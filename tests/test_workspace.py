"""Tests for workspace isolation (gitignore + hard excludes)."""

from __future__ import annotations

from pathlib import Path

from nood.memory.workspace import Workspace


def _make_tree(root: Path) -> None:
    (root / "src").mkdir()
    (root / "src" / "main.py").write_text("print('hi')\n", encoding="utf-8")
    (root / "README.md").write_text("# readme\n", encoding="utf-8")
    (root / "node_modules").mkdir()
    (root / "node_modules" / "lib.js").write_text("x\n", encoding="utf-8")
    (root / ".git").mkdir()
    (root / ".git" / "config").write_text("[core]\n", encoding="utf-8")
    (root / "secret.env").write_text("KEY=1\n", encoding="utf-8")
    (root / ".gitignore").write_text("secret.env\n*.log\n", encoding="utf-8")
    (root / "debug.log").write_text("noise\n", encoding="utf-8")


def test_is_excluded(tmp_path: Path) -> None:
    _make_tree(tmp_path)
    ws = Workspace(tmp_path)
    assert ws.is_excluded(tmp_path / "node_modules" / "lib.js")
    assert ws.is_excluded(tmp_path / ".git" / "config")
    assert ws.is_excluded(tmp_path / "secret.env")  # gitignored
    assert ws.is_excluded(tmp_path / "debug.log")  # gitignored glob
    assert not ws.is_excluded(tmp_path / "src" / "main.py")
    assert not ws.is_excluded(tmp_path / "README.md")


def test_outside_root_is_excluded(tmp_path: Path) -> None:
    _make_tree(tmp_path)
    ws = Workspace(tmp_path)
    assert ws.is_excluded(tmp_path.parent / "elsewhere.txt")


def test_list_files_skips_excluded(tmp_path: Path) -> None:
    _make_tree(tmp_path)
    ws = Workspace(tmp_path)
    listed = {p.as_posix() for p in ws.list_files()}
    assert "src/main.py" in listed
    assert "README.md" in listed
    assert "node_modules/lib.js" not in listed
    assert ".git/config" not in listed
    assert "secret.env" not in listed
    assert "debug.log" not in listed
