"""Agent tools: read/list/search (read-only) and write/edit/delete (mutating).

Every tool operates within the workspace (paths are jailed to the root) and routes mutations
through :class:`SafeEditor`, so all agent edits are undoable with ``/undo``.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from nood.memory.retrieve import Retriever
from nood.memory.workspace import Workspace
from nood.ops.editor import SafeEditor
from nood.ops.fs_read import FileReadError, read_file
from nood.ops.fs_write import FileOpError

MAX_RESULT_CHARS = 6000

ToolHandler = Callable[[dict[str, Any]], Awaitable[str]]


@dataclass(frozen=True)
class Tool:
    name: str
    description: str
    parameters: dict[str, Any]
    handler: ToolHandler
    mutating: bool


def tool_schema(tool: Tool) -> dict[str, Any]:
    """Render a tool as an Ollama/OpenAI-style function schema."""
    return {
        "type": "function",
        "function": {
            "name": tool.name,
            "description": tool.description,
            "parameters": tool.parameters,
        },
    }


def _arg(args: dict[str, Any], key: str) -> str:
    value = args.get(key)
    return value if isinstance(value, str) else ""


def _normalize_path(raw: str) -> str:
    """Strip a stray leading ``@`` (UI mention marker) and surrounding quotes/whitespace."""
    cleaned = raw.strip().strip("\"'").strip()
    if cleaned.startswith("@"):
        cleaned = cleaned[1:].strip()
    return cleaned


def _safe_path(workspace: Workspace, raw: str) -> Path:
    relative = _normalize_path(raw)
    target = (workspace.root / relative).resolve()
    if target != workspace.root and workspace.root not in target.parents:
        raise FileOpError(f"path is outside the workspace: {raw}")
    return target


def build_tools(workspace: Workspace, editor: SafeEditor, retriever: Retriever) -> list[Tool]:
    async def list_files(args: dict[str, Any]) -> str:
        pattern = _arg(args, "pattern").lower()
        files = [f.as_posix() for f in workspace.list_files(refresh=True)]
        if pattern:
            files = [f for f in files if pattern in f.lower()]
        return "\n".join(files[:200]) or "(no files)"

    async def read_file_tool(args: dict[str, Any]) -> str:
        path = _arg(args, "path")
        if not path:
            return "error: 'path' is required"
        try:
            content = read_file(_safe_path(workspace, path))
        except (FileReadError, FileOpError) as exc:
            return f"error: {exc}"
        return content[:MAX_RESULT_CHARS]

    async def search_code(args: dict[str, Any]) -> str:
        query = _arg(args, "query")
        if not query:
            return "error: 'query' is required"
        result = await retriever.search(query, top_k=6)
        if not result.seeds:
            return "(no matches — has the index been built with /index?)"
        return result.context[:MAX_RESULT_CHARS]

    async def write_file_tool(args: dict[str, Any]) -> str:
        path, content = _arg(args, "path"), _arg(args, "content")
        if not path:
            return "error: 'path' is required"
        try:
            editor.write(_safe_path(workspace, path), content)
        except (FileReadError, FileOpError) as exc:
            return f"error: {exc}"
        return f"wrote {path} ({len(content)} chars)"

    async def edit_file_tool(args: dict[str, Any]) -> str:
        path, find, replace = _arg(args, "path"), _arg(args, "find"), _arg(args, "replace")
        if not path or not find:
            return "error: 'path' and 'find' are required"
        try:
            target = _safe_path(workspace, path)
            original = read_file(target)
        except (FileReadError, FileOpError) as exc:
            return f"error: {exc}"
        if find not in original:
            return "error: the 'find' text was not found in the file"
        editor.write(target, original.replace(find, replace, 1))
        return f"edited {path}"

    async def delete_file_tool(args: dict[str, Any]) -> str:
        path = _arg(args, "path")
        if not path:
            return "error: 'path' is required"
        try:
            editor.delete(_safe_path(workspace, path), confirm=True)
        except (FileReadError, FileOpError) as exc:
            return f"error: {exc}"
        return f"deleted {path}"

    return [
        Tool(
            "list_files",
            "List files in the workspace; optional 'pattern' substring filter.",
            {"type": "object", "properties": {"pattern": {"type": "string"}}},
            list_files,
            mutating=False,
        ),
        Tool(
            "read_file",
            "Read a file's full contents.",
            {
                "type": "object",
                "properties": {"path": {"type": "string"}},
                "required": ["path"],
            },
            read_file_tool,
            mutating=False,
        ),
        Tool(
            "search_code",
            "Search the indexed codebase for relevant symbols and code.",
            {
                "type": "object",
                "properties": {"query": {"type": "string"}},
                "required": ["query"],
            },
            search_code,
            mutating=False,
        ),
        Tool(
            "write_file",
            "Create or overwrite a file with the given full content.",
            {
                "type": "object",
                "properties": {"path": {"type": "string"}, "content": {"type": "string"}},
                "required": ["path", "content"],
            },
            write_file_tool,
            mutating=True,
        ),
        Tool(
            "edit_file",
            "Change a file's contents: replace the first occurrence of 'find' with 'replace'. "
            "To REMOVE a line or text, pass it as 'find' and set 'replace' to an empty string. "
            "Use this for any edit to an existing file.",
            {
                "type": "object",
                "properties": {
                    "path": {"type": "string"},
                    "find": {"type": "string"},
                    "replace": {"type": "string"},
                },
                "required": ["path", "find", "replace"],
            },
            edit_file_tool,
            mutating=True,
        ),
        Tool(
            "delete_file",
            "Delete an ENTIRE file from the workspace. Never use this to remove a line or some "
            "text — use edit_file for that.",
            {
                "type": "object",
                "properties": {"path": {"type": "string"}},
                "required": ["path"],
            },
            delete_file_tool,
            mutating=True,
        ),
    ]
