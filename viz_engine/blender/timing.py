"""Narration cues and interpolation independent of Blender."""

import math
from string import punctuation


class NarrationTiming:
    """Look up line edges and word starts by episode line ID."""

    def __init__(self, episode, timings, fps=30):
        if not math.isfinite(fps) or fps <= 0:
            raise ValueError("fps must be positive and finite")
        self.fps = fps
        self.lines = {}
        for spec, line in zip(episode["lines"], timings["lines"], strict=True):
            if spec["text"] != line["text"]:
                raise ValueError(f"stale narration timings for line {spec['id']!r}")
            self.lines[spec["id"]] = line

    def to_frame(self, seconds):
        """Round to the nearest frame, with frame zero at narration start."""
        return math.floor(seconds * self.fps + 0.5)

    def L(self, line, edge="start", *, frame=False):
        """Return a line edge in seconds, or in frames when requested."""
        if edge not in ("start", "end"):
            raise ValueError("edge must be start or end")
        seconds = self.lines[line][edge]
        return self.to_frame(seconds) if frame else seconds

    def W(self, line, word, nth=0, *, frame=False):
        """Return the start of a word-prefix occurrence in seconds or frames."""
        prefix = word.casefold()
        hits = [item["start"] for item in self.lines[line]["words"]
                if item["w"].strip(punctuation).casefold().startswith(prefix)]
        if not prefix or not 0 <= nth < len(hits):
            raise ValueError(f"missing word cue {word!r} occurrence {nth} in {line!r}")
        seconds = hits[nth]
        return self.to_frame(seconds) if frame else seconds


def lin(value):
    """Clamp interpolation progress between zero and one."""
    return min(1.0, max(0.0, value))


def ease(value):
    """Apply cubic smoothstep."""
    value = lin(value)
    return value * value * (3 - 2 * value)


def seg(time, keys, fn=ease):
    """Interpolate values on a piecewise timeline."""
    if time <= keys[0][0]:
        return keys[0][1]
    for (t0, v0), (t1, v1) in zip(keys, keys[1:]):
        if t0 <= time <= t1:
            return v0 + (v1 - v0) * fn((time - t0) / (t1 - t0 + 1e-9))
    return keys[-1][1]


def pulse(time, start, end, fade=0.2):
    """Return a trapezoidal animation envelope."""
    if time < start or time > end:
        return 0.0
    return min(1.0, (time - start) / fade, (end - time) / fade)


def smooth_crossings(start, end, positions):
    """Find times when a smoothstep translation crosses intermediate positions."""
    t0, x0 = start
    t1, x1 = end
    if t1 <= t0 or x0 == x1:
        return []
    times = []
    for position in positions:
        progress = (position - x0) / (x1 - x0)
        if not 0 < progress < 1:
            continue
        lo, hi = 0.0, 1.0
        for _ in range(40):
            mid = (lo + hi) / 2
            if ease(mid) < progress:
                lo = mid
            else:
                hi = mid
        times.append(t0 + (t1 - t0) * (lo + hi) / 2)
    return sorted(times)
