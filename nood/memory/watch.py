"""Watchdog-based incremental re-indexing.

On a file create/modify/move inside the workspace, schedule ``Indexer.index_file`` on the running
event loop. Only the changed file is re-parsed; excluded paths are ignored.
"""

from __future__ import annotations

import asyncio
import logging
import os
from pathlib import Path

from watchdog.events import FileMovedEvent, FileSystemEvent, FileSystemEventHandler
from watchdog.observers import Observer

from nood.memory.indexer import Indexer
from nood.memory.workspace import Workspace

logger = logging.getLogger(__name__)


class _ReindexHandler(FileSystemEventHandler):
    def __init__(
        self, workspace: Workspace, indexer: Indexer, loop: asyncio.AbstractEventLoop
    ) -> None:
        self._ws = workspace
        self._indexer = indexer
        self._loop = loop

    def _schedule(self, raw_path: str | bytes) -> None:
        path = Path(os.fsdecode(raw_path))
        if path.is_dir() or self._ws.is_excluded(path):
            return
        asyncio.run_coroutine_threadsafe(self._reindex(path), self._loop)

    async def _reindex(self, path: Path) -> None:
        try:
            await self._indexer.index_file(path)
        except Exception as exc:  # background thread: never let a bad file kill the watcher
            logger.warning("Re-index failed for %s: %s", path, exc)

    def on_modified(self, event: FileSystemEvent) -> None:
        if not event.is_directory:
            self._schedule(event.src_path)

    def on_created(self, event: FileSystemEvent) -> None:
        if not event.is_directory:
            self._schedule(event.src_path)

    def on_moved(self, event: FileSystemEvent) -> None:
        if isinstance(event, FileMovedEvent) and not event.is_directory:
            self._schedule(event.dest_path)


class IndexWatcher:
    """Starts/stops a recursive workspace watcher that keeps the index fresh."""

    def __init__(
        self, workspace: Workspace, indexer: Indexer, loop: asyncio.AbstractEventLoop
    ) -> None:
        self._observer = Observer()
        self._observer.schedule(
            _ReindexHandler(workspace, indexer, loop), str(workspace.root), recursive=True
        )
        self._started = False

    def start(self) -> None:
        self._observer.start()
        self._started = True

    def stop(self) -> None:
        if self._started:
            self._observer.stop()
            self._observer.join(timeout=2.0)
            self._started = False
