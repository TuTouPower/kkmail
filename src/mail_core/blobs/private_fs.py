"""Shared private-directory, file-mode, fsync, and cleanup primitives."""

from __future__ import annotations

import os
import shutil
from pathlib import Path


class PrivatePathError(RuntimeError):
    """A path cannot be made application-private without following a symlink."""


def fsync_dir(path: Path) -> None:
    try:
        fd = os.open(path, os.O_RDONLY)
    except OSError:
        return
    try:
        os.fsync(fd)
    except OSError:
        pass
    finally:
        os.close(fd)


def set_private_file(path: Path) -> None:
    try:
        path.chmod(0o600)
    except OSError:
        pass


def safe_rmtree(path: Path) -> None:
    try:
        if path.is_symlink():
            path.unlink()
        elif path.is_dir():
            shutil.rmtree(path, ignore_errors=True)
        elif path.exists():
            path.unlink()
    except OSError:
        pass


def make_private_dir(path: Path, *, strict: bool = False) -> Path:
    if path.is_symlink():
        raise PrivatePathError(f"refusing symlink directory: {path}")
    path.mkdir(parents=True, exist_ok=True)
    try:
        path.chmod(0o700)
    except OSError:
        if strict:
            raise
    return path


def make_private_chain(path: Path, root: Path, *, strict: bool = False) -> Path:
    root_abs = Path(os.path.abspath(root))
    current = Path(os.path.abspath(path))
    if current != root_abs and root_abs not in current.parents:
        raise PrivatePathError(f"path is outside private root: {path}")
    current.mkdir(parents=True, exist_ok=True)
    while True:
        make_private_dir(current, strict=strict)
        if current == root_abs:
            return path
        current = current.parent
