"""Tests for filesystem mutation primitives."""

from __future__ import annotations

from pathlib import Path

import pytest

from nood.ops.fs_write import FileOpError, copy_file, delete_file, move_file, write_file


def test_write_file_creates_parents(tmp_path: Path) -> None:
    target = tmp_path / "sub" / "a.txt"
    write_file(target, "hello")
    assert target.read_text(encoding="utf-8") == "hello"


def test_copy_file(tmp_path: Path) -> None:
    src = tmp_path / "a.txt"
    src.write_text("x", encoding="utf-8")
    copy_file(src, tmp_path / "b.txt")
    assert (tmp_path / "b.txt").read_text(encoding="utf-8") == "x"


def test_copy_missing_source_raises(tmp_path: Path) -> None:
    with pytest.raises(FileOpError):
        copy_file(tmp_path / "nope.txt", tmp_path / "b.txt")


def test_move_file(tmp_path: Path) -> None:
    src = tmp_path / "a.txt"
    src.write_text("x", encoding="utf-8")
    move_file(src, tmp_path / "b.txt")
    assert not src.exists()
    assert (tmp_path / "b.txt").read_text(encoding="utf-8") == "x"


def test_delete_requires_confirmation(tmp_path: Path) -> None:
    target = tmp_path / "a.txt"
    target.write_text("x", encoding="utf-8")
    with pytest.raises(FileOpError):
        delete_file(target, confirm=False)
    assert target.exists()  # untouched


def test_delete_with_confirmation(tmp_path: Path) -> None:
    target = tmp_path / "a.txt"
    target.write_text("x", encoding="utf-8")
    delete_file(target, confirm=True)
    assert not target.exists()


def test_delete_directory_refused(tmp_path: Path) -> None:
    (tmp_path / "d").mkdir()
    with pytest.raises(FileOpError):
        delete_file(tmp_path / "d", confirm=True)
