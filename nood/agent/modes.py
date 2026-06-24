"""Agent modes and their permission policies.

- ``chat``  — no tools; plain conversation (handled outside the agent).
- ``plan``  — read-only tools; the agent may inspect but never modify.
- ``ask``   — all tools; every mutation requires explicit confirmation.
- ``auto``  — all tools; mutations applied without prompts (all undoable via /undo).
- ``dnd``   — all tools; mutations applied silently, summarized in a retrospective log.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum


class AgentMode(StrEnum):
    CHAT = "chat"
    PLAN = "plan"
    ASK = "ask"
    AUTO = "auto"
    DND = "dnd"


@dataclass(frozen=True)
class ModePolicy:
    allow_mutations: bool
    confirm_mutations: bool
    silent: bool


POLICIES: dict[AgentMode, ModePolicy] = {
    AgentMode.PLAN: ModePolicy(allow_mutations=False, confirm_mutations=False, silent=False),
    AgentMode.ASK: ModePolicy(allow_mutations=True, confirm_mutations=True, silent=False),
    AgentMode.AUTO: ModePolicy(allow_mutations=True, confirm_mutations=False, silent=False),
    AgentMode.DND: ModePolicy(allow_mutations=True, confirm_mutations=False, silent=True),
}
