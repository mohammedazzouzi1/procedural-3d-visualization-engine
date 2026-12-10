"""Read and validate public episode specifications."""

import json
import math
import re
from pathlib import Path

_IDENTIFIER = re.compile(r"[a-z][a-z0-9_-]*")


def _identifier(value, field):
    if not isinstance(value, str) or not _IDENTIFIER.fullmatch(value):
        raise ValueError(f"{field} must be a lowercase identifier")


def _text(value, field):
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{field} must be nonempty text")


def _number(value, field, *, allow_zero):
    if (type(value) not in (int, float) or not 0 <= value < math.inf
            or (value == 0 and not allow_zero)):
        range_name = "nonnegative" if allow_zero else "positive"
        raise ValueError(f"{field} must be a finite {range_name} number")


def validate_episode(episode):
    """Validate required fields and unique line IDs, and return the episode."""
    if not isinstance(episode, dict):
        raise ValueError("episode must be an object")
    _identifier(episode.get("id"), "id")
    for field in ("title", "voice"):
        _text(episode.get(field), field)
    _number(episode.get("speed"), "speed", allow_zero=False)
    lines = episode.get("lines")
    if not isinstance(lines, list) or not lines:
        raise ValueError("lines must be a nonempty list")
    ids = set()
    for index, line in enumerate(lines):
        if not isinstance(line, dict):
            raise ValueError(f"lines[{index}] must be an object")
        line_id = line.get("id")
        _identifier(line_id, f"lines[{index}].id")
        if line_id in ids:
            raise ValueError(f"duplicate line ID {line_id!r}")
        ids.add(line_id)
        _text(line.get("text"), f"lines[{index}].text")
        _number(line.get("pause_after"), f"lines[{index}].pause_after", allow_zero=True)
    return episode


def load_episode(path):
    return validate_episode(json.loads(Path(path).read_text(encoding="utf-8-sig")))
