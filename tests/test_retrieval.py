"""Tests for the index store, incremental indexer, and hybrid retriever."""

from __future__ import annotations

from pathlib import Path

import pytest

from nood.llm.ollama_client import FakeOllamaClient, OllamaClient
from nood.memory.index.store import IndexStore
from nood.memory.indexer import Indexer
from nood.memory.retrieve import Retriever
from nood.memory.workspace import Workspace


def _stack(root: Path) -> tuple[Indexer, Retriever, IndexStore]:
    store = IndexStore(":memory:")
    client = FakeOllamaClient()
    workspace = Workspace(root)
    return Indexer(workspace, store, client), Retriever(store, client), store


async def test_index_all_skips_excluded(fixture_codebase: Path) -> None:
    indexer, _, store = _stack(fixture_codebase)
    total = await indexer.index_all()
    assert total > 0
    names = store.names()
    assert "hash_password" in names
    assert "add" in names
    assert "should_not_index" not in names  # node_modules excluded


async def test_lexical_search_finds_symbol(fixture_codebase: Path) -> None:
    indexer, retriever, _ = _stack(fixture_codebase)
    await indexer.index_all()
    result = await retriever.search("multiply", top_k=5)
    assert any(s.name == "multiply" for s in result.seeds)


async def test_structural_expansion_pulls_referenced_def(fixture_codebase: Path) -> None:
    indexer, retriever, _ = _stack(fixture_codebase)
    await indexer.index_all()
    # "login" references hash_password; a query for login should expand to it.
    result = await retriever.search("login", top_k=1, expand=True)
    seed_names = {s.name for s in result.seeds}
    expanded_names = {s.name for s in result.expanded}
    assert "login" in seed_names
    assert "hash_password" in (seed_names | expanded_names)


async def test_incremental_reindex_only_touches_changed_file(fixture_codebase: Path) -> None:
    indexer, _, store = _stack(fixture_codebase)
    await indexer.index_all()
    before = store.count()

    # Unchanged file → no work.
    assert await indexer.index_file(fixture_codebase / "math_utils.py") == 0

    # Change one file (add a 3rd function) → re-indexed; net count grows by one.
    (fixture_codebase / "math_utils.py").write_text(
        "def add(a, b):\n    return a + b\n\n"
        "def multiply(a, b):\n    return a * b\n\n"
        "def subtract(a, b):\n    return a - b\n",
        encoding="utf-8",
    )
    assert await indexer.index_file(fixture_codebase / "math_utils.py") == 3
    assert "subtract" in store.names()
    assert store.count() == before + 1


async def test_context_respects_budget(fixture_codebase: Path) -> None:
    store = IndexStore(":memory:")
    client = FakeOllamaClient()
    indexer = Indexer(Workspace(fixture_codebase), store, client)
    await indexer.index_all()
    retriever = Retriever(store, client, char_budget=120)
    result = await retriever.search("add multiply login hash", top_k=8)
    assert len(result.context) <= 120 + 200  # budget honored (allow one block overhang)


@pytest.mark.live
async def test_live_vector_search(live_client: OllamaClient, fixture_codebase: Path) -> None:
    store = IndexStore(":memory:")
    workspace = Workspace(fixture_codebase)
    indexer = Indexer(workspace, store, live_client, embed_model="nomic-embed-text")
    await indexer.index_all()
    retriever = Retriever(store, live_client, embed_model="nomic-embed-text")
    # A semantic query that doesn't lexically contain the symbol name.
    result = await retriever.search("authenticate a user credential", top_k=5)
    assert any(s.name in {"login", "hash_password"} for s in result.seeds)
