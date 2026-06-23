"""Slash-command registry for the nood TUI.

Each operation in the interface is a ``/command``. Built-ins live here; later phases register
their own (read, edit, plan, etc.) by appending to :func:`default_commands`. Handlers are async
and receive the running app plus the raw argument string.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import TYPE_CHECKING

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


async def _cmd_mode(app: NoodREPL, args: str) -> None:
    target = args.strip().lower()
    if not target:
        app.write_info(
            f"[bold]mode[/]: {app.mode}  " f"[dim](active: chat; agent modes land in Phase 5)[/]"
        )
        return
    if target not in app.known_modes:
        app.write_info(f"[{WARN}]mode not available yet[/]: {target}")
        return
    app.set_mode(target)
    app.write_info(f"mode → [bold]{target}[/]")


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
        SlashCommand("clear", "Clear the conversation", _cmd_clear),
        SlashCommand("health", "Check Ollama + models", _cmd_health),
        SlashCommand("exit", "Quit nood", _cmd_exit),
    ]
