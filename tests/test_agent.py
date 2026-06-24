"""Tests for the agent tool-calling loop and modes."""

from __future__ import annotations

import io
import json
from pathlib import Path

import pytest
from rich.console import Console

from nood.agent.agent import Agent, parse_tool_call
from nood.agent.modes import POLICIES, AgentMode
from nood.agent.tools import build_tools
from nood.llm.ollama_client import FakeOllamaClient, OllamaClient
from nood.memory.index.store import IndexStore
from nood.memory.retrieve import Retriever
from nood.memory.workspace import Workspace
from nood.ops.editor import SafeEditor


def _tool_msg(name: str, **args: object) -> dict[str, object]:
    return {"role": "assistant", "content": json.dumps({"name": name, "arguments": args})}


def _agent(root: Path, responses: list[dict[str, object]], confirm: bool = True) -> Agent:
    client = FakeOllamaClient(responses=responses)
    workspace = Workspace(root)
    editor = SafeEditor(root)
    retriever = Retriever(IndexStore(":memory:"), client)
    tools = build_tools(workspace, editor, retriever)

    async def _confirm(_question: str) -> bool:
        return confirm

    return Agent(
        client, "m", tools, console=Console(file=io.StringIO()), confirm=_confirm, max_steps=6
    )


# -- parsing -----------------------------------------------------------------


def test_parse_native_tool_call() -> None:
    msg = {"tool_calls": [{"function": {"name": "read_file", "arguments": {"path": "a.py"}}}]}
    call = parse_tool_call(msg)
    assert call is not None and call.name == "read_file" and call.args["path"] == "a.py"


def test_parse_json_in_content() -> None:
    msg = {"content": '{"name": "write_file", "arguments": {"path": "x", "content": "y"}}'}
    call = parse_tool_call(msg)
    assert call is not None and call.name == "write_file"


def test_parse_code_fenced_json() -> None:
    msg = {"content": '```json\n{"name": "list_files", "arguments": {}}\n```'}
    call = parse_tool_call(msg)
    assert call is not None and call.name == "list_files"


def test_parse_plain_text_is_not_a_call() -> None:
    assert parse_tool_call({"content": "Here is your answer."}) is None


# -- agent loop --------------------------------------------------------------


async def test_auto_mode_creates_file(tmp_path: Path) -> None:
    agent = _agent(
        tmp_path,
        responses=[
            _tool_msg("write_file", path="hello.py", content="print('hi')"),
            {"content": "Created hello.py with a print statement."},
        ],
    )
    result = await agent.run([], "create hello.py", AgentMode.AUTO, POLICIES[AgentMode.AUTO])
    assert (tmp_path / "hello.py").read_text(encoding="utf-8") == "print('hi')"
    assert "Created" in result.answer
    assert any("write_file" in a for a in result.actions)


async def test_plan_mode_refuses_write(tmp_path: Path) -> None:
    agent = _agent(
        tmp_path,
        responses=[
            _tool_msg("write_file", path="hello.py", content="x"),
            {"content": "I would create hello.py, but plan mode is read-only."},
        ],
    )
    result = await agent.run([], "create hello.py", AgentMode.PLAN, POLICIES[AgentMode.PLAN])
    assert not (tmp_path / "hello.py").exists()
    assert result.actions == []  # nothing executed


async def test_ask_mode_declined_does_not_write(tmp_path: Path) -> None:
    agent = _agent(
        tmp_path,
        responses=[
            _tool_msg("write_file", path="hello.py", content="x"),
            {"content": "Okay, I won't change anything."},
        ],
        confirm=False,
    )
    await agent.run([], "create hello.py", AgentMode.ASK, POLICIES[AgentMode.ASK])
    assert not (tmp_path / "hello.py").exists()


async def test_read_then_edit(tmp_path: Path) -> None:
    (tmp_path / "a.txt").write_text("hello world", encoding="utf-8")
    agent = _agent(
        tmp_path,
        responses=[
            _tool_msg("read_file", path="a.txt"),
            _tool_msg("edit_file", path="a.txt", find="world", replace="nood"),
            {"content": "Replaced 'world' with 'nood'."},
        ],
    )
    await agent.run([], "change world to nood in a.txt", AgentMode.AUTO, POLICIES[AgentMode.AUTO])
    assert (tmp_path / "a.txt").read_text(encoding="utf-8") == "hello nood"


async def test_max_steps_terminates(tmp_path: Path) -> None:
    # Distinct tool calls each step → never finishes → must stop at the step limit.
    agent = _agent(tmp_path, responses=[_tool_msg("list_files", pattern=str(i)) for i in range(20)])
    result = await agent.run([], "loop", AgentMode.AUTO, POLICIES[AgentMode.AUTO])
    assert "step limit" in result.answer


async def test_repeated_failing_call_stops(tmp_path: Path) -> None:
    # The model keeps issuing the same (failing) call → repeat-guard stops it.
    agent = _agent(
        tmp_path, responses=[_tool_msg("read_file", path="missing.txt") for _ in range(8)]
    )
    result = await agent.run([], "read it", AgentMode.AUTO, POLICIES[AgentMode.AUTO])
    assert "kept failing" in result.answer


async def test_path_with_at_prefix_is_normalized(tmp_path: Path) -> None:
    # The model sometimes copies the "@" from a mention into the path argument.
    agent = _agent(
        tmp_path,
        responses=[
            _tool_msg("write_file", path="@out.txt", content="hi"),
            {"content": "Wrote out.txt."},
        ],
    )
    await agent.run([], "write @out.txt", AgentMode.AUTO, POLICIES[AgentMode.AUTO])
    assert (tmp_path / "out.txt").read_text(encoding="utf-8") == "hi"


async def test_path_jail_blocks_escape(tmp_path: Path) -> None:
    agent = _agent(
        tmp_path,
        responses=[
            _tool_msg("write_file", path="../escape.txt", content="x"),
            {"content": "That path is outside the workspace."},
        ],
    )
    await agent.run([], "write outside", AgentMode.AUTO, POLICIES[AgentMode.AUTO])
    assert not (tmp_path.parent / "escape.txt").exists()


@pytest.mark.live
async def test_live_agent_creates_file(live_client: OllamaClient, tmp_path: Path) -> None:
    workspace = Workspace(tmp_path)
    editor = SafeEditor(tmp_path)
    retriever = Retriever(IndexStore(":memory:"), live_client)
    tools = build_tools(workspace, editor, retriever)

    async def _yes(_q: str) -> bool:
        return True

    agent = Agent(
        live_client,
        "qwen2.5-coder:7b",
        tools,
        console=Console(file=io.StringIO()),
        confirm=_yes,
        keep_alive="2m",
    )
    await agent.run(
        [],
        "Create a file named gen.txt containing exactly the text: nood was here",
        AgentMode.AUTO,
        POLICIES[AgentMode.AUTO],
    )
    assert (tmp_path / "gen.txt").exists()
