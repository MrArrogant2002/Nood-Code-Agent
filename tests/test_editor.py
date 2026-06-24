"""Tests for SafeEditor's byte-exact undo."""

from __future__ import annotations

from pathlib import Path

import pytest

from nood.ops.editor import SafeEditor
from nood.ops.fs_write import FileOpError


def test_write_new_file_then_undo_removes_it(tmp_path: Path) -> None:
    editor = SafeEditor(tmp_path)
    new = tmp_path / "new.txt"
    editor.write(new, "content")
    assert new.read_text(encoding="utf-8") == "content"
    editor.undo()
    assert not new.exists()


def test_write_existing_then_undo_restores_bytes(tmp_path: Path) -> None:
    target = tmp_path / "a.txt"
    target.write_bytes(b"ORIGINAL")
    editor = SafeEditor(tmp_path)
    editor.write(target, "CHANGED")
    assert target.read_text(encoding="utf-8") == "CHANGED"
    editor.undo()
    assert target.read_bytes() == b"ORIGINAL"


def test_move_then_undo(tmp_path: Path) -> None:
    src = tmp_path / "a.txt"
    src.write_bytes(b"DATA")
    editor = SafeEditor(tmp_path)
    editor.move(src, tmp_path / "b.txt")
    assert not src.exists()
    editor.undo()
    assert src.read_bytes() == b"DATA"
    assert not (tmp_path / "b.txt").exists()


def test_delete_then_undo_restores(tmp_path: Path) -> None:
    target = tmp_path / "a.txt"
    target.write_bytes(b"KEEP")
    editor = SafeEditor(tmp_path)
    editor.delete(target, confirm=True)
    assert not target.exists()
    editor.undo()
    assert target.read_bytes() == b"KEEP"


def test_delete_without_confirm_raises(tmp_path: Path) -> None:
    target = tmp_path / "a.txt"
    target.write_text("x", encoding="utf-8")
    editor = SafeEditor(tmp_path)
    with pytest.raises(FileOpError):
        editor.delete(target, confirm=False)
    assert target.exists()


def test_undo_with_nothing_raises(tmp_path: Path) -> None:
    editor = SafeEditor(tmp_path)
    with pytest.raises(FileOpError):
        editor.undo()


def test_git_backed_flag(tmp_path: Path) -> None:
    assert SafeEditor(tmp_path).git_backed is False
    (tmp_path / ".git").mkdir()
    assert SafeEditor(tmp_path).git_backed is True
