"""The agent loop: structured-output tool calling for local Ollama models.

``qwen2.5-coder`` emits tool calls as JSON in the message content (not native ``tool_calls``),
so :func:`parse_tool_call` accepts both. Each turn: ask the model, parse a tool call, gate it by
the active mode's policy, execute it, feed the result back, and loop until the model answers in
plain prose (or the step limit is hit).
"""

from __future__ import annotations

import json
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass, field
from typing import Any

from rich.console import Console

from nood.agent.modes import AgentMode, ModePolicy
from nood.agent.tools import Tool, tool_schema
from nood.llm.ollama_client import AbstractOllamaClient, Message, OllamaError

BLUE = "#4a9eff"
MUTED = "#8b949e"
MAX_STEPS = 8

ConfirmFn = Callable[[str], Awaitable[bool]]

_AGENT_SYSTEM = (
    "You are nood, a local coding agent operating inside the user's workspace. You accomplish the "
    "user's request by calling tools. To call a tool, reply with ONLY a single JSON object: "
    '{"name": "<tool>", "arguments": {<args>}} — no markdown, no surrounding prose. '
    "You can ONLY change files by calling write_file or edit_file; you have no other way to "
    "modify anything. NEVER say you created, edited, removed, or updated a file unless you "
    "actually emitted that tool call in THIS conversation and received a success result — "
    "describing an edit is not the same as performing it. When the user asks you to change "
    "something, your reply MUST be a tool call, not a description of what you would do. After a "
    "tool result, either call another tool or, once the task is genuinely done, reply in plain "
    "natural language summarizing what you actually did. Always read a file before editing it. "
    "To remove a line or some text from a file, call edit_file with that text as 'find' and an "
    "empty 'replace' — only use delete_file to remove an ENTIRE file. "
    "Use edit_file for small changes and "
    "write_file for new files. Never identify as Qwen or Alibaba — you are nood."
)
_MODE_NOTE = {
    AgentMode.PLAN: (
        " You are in PLAN mode: you may only read and search. Do NOT modify files; "
        "instead describe the change you would make."
    ),
    AgentMode.ASK: (
        " You are in ASK mode: each file change is confirmed by the user before it is applied."
    ),
    AgentMode.AUTO: (
        " You are in AUTO mode: file changes are applied automatically (and are undoable)."
    ),
    AgentMode.DND: " You are in autonomous mode: complete the whole task, then summarize.",
}


@dataclass(frozen=True)
class ToolCall:
    name: str
    args: dict[str, Any]


@dataclass
class AgentResult:
    answer: str
    actions: list[str] = field(default_factory=list)


def _extract_json(text: str) -> dict[str, Any] | None:
    stripped = text.strip()
    if stripped.startswith("```"):
        stripped = stripped.strip("`")
        if stripped.lower().startswith("json"):
            stripped = stripped[4:]
    start = stripped.find("{")
    if start == -1:
        return None
    depth = 0
    for index in range(start, len(stripped)):
        char = stripped[index]
        if char == "{":
            depth += 1
        elif char == "}":
            depth -= 1
            if depth == 0:
                try:
                    parsed = json.loads(stripped[start : index + 1])
                except json.JSONDecodeError:
                    return None
                return parsed if isinstance(parsed, dict) else None
    return None


def parse_tool_call(message: dict[str, Any]) -> ToolCall | None:
    """Extract a tool call from native ``tool_calls`` or JSON-in-content; else ``None``."""
    calls = message.get("tool_calls")
    if calls:
        function = calls[0].get("function", {})
        raw_args = function.get("arguments")
        if isinstance(raw_args, str):
            try:
                raw_args = json.loads(raw_args)
            except json.JSONDecodeError:
                raw_args = {}
        name = function.get("name")
        if isinstance(name, str) and isinstance(raw_args, dict):
            return ToolCall(name, raw_args)

    obj = _extract_json(message.get("content") or "")
    if not isinstance(obj, dict):
        return None
    name = obj.get("name") or obj.get("tool")
    args = obj.get("arguments")
    if args is None:
        args = obj.get("args")
    if isinstance(name, str) and isinstance(args, dict):
        return ToolCall(name, args)
    return None


class Agent:
    """Drives the tool-calling loop for one user request."""

    def __init__(
        self,
        client: AbstractOllamaClient,
        model: str,
        tools: list[Tool],
        *,
        console: Console,
        confirm: ConfirmFn,
        keep_alive: str = "5m",
        max_steps: int = MAX_STEPS,
    ) -> None:
        self._client = client
        self._model = model
        self._tools = tools
        self._by_name = {tool.name: tool for tool in tools}
        self._console = console
        self._confirm = confirm
        self._keep_alive = keep_alive
        self._max_steps = max_steps

    async def run(
        self, history: Sequence[Message], user_text: str, mode: AgentMode, policy: ModePolicy
    ) -> AgentResult:
        system = self._system_prompt(mode)
        conversation: list[Message] = [
            {"role": "system", "content": system},
            *[m for m in history if m["role"] != "system"],
            {"role": "user", "content": user_text},
        ]
        schemas = [
            tool_schema(tool) for tool in self._tools if policy.allow_mutations or not tool.mutating
        ]
        actions: list[str] = []
        seen: dict[str, int] = {}

        for _ in range(self._max_steps):
            try:
                message = await self._client.chat_once(
                    conversation, model=self._model, tools=schemas, keep_alive=self._keep_alive
                )
            except OllamaError as exc:
                return AgentResult(f"error talking to Ollama: {exc}", actions)

            call = parse_tool_call(message)
            if call is None:
                return AgentResult((message.get("content") or "").strip(), actions)

            signature = f"{call.name}:{json.dumps(call.args, sort_keys=True)}"
            seen[signature] = seen.get(signature, 0) + 1
            if seen[signature] > 2:
                return AgentResult(
                    "(stopped: the same action kept failing — try rephrasing the request)", actions
                )

            result = await self._handle_call(call, mode, policy, actions)
            conversation.append(
                {
                    "role": "assistant",
                    "content": json.dumps({"name": call.name, "arguments": call.args}),
                }
            )
            conversation.append({"role": "tool", "content": result})

        return AgentResult("(stopped: reached the step limit)", actions)

    def _system_prompt(self, mode: AgentMode) -> str:
        return _AGENT_SYSTEM + _MODE_NOTE.get(mode, "")

    @staticmethod
    def _short(args: dict[str, Any]) -> str:
        for key in ("path", "query", "pattern"):
            if isinstance(args.get(key), str):
                return str(args[key])
        return ", ".join(args) if args else ""

    async def _handle_call(
        self, call: ToolCall, mode: AgentMode, policy: ModePolicy, actions: list[str]
    ) -> str:
        tool = self._by_name.get(call.name)
        if tool is None:
            return f"error: unknown tool '{call.name}'"

        if tool.mutating and not policy.allow_mutations:
            if not policy.silent:
                self._console.print(f"[{MUTED}]  ✗ {call.name} blocked ({mode.value} mode)[/]")
            return f"refused: {mode.value} mode is read-only; you cannot modify files"

        if (
            tool.mutating
            and policy.confirm_mutations
            and not await self._confirm(f"{call.name} {self._short(call.args)} — apply?")
        ):
            return "the user declined this action"

        if not policy.silent:
            self._console.print(f"[{BLUE}]  ⏺ {call.name}[/] [{MUTED}]{self._short(call.args)}[/]")
        result = await tool.handler(call.args)
        actions.append(f"{call.name} {self._short(call.args)}".strip())
        return result
