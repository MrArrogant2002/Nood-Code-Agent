"""Tree-sitter symbol extraction.

Parses a source file and returns the top-level/nested definitions (functions, classes, …) with
their line ranges, full code, and a *skeleton* (the signature without the body). Language is
inferred from the file extension; unknown extensions yield no symbols.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from tree_sitter_language_pack import get_parser

logger = logging.getLogger(__name__)

# File extension → tree-sitter language name (only languages we extract symbols for).
EXT_LANG: dict[str, str] = {
    ".py": "python",
    ".js": "javascript",
    ".jsx": "javascript",
    ".ts": "typescript",
    ".tsx": "tsx",
    ".go": "go",
    ".rs": "rust",
    ".java": "java",
    ".c": "c",
    ".h": "c",
    ".cpp": "cpp",
    ".cc": "cpp",
    ".hpp": "cpp",
    ".rb": "ruby",
    ".cs": "csharp",
}

# Node kinds that represent a definition worth indexing (covers the languages above).
DEFINITION_KINDS = frozenset(
    {
        "function_definition",
        "function_declaration",
        "function_item",
        "method_definition",
        "method_declaration",
        "class_definition",
        "class_declaration",
        "class_specifier",
        "struct_specifier",
        "struct_item",
        "enum_item",
        "enum_declaration",
        "interface_declaration",
        "impl_item",
        "trait_item",
        "constructor_declaration",
        "type_alias",
    }
)

_NAME_FALLBACK_KINDS = frozenset(
    {"identifier", "type_identifier", "field_identifier", "constant", "name"}
)

# Kinds whose skeleton should also list member signatures (so the model sees real method names).
CLASS_KINDS = frozenset(
    {
        "class_definition",
        "class_declaration",
        "class_specifier",
        "struct_specifier",
        "struct_item",
        "impl_item",
        "interface_declaration",
        "trait_item",
        "enum_declaration",
    }
)


@dataclass(frozen=True)
class Symbol:
    """A single code definition."""

    name: str
    kind: str
    start_line: int
    end_line: int
    code: str
    skeleton: str


def language_for(path: Path | str) -> str | None:
    """Return the tree-sitter language for *path*, or ``None`` if unsupported."""
    return EXT_LANG.get(Path(path).suffix.lower())


def extract_symbols(code: str, language: str) -> list[Symbol]:
    """Extract definitions from *code* written in *language*."""
    try:
        parser: Any = get_parser(language)
    except (LookupError, RuntimeError):
        logger.warning("No tree-sitter grammar for language %r", language)
        return []

    data = code.encode("utf-8")
    # The language-pack binding exposes node members as methods (kind(), start_byte(), …) and its
    # runtime API diverges from the tree-sitter type stubs, so nodes are treated as Any here.
    tree: Any = parser.parse(code)
    root: Any = tree.root_node()
    symbols: list[Symbol] = []

    def text(node: Any) -> str:
        return data[node.start_byte() : node.end_byte()].decode("utf-8", errors="ignore")

    def line_of(byte: int) -> int:
        return data[:byte].count(b"\n") + 1

    def name_of(node: Any) -> str | None:
        named = node.child_by_field_name("name")
        if named is not None:
            return text(named)
        for index in range(node.child_count()):
            child = node.child(index)
            if child.kind() in _NAME_FALLBACK_KINDS:
                return text(child)
        return None

    def signature_of(node: Any) -> str:
        body = node.child_by_field_name("body")
        if body is not None:
            head = data[node.start_byte() : body.start_byte()]
            return head.decode("utf-8", errors="ignore").strip()
        first = text(node).splitlines()
        return first[0].strip() if first else ""

    def skeleton_of(node: Any) -> str:
        signature = signature_of(node)
        if node.kind() not in CLASS_KINDS:
            return signature
        body = node.child_by_field_name("body")
        if body is None:
            return signature
        members = [
            "    " + signature_of(body.child(index)).replace("\n", " ")
            for index in range(body.child_count())
            if body.child(index).kind() in DEFINITION_KINDS
        ]
        return signature + "\n" + "\n".join(members) if members else signature

    def walk(node: Any) -> None:
        if node.kind() in DEFINITION_KINDS:
            name = name_of(node)
            if name:
                symbols.append(
                    Symbol(
                        name=name,
                        kind=node.kind(),
                        start_line=line_of(node.start_byte()),
                        end_line=line_of(node.end_byte()),
                        code=text(node),
                        skeleton=skeleton_of(node),
                    )
                )
        for index in range(node.child_count()):
            walk(node.child(index))

    walk(root)
    return symbols
