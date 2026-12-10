
# Technical notes

## Modules

| Module | Responsibility |
| --- | --- |
| `viz_engine.episode` | Reads and validates episode JSON. Each episode has an ID, title, voice, positive speed, and ordered lines with unique IDs, text, and nonnegative pauses. |
| `viz_engine.pipeline.checkpoint` | Records stages behind a per-episode file lock and atomically replaces checkpoint JSON. A recorded stage is complete while all recorded outputs exist. |
| `viz_engine.pipeline.tts` | Synthesizes and trims each line, resamples narration to 48 kHz, and estimates word boundaries from syllable weights and short-time energy valleys. `MockTTS` emits deterministic tones and noise. The optional `KokoroTTS` adapter imports Kokoro on first use and accepts local model and voice files. |
| `viz_engine.pipeline.subs` | Builds ASS karaoke with short chunks, one highlight state per word, and a pop animation on chunk transitions. |
| `viz_engine.pipeline.sfx` and `mix` | Generate original effects and a seeded music bed. The mixer applies narration-driven ducking with a 30 ms attack and 250 ms release, places cues, and normalizes through two FFmpeg passes to −14 LUFS and −1.5 dBTP. |
| `viz_engine.pipeline.qc` | Checks streams, dimensions, frame rate, duration, black frames, frozen video, silence, loudness, true peak, and subtitle coverage. Coverage uses timed words when available. |
| `viz_engine.blender` | Provides geometry and narration math in regular Python. The Blender toolkit adds procedural materials and primitives, booleans, section planes, light and camera rigs, and animation keyframes. |
| `scenes/` | Provides pin-tumbler, zipper, and bicycle freewheel examples with independent episode specs and projected label anchors. |
| `viz_engine.assemble` | Composes a PNG sequence, source video, or solid color with mixed audio, timed labels, and ASS subtitles. Label and subtitle styles accept a system font family. |
| `viz_engine.demo` | Runs the local preview and prints a JSON summary with generated media and QC results. |

## Data flow

Episode JSON feeds MockTTS, which writes `narration.wav` and `timings.json`. The same timing file drives karaoke in `captions.ass` and the scene's line and word cues. With Blender enabled, the scene bakes its 30 fps motion and exports projected positions and mechanical events to `blender/anchors.json`. The preview samples up to 24 evenly spaced frames at 270×480 and holds each sample on the original narration timeline. Mechanical events can supply extra sound cues, and sampled positions move feature labels with the rendered frames.

The audio stage writes the procedural bed and effects, then produces `mix.wav` with a 1.5-second tail. FFmpeg combines the mix, picture, and overlays into `preview.mp4`. FFprobe and FFmpeg measure the result and the demo writes `qc.md`. A freeze finding is possible on held preview frames and on the solid background. The demo reports the measured finding using the same detector as the QC module.

Without Blender, FFmpeg supplies the background. Without FFmpeg, the demo still writes audio, timings, and captions. It uses the same cue placement and ducking with a peak-protected PCM16 mix, then skips MP4 encoding and QC. Without FFprobe, it encodes the MP4 when FFmpeg is available and skips QC.

## Public edition scope

The examples use new technical narration and procedural materials, geometry, sound, and lighting. The public runner accepts executable paths and a local output directory. It uses a small set of technical overlays, seeded audio, and a sparse preview. The reusable checkpoint API remains available for resumable workflows. The final Blender mode writes a 1080×1920 scene with a full-rate timeline and can render its frame sequence or a selected range.

## Commands

Run from the repository root with Python 3.12 and NumPy. FFmpeg with libass and libx264 support and FFprobe enable MP4 and QC. Blender 4.x or 5.x enables rendered previews.

```text
python -m unittest discover -s tests -t .
python -m viz_engine.demo --scene pin_tumbler --out demo-output
python -m viz_engine.demo --scene pin_tumbler --out demo-rendered --blender "<path-to-blender>"
```

A scene can also be built directly in Blender. Omit `--render` to save the scene and anchors without rendering. Use `--start` and `--end` together to render just one frame as a still.

```text
blender --background --factory-startup --python-exit-code 1 --python scenes/pin_tumbler/scene.py -- --timings demo-output/timings.json --out scene-output --render
```

Without `--blender`, the assembly runs over a solid background so QC passes 11 of 12 checks and flags `freeze` as expected. With `--blender`, up to 24 preview frames (270×480) are rendered and held across the narration timeline, so `freeze` is also reported in preview mode. `docs/assets/blender_preview.png` is frame 24 from a procedural `pin_tumbler` preview render. Note that even in full-rate mode, `VISUAL_TAIL` (0.9 s) is shorter than the audio mix tail (1.5 s), so callers aiming for a zero-freeze QC pass should align the visual tail duration with the audio mix tail.
