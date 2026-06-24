"""Shared pytest fixtures for nood-code-agent."""

from __future__ import annotations

import subprocess
from collections.abc import AsyncIterator
from pathlib import Path

import httpx
import pytest

from nood.llm.ollama_client import FakeOllamaClient, OllamaClient

LIVE_HOST = "http://localhost:11434"


@pytest.fixture
def fake_ollama() -> FakeOllamaClient:
    """An offline Ollama client for unit tests."""
    return FakeOllamaClient()


def _ollama_reachable(host: str = LIVE_HOST) -> bool:
    try:
        httpx.get(f"{host}/api/tags", timeout=2.0)
    except httpx.HTTPError:
        return False
    return True


@pytest.fixture
async def live_client() -> AsyncIterator[OllamaClient]:
    """A real Ollama client; skips the test if Ollama is not reachable.

    Async so that ``aclose()`` runs on the same event loop the client was used on.
    """
    if not _ollama_reachable():
        pytest.skip("Ollama not reachable at " + LIVE_HOST)
    client = OllamaClient(LIVE_HOST)
    yield client
    await client.aclose()


@pytest.fixture
def fixture_codebase(tmp_path: Path) -> Path:
    """A small Python codebase with known symbols and a cross-symbol reference."""
    (tmp_path / "auth.py").write_text(
        "def hash_password(raw):\n"
        "    return 'h:' + raw\n\n"
        "def login(user, password):\n"
        "    return hash_password(password) == user.secret\n",
        encoding="utf-8",
    )
    (tmp_path / "math_utils.py").write_text(
        "def add(a, b):\n    return a + b\n\n" "def multiply(a, b):\n    return a * b\n",
        encoding="utf-8",
    )
    (tmp_path / "node_modules").mkdir()
    (tmp_path / "node_modules" / "ignored.py").write_text(
        "def should_not_index():\n    return 1\n", encoding="utf-8"
    )
    return tmp_path


@pytest.fixture
def temp_repo(tmp_path: Path) -> Path:
    """An initialized, configured git repository in a temp directory."""

    def run(*args: str) -> None:
        subprocess.run(["git", *args], cwd=tmp_path, check=True, capture_output=True)

    run("init")
    run("config", "user.email", "test@nood.local")
    run("config", "user.name", "nood test")
    return tmp_path
