# Architecture

This document describes the system design of **Procedural 3D Visualization Engine**: its module responsibilities,
artifact data flow, state management, and failure handling.

## System design goals

1. **Audio-first synchronization**: Speech synthesis and word-boundary alignment run before 3D scene baking so that
   animation keyframes, mechanical sound cues, and karaoke captions share a single timeline (`timings.json`).
2. **Tiered offline execution**: Every stage works locally without network access or cloud APIs, and the demo pipeline
   adapts to the tools installed on the host (pure Python/NumPy -> FFmpeg -> FFmpeg + FFprobe + Blender).
3. **Deterministic outputs**: `MockTTS`, procedural `sfx` generators, and `sfx.music_bed` are explicitly seeded so audio
   and timing artifacts are reproducible across runs.

## Components

| Component | Module(s) | Responsibility |
| --- | --- | --- |
| Episode loader & validator | `viz_engine/episode.py` | Parses episode JSON (`utf-8-sig`) and enforces top-level and per-line schema invariants. |
| TTS & word aligner | `viz_engine/pipeline/tts.py` | Synthesizes mono 24 kHz lines via `TTSBackend` (`MockTTS` or `KokoroTTS`), trims silence, upsamples to 48 kHz, and aligns word spans to short-time energy valleys. |
| Subtitle builder | `viz_engine/pipeline/subs.py` | Converts `timings.json` into 1080×1920 ASS events with 3-word / 16-char chunks, per-word color states, 80 ms pop animation, and font fallback resolution. |
| Procedural audio & mixer | `viz_engine/pipeline/_audio.py`, `sfx.py`, `mix.py` | Generates 48 kHz PCM16 effects and music beds; mixes narration, ducked music, and timed SFX cues; normalizes to −14 LUFS / −1.5 dBTP via two-pass FFmpeg `loudnorm` or peak-limits in NumPy. |
| Blender math & toolkit | `viz_engine/blender/geometry.py`, `timing.py`, `toolkit.py`, `render.py` | Separates pure-Python geometry and `NarrationTiming` cue queries from `bpy`-dependent mesh, material, boolean cutaway, lighting, camera, and Eevee render helpers. |
| Mechanical scenes | `scenes/*/scene.py`, `scenes/*/episode.json` | Build procedural 3D rigs (`pin_tumbler`, `zipper`, `freewheel`), bake 30 fps keyframes from `NarrationTiming`, project 3D anchors to 1080×1920 coordinates, and emit `anchors.json` + PNG frames. |
| Video compositor | `viz_engine/assemble.py` | Validates PNG frame sequences and builds H.264/AAC MP4s with timed labels, ASS subtitles, trailing pad/clone, and audio fade-out. |
| Media quality checker | `viz_engine/pipeline/qc.py` | Probes streams with FFprobe, runs FFmpeg video/audio/loudness detectors, computes word-level or silence-proxy subtitle coverage, and writes `qc.md`. |
| Checkpoint store | `viz_engine/pipeline/checkpoint.py` | Persists completed stage output paths per episode in `CHECKPOINTS/<episode>.json` behind an OS file lock. |
| Demo orchestrator | `viz_engine/demo.py` | Runs the end-to-end preview flow and outputs a structured JSON summary. |

## Data flow

```mermaid
flowchart TD
    E[episode.json] -->|validate_episode| T[tts.synth_script]
    T -->|48 kHz PCM16| NW[narration.wav]
    T -->|line & word intervals| TJ[timings.json]

    TJ --> S[subs.build_ass]
    S --> CA[captions.ass]

    E --> SC[scenes/&lt;name&gt;/scene.py]
    TJ --> SC
    SC -->|preview: up to 24 PNGs<br/>full: all frames + scene.blend| FR[blender/frames/frame_XXXX.png]
    SC -->|pts, ticks, events, lines| AN[blender/anchors.json]

    TJ -->|duration + 1.5 s| SFX[sfx.music_bed + whoosh/tick/hit]
    AN -->|mechanical ticks & events| MIX[mix.mix]
    NW --> MIX
    SFX --> MIX
    MIX -->|2-pass loudnorm or PCM16 peak limit| MW[mix.wav]

    FR -->|optional| ASM[assemble.compose]
    AN -->|feature label coords| ASM
    CA --> ASM
    MW --> ASM
    ASM -->|libx264 + aac| MP4[preview.mp4]

    MP4 --> QC[qc.qc_video]
    CA --> QC
    TJ --> QC
    QC --> QCR[qc.md]
```

### Timeline & coordinate conventions

- **Audio sample rate**: All final audio assets (`narration.wav`, `music.wav`, SFX WAVs, `mix.wav`) run at `48_000` Hz (`_audio.SAMPLE_RATE`). `TTSBackend` operates at `24_000` Hz (`KOKORO_RATE`) and `tts._upsample` doubles the rate with a 32-tap windowed-sinc kernel.
- **Video timeline**: `render.FPS` is `30` fps. Total visual frame count is `ceil((narration_duration + VISUAL_TAIL) * 30)` where `VISUAL_TAIL = 0.9` s; the audio mix adds a `1.5` s tail (`mix.py`).
- **Canvas**: Full render resolution is `1080×1920` (`FINAL_SIZE`), matching ASS `PlayResX: 1080`, `PlayResY: 1920`. Preview mode renders at `270×480` (`PREVIEW_SIZE`) across up to `24` sampled frames (`PREVIEW_FRAMES`) and scales/pads to target dimensions in `assemble.compose`, while `anchors.json` stores projected coordinates in `1080×1920` ASS space (`_feature_labels` clamps them to `[240..840, 220..1020]`).

## State and persistence

- **Run outputs (`--out`)**: Each invocation of `viz_engine.demo` or `scene.py` writes artifacts into the caller-specified output directory. Intermediate staging directories are created with `tempfile.TemporaryDirectory` inside the target parent directory (e.g., `mix-` in `mix.py`, `compose-` in `assemble.py`) and promoted via `os.replace` so partial outputs do not overwrite final files.
- **Checkpoints (`CHECKPOINTS/<episode>.json`)**:
  - `checkpoint.mark_done(episode, stage, outputs)` records absolute output paths per stage name.
  - Concurrency safety is handled via a companion `.lock` file (`CHECKPOINTS/<episode>.lock`) locked with `msvcrt.locking` on Windows or `fcntl.flock` on POSIX, because the JSON file itself is replaced atomically on every update (`NamedTemporaryFile` + `flush` + `os.fsync` + `os.replace`).
  - `checkpoint.is_done(episode, stage)` returns `True` only when the stage is recorded **and** every recorded output path still exists on disk. `checkpoint.reset(episode, stage)` removes a single stage key to force re-execution.

## Failure handling and degradation

### 1. Capability degradation in `viz_engine.demo`

| Available tools | Audio path | Video path | QC path |
| --- | --- | --- | --- |
| Python + NumPy only | `MockTTS` + procedural SFX + `mix(..., normalize=False)` peak-protected PCM16 `mix.wav` | Skipped (`"video": "skipped (FFmpeg unavailable)"`) | Skipped |
| + FFmpeg (no FFprobe) | Two-pass `loudnorm` 24-bit PCM `mix.wav` | `preview.mp4` on solid `0x20304A` background | Skipped (`"qc": "skipped (ffprobe unavailable)"`) |
| + FFmpeg + FFprobe | Two-pass `loudnorm` `mix.wav` | `preview.mp4` on solid `0x20304A` background | Full 12-check `qc.md` (`freeze` fails on static background) |
| + Blender (`--blender`) | Two-pass `loudnorm` `mix.wav` with `anchors.json` tick/event cues | Up to 24 Eevee frames (270×480) + animated labels -> `preview.mp4` | Full 12-check `qc.md` (`freeze` fails when 24 frames are held over full duration) |

### 2. Input and media validation

- **Episode schema (`episode.py`)**: Rejects non-object payloads, invalid identifiers (`[a-z][a-z0-9_-]*`), duplicate line IDs, empty text, or non-finite/out-of-range `speed` and `pause_after` with `ValueError`.
- **Stale timing guard (`NarrationTiming`)**: Compares each `episode["lines"][i]["text"]` against `timings["lines"][i]["text"]` (`zip(..., strict=True)`) and raises `ValueError` if a scene is built against outdated timings.
- **PNG frame validation (`assemble._check_frames`)**: Verifies contiguous `frame_0000.png`-style naming with no missing or extra files, minimum byte length (45 bytes), PNG magic header (`\x89PNG\r\n\x1a\n`), and trailing `IEND` chunk before starting FFmpeg.
- **Safe ASS staging (`assemble.compose`)**: Copies subtitles and builds `labels.ass` inside a temporary working directory using fixed relative filenames so FFmpeg `ass=` filter arguments do not break on colons, backslashes, or spaces in host paths.

### 3. Runtime error handling

- **Subprocess failures**: `demo.main` catches `subprocess.CalledProcessError` (decoding stderr when bytes) and `(OSError, ValueError, RuntimeError)`, printing a concise error to `stderr` and returning exit code `1`. `assemble.compose` raises `RuntimeError` containing captured FFmpeg `stderr` on non-zero exit.
- **Non-finite `loudnorm` edge case (`mix._second_pass_filter`)**: If FFmpeg's first-pass `loudnorm` JSON reports `-inf` or `nan` (for example on digital silence), the mixer omits `linear=true` and falls back to the single-pass `loudnorm` target expression instead of passing invalid numeric parameters.
- **Blender API compatibility**:
  - `viz_engine.blender.toolkit` catches `ModuleNotFoundError` for `bpy` so pure-Python modules and tests can import `viz_engine.blender`; calling `bpy`-dependent helpers outside Blender raises `RuntimeError` via `require_blender()`.
  - `render.configure_render` tries `BLENDER_EEVEE` and falls back to `BLENDER_EEVEE_NEXT`, and conditionally sets Eevee attributes via `hasattr`.
  - `toolkit.set_alpha` supports both `surface_render_method` (Blender 4.2+/5.x) and `blend_method` (earlier 4.x), and `toolkit.linearize_keyframes` handles both legacy `action.fcurves` and layered `action.layers` / `channelbags`.
- **Checkpoint safety (`checkpoint._write`)**: If `os.replace` fails, the `finally` block unlinks the temporary `.tmp` file so the previous checkpoint JSON remains intact and no orphan temp files accumulate.
