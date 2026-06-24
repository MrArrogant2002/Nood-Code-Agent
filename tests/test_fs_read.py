"""Tests for encoding-aware file reading."""

from __future__ import annotations

from pathlib import Path

import pytest

from nood.ops.fs_read import BinaryFileError, FileReadError, read_file


def test_reads_utf8(tmp_path: Path) -> None:
    target = tmp_path / "a.txt"
    target.write_text("héllo wörld\n", encoding="utf-8")
    assert "héllo wörld" in read_file(target)


def test_reads_utf16(tmp_path: Path) -> None:
    target = tmp_path / "b.txt"
    target.write_text("utf16 café\n", encoding="utf-16")  # writes a BOM
    assert "utf16 café" in read_file(target)


def test_missing_file_raises(tmp_path: Path) -> None:
    with pytest.raises(FileReadError):
        read_file(tmp_path / "nope.txt")


def test_binary_file_raises(tmp_path: Path) -> None:
    target = tmp_path / "img.bin"
    target.write_bytes(b"\x89PNG\r\n\x1a\n\x00\x00\x00\x0d" + bytes(range(40)))
    with pytest.raises(BinaryFileError):
        read_file(target)


def test_max_bytes_truncates(tmp_path: Path) -> None:
    target = tmp_path / "big.txt"
    target.write_text("a" * 1000, encoding="utf-8")
    out = read_file(target, max_bytes=100)
    assert len(out) == 100
