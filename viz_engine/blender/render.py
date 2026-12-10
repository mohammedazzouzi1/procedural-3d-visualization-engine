"""Shared command-line entry and render settings for Blender examples."""

import argparse
import json
import math
import os
import sys
from pathlib import Path

from viz_engine.episode import load_episode

from .geometry import sample_frames
from .timing import NarrationTiming
from .toolkit import require_blender

FPS = 30
FINAL_SIZE = (1080, 1920)
PREVIEW_SIZE = (270, 480)
PREVIEW_FRAMES = 24
VISUAL_TAIL = 0.9


def scene_frame_count(duration):
    return math.ceil((duration + VISUAL_TAIL) * FPS)


def _is_link_or_junction(path: Path) -> bool:
    if path.is_symlink():
        return True
    isjunction = getattr(os.path, "isjunction", None)
    return bool(isjunction and isjunction(path))


def _assert_safe_dir(path: Path) -> Path:
    target = Path(path)
    for entry in (target, *target.parents):
        if entry.exists() and _is_link_or_junction(entry):
            raise ValueError(f"Refusing symlink or junction path: {entry}")
    return target.resolve()


def scene_args(default_episode):
    parser = argparse.ArgumentParser(description="Build a procedural Blender example")
    parser.add_argument("--episode", type=Path, default=default_episode)
    parser.add_argument("--timings", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--render", action="store_true")
    parser.add_argument("--preview", action="store_true")
    parser.add_argument("--start", type=int, default=0)
    parser.add_argument("--end", type=int)
    args = parser.parse_args(sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else [])
    timings = json.loads(args.timings.read_text(encoding="utf-8"))
    episode = load_episode(args.episode)
    narration = NarrationTiming(episode, timings, FPS)
    args.out = _assert_safe_dir(args.out)
    args.out.mkdir(parents=True, exist_ok=True)
    return args, timings, narration


def configure_render(scene, preview):
    """Configure Eevee at quarter dimensions with limited sampling for previews."""
    render = scene.render
    try:
        render.engine = "BLENDER_EEVEE"
    except (TypeError, ValueError):
        render.engine = "BLENDER_EEVEE_NEXT"
    render.resolution_x, render.resolution_y = PREVIEW_SIZE if preview else FINAL_SIZE
    render.resolution_percentage = 100
    render.image_settings.file_format = "PNG"
    render.image_settings.color_mode = "RGB"
    render.fps = FPS
    render.use_overwrite = True
    render.use_placeholder = False
    render.film_transparent = False
    if preview:
        render.threads_mode = "FIXED"
        render.threads = 1
    eevee = getattr(scene, "eevee", None)
    for name, value in (("taa_render_samples", 8 if preview else 48),
                        ("use_raytracing", not preview), ("use_shadows", True)):
        if hasattr(eevee, name):
            setattr(eevee, name, value)
    scene.view_settings.view_transform = "Standard"
    scene.view_settings.look = "None"
    scene.view_settings.exposure = -0.35


def write_scene(scene, args, anchors):
    """Export full-rate anchors and optionally render the selected range."""
    bpy = require_blender()
    frame_count = anchors["frames"]
    end = frame_count - 1 if args.end is None else args.end
    if not 0 <= args.start <= end < frame_count:
        raise ValueError("render range must be inside the animation")
    (args.out / "anchors.json").write_text(json.dumps(anchors), encoding="utf-8")
    frames = args.out / "frames"
    if not args.preview:
        scene.frame_set(args.start)
        scene.render.filepath = str(frames / "frame_")
        bpy.ops.wm.save_as_mainfile(filepath=str(args.out / "scene.blend"))
    if args.render:
        _assert_safe_dir(frames)
        frames.mkdir(exist_ok=True)
        if args.preview:
            for stale in frames.glob("frame_*.png"):
                if not _is_link_or_junction(stale):
                    stale.unlink()
            for index, frame in enumerate(sample_frames(args.start, end, PREVIEW_FRAMES)):
                scene.frame_set(frame)
                scene.render.filepath = str(frames / f"frame_{index:04d}.png")
                bpy.ops.render.render(write_still=True)
        else:
            scene.frame_start, scene.frame_end = args.start, end
            scene.render.use_overwrite = True
            bpy.ops.render.render(animation=True)
    print(f"Scene ready ({frame_count} timeline frames)")
