"""Filesystem mutation primitives for nood-code-agent.

Pure operations (no undo bookkeeping — that lives in :mod:`nood.ops.editor`). Deletion requires
an explicit ``confirm=True`` so a caller can never remove a file by accident.
"""

from __future__ import annotations

import shutil
from pathlib import Path


class FileOpError(Exception):
    """Raised when a filesystem operation cannot be performed."""


def write_file(path: Path | str, content: str, *, encoding: str = "utf-8") -> None:
    """Write *content* to *path*, creating parent directories as needed."""
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(content, encoding=encoding)


def copy_file(src: Path | str, dst: Path | str) -> None:
    """Copy a file from *src* to *dst* (parents created)."""
    source, destination = Path(src), Path(dst)
    if not source.is_file():
        raise FileOpError(f"source is not a file: {source}")
    destination.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(source, destination)


def move_file(src: Path | str, dst: Path | str) -> None:
    """Move/rename a file from *src* to *dst* (parents created)."""
    source, destination = Path(src), Path(dst)
    if not source.exists():
        raise FileOpError(f"source not found: {source}")
    destination.parent.mkdir(parents=True, exist_ok=True)
    shutil.move(str(source), str(destination))


def delete_file(path: Path | str, *, confirm: bool) -> None:
    """Delete a file. Raises unless ``confirm`` is ``True``."""
    if not confirm:
        raise FileOpError("delete requires explicit confirmation")
    target = Path(path)
    if not target.exists():
        raise FileOpError(f"not found: {target}")
    if target.is_dir():
        raise FileOpError(f"refusing to delete a directory: {target}")
    target.unlink()
