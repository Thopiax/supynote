"""Write files so that a kill mid-write leaves the old file (or none), never a truncated one."""
import os
import shutil
from contextlib import contextmanager
from pathlib import Path


def part_path(path: Path) -> Path:
    """Where `path` is written first: same folder, so os.replace is atomic, and a name nothing globs for."""
    return path.with_name(f".{path.name}.part")


@contextmanager
def atomic_open(path: Path, mode: str = "wb", **kwargs):
    """Like open(path, mode) for writing; the file appears under its real name only when complete."""
    tmp = part_path(path)
    try:
        with open(tmp, mode, **kwargs) as f:
            yield f
        os.replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)  # after a replace it is gone; after a failure it is the debris


def atomic_copy(src: Path, dst: Path) -> None:
    """shutil.copy2 that never leaves a half-copied dst."""
    tmp = part_path(dst)
    try:
        shutil.copy2(src, tmp)
        os.replace(tmp, dst)
    finally:
        tmp.unlink(missing_ok=True)
