"""Slash-command registry for the nood TUI.

Each operation in the interface is a ``/command``. Built-ins live here; later phases register
their own (read, edit, plan, etc.) by appending to :func:`default_commands`. Handlers are async
and receive the running app plus the raw argument string.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import TYPE_CHECKING

from rich.markup import escape

from nood.ops.fs_write import FileOpError

if TYPE_CHECKING:
    from nood.tui.app import NoodREPL

WARN = "#4a9eff"

CommandHandler = Callable[["NoodREPL", str], Awaitable[None]]


@dataclass(frozen=True)
class SlashCommand:
    """A single ``/command`` the user can invoke."""

    name: str
    summary: str
    handler: CommandHandler


async def _cmd_help(app: NoodREPL, args: str) -> None:
    rows = "\n".join(f"  [bold]/{cmd.name}[/]  [dim]{cmd.summary}[/]" for cmd in app.commands)
    app.write_info(f"[bold]commands[/]\n{rows}\n[dim]plain text (no slash) chats with the model[/]")


async def _cmd_clear(app: NoodREPL, args: str) -> None:
    app.clear_conversation()


async def _cmd_model(app: NoodREPL, args: str) -> None:
    models = await app.client.list_models()
    available = sorted(model.name for model in models)
    target = args.strip()
    if target:
        if target not in available:
            app.write_info(f"[{WARN}]model not found[/]: {target} — see [bold]/model[/]")
            return
        app.set_model(target)
        app.write_info(f"model → [bold]{target}[/]")
        return
    if not available:
        app.write_info(f"[{WARN}]no models available[/] — pull one with `ollama pull`")
        return
    chosen = await app.select_model(available)
    if chosen is not None and chosen != app.model:
        app.set_model(chosen)
        app.write_info(f"model → [bold]{chosen}[/]")


_MODE_HELP = (
    "[bold]chat[/] talk only · [bold]plan[/] read-only agent · "
    "[bold]ask[/] agent, confirm each edit · [bold]auto[/] agent, auto-apply (undoable) · "
    "[bold]dnd[/] autonomous + log"
)


async def _cmd_mode(app: NoodREPL, args: str) -> None:
    target = args.strip().lower()
    if not target:
        app.write_info(f"[bold]mode[/]: {app.mode}\n{_MODE_HELP}")
        return
    if target not in app.known_modes:
        app.write_info(f"[{WARN}]unknown mode[/]: {escape(target)}\n{_MODE_HELP}")
        return
    app.set_mode(target)
    app.write_info(f"mode → [bold]{target}[/]")


async def _cmd_files(app: NoodREPL, args: str) -> None:
    files = app.workspace.list_files(refresh=True)
    needle = args.strip().lower()
    if needle:
        files = [f for f in files if needle in f.as_posix().lower()]
    if not files:
        app.write_info("[dim]no matching files[/]")
        return
    shown = files[:40]
    listing = "\n".join(f"  {f.as_posix()}" for f in shown)
    more = f"\n  … and {len(files) - len(shown)} more" if len(files) > len(shown) else ""
    app.write_info(
        f"[bold]{len(files)} file(s)[/] (excludes .git/node_modules/.gitignore)\n{listing}{more}"
    )


async def _cmd_mv(app: NoodREPL, args: str) -> None:
    parts = args.split()
    if len(parts) != 2:
        app.write_info("usage: [bold]/mv <src> <dst>[/]")
        return
    root = app.workspace.root
    try:
        app.editor.move(root / parts[0], root / parts[1])
    except FileOpError as exc:
        app.write_info(f"[{WARN}]{escape(str(exc))}[/]")
        return
    app.write_info(
        f"moved [bold]{escape(parts[0])}[/] → [bold]{escape(parts[1])}[/]  [dim](/undo)[/]"
    )


async def _cmd_cp(app: NoodREPL, args: str) -> None:
    parts = args.split()
    if len(parts) != 2:
        app.write_info("usage: [bold]/cp <src> <dst>[/]")
        return
    root = app.workspace.root
    try:
        app.editor.copy(root / parts[0], root / parts[1])
    except FileOpError as exc:
        app.write_info(f"[{WARN}]{escape(str(exc))}[/]")
        return
    app.write_info(
        f"copied [bold]{escape(parts[0])}[/] → [bold]{escape(parts[1])}[/]  [dim](/undo)[/]"
    )


async def _cmd_rm(app: NoodREPL, args: str) -> None:
    target = args.strip()
    if not target:
        app.write_info("usage: [bold]/rm <path>[/]")
        return
    path = app.workspace.root / target
    if not path.exists():
        app.write_info(f"[{WARN}]not found[/]: {escape(target)}")
        return
    if not await app.confirm(f"delete {target}?"):
        app.write_info("[dim]cancelled[/]")
        return
    try:
        app.editor.delete(path, confirm=True)
    except FileOpError as exc:
        app.write_info(f"[{WARN}]{escape(str(exc))}[/]")
        return
    app.write_info(f"deleted [bold]{escape(target)}[/]  [dim](/undo to restore)[/]")


async def _cmd_undo(app: NoodREPL, args: str) -> None:
    try:
        count = app.editor.undo()
    except FileOpError as exc:
        app.write_info(f"[dim]{escape(str(exc))}[/]")
        return
    app.write_info(f"[bold]undone[/] — restored {count} file(s)")


async def _cmd_index(app: NoodREPL, args: str) -> None:
    app.write_info("[dim]indexing workspace…[/]")
    total = await app.indexer.index_all()
    app.write_info(f"indexed [bold]{total}[/] symbol(s) — chat is now codebase-aware")


async def _cmd_search(app: NoodREPL, args: str) -> None:
    query = args.strip()
    if not query:
        app.write_info("usage: [bold]/search <query>[/]")
        return
    result = await app.retriever.search(query)
    if not result.seeds:
        app.write_info("[dim]no matches (run [bold]/index[/] first?)[/]")
        return
    lines = [
        f"  [bold]{escape(s.name)}[/] [dim]{escape(s.file)}:{s.start_line} ({s.kind})[/]"
        for s in result.seeds
    ]
    related = ", ".join(escape(s.name) for s in result.expanded)
    body = "\n".join(lines)
    extra = f"\n[dim]related: {related}[/]" if related else ""
    app.write_info(f"[bold]{len(result.seeds)} match(es)[/]\n{body}{extra}")


async def _cmd_health(app: NoodREPL, args: str) -> None:
    models = await app.client.list_models()
    loaded = await app.client.ps()
    names = ", ".join(sorted(model.name for model in models)) or "none"
    resident = ", ".join(model.name for model in loaded) or "none"
    app.write_info(f"[bold]available[/]: {names}\n[bold]loaded[/]: {resident}")


async def _cmd_exit(app: NoodREPL, args: str) -> None:
    app.request_exit()


def default_commands() -> list[SlashCommand]:
    """Return the built-in slash commands, in display order."""
    return [
        SlashCommand("help", "List commands", _cmd_help),
        SlashCommand("model", "Show or switch the active model", _cmd_model),
        SlashCommand("mode", "Show or switch the agent mode", _cmd_mode),
        SlashCommand("files", "List workspace files (@ to attach in chat)", _cmd_files),
        SlashCommand("index", "Index the codebase for retrieval", _cmd_index),
        SlashCommand("search", "Search the codebase (semantic + lexical)", _cmd_search),
        SlashCommand("mv", "Move/rename a file (undoable)", _cmd_mv),
        SlashCommand("cp", "Copy a file (undoable)", _cmd_cp),
        SlashCommand("rm", "Delete a file (asks first; undoable)", _cmd_rm),
        SlashCommand("undo", "Revert nood's file changes", _cmd_undo),
        SlashCommand("clear", "Clear the conversation", _cmd_clear),
        SlashCommand("health", "Check Ollama + models", _cmd_health),
        SlashCommand("exit", "Quit nood", _cmd_exit),
    ]
