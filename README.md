<p align="center"><img src="docs/assets/banner.svg" alt="Procedural 3D Visualization Engine" width="100%"></p>

# Procedural 3D Visualization Engine

A Python and Blender (`bpy`) pipeline that builds procedural 1080×1920 mechanical visualizations driven by
**narration word timings, procedural audio mixing with ducking and EBU R128 loudness normalization, word-highlighted
ASS subtitles, and FFmpeg quality checks**, all runnable offline with deterministic synthetic defaults.

![Python](https://img.shields.io/badge/python-3.12-3776AB?logo=python&logoColor=white)
![Dependency](https://img.shields.io/badge/dependency-numpy-013243?logo=numpy&logoColor=white)
![Tests](https://img.shields.io/badge/tests-unittest-informational)
![Renderer](https://img.shields.io/badge/renderer-Blender%20%2B%20FFmpeg-E87D0D)

## Overview

The engine turns structured episode specifications (`episode.json`) into vertical 30 fps mechanical explainers where
audio timing leads animation. Narration is synthesized and segmented into line and word boundaries first; those timing
cues then drive both word-level ASS karaoke captions and keyframed 3D motion, section cuts, and camera moves inside
Blender.

Everything degrades gracefully for local development and testing without external services: the default `MockTTS`
synthesizes deterministic tones using only Python and NumPy, the mixer falls back to peak-protected PCM16 mixing when
FFmpeg is absent, and the demo composes overlays onto a solid background when Blender is not supplied.

## Core engineering features

| Feature | Module | What it does |
|---|---|---|
| Episode specification validation | `viz_engine/episode.py` | Loads UTF-8/BOM JSON episodes and validates lowercase identifiers, unique line IDs, non-empty text, positive speed, and finite nonnegative pauses. |
| Narration synthesis & word alignment | `viz_engine/pipeline/tts.py` | Trims silence, upsamples 24 kHz mono speech to 48 kHz via windowed-sinc interpolation, and snaps syllable-weighted word boundaries to 10 ms short-time energy valleys. Includes offline `MockTTS` and optional lazy-loaded `KokoroTTS`. |
| Word-highlighted ASS subtitles | `viz_engine/pipeline/subs.py` | Generates 1080×1920 ASS captions grouped into chunks of up to 3 words and 16 characters, with per-word color highlighting, an 80 ms pop transition, system font fallback lookup, and ASS escape sanitization. |
| Procedural SFX & music bed | `viz_engine/pipeline/sfx.py`, `viz_engine/pipeline/_audio.py` | Synthesizes deterministic 48 kHz PCM16 effects (`whoosh`, `hit`, `riser`, `pop`, `tick`, `ding`, `sub_boom`, `glitch`) and a seeded chord/kick `music_bed`. |
| Narration-ducked audio mixing | `viz_engine/pipeline/mix.py` | Loops the music bed across a 1.5 s tail, applies narration-activity ducking (30 ms attack, 250 ms release), places timed SFX cues, and runs two-pass FFmpeg `loudnorm` to −14 LUFS / −1.5 dBTP (or NumPy peak protection offline). |
| Blender toolkit & timing math | `viz_engine/blender/geometry.py`, `timing.py`, `toolkit.py`, `render.py` | Provides Blender-independent geometry math, `NarrationTiming` cue lookups (`L`, `W`), `smooth_crossings` event timing, procedural `bpy` mesh/material/boolean/section/camera/lighting helpers, and Eevee render configuration. |
| Example mechanical scenes | `scenes/pin_tumbler/`, `scenes/zipper/`, `scenes/freewheel/` | Three self-contained mechanical scenes with episode scripts, procedural 3D geometry, animated section planes, projected 2D label anchors, and mechanical tick cues. |
| Video & overlay composition | `viz_engine/assemble.py` | Validates contiguous `frame_0000.png` PNG sequences (header and `IEND` trailer), source video, or solid color backgrounds, and burns timed labels and ASS captions into H.264/AAC MP4 via FFmpeg. |
| Automated quality checks | `viz_engine/pipeline/qc.py` | Uses FFprobe and FFmpeg (`blackdetect`, `freezedetect`, `silencedetect`, `ebur128`) to validate 12 total checks (11 media/loudness checks plus 1 word-timing or silence-proxy subtitle coverage check), writing a Markdown report (`qc.md`). |
| Atomic production checkpoints | `viz_engine/pipeline/checkpoint.py` | Tracks completed stages per episode in `CHECKPOINTS/<episode>.json` using cross-platform file locks (`msvcrt` / `fcntl`), atomic `os.replace` writes, and output-existence verification. |
| Offline preview runner | `viz_engine/demo.py` | End-to-end CLI that runs TTS, subtitles, optional Blender preview rendering (up to 24 frames at 270×480), audio mixing, MP4 composition, and QC, printing a JSON summary. |

## Architecture

```mermaid
flowchart LR
    Ep[(scenes/&lt;name&gt;/episode.json)] --> Load[episode.py<br/>validate schema]
    Load --> TTS[pipeline/tts.py<br/>MockTTS or KokoroTTS]
    TTS --> Nar[(narration.wav<br/>48 kHz)]
    TTS --> Tim[(timings.json<br/>line &amp; word spans)]

    Tim --> Subs[pipeline/subs.py<br/>chunk &amp; highlight]
    Subs --> ASS[(captions.ass)]

    Tim --> Scene[scenes/&lt;name&gt;/scene.py<br/>Blender bpy + toolkit]
    Ep --> Scene
    Scene --> Frames[(blender/frames/*.png)]
    Scene --> Anchors[(blender/anchors.json<br/>pts + ticks + events)]

    SFX[pipeline/sfx.py<br/>music bed + effects] --> Mix[pipeline/mix.py<br/>30/250 ms duck + loudnorm]
    Nar --> Mix
    Anchors -->|tick &amp; event cues| Mix
    Mix --> MixWav[(mix.wav)]

    Frames --> Asm[assemble.py<br/>FFmpeg libx264/aac]
    Anchors -->|projected label coords| Asm
    ASS --> Asm
    MixWav --> Asm
    Asm --> MP4[(preview.mp4)]

    MP4 --> QC[pipeline/qc.py<br/>FFprobe + FFmpeg]
    ASS --> QC
    Tim --> QC
    QC --> Report[(qc.md)]

    CP[pipeline/checkpoint.py<br/>optional stage state] -.->|atomic JSON + lock| Load
```

### System workflow

```mermaid
sequenceDiagram
    participant CLI as viz_engine.demo
    participant TTS as pipeline.tts (MockTTS)
    participant Sub as pipeline.subs
    participant Bl as Blender scene.py
    participant Mix as pipeline.mix
    participant Asm as assemble.compose
    participant QC as pipeline.qc

    CLI->>TTS: synth_script(episode.lines)
    TTS-->>CLI: narration.wav + timings.json
    CLI->>Sub: build_ass(timings.json)
    Sub-->>CLI: captions.ass
    alt --blender provided
        CLI->>Bl: --preview --render --timings timings.json
        Bl-->>CLI: up to 24 PNGs (270x480) + anchors.json
    else no Blender
        Note over CLI: Use solid background (0x20304A), no anchors
    end
    CLI->>Mix: mix(narration, music_bed, cues, normalize=ffmpeg_present)
    Mix-->>CLI: mix.wav (with 1.5 s tail)
    alt FFmpeg available
        CLI->>Asm: compose(mix.wav, captions.ass, frames/background, labels)
        Asm-->>CLI: preview.mp4
        alt FFprobe available
            CLI->>QC: qc_video(preview.mp4, expected, captions.ass, timings.json)
            QC-->>CLI: qc.md + check summary
        else no FFprobe
            CLI-->>CLI: skip QC
        end
    else no FFmpeg
        CLI-->>CLI: skip MP4 & QC (keep PCM16 mix.wav)
    end
```

More detail on components, state, and failure handling: [docs/architecture.md](docs/architecture.md) · module reference: [docs/TECHNICAL_NOTES.md](docs/TECHNICAL_NOTES.md).

## Technology stack

- **Python 3.12** with **NumPy** (`requirements.txt`) for audio synthesis, signal processing, timing math, and pipeline orchestration.
- **Blender 4.x / 5.x** (`bpy`, `bmesh`, `mathutils`, `bpy_extras`) for procedural 3D modeling, live boolean cutaways, lighting, camera rigs, and Eevee rendering (`BLENDER_EEVEE` / `BLENDER_EEVEE_NEXT`).
- **FFmpeg** (`libx264`, `libass`, `loudnorm`, `ebur128`, `blackdetect`, `freezedetect`, `silencedetect`) and **FFprobe** for video assembly, loudness normalization, and media QC.
- **Optional local TTS**: `kokoro-onnx` and `soundfile` (`requirements-optional.txt`) for `KokoroTTS` with caller-supplied model and voice files.
- **`unittest`** for the automated test suite.

## Demonstration

<p align="center"><img src="docs/assets/blender_preview.png" alt="Procedural pin-tumbler housing, low-resolution Blender preview frame" width="270"></p>

*Low-resolution preview frame (270×480, frame 24) rendered by `viz_engine.demo --blender` from the procedural pin-tumbler scene.*

The demo builds the `pin_tumbler` episode offline using `MockTTS`, procedural SFX/music, ASS captions, FFmpeg loudness
normalization, and QC over a solid background (no Blender required):

```powershell
python -m viz_engine.demo --scene pin_tumbler --out demo-output
```

Output observed when running the command in an environment with Python 3.12, FFmpeg, and FFprobe (without `--blender`):

```json
{
  "scene": "pin_tumbler",
  "narration_seconds": 26.355,
  "blend_frames_rendered": 0,
  "mix": "mix.wav",
  "loudness_normalized": true,
  "video": "preview.mp4",
  "qc": {
    "passed": 11,
    "total": 12,
    "failed": [
      "freeze"
    ],
    "report": "qc.md"
  }
}
```

The `freeze` check fails as expected when no rendered animation frames are supplied (solid static background) or when
up to 24 sparse preview frames (`--blender`) are held across the 26.355 s narration. Available demo scenes are
`pin_tumbler`, `zipper`, and `freewheel`.

## Installation and quick start

```powershell
git clone https://github.com/mohammedazzouzi1/procedural-3d-visualization-engine.git
cd procedural-3d-visualization-engine
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
python -m unittest discover -s tests -t .
python -m viz_engine.demo --scene pin_tumbler --out demo-output
```

To include a low-resolution rendered preview from a local Blender installation, or build and render a full 1080×1920
Blender scene directly:

```powershell
python -m viz_engine.demo --scene pin_tumbler --out demo-rendered --blender "<path-to-blender>"
blender --background --factory-startup --python-exit-code 1 --python scenes/pin_tumbler/scene.py -- --timings demo-output/timings.json --out scene-output --render
```

For local neural narration with `KokoroTTS`, install optional dependencies (`pip install -r requirements-optional.txt`)
and pass paths to local Kokoro ONNX model and voice files to `viz_engine.pipeline.tts.KokoroTTS`.

## Configuration

No global configuration files or environment variables are required. Behavior is configured through per-scene episode
specifications and CLI arguments:

- **Episode specifications (`scenes/<name>/episode.json`)**: Define `id`, `title`, `voice`, `speed`, and ordered `lines`
  (`id`, `text`, `pause_after`). Minimal example structure:

```json
{
  "id": "example_mechanism",
  "title": "Example mechanism",
  "voice": "mock",
  "speed": 1,
  "lines": [
    {
      "id": "intro",
      "text": "First spoken line.",
      "pause_after": 0.12
    }
  ]
}
```

- **Demo CLI (`viz_engine.demo`)**: `--scene {pin_tumbler,zipper,freewheel}`, `--out <dir>`, and optional `--blender <exe>`.
- **Scene CLI (`scenes/<name>/scene.py`)**: `--timings <path>`, `--out <dir>`, optional `--episode <path>`, `--preview`,
  `--render`, `--start <frame>`, and `--end <frame>`.
- **QC CLI (`viz_engine.pipeline.qc`)**: `<mp4> [--ass <path>] [--timings <path>] [--out <report.md>]`.

## Testing and quality assurance

```powershell
python -m unittest discover -s tests -t . -v
```

The test suite runs offline against temporary directories with synthetic audio/JSON fixtures and mocked
`subprocess`/FFmpeg calls (no Blender binary or network required). It covers episode schema validation, TTS syllable
weighting and energy-valley alignment, ASS chunking and escaping, procedural SFX/music determinism, ducking envelope
dynamics and two-pass `loudnorm` parsing, FFmpeg QC parsing and word-timing subtitle coverage, PNG sequence validation,
atomic locked checkpoints, and Blender-free geometry/timing helpers.

GitHub Actions (`.github/workflows/tests.yml`) runs the full test suite and the offline `pin_tumbler` demo on
`ubuntu-latest` with Python 3.12 and FFmpeg on every push and pull request.

## Security considerations

- **No credentials or network calls**: The repository stores no secrets, tokens, or `.env` files. Offline tests and
  `viz_engine.demo` use synthetic data and `MockTTS` with zero network requests; `KokoroTTS` reads only caller-supplied
  local model and voice files.
- **Path and input sanitization**: `checkpoint.py` rejects episode names containing path separators, `:`, null bytes,
  `.`, or `..`. `episode.py` enforces strict identifier patterns and finite numeric bounds. `assemble.py` verifies
  contiguous `frame_0000.png` sequences along with PNG signatures and `IEND` trailers before invoking FFmpeg.
- **Safe subprocess and filtergraph handling**: External commands (`ffmpeg`, `ffprobe`, `fc-list`, `blender`) are
  invoked as argument arrays without shell interpolation. `assemble.py` validates `background` color literals before
  constructing `lavfi` inputs, copies ASS files into a temporary directory under fixed relative names (`captions.ass`,
  `labels.ass`), and `subs.py` escapes `{`, `}`, and `\` characters. Output helpers also reject symlinks and Windows
  junctions.
- See [SECURITY.md](SECURITY.md).

## Limitations and roadmap

Implemented: everything listed in the Core engineering features table above.

Current limitations:

- **Blender paths are not run in CI**: Automated tests verify Blender-independent geometry and timing helpers and ensure
  `viz_engine.blender.toolkit` imports without `bpy`, while full Blender scene execution and rendering are run locally
  with a Blender 4.x/5.x installation.
- **Preview freeze finding**: `viz_engine.demo` uses either a solid background or up to 24 held preview frames across
  the full narration duration, so the QC `freeze` detector flags static segments in preview mode. Even in full-rate mode,
  `VISUAL_TAIL` (0.9 s) is shorter than the 1.5 s audio tail in `mix.py`, so `tpad` holds the final frame unless visual
  and audio tail lengths are matched.
- **Checkpoint module is standalone**: `viz_engine.pipeline.checkpoint` provides atomic stage tracking as a library
  module and is not wired into `viz_engine.demo` automatically.
- **Kokoro language/rate constraints**: `KokoroTTS` is configured for `lang="en-us"` at 24 kHz and requires local model
  and voice files outside the repository.

Planned (not implemented):

- Automated CI coverage for headless Blender scene builds.
- A batch pipeline CLI wiring `viz_engine.pipeline.checkpoint` across TTS, Blender rendering, mixing, assembly, and QC.
- Configurable language and sample-rate options in `KokoroTTS`.

## License

No license has been selected yet. All rights reserved until a license file is added.
