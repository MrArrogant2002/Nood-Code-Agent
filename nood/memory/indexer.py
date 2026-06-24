"""Incremental code indexer: workspace files → symbols → store (+ embeddings).

Skips unchanged files by content hash, so re-indexing after one edit only re-parses that file.
Embeddings come from the Ollama embed model; if embedding fails the symbols are still indexed
(lexical search keeps working).
"""

from __future__ import annotations

import hashlib
import logging
from pathlib import Path

import numpy as np

from nood.llm.ollama_client import AbstractOllamaClient, OllamaError
from nood.memory.index.store import IndexStore
from nood.memory.index.symbols import Symbol, extract_symbols, language_for
from nood.memory.workspace import Workspace
from nood.ops.fs_read import FileReadError, read_file

logger = logging.getLogger(__name__)


class Indexer:
    """Builds and maintains the symbol index for a workspace."""

    def __init__(
        self,
        workspace: Workspace,
        store: IndexStore,
        client: AbstractOllamaClient,
        *,
        embed_model: str = "nomic-embed-text",
    ) -> None:
        self._ws = workspace
        self._store = store
        self._client = client
        self._embed_model = embed_model

    def _rel(self, path: Path) -> str:
        return path.resolve().relative_to(self._ws.root).as_posix()

    async def index_file(self, path: Path | str) -> int:
        """Index one file if it changed. Returns the number of symbols stored for it."""
        file_path = Path(path)
        if language_for(file_path) is None or self._ws.is_excluded(file_path):
            return 0
        try:
            raw = file_path.read_bytes()
        except OSError:
            return 0
        rel = self._rel(file_path)
        file_hash = hashlib.sha256(raw).hexdigest()
        if self._store.get_file_hash(rel) == file_hash:
            return 0
        try:
            code = read_file(file_path)
        except FileReadError:
            return 0
        language = language_for(file_path)
        assert language is not None  # guarded above
        symbols = extract_symbols(code, language)
        embeddings = await self._embed(symbols)
        self._store.replace_file(rel, file_hash, list(zip(symbols, embeddings, strict=True)))
        return len(symbols)

    async def index_all(self) -> int:
        """(Re)index every supported file in the workspace. Returns total symbol count."""
        seen: set[str] = set()
        for relative in self._ws.list_files(refresh=True):
            file_path = self._ws.root / relative
            if language_for(file_path) is None:
                continue
            seen.add(relative.as_posix())
            await self.index_file(file_path)
        for stored in self._store.paths():
            if stored not in seen:
                self._store.remove_file(stored)
        return self._store.count()

    async def _embed(self, symbols: list[Symbol]) -> list[bytes | None]:
        if not symbols:
            return []
        texts = [f"{s.kind} {s.name}\n{s.skeleton}" for s in symbols]
        try:
            vectors = await self._client.embed(texts, model=self._embed_model)
        except OllamaError:
            logger.warning("Embedding failed; indexing %d symbols lexical-only", len(symbols))
            return [None] * len(symbols)
        if len(vectors) != len(symbols):
            logger.warning("Embedding count mismatch; indexing lexical-only")
            return [None] * len(symbols)
        return [np.asarray(vector, dtype=np.float32).tobytes() for vector in vectors]
