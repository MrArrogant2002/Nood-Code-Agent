"""Input completion for the nood REPL: ``/commands`` and ``@file`` mentions."""

from __future__ import annotations

from collections.abc import Iterable

from prompt_toolkit.completion import CompleteEvent, Completer, Completion
from prompt_toolkit.document import Document

from nood.memory.workspace import Workspace
from nood.tui.commands import SlashCommand

MAX_FILE_COMPLETIONS = 50


class NoodCompleter(Completer):
    """Completes ``/commands`` (line start) and ``@file`` mentions (anywhere)."""

    def __init__(self, commands: list[SlashCommand], workspace: Workspace) -> None:
        self._commands = commands
        self._workspace = workspace

    def get_completions(
        self, document: Document, complete_event: CompleteEvent
    ) -> Iterable[Completion]:
        text = document.text_before_cursor

        if text.startswith("/") and " " not in text:
            word = text[1:].lower()
            for command in self._commands:
                if command.name.startswith(word):
                    yield Completion(
                        command.name,
                        start_position=-len(word),
                        display=f"/{command.name}",
                        display_meta=command.summary,
                    )
            return

        token = text[text.rfind(" ") + 1 :]
        if token.startswith("@"):
            prefix = token[1:].lower()
            count = 0
            for relative in self._workspace.list_files():
                posix = relative.as_posix()
                if prefix in posix.lower():
                    yield Completion(f"@{posix}", start_position=-len(token), display=posix)
                    count += 1
                    if count >= MAX_FILE_COMPLETIONS:
                        return
