"""Tests for tree-sitter symbol extraction."""

from __future__ import annotations

from nood.memory.index.symbols import extract_symbols, language_for

PY = (
    "import os\n\n"
    "def greet(name):\n"
    "    return f'hi {name}'\n\n"
    "class Greeter:\n"
    "    def hello(self):\n"
    "        return greet(self.name)\n"
)


def test_language_for() -> None:
    assert language_for("a.py") == "python"
    assert language_for("a.ts") == "typescript"
    assert language_for("a.unknownext") is None


def test_extracts_functions_and_classes() -> None:
    symbols = {s.name: s for s in extract_symbols(PY, "python")}
    assert "greet" in symbols
    assert "Greeter" in symbols
    assert "hello" in symbols
    assert symbols["greet"].kind == "function_definition"
    assert symbols["Greeter"].kind == "class_definition"


def test_skeleton_drops_body_keeps_signature() -> None:
    greet = {s.name: s for s in extract_symbols(PY, "python")}["greet"]
    assert greet.skeleton == "def greet(name):"
    assert "return" not in greet.skeleton  # body dropped
    assert "return" in greet.code  # full code kept


def test_class_skeleton_lists_method_signatures() -> None:
    code = (
        "class Store:\n"
        "    def __init__(self, db):\n        self.db = db\n"
        "    def get_file_hash(self, path):\n        return None\n"
    )
    store = {s.name: s for s in extract_symbols(code, "python")}["Store"]
    assert "class Store:" in store.skeleton
    assert "def __init__(self, db):" in store.skeleton  # real method name grounded
    assert "def get_file_hash(self, path):" in store.skeleton
    assert "return None" not in store.skeleton  # bodies still dropped


def test_unknown_language_returns_empty() -> None:
    assert extract_symbols("x = 1", "not_a_language") == []
