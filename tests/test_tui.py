"""Tests for the inline chat REPL and its slash-command interface."""

from __future__ import annotations

import io
from collections.abc import AsyncIterator, Sequence

import pytest

from nood.llm.ollama_client import (
    FakeOllamaClient,
    Message,
    ModelInfo,
    OllamaClient,
    OllamaConnectionError,
)
from nood.tui.app import NoodREPL


def _repl(
    client: FakeOllamaClient | None = None, model: str = "m", **kwargs: object
) -> tuple[NoodREPL, io.StringIO]:
    buffer = io.StringIO()
    repl = NoodREPL(
        client=client or FakeOllamaClient(),
        model=model,
        own_client=False,
        console_file=buffer,
        **kwargs,  # type: ignore[arg-type]
    )
    return repl, buffer


async def test_chat_streams_reply() -> None:
    repl, buffer = _repl(FakeOllamaClient(chat_tokens=["Hello", " ", "world"]))
    assert await repl.handle_line("hi") is True
    assert repl.last_reply == "Hello world"
    assert "Hello world" in buffer.getvalue()


async def test_empty_input_is_noop() -> None:
    repl, _ = _repl()
    assert await repl.handle_line("   ") is True
    assert repl.last_reply == ""


async def test_help_lists_commands() -> None:
    repl, buffer = _repl()
    await repl.handle_line("/help")
    out = buffer.getvalue()
    assert "/clear" in out
    assert "/model" in out


async def test_unknown_command_reports_error() -> None:
    repl, buffer = _repl()
    await repl.handle_line("/bogus")
    assert "unknown command" in buffer.getvalue()


async def test_clear_resets_conversation() -> None:
    repl, buffer = _repl(FakeOllamaClient(chat_tokens=["ok"]))
    await repl.handle_line("hello there")
    assert repl.last_reply == "ok"

    await repl.handle_line("/clear")
    assert repl.last_reply == ""
    assert "cleared" in buffer.getvalue()


async def test_model_direct_switch() -> None:
    fake = FakeOllamaClient(
        models=[ModelInfo(name="qwen3:1.7b"), ModelInfo(name="qwen2.5-coder:7b")]
    )
    repl, buffer = _repl(fake, model="qwen2.5-coder:7b")
    await repl.handle_line("/model qwen3:1.7b")
    assert repl.model == "qwen3:1.7b"
    assert "model" in buffer.getvalue()


async def test_model_not_found_keeps_current() -> None:
    fake = FakeOllamaClient(models=[ModelInfo(name="a")])
    repl, buffer = _repl(fake, model="a")
    await repl.handle_line("/model zzz")
    assert repl.model == "a"
    assert "not found" in buffer.getvalue()


async def test_mode_switch_and_unknown() -> None:
    repl, buffer = _repl()
    await repl.handle_line("/mode plan")
    assert repl.mode == "plan"
    await repl.handle_line("/mode bogusmode")
    assert "unknown mode" in buffer.getvalue()


async def test_exit_command_returns_false() -> None:
    repl, _ = _repl()
    assert await repl.handle_line("/exit") is False


async def test_quit_alias_returns_false() -> None:
    repl, _ = _repl()
    assert await repl.handle_line("/quit") is False


class _InterruptingClient(FakeOllamaClient):
    async def chat(
        self,
        messages: Sequence[Message],
        *,
        model: str,
        keep_alive: str | None = None,
        options: dict[str, object] | None = None,
    ) -> AsyncIterator[str]:
        yield "partial"
        raise KeyboardInterrupt


async def test_stream_interrupt_is_caught() -> None:
    repl, buffer = _repl(_InterruptingClient())
    assert await repl.handle_line("go") is True
    out = buffer.getvalue()
    assert "partial" in out
    assert "stopped" in out
    assert repl.last_reply == "partial"


class _FailingClient(FakeOllamaClient):
    async def list_models(self) -> list[ModelInfo]:
        raise OllamaConnectionError("ollama down")


async def test_command_handles_ollama_error() -> None:
    repl, buffer = _repl(_FailingClient())
    await repl.handle_line("/health")
    assert "error" in buffer.getvalue()


async def test_run_loop_dispatches_and_exits(monkeypatch: pytest.MonkeyPatch) -> None:
    from prompt_toolkit.application import create_app_session
    from prompt_toolkit.input import create_pipe_input
    from prompt_toolkit.output import DummyOutput

    repl, buffer = _repl()
    monkeypatch.setattr(repl, "_is_interactive", lambda: True)

    with create_pipe_input() as pipe:
        pipe.send_text("/help\n/exit\n")
        with create_app_session(input=pipe, output=DummyOutput()):
            await repl.run()

    out = buffer.getvalue()
    assert "/clear" in out  # /help ran inside the real loop
    assert "bye" in out  # /exit broke the loop cleanly


async def test_model_picker_selects_via_run_loop(monkeypatch: pytest.MonkeyPatch) -> None:
    from prompt_toolkit.application import create_app_session
    from prompt_toolkit.input import create_pipe_input
    from prompt_toolkit.output import DummyOutput

    fake = FakeOllamaClient(
        models=[ModelInfo(name="qwen3:1.7b"), ModelInfo(name="qwen2.5-coder:7b")]
    )
    repl, _ = _repl(fake, model="qwen2.5-coder:7b")
    monkeypatch.setattr(repl, "_is_interactive", lambda: True)

    with create_pipe_input() as pipe:
        # /model opens the picker; type the model + Enter selects it; /exit quits.
        pipe.send_text("/model\nqwen3:1.7b\n/exit\n")
        with create_app_session(input=pipe, output=DummyOutput()):
            await repl.run()

    assert repl.model == "qwen3:1.7b"


def test_completer_offers_commands_and_files(tmp_path: object) -> None:
    from pathlib import Path

    from prompt_toolkit.completion import CompleteEvent
    from prompt_toolkit.document import Document

    from nood.memory.workspace import Workspace
    from nood.tui.commands import default_commands
    from nood.tui.completion import NoodCompleter

    root = Path(str(tmp_path))
    (root / "main.py").write_text("x\n", encoding="utf-8")
    (root / "node_modules").mkdir()
    (root / "node_modules" / "lib.js").write_text("x\n", encoding="utf-8")
    completer = NoodCompleter(default_commands(), Workspace(root))

    commands = [c.text for c in completer.get_completions(Document("/he"), CompleteEvent())]
    assert "help" in commands

    files = [c.text for c in completer.get_completions(Document("look @"), CompleteEvent())]
    assert "@main.py" in files
    assert all("node_modules" not in f for f in files)


class _RecordingClient(FakeOllamaClient):
    def __init__(self, **kwargs: object) -> None:
        super().__init__(**kwargs)  # type: ignore[arg-type]
        self.last_messages: list[Message] | None = None

    async def chat(
        self,
        messages: Sequence[Message],
        *,
        model: str,
        keep_alive: str | None = None,
        options: dict[str, object] | None = None,
    ) -> AsyncIterator[str]:
        self.last_messages = list(messages)
        for token in self._chat_tokens:
            yield token


async def test_mention_attaches_file_content(tmp_path: object) -> None:
    from pathlib import Path

    root = Path(str(tmp_path))
    (root / "notes.txt").write_text("SECRET_MARKER_123", encoding="utf-8")
    client = _RecordingClient(chat_tokens=["ok"])
    repl, buffer = _repl(client, workspace=root)

    await repl.handle_line("summarize @notes.txt")

    assert client.last_messages is not None
    assert "SECRET_MARKER_123" in client.last_messages[-1]["content"]
    assert "attached" in buffer.getvalue()


async def test_mention_excluded_is_skipped(tmp_path: object) -> None:
    from pathlib import Path

    root = Path(str(tmp_path))
    (root / "node_modules").mkdir()
    (root / "node_modules" / "x.txt").write_text("NOPE_CONTENT", encoding="utf-8")
    client = _RecordingClient(chat_tokens=["ok"])
    repl, buffer = _repl(client, workspace=root)

    await repl.handle_line("read @node_modules/x.txt")

    assert client.last_messages is not None
    assert "NOPE_CONTENT" not in client.last_messages[-1]["content"]
    assert "skipped" in buffer.getvalue()


async def test_files_command_lists(tmp_path: object) -> None:
    from pathlib import Path

    root = Path(str(tmp_path))
    (root / "main.py").write_text("x\n", encoding="utf-8")
    repl, buffer = _repl(workspace=root)
    await repl.handle_line("/files")
    assert "main.py" in buffer.getvalue()


async def test_mv_then_undo(tmp_path: object) -> None:
    from pathlib import Path

    root = Path(str(tmp_path))
    (root / "a.txt").write_text("DATA", encoding="utf-8")
    repl, _ = _repl(workspace=root)

    await repl.handle_line("/mv a.txt b.txt")
    assert (root / "b.txt").exists()
    assert not (root / "a.txt").exists()

    await repl.handle_line("/undo")
    assert (root / "a.txt").read_text(encoding="utf-8") == "DATA"
    assert not (root / "b.txt").exists()


async def test_cp_creates_copy(tmp_path: object) -> None:
    from pathlib import Path

    root = Path(str(tmp_path))
    (root / "a.txt").write_text("X", encoding="utf-8")
    repl, _ = _repl(workspace=root)

    await repl.handle_line("/cp a.txt copy.txt")
    assert (root / "copy.txt").read_text(encoding="utf-8") == "X"


async def test_rm_without_confirmation_cancels(tmp_path: object) -> None:
    from pathlib import Path

    root = Path(str(tmp_path))
    (root / "a.txt").write_text("X", encoding="utf-8")
    repl, buffer = _repl(workspace=root)  # no session → confirm() returns False

    await repl.handle_line("/rm a.txt")
    assert (root / "a.txt").exists()
    assert "cancelled" in buffer.getvalue()


async def test_undo_with_nothing(tmp_path: object) -> None:
    from pathlib import Path

    repl, buffer = _repl(workspace=Path(str(tmp_path)))
    await repl.handle_line("/undo")
    assert "nothing to undo" in buffer.getvalue()


async def test_rm_confirmed_via_run_loop(monkeypatch: pytest.MonkeyPatch, tmp_path: object) -> None:
    from pathlib import Path

    from prompt_toolkit.application import create_app_session
    from prompt_toolkit.input import create_pipe_input
    from prompt_toolkit.output import DummyOutput

    root = Path(str(tmp_path))
    (root / "doomed.txt").write_text("bye", encoding="utf-8")
    repl, _ = _repl(workspace=root)
    monkeypatch.setattr(repl, "_is_interactive", lambda: True)

    with create_pipe_input() as pipe:
        # /rm asks to confirm → "y" deletes it → /exit quits.
        pipe.send_text("/rm doomed.txt\ny\n/exit\n")
        with create_app_session(input=pipe, output=DummyOutput()):
            await repl.run()

    assert not (root / "doomed.txt").exists()


async def test_index_and_search_commands(fixture_codebase: object) -> None:
    repl, buffer = _repl(workspace=fixture_codebase)
    await repl.handle_line("/index")
    assert "indexed" in buffer.getvalue()
    await repl.handle_line("/search multiply")
    assert "multiply" in buffer.getvalue()


@pytest.mark.live
async def test_live_chat_streams(live_client: OllamaClient) -> None:
    buffer = io.StringIO()
    repl = NoodREPL(
        client=live_client,
        model="qwen2.5-coder:7b",
        keep_alive="1m",
        own_client=False,
        console_file=buffer,
    )
    await repl.handle_line("Reply with the single word: ok")
    assert repl.last_reply.strip() != ""
