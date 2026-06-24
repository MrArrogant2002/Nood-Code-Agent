"""Hybrid code retrieval: lexical (FTS5) ∥ vector (cosine) → RRF → structural expansion.

Returns a minimized context string: full code for the top seeds (skeleton if a seed is large),
skeleton-only for 1-hop structural neighbours, truncated to a character budget. This is the
deterministic, always-fresh replacement for LLM-built GraphRAG.
"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass

import numpy as np
import numpy.typing as npt

from nood.llm.ollama_client import AbstractOllamaClient, OllamaError
from nood.memory.index.store import IndexStore, SymbolRow

logger = logging.getLogger(__name__)

RRF_K = 60
MAX_EXPANSIONS = 10
FULL_CODE_CAP = 1200  # seeds longer than this are shown as skeletons
_IDENT = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")


@dataclass(frozen=True)
class RetrievalResult:
    seeds: list[SymbolRow]
    expanded: list[SymbolRow]
    context: str


class Retriever:
    """Combines lexical + vector retrieval, then expands along symbol references."""

    def __init__(
        self,
        store: IndexStore,
        client: AbstractOllamaClient,
        *,
        embed_model: str = "nomic-embed-text",
        char_budget: int = 6000,
    ) -> None:
        self._store = store
        self._client = client
        self._embed_model = embed_model
        self._budget = char_budget

    async def search(self, query: str, *, top_k: int = 8, expand: bool = True) -> RetrievalResult:
        lexical = self._store.lexical_search(query, limit=top_k * 3)
        vector = await self._vector_search(query, limit=top_k * 3)
        fused = self._rrf(lexical, vector)[:top_k]
        seeds = self._store.get_symbols(fused)
        expanded = self._expand(seeds) if expand else []
        return RetrievalResult(seeds, expanded, self._assemble(seeds, expanded))

    async def _vector_search(self, query: str, limit: int) -> list[int]:
        rows = self._store.all_embeddings()
        if not rows:
            return []
        try:
            response = await self._client.embed([query], model=self._embed_model)
        except OllamaError:
            return []
        if not response:
            return []
        q: npt.NDArray[np.float32] = np.asarray(response[0], dtype=np.float32)
        q_norm = float(np.linalg.norm(q))
        if q_norm == 0.0:
            return []
        scored: list[tuple[int, float]] = []
        for symbol_id, blob in rows:
            vector: npt.NDArray[np.float32] = np.frombuffer(blob, dtype=np.float32)
            if vector.shape != q.shape:
                continue
            v_norm = float(np.linalg.norm(vector))
            if v_norm == 0.0:
                continue
            scored.append((symbol_id, float(q.dot(vector)) / (q_norm * v_norm)))
        scored.sort(key=lambda item: item[1], reverse=True)
        return [symbol_id for symbol_id, _ in scored[:limit]]

    @staticmethod
    def _rrf(*ranked_lists: list[int]) -> list[int]:
        scores: dict[int, float] = {}
        for ranked in ranked_lists:
            for rank, symbol_id in enumerate(ranked):
                scores[symbol_id] = scores.get(symbol_id, 0.0) + 1.0 / (RRF_K + rank + 1)
        return [sid for sid, _ in sorted(scores.items(), key=lambda item: item[1], reverse=True)]

    def _expand(self, seeds: list[SymbolRow]) -> list[SymbolRow]:
        names = self._store.names()
        seed_ids = {s.id for s in seeds}
        seed_names = {s.name for s in seeds}
        found: dict[int, SymbolRow] = {}
        for seed in seeds:
            referenced = {tok for tok in _IDENT.findall(seed.code) if tok in names}
            for token in referenced - seed_names:
                for row in self._store.symbols_by_name(token):
                    if row.id not in seed_ids and row.id not in found:
                        found[row.id] = row
                        if len(found) >= MAX_EXPANSIONS:
                            return list(found.values())
        return list(found.values())

    def _assemble(self, seeds: list[SymbolRow], expanded: list[SymbolRow]) -> str:
        parts: list[str] = []
        used = 0
        for seed in seeds:
            block = self._format(seed, full=len(seed.code) <= FULL_CODE_CAP)
            if used + len(block) > self._budget:
                break
            parts.append(block)
            used += len(block)
        for neighbour in expanded:
            block = self._format(neighbour, full=False)
            if used + len(block) > self._budget:
                break
            parts.append(block)
            used += len(block)
        return "\n\n".join(parts)

    @staticmethod
    def _format(symbol: SymbolRow, *, full: bool) -> str:
        body = symbol.code if full else symbol.skeleton
        header = (
            f"// {symbol.file}:{symbol.start_line}-{symbol.end_line} ({symbol.kind} {symbol.name})"
        )
        return f"{header}\n{body}"
