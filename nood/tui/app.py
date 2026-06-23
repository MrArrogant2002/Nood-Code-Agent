"""Inline terminal chat for nood-code-agent — Claude-Code-style REPL (prompt_toolkit + Rich).

Renders inline (no alternate screen): the banner and replies flow into the terminal's normal
scrollback, and the live input line sits at the bottom. Every operation is a ``/command`` (see
:mod:`nood.tui.commands`); plain text chats with the model. ``/model`` opens an inline,
arrow-navigable picker; ``/exit`` quits; Ctrl-C interrupts a streaming reply.
"""

from __future__ import annotations

import sys
from collections.abc import Iterable
from pathlib import Path
from typing import TextIO

from prompt_toolkit import PromptSession
from prompt_toolkit.application import get_app
from prompt_toolkit.completion import CompleteEvent, Completer, Completion, WordCompleter
from prompt_toolkit.document import Document
from prompt_toolkit.formatted_text import FormattedText
from prompt_toolkit.shortcuts import clear
from prompt_toolkit.styles import Style
from rich.box import ROUNDED
from rich.console import Console
from rich.markup import escape
from rich.panel import Panel

from nood.llm.ollama_client import AbstractOllamaClient, Message, OllamaError
from nood.tui.commands import SlashCommand, default_commands

DEFAULT_SYSTEM_PROMPT = "You are nood, a concise local coding assistant."

BLUE = "#4a9eff"
BLUE_DEEP = "#1f6feb"
MUTED = "#8b949e"
USER = "#7d8590"

KNOWN_MODES = ("chat",)
EXIT_ALIASES = ("exit", "quit")

PROMPT_STYLE = Style.from_dict(
    {
        "prompt": f"{BLUE} bold",
        "bottom-toolbar": f"{MUTED} bg:#161b22",
        "completion-menu.completion": "bg:#161b22 #c9d1d9",
        "completion-menu.completion.current": f"bg:{BLUE_DEEP} #ffffff",
    }
)


class SlashCompleter(Completer):
    """Arrow-navigable dropdown for ``/commands`` (only while typing the command name)."""

    def __init__(self, commands: list[SlashCommand]) -> None:
        self._commands = commands

    def get_completions(
        self, document: Document, complete_event: CompleteEvent
    ) -> Iterable[Completion]:
        text = document.text_before_cursor
        if not text.startswith("/") or " " in text:
            return
        word = text[1:].lower()
        for command in self._commands:
            if command.name.startswith(word):
                yield Completion(
                    command.name,
                    start_position=-len(word),
                    display=f"/{command.name}",
                    display_meta=command.summary,
                )


class NoodREPL:
    """Inline chat REPL. Public methods are the surface used by slash commands."""

    def __init__(
        self,
        client: AbstractOllamaClient,
        *,
        model: str,
        keep_alive: str = "5m",
        context_limit: int = 8192,
        mode: str = "chat",
        workspace: Path | None = None,
        system_prompt: str | None = DEFAULT_SYSTEM_PROMPT,
        own_client: bool = True,
        console_file: TextIO | None = None,
    ) -> None:
        self._client = client
        self._model = model
        self._keep_alive = keep_alive
        self._context_limit = context_limit
        self._mode = mode
        self._workspace = workspace or Path.cwd()
        self._system_prompt = system_prompt
        self._own_client = own_client
        self._file: TextIO = console_file or sys.stdout
        self._console = Console(file=self._file, highlight=False)
        self._should_exit = False
        self.last_reply = ""
        self._commands: list[SlashCommand] = default_commands()
        self._command_map = {cmd.name: cmd for cmd in self._commands}
        self._session: PromptSession[str] | None = None
        self._messages: list[Message] = (
            [{"role": "system", "content": system_prompt}] if system_prompt else []
        )

    # -- public API used by slash commands ---------------------------------

    @property
    def client(self) -> AbstractOllamaClient:
        return self._client

    @property
    def commands(self) -> list[SlashCommand]:
        return self._commands

    @property
    def model(self) -> str:
        return self._model

    @property
    def mode(self) -> str:
        return self._mode

    @property
    def known_modes(self) -> tuple[str, ...]:
        return KNOWN_MODES

    def request_exit(self) -> None:
        self._should_exit = True

    def set_model(self, name: str) -> None:
        self._model = name

    def set_mode(self, mode: str) -> None:
        self._mode = mode

    def write_info(self, markup: str) -> None:
        self._console.print(markup)

    def clear_conversation(self) -> None:
        self._messages = (
            [{"role": "system", "content": self._system_prompt}] if self._system_prompt else []
        )
        self.last_reply = ""
        if self._session is not None:
            clear()
            self._print_banner()
        self.write_info("[dim]conversation cleared[/]")

    async def select_model(self, models: list[str]) -> str | None:
        """Inline, arrow-navigable model picker. Returns the chosen name or ``None``.

        Opens the completion menu immediately with an empty buffer so every model is listed
        and navigable with the arrow keys; type to filter. Only a valid model is returned.
        """
        if self._session is None:
            return None
        completer = WordCompleter(models, ignore_case=True, match_middle=True)

        def _open_menu() -> None:
            get_app().current_buffer.start_completion(select_first=False)

        label = FormattedText(
            [("class:prompt", "  pick model "), ("", f"(↑/↓, Enter · now: {self._model}) ")]
        )
        try:
            answer = await self._session.prompt_async(
                label,
                completer=completer,
                complete_while_typing=True,
                default="",
                pre_run=_open_menu,
            )
        except (KeyboardInterrupt, EOFError):
            return None
        answer = answer.strip().lower()
        for name in models:
            if name.lower() == answer:
                return name
        return None

    # -- rendering ---------------------------------------------------------

    def _print_banner(self) -> None:
        body = (
            f"[bold {BLUE}]✻ nood-code-agent[/]\n\n"
            f"[{MUTED}]model[/]  {self._model}\n"
            f"[{MUTED}]mode[/]   {self._mode}\n"
            f"[{MUTED}]cwd[/]    {self._workspace}\n\n"
            f"[{MUTED}]/help for commands · /model to switch · /exit to quit[/]"
        )
        self._console.print(Panel(body, box=ROUNDED, border_style=BLUE_DEEP, padding=(0, 1)))

    def _bottom_toolbar(self) -> FormattedText:
        return FormattedText(
            [
                (
                    "class:bottom-toolbar",
                    f" model: {self._model} · mode: {self._mode} · "
                    f"/help · ^C stop · /exit quit ",
                )
            ]
        )

    # -- command + chat handling -------------------------------------------

    async def handle_line(self, text: str) -> bool:
        """Process one input line. Returns ``False`` when the REPL should exit."""
        text = text.strip()
        if not text:
            return True
        if text.startswith("/"):
            head = text[1:].split(maxsplit=1)[0].lower()
            if head in EXIT_ALIASES:
                return False
            await self._dispatch_command(text)
            return not self._should_exit
        await self._stream_reply(text)
        return True

    async def _dispatch_command(self, text: str) -> None:
        body = text[1:]
        parts = body.split(maxsplit=1)
        name = parts[0].lower() if parts else ""
        args = parts[1] if len(parts) > 1 else ""
        command = self._command_map.get(name)
        if command is None:
            self.write_info(f"[{BLUE}]unknown command[/]: /{escape(name)} — try [bold]/help[/]")
            return
        try:
            await command.handler(self, args)
        except OllamaError as exc:
            self.write_info(f"[{BLUE}]error[/]: {escape(str(exc))}")

    async def _stream_reply(self, user_text: str) -> None:
        self._console.print(f"[{USER}]> {escape(user_text)}[/]")
        self._console.print(f"[{BLUE}]⏺[/] ", end="")

        conversation = [*self._messages, {"role": "user", "content": user_text}]
        accumulated = ""
        try:
            async for token in self._client.chat(
                conversation, model=self._model, keep_alive=self._keep_alive
            ):
                accumulated += token
                self._file.write(token)
                self._file.flush()
        except KeyboardInterrupt:
            self.last_reply = accumulated
            self._console.print("[dim] (stopped)[/]")
            return
        except OllamaError as exc:
            self._console.print(f"\n[{BLUE}]error[/]: {escape(str(exc))}")
            return

        self._console.print()
        self._messages.append({"role": "user", "content": user_text})
        self._messages.append({"role": "assistant", "content": accumulated})
        self.last_reply = accumulated

    # -- main loop ---------------------------------------------------------

    def _is_interactive(self) -> bool:
        return sys.stdin.isatty() and sys.stdout.isatty()

    async def run(self) -> None:
        self._print_banner()
        if not self._is_interactive():
            self._console.print(
                f"[{BLUE}]nood needs an interactive terminal.[/] "
                "Use Windows Terminal or PowerShell, or in Git Bash run: [bold]winpty nood[/]"
            )
            if self._own_client:
                await self._client.aclose()
            return
        self._session = PromptSession(
            completer=SlashCompleter(self._commands),
            complete_while_typing=True,
            style=PROMPT_STYLE,
            bottom_toolbar=self._bottom_toolbar,
        )
        try:
            while not self._should_exit:
                try:
                    text = await self._session.prompt_async(FormattedText([("class:prompt", "> ")]))
                except KeyboardInterrupt:
                    continue
                except EOFError:
                    break
                if not await self.handle_line(text):
                    break
        finally:
            self._console.print(f"[{MUTED}]bye[/]")
            if self._own_client:
                await self._client.aclose()
