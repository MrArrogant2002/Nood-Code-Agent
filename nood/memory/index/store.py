"""SQLite-backed symbol index: rows + FTS5 lexical search + embedding blobs.

Incremental at file granularity: :meth:`replace_file` swaps out all rows for one path in a single
transaction, so re-indexing a changed file never touches others. Embeddings are stored as raw
float32 bytes; vector search lives in :mod:`nood.memory.retrieve`.
"""

from __future__ import annotations

import re
import sqlite3
from dataclasses import dataclass
from pathlib import Path

from nood.memory.index.symbols import Symbol

_SCHEMA = """
CREATE TABLE IF NOT EXISTS files (
    path TEXT PRIMARY KEY,
    hash TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS symbols (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    file TEXT NOT NULL,
    name TEXT NOT NULL,
    kind TEXT NOT NULL,
    start_line INTEGER NOT NULL,
    end_line INTEGER NOT NULL,
    code TEXT NOT NULL,
    skeleton TEXT NOT NULL,
    embedding BLOB
);
CREATE INDEX IF NOT EXISTS idx_symbols_file ON symbols(file);
CREATE INDEX IF NOT EXISTS idx_symbols_name ON symbols(name);
CREATE VIRTUAL TABLE IF NOT EXISTS symbols_fts USING fts5(name, code);
"""

_COLUMNS = "id, file, name, kind, start_line, end_line, code, skeleton"


@dataclass(frozen=True)
class SymbolRow:
    """A stored symbol (without its embedding)."""

    id: int
    file: str
    name: str
    kind: str
    start_line: int
    end_line: int
    code: str
    skeleton: str


def _fts_query(query: str) -> str | None:
    tokens = re.findall(r"[A-Za-z0-9_]+", query)
    if not tokens:
        return None
    return " OR ".join(f"{token}*" for token in tokens)


class IndexStore:
    """Persistent (or in-memory) store of code symbols."""

    def __init__(self, db_path: Path | str = ":memory:") -> None:
        if db_path != ":memory:":
            Path(db_path).parent.mkdir(parents=True, exist_ok=True)
        self._conn = sqlite3.connect(str(db_path))
        self._conn.executescript(_SCHEMA)
        self._conn.commit()

    def close(self) -> None:
        self._conn.close()

    def get_file_hash(self, path: str) -> str | None:
        row = self._conn.execute("SELECT hash FROM files WHERE path = ?", (path,)).fetchone()
        return None if row is None else str(row[0])

    def paths(self) -> list[str]:
        return [str(r[0]) for r in self._conn.execute("SELECT path FROM files")]

    def count(self) -> int:
        return int(self._conn.execute("SELECT COUNT(*) FROM symbols").fetchone()[0])

    def replace_file(
        self, path: str, file_hash: str, records: list[tuple[Symbol, bytes | None]]
    ) -> None:
        cur = self._conn.cursor()
        old_ids = [r[0] for r in cur.execute("SELECT id FROM symbols WHERE file = ?", (path,))]
        cur.executemany("DELETE FROM symbols_fts WHERE rowid = ?", [(i,) for i in old_ids])
        cur.execute("DELETE FROM symbols WHERE file = ?", (path,))
        for symbol, embedding in records:
            cur.execute(
                "INSERT INTO symbols "
                "(file, name, kind, start_line, end_line, code, skeleton, embedding) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    path,
                    symbol.name,
                    symbol.kind,
                    symbol.start_line,
                    symbol.end_line,
                    symbol.code,
                    symbol.skeleton,
                    embedding,
                ),
            )
            cur.execute(
                "INSERT INTO symbols_fts (rowid, name, code) VALUES (?, ?, ?)",
                (cur.lastrowid, symbol.name, symbol.code),
            )
        cur.execute("INSERT OR REPLACE INTO files (path, hash) VALUES (?, ?)", (path, file_hash))
        self._conn.commit()

    def remove_file(self, path: str) -> None:
        cur = self._conn.cursor()
        old_ids = [r[0] for r in cur.execute("SELECT id FROM symbols WHERE file = ?", (path,))]
        cur.executemany("DELETE FROM symbols_fts WHERE rowid = ?", [(i,) for i in old_ids])
        cur.execute("DELETE FROM symbols WHERE file = ?", (path,))
        cur.execute("DELETE FROM files WHERE path = ?", (path,))
        self._conn.commit()

    def lexical_search(self, query: str, limit: int) -> list[int]:
        match = _fts_query(query)
        if match is None:
            return []
        rows = self._conn.execute(
            "SELECT rowid FROM symbols_fts WHERE symbols_fts MATCH ? ORDER BY rank LIMIT ?",
            (match, limit),
        ).fetchall()
        return [int(r[0]) for r in rows]

    def all_embeddings(self) -> list[tuple[int, bytes]]:
        rows = self._conn.execute(
            "SELECT id, embedding FROM symbols WHERE embedding IS NOT NULL"
        ).fetchall()
        return [(int(r[0]), bytes(r[1])) for r in rows]

    def get_symbols(self, ids: list[int]) -> list[SymbolRow]:
        if not ids:
            return []
        placeholders = ",".join("?" for _ in ids)
        rows = self._conn.execute(
            f"SELECT {_COLUMNS} FROM symbols WHERE id IN ({placeholders})", ids
        ).fetchall()
        by_id = {int(r[0]): SymbolRow(*r) for r in rows}
        return [by_id[i] for i in ids if i in by_id]

    def symbols_by_name(self, name: str) -> list[SymbolRow]:
        rows = self._conn.execute(
            f"SELECT {_COLUMNS} FROM symbols WHERE name = ?", (name,)
        ).fetchall()
        return [SymbolRow(*r) for r in rows]

    def names(self) -> set[str]:
        return {str(r[0]) for r in self._conn.execute("SELECT DISTINCT name FROM symbols")}
