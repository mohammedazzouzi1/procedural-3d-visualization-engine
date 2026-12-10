"""Pure geometry calculations used by the Blender toolkit."""

import math


def box_parameters(x0, x1, y0, y1, z0, z1):
    """Convert ordered bounds into a cube center and positive dimensions."""
    axes = ((x0, x1), (y0, y1), (z0, z1))
    if any(not math.isfinite(lo) or not math.isfinite(hi) or lo >= hi for lo, hi in axes):
        raise ValueError("box bounds must be finite and strictly increasing")
    return tuple((lo + hi) / 2 for lo, hi in axes), tuple(hi - lo for lo, hi in axes)


def cylinder_rotation(axis):
    """Return Euler angles that map a Z-aligned cylinder onto the given axis."""
    return {"X": (0, math.pi / 2, 0), "Y": (math.pi / 2, 0, 0), "Z": (0, 0, 0)}[axis.upper()]


def sample_frames(start, end, count):
    """Select up to count unique frames across an inclusive range."""
    if start < 0 or end < start or count < 1:
        raise ValueError("invalid frame range or count")
    count = min(count, end - start + 1)
    if count == 1:
        return [start]
    return [start + round(index * (end - start) / (count - 1)) for index in range(count)]
