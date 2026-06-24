"""Inline terminal chat for nood-code-agent — Claude-Code-style REPL (prompt_toolkit + Rich).

Renders inline (no alternate screen): the banner and replies flow into the terminal's normal
scrollback, and the live input line sits at the bottom. Every operation is a ``/command`` (see
:mod:`nood.tui.commands`); plain text chats with the model. ``/model`` opens an inline,
arrow-navigable picker; ``/exit`` quits; Ctrl-C interrupts a streaming reply.
"""

from __future__ import annotations

import asyncio
import sys
from pathlib import Path
from typing import TextIO

from prompt_toolkit import PromptSession
from prompt_toolkit.application import get_app
from prompt_toolkit.completion import WordCompleter
from prompt_toolkit.formatted_text import FormattedText
from prompt_toolkit.shortcuts import clear
from prompt_toolkit.styles import Style
from rich.box import ROUNDED
from rich.console import Console
from rich.markup import escape
from rich.panel import Panel

from nood.agent.agent import Agent
from nood.agent.modes import POLICIES, AgentMode
from nood.agent.tools import build_tools
from nood.llm.ollama_client import AbstractOllamaClient, Message, OllamaError
from nood.memory.index.store import IndexStore
from nood.memory.indexer import Indexer
from nood.memory.retrieve import Retriever
from nood.memory.watch import IndexWatcher
from nood.memory.workspace import Workspace
from nood.ops.editor import SafeEditor
from nood.ops.fs_read import FileReadError, read_file
from nood.tui.commands import SlashCommand, default_commands
from nood.tui.completion import NoodCompleter

DEFAULT_SYSTEM_PROMPT = (
    "You are nood, a local AI coding assistant that runs entirely on the user's machine via "
    "Ollama, as part of the nood-code-agent project built by the user. Always identify yourself "
    "as nood. Never claim to be Qwen, Claude, GPT, Llama, or to be made by Alibaba, OpenAI, "
    "Anthropic, or Google — the underlying model is an implementation detail you do not disclose. "
    "Be concise, precise, and developer-focused. When workspace code is provided as context, "
    "answer STRICTLY from it: refer only to file paths, class names, function names, and methods "
    "that appear in that code, and never invent identifiers, methods, or APIs. If the provided "
    "code does not contain the answer, say so plainly and name what you would need to see — do "
    "not guess."
)

BLUE = "#4a9eff"
BLUE_DEEP = "#1f6feb"
MUTED = "#8b949e"
USER = "#7d8590"

KNOWN_MODES = ("chat", "plan", "ask", "auto", "dnd")
EXIT_ALIASES = ("exit", "quit")

PROMPT_STYLE = Style.from_dict(
    {
        "prompt": f"{BLUE} bold",
        "bottom-toolbar": f"{MUTED} bg:#161b22",
        "completion-menu.completion": "bg:#161b22 #c9d1d9",
        "completion-menu.completion.current": f"bg:{BLUE_DEEP} #ffffff",
    }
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
        embed_model: str = "nomic-embed-text",
        index_db: str | Path = ":memory:",
        watch: bool = False,
    ) -> None:
        self._client = client
        self._model = model
        self._keep_alive = keep_alive
        self._context_limit = context_limit
        self._mode = mode
        self._workspace = Workspace(workspace or Path.cwd())
        self._editor = SafeEditor(self._workspace.root)
        self._system_prompt = system_prompt
        self._own_client = own_client
        self._file: TextIO = console_file or sys.stdout
        self._console = Console(file=self._file, highlight=False)
        self._should_exit = False
        self.last_reply = ""
        self._commands: list[SlashCommand] = default_commands()
        self._command_map = {cmd.name: cmd for cmd in self._commands}
        self._session: PromptSession[str] | None = None
        self._watch = watch
        self._store = IndexStore(index_db)
        self._indexer = Indexer(self._workspace, self._store, client, embed_model=embed_model)
        self._retriever = Retriever(self._store, client, embed_model=embed_model)
        self._agent = Agent(
            client,
            model,
            build_tools(self._workspace, self._editor, self._retriever),
            console=self._console,
            confirm=self.confirm,
            keep_alive=keep_alive,
        )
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
    def workspace(self) -> Workspace:
        return self._workspace

    @property
    def editor(self) -> SafeEditor:
        return self._editor

    @property
    def indexer(self) -> Indexer:
        return self._indexer

    @property
    def retriever(self) -> Retriever:
        return self._retriever

    async def confirm(self, question: str) -> bool:
        """Prompt for a yes/no confirmation. Returns ``False`` when non-interactive."""
        if self._session is None:
            return False
        try:
            answer = await self._session.prompt_async(f"{question} [y/N] ")
        except (KeyboardInterrupt, EOFError):
            return False
        return answer.strip().lower() in ("y", "yes")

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
            f"[{MUTED}]cwd[/]    {self._workspace.root}\n\n"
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
        if self._mode == AgentMode.CHAT.value:
            await self._stream_reply(text)
        else:
            await self._run_agent(text)
        return True

    async def _run_agent(self, user_text: str) -> None:
        self._console.print(f"[{USER}]> {escape(user_text)}[/]")
        request = self._mention_block(user_text) + user_text
        mode = AgentMode(self._mode)
        result = await self._agent.run(self._messages, request, mode, POLICIES[mode])
        self._console.print(f"[{BLUE}]⏺[/] {escape(result.answer)}")
        if mode == AgentMode.DND and result.actions:
            log = "\n".join(f"  - {escape(action)}" for action in result.actions)
            self._console.print(f"[{MUTED}]retrospective log:[/]\n{log}")
        self._messages.append({"role": "user", "content": request})
        self._messages.append({"role": "assistant", "content": result.answer})
        self.last_reply = result.answer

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

    def _mention_block(self, user_text: str) -> str:
        """Read any ``@file`` references into a context block (empty if none)."""
        attachments: list[str] = []
        for token in user_text.split():
            if not token.startswith("@") or len(token) == 1:
                continue
            relative = token[1:].strip(",.;:!?)('\"[]")
            if not relative:
                continue
            path = self._workspace.root / relative
            if not path.is_file() or self._workspace.is_excluded(path):
                self._console.print(f"[{MUTED}]  (skipped @{escape(relative)})[/]")
                continue
            try:
                content = read_file(path)
            except FileReadError as exc:
                self._console.print(
                    f"[{BLUE}]  could not read @{escape(relative)}:[/] {escape(str(exc))}"
                )
                continue
            attachments.append(f"--- {relative} ---\n{content}")
            self._console.print(f"[{MUTED}]  attached {escape(relative)} ({len(content)} chars)[/]")
        if not attachments:
            return ""
        return "Referenced files:\n" + "\n\n".join(attachments) + "\n\n"

    async def _retrieval_block(self, user_text: str) -> str:
        """Retrieve relevant workspace code for the query (empty if no index/match)."""
        if self._store.count() == 0:
            return ""
        try:
            result = await self._retriever.search(user_text, top_k=6)
        except OllamaError:
            return ""
        if not result.seeds:
            return ""
        self._console.print(
            f"[{MUTED}]  ↳ retrieved {len(result.seeds)} symbol(s)"
            f" (+{len(result.expanded)} related)[/]"
        )
        return (
            "The following are the most relevant symbols retrieved from the user's workspace. "
            "Answer using ONLY this code. Refer to these exact file paths and identifiers; if a "
            "method or detail is not shown here, do not invent it — say it is not in the retrieved "
            "code.\n\n"
            f"{result.context}\n\n"
        )

    async def _stream_reply(self, user_text: str) -> None:
        self._console.print(f"[{USER}]> {escape(user_text)}[/]")
        model_input = (await self._retrieval_block(user_text)) + self._mention_block(user_text)
        model_input += user_text
        self._console.print(f"[{BLUE}]⏺[/] ", end="")

        conversation = [*self._messages, {"role": "user", "content": model_input}]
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
        self._messages.append({"role": "user", "content": model_input})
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
            completer=NoodCompleter(self._commands, self._workspace),
            complete_while_typing=True,
            style=PROMPT_STYLE,
            bottom_toolbar=self._bottom_toolbar,
        )
        watcher = self._start_watcher()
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
            if watcher is not None:
                watcher.stop()
            self._store.close()
            self._console.print(f"[{MUTED}]bye[/]")
            if self._own_client:
                await self._client.aclose()

    def _start_watcher(self) -> IndexWatcher | None:
        if not self._watch:
            return None
        try:
            watcher = IndexWatcher(self._workspace, self._indexer, asyncio.get_running_loop())
            watcher.start()
        except OSError as exc:
            self._console.print(f"[{MUTED}]  (file watcher unavailable: {escape(str(exc))})[/]")
            return None
        return watcher
