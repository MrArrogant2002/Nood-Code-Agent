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
    await repl.handle_line("/mode chat")
    assert repl.mode == "chat"
    await repl.handle_line("/mode plan")
    assert "not available" in buffer.getvalue()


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
