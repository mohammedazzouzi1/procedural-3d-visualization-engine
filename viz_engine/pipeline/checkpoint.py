"""Atomic per-episode production checkpoints."""

import json
import os
import tempfile
from contextlib import contextmanager
from pathlib import Path

CHECKPOINT_DIR = Path("CHECKPOINTS")


def _checkpoint_path(episode):
    if not isinstance(episode, str) or episode in {"", ".", ".."} or any(
        char in episode for char in "/\\:\x00"
    ):
        raise ValueError("episode must be a single filename component")
    return CHECKPOINT_DIR / f"{episode}.json"


@contextmanager
def _locked(path):
    # Lock a stable file since the JSON itself is replaced on every write.
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.with_suffix(".lock").open("a+b") as lock:
        lock.seek(0)
        if os.name == "nt":
            import msvcrt

            msvcrt.locking(lock.fileno(), msvcrt.LK_LOCK, 1)
            try:
                yield
            finally:
                msvcrt.locking(lock.fileno(), msvcrt.LK_UNLCK, 1)
        else:
            import fcntl

            fcntl.flock(lock.fileno(), fcntl.LOCK_EX)
            try:
                yield
            finally:
                fcntl.flock(lock.fileno(), fcntl.LOCK_UN)


def _read(path):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {}


def _write(path, state):
    temp_path = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w", encoding="utf-8", dir=path.parent, suffix=".tmp", delete=False
        ) as handle:
            temp_path = Path(handle.name)
            json.dump(state, handle, indent=2)
            handle.write("\n")
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temp_path, path)
    finally:
        if temp_path is not None:
            temp_path.unlink(missing_ok=True)


def mark_done(episode, stage, outputs):
    """Record the paths produced by a completed stage."""
    path = _checkpoint_path(episode)
    if isinstance(outputs, (str, os.PathLike)):
        outputs = [outputs]
    recorded = [str(Path(output).absolute()) for output in outputs]
    with _locked(path):
        state = _read(path)
        state[stage] = recorded
        _write(path, state)


def is_done(episode, stage):
    """Return whether the stage was recorded and all its outputs still exist."""
    path = _checkpoint_path(episode)
    if not path.exists():
        return False
    with _locked(path):
        outputs = _read(path).get(stage)
        return outputs is not None and all(Path(output).exists() for output in outputs)


def reset(episode, stage):
    """Remove one stage from the checkpoint."""
    path = _checkpoint_path(episode)
    if not path.exists():
        return
    with _locked(path):
        state = _read(path)
        if stage in state:
            del state[stage]
            _write(path, state)
