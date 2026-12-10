"""Build a small offline preview of a procedural mechanical scene."""

import argparse
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

from .assemble import compose
from .blender.geometry import sample_frames
from .blender.render import FPS, PREVIEW_FRAMES, PREVIEW_SIZE, scene_frame_count
from .blender.timing import NarrationTiming
from .episode import load_episode
from .pipeline import mix, qc, sfx, subs, tts
from .pipeline._audio import write_wav

SCENES = Path(__file__).resolve().parents[1] / "scenes"
FEATURES = {
    "pin_tumbler": ("shear", "Shear line", "shear_line", "spin", "shear_r"),
    "zipper": ("channel", "Slider channel", "slider", "locks", "channel"),
    "freewheel": ("spring", "Pawl spring", "springs", "catch", "spring"),
}


def _render(blender, scene_dir, timings_path, out):
    subprocess.run(
        [str(blender), "--background", "--factory-startup", "--threads", "1",
         "--python-exit-code", "1", "--python", str(scene_dir / "scene.py"), "--",
         "--timings", str(timings_path), "--out", str(out), "--preview", "--render"],
        check=True,
    )
    return json.loads((out / "anchors.json").read_text(encoding="utf-8"))


def _audio(out, timings, feature_time, action_time, anchors, normalize):
    narration = out / "narration.wav"
    music = out / "music.wav"
    write_wav(music, sfx.music_bed(timings["duration"] + 1.5, 96, "D minor", "pulse", 7))
    whoosh, tick, hit = (out / f"{name}.wav" for name in ("whoosh", "tick", "hit"))
    sfx.whoosh(whoosh, seed=3)
    sfx.tick(tick, seed=4)
    sfx.hit(hit, seed=1)
    cues = [
        {"sfx_path": whoosh, "t": 0.10, "gain_db": -12},
        {"sfx_path": tick, "t": feature_time, "gain_db": -14},
        {"sfx_path": hit, "t": action_time, "gain_db": -12},
    ]
    cues.extend({"sfx_path": tick, "t": time, "gain_db": -18} for time in anchors.get("ticks", []))
    mix_path = out / "mix.wav"
    mix.mix(narration, music, cues, mix_path, normalize=normalize)
    return mix_path


def _feature_labels(timeline, line, text, anchor, anchors, source_frames, frame_rate):
    start, end = timeline.L(line), timeline.L(line, "end")
    if not source_frames:
        return [{"text": text, "start": start, "end": end}]
    labels = []
    for index, frame in enumerate(source_frames):
        visible_from = max(start, index / frame_rate)
        visible_to = min(end, (index + 1) / frame_rate)
        if visible_to - visible_from < 0.01:
            continue
        x, y = anchors["pts"][frame][anchor]
        labels.append({
            "text": text, "start": visible_from, "end": visible_to,
            "x": min(840, max(240, x)), "y": min(1020, max(220, y - 100)),
        })
    return labels


def _is_link_or_junction(path: Path) -> bool:
    if path.is_symlink():
        return True
    isjunction = getattr(os.path, "isjunction", None)
    return bool(isjunction and isjunction(path))


def _ensure_safe_output_dir(out_dir: Path) -> Path:
    target = Path(out_dir)
    for entry in (target, *target.parents):
        if entry.exists() and _is_link_or_junction(entry):
            raise ValueError(f"Refusing symlink or junction in output path: {entry}")
    if target.exists():
        if not target.is_dir():
            raise ValueError(f"Output path exists and is not a directory: {target}")
        for child in target.rglob("*"):
            if _is_link_or_junction(child):
                raise ValueError(f"Refusing symlink or junction inside output directory: {child}")
    return target.resolve()


def run_demo(scene_name, out, blender=None):
    """Generate local media and return a summary of the stages and QC checks."""
    scene_dir = SCENES / scene_name
    episode = load_episode(scene_dir / "episode.json")
    out = _ensure_safe_output_dir(out)
    out.mkdir(parents=True, exist_ok=True)
    timings_path, captions = out / "timings.json", out / "captions.ass"
    timings = tts.synth_script(episode["lines"], out / "narration.wav", timings_path,
                              voice=episode["voice"], speed=episode["speed"], backend=tts.MockTTS())
    subs.build_ass(timings, captions)
    timeline = NarrationTiming(episode, timings)
    frame_count = scene_frame_count(timings["duration"])
    visual_dir = out / "blender"
    anchors = _render(blender, scene_dir, timings_path, visual_dir) if blender else {}
    line, label, feature, action, anchor = FEATURES[scene_name]
    events = anchors.get("events", {})
    feature_time = events.get(feature, timeline.L(line))
    action_time = events.get(action, timeline.L(line, "end"))
    ffmpeg = shutil.which("ffmpeg") is not None
    mix_path = _audio(out, timings, feature_time, action_time, anchors, ffmpeg)
    total = timings["duration"] + 1.5
    summary = {
        "scene": scene_name,
        "narration_seconds": round(timings["duration"], 3),
        "blend_frames_rendered": min(PREVIEW_FRAMES, frame_count) if blender else 0,
        "mix": mix_path.name,
        "loudness_normalized": ffmpeg,
    }
    if not ffmpeg:
        return summary | {"video": "skipped (FFmpeg unavailable)", "qc": "skipped"}
    visual = {}
    source_frames, frame_rate = [], None
    if blender:
        rendered_count = summary["blend_frames_rendered"]
        frame_rate = rendered_count * FPS / frame_count
        source_frames = sample_frames(0, frame_count - 1, rendered_count)
        visual = {"frames": visual_dir / "frames", "frame_count": rendered_count, "frame_rate": frame_rate}
    labels = [{"text": episode["title"], "start": 0, "end": min(2.0, total)}]
    labels.extend(_feature_labels(timeline, line, label, anchor, anchors, source_frames, frame_rate))
    mp4 = out / "preview.mp4"
    compose(mix_path, captions, mp4, duration=total, labels=labels, size=PREVIEW_SIZE,
            fps=FPS, preview=True, **visual)
    summary["video"] = mp4.name
    if shutil.which("ffprobe") is None:
        return summary | {"qc": "skipped (ffprobe unavailable)"}
    width, height = PREVIEW_SIZE
    expected = {"w": width, "h": height, "fps": FPS, "min_dur": total - 0.1, "max_dur": total + 0.1}
    checks = qc.qc_video(mp4, expected, captions, out / "qc.md", timings_json=timings_path)
    summary["qc"] = {
        "passed": sum(result["pass"] for result in checks.values()),
        "total": len(checks),
        "failed": [name for name, result in checks.items() if not result["pass"]],
        "report": "qc.md",
    }
    return summary


def main(argv=None):
    parser = argparse.ArgumentParser(description="Build an offline mechanical preview")
    parser.add_argument("--scene", choices=FEATURES, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--blender", type=Path, help="Path to a local Blender executable")
    args = parser.parse_args(argv)
    try:
        blender = args.blender.resolve(strict=True) if args.blender else None
        summary = run_demo(args.scene, args.out, blender)
    except subprocess.CalledProcessError as error:
        stderr = error.stderr.decode("utf-8", errors="replace") if isinstance(error.stderr, bytes) else error.stderr
        message = (stderr or "").strip() or f"media tool exited with status {error.returncode}"
        print(f"Demo failed ({message})", file=sys.stderr)
        return 1
    except (OSError, ValueError, RuntimeError) as error:
        print(f"Demo failed ({error})", file=sys.stderr)
        return 1
    print(json.dumps(summary, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
