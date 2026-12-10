"""Compose local PNG frames or video, a mixed WAV, and ASS overlays into MP4."""

import math
import os
import re
import shutil
import subprocess
import tempfile
from fractions import Fraction
from pathlib import Path

from .pipeline.subs import ass_time, build_ass, escape_ass

_PNG_HEADER = b"\x89PNG\r\n\x1a\n"
_PNG_END = b"\x00\x00\x00\x00IEND\xaeB\x60\x82"
_BG_COLOR_RE = re.compile(r"^(?:0x|#)?[0-9A-Fa-f]{6}(?:[0-9A-Fa-f]{2})?$|^[A-Za-z][A-Za-z0-9]{0,23}$")


def _check_frames(directory, frame_count, start_number):
    if type(frame_count) is not int or frame_count < 1:
        raise ValueError("frame_count must be a positive integer for PNG input")
    expected = {f"frame_{index:04d}.png" for index in range(start_number, start_number + frame_count)}
    actual = {path.name for path in directory.glob("frame_*.png")}
    if expected != actual:
        missing = sorted(expected - actual)
        extra = sorted(actual - expected)
        raise ValueError(f"invalid frame sequence (missing {missing[:5]}, extra {extra[:5]})")
    for name in sorted(expected):
        path = directory / name
        with path.open("rb") as frame:
            if path.stat().st_size < 45 or frame.read(8) != _PNG_HEADER:
                raise ValueError(f"incomplete PNG frame {name}")
            frame.seek(-12, os.SEEK_END)
            if frame.read(12) != _PNG_END:
                raise ValueError(f"incomplete PNG frame {name}")


def build_labels(labels, out_ass, style=None):
    """Write timed labels with optional x/y positions on the 1080 by 1920 ASS canvas."""
    settings = {"size": 68, "outline": 5} | (style or {})
    events = []
    for label in labels:
        start, end = label["start"], label["end"]
        if not math.isfinite(start) or not math.isfinite(end) or not 0 <= start < end:
            raise ValueError("label times must be finite and increasing")
        x, y = label.get("x", 540), label.get("y", 140)
        if not math.isfinite(x) or not math.isfinite(y):
            raise ValueError("label position must be finite")
        text = escape_ass(label["text"])
        events.append(
            rf"Dialogue: 0,{ass_time(start)},{ass_time(end)},Default,,0,0,0,,{{\an8\pos({x:g},{y:g})}}{text}"
        )
    build_ass({"lines": []}, out_ass, settings)
    with Path(out_ass).open("a", encoding="utf-8") as handle:
        handle.writelines(event + "\n" for event in events)


def compose(
    mix_wav, captions_ass, out_mp4, *, duration, video=None, frames=None,
    frame_count=None, frame_rate=None, start_number=0, labels=(), label_style=None,
    size=(1080, 1920), fps=30, background="0x20304A", preview=False,
):
    """Burn timed labels and karaoke captions into a local H.264/AAC video.

    PNG input uses contiguous frame_0000.png-style names. If no visual input
    is supplied, use a solid background. Short inputs hold on the last frame.
    """
    if isinstance(duration, bool) or not math.isfinite(duration) or duration <= 0:
        raise ValueError("duration must be positive and finite")
    if isinstance(fps, bool) or not math.isfinite(fps) or fps <= 0:
        raise ValueError("fps must be positive and finite")
    if frames is not None and video is not None:
        raise ValueError("choose one visual input")
    width, height = size
    if any(type(side) is not int or side < 2 or side % 2 for side in size):
        raise ValueError("video dimensions must be positive even integers")
    mix_wav, captions_ass, out_mp4 = (Path(path).resolve() for path in (mix_wav, captions_ass, out_mp4))
    if frames is not None:
        directory = Path(frames).resolve(strict=True)
        if type(start_number) is not int or start_number < 0:
            raise ValueError("start_number must be a nonnegative integer")
        _check_frames(directory, frame_count, start_number)
        rate = Fraction(str(fps if frame_rate is None else frame_rate)).limit_denominator(100_000)
        if rate <= 0:
            raise ValueError("frame_rate must be positive")
        pattern = directory.as_posix().replace("%", "%%") + "/frame_%04d.png"
        visual = ["-framerate", str(rate), "-start_number", str(start_number), "-i", pattern]
    elif video is not None:
        visual = ["-i", str(Path(video).resolve(strict=True))]
    else:
        if not isinstance(background, str) or not _BG_COLOR_RE.fullmatch(background):
            raise ValueError("background must be a valid hex or named color")
        visual = ["-f", "lavfi", "-i", f"color=c={background}:s={width}x{height}:r={fps}"]
    out_mp4.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="compose-", dir=out_mp4.parent) as folder:
        work = Path(folder)
        shutil.copyfile(captions_ass, work / "captions.ass")
        build_labels(labels, work / "labels.ass", label_style)
        # Fixed relative ASS names avoid shell and filtergraph path escaping.
        filters = (
            f"fps={fps},scale={width}:{height}:force_original_aspect_ratio=decrease:force_divisible_by=2,"
            f"pad={width}:{height}:(ow-iw)/2:(oh-ih)/2,setsar=1,tpad=stop_mode=clone:stop_duration={duration:.6f},"
            "ass=labels.ass,ass=captions.ass,format=yuv420p"
        )
        fade = min(duration, 0.35)
        master = work / "output.mp4"
        command = [
            "ffmpeg", "-nostdin", "-hide_banner", "-loglevel", "error",
            *(["-threads", "1", "-filter_threads", "1"] if preview else []),
            *visual, "-i", str(mix_wav), "-map", "0:v:0", "-map", "1:a:0", "-vf", filters,
            "-af", f"apad,afade=t=out:st={duration - fade:.6f}:d={fade:.6f}",
            "-t", f"{duration:.6f}", "-c:v", "libx264",
            "-preset", "veryfast" if preview else "slow", "-crf", "22" if preview else "16",
            *(["-threads", "1"] if preview else []),
            "-c:a", "aac", "-b:a", "128k" if preview else "320k", "-ar", "48000",
            "-movflags", "+faststart", str(master),
        ]
        result = subprocess.run(command, cwd=work, capture_output=True, text=True, encoding="utf-8",
                                errors="replace")
        if result.returncode:
            raise RuntimeError(f"FFmpeg composition failed\n{result.stderr.strip()}")
        os.replace(master, out_mp4)
