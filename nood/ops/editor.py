"""Reversible file edits for nood-code-agent.

`SafeEditor` snapshots each affected file's bytes *before* mutating it, so :meth:`undo` restores
the exact prior state (byte-for-byte), recreating deleted files and removing newly created ones.
Operations are restricted to regular files so undo is always exact.
"""

from __future__ import annotations

from pathlib import Path

from nood.ops import fs_write
from nood.ops.fs_write import FileOpError


class SafeEditor:
    """Apply file mutations with a byte-exact, in-memory undo journal."""

    def __init__(self, root: Path | str) -> None:
        self._root = Path(root).resolve()
        self._git_backed = (self._root / ".git").is_dir()
        self._snapshots: list[tuple[Path, bytes | None]] = []
        self._active = False

    @property
    def git_backed(self) -> bool:
        """Whether the workspace is a git repo (an extra recovery net beyond /undo)."""
        return self._git_backed

    def has_changes(self) -> bool:
        return self._active

    def _snapshot(self, *paths: Path) -> None:
        for path in paths:
            self._snapshots.append((path, path.read_bytes() if path.is_file() else None))
        self._active = True

    def write(self, path: Path | str, content: str) -> None:
        target = Path(path)
        if target.is_dir():
            raise FileOpError(f"refusing to overwrite a directory: {target}")
        self._snapshot(target)
        fs_write.write_file(target, content)

    def copy(self, src: Path | str, dst: Path | str) -> None:
        source, destination = Path(src), Path(dst)
        if source.is_dir():
            raise FileOpError(f"refusing to copy a directory: {source}")
        self._snapshot(destination)
        fs_write.copy_file(source, destination)

    def move(self, src: Path | str, dst: Path | str) -> None:
        source, destination = Path(src), Path(dst)
        if source.is_dir():
            raise FileOpError(f"refusing to move a directory: {source}")
        self._snapshot(source, destination)
        fs_write.move_file(source, destination)

    def delete(self, path: Path | str, *, confirm: bool) -> None:
        target = Path(path)
        if target.is_dir():
            raise FileOpError(f"refusing to delete a directory: {target}")
        if not confirm:
            raise FileOpError("delete requires explicit confirmation")
        self._snapshot(target)
        fs_write.delete_file(target, confirm=True)

    def undo(self) -> int:
        """Restore every snapshotted file to its prior state. Returns files touched."""
        if not self._active:
            raise FileOpError("nothing to undo")
        for path, data in reversed(self._snapshots):
            if data is None:
                if path.is_file():
                    path.unlink()
            else:
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(data)
        count = len(self._snapshots)
        self._snapshots.clear()
        self._active = False
        return count
