"""Workspace file enumeration with isolation.

Excludes anything matched by the workspace ``.gitignore`` plus a hard-coded set of directories
that should never be indexed or read by the agent (``.git``, ``node_modules``, virtualenvs, …).
"""

from __future__ import annotations

import os
from pathlib import Path

from pathspec import GitIgnoreSpec

# Directories never parsed, indexed, or read — regardless of .gitignore.
HARD_EXCLUDES = frozenset(
    {
        ".git",
        ".hg",
        ".svn",
        "node_modules",
        "venv",
        ".venv",
        "env",
        "__pycache__",
        ".mypy_cache",
        ".ruff_cache",
        ".pytest_cache",
        ".tox",
        "dist",
        "build",
        ".idea",
        ".vscode",
    }
)


class Workspace:
    """A project root with gitignore-aware file enumeration."""

    def __init__(self, root: Path | str) -> None:
        self.root = Path(root).resolve()
        self._spec = self._load_gitignore()
        self._files: list[Path] | None = None

    def _load_gitignore(self) -> GitIgnoreSpec:
        gitignore = self.root / ".gitignore"
        lines: list[str] = []
        if gitignore.is_file():
            lines = gitignore.read_text(encoding="utf-8", errors="ignore").splitlines()
        return GitIgnoreSpec.from_lines(lines)

    def is_excluded(self, path: Path | str) -> bool:
        """True if *path* is outside the workspace, hard-excluded, or gitignored."""
        try:
            rel = Path(path).resolve().relative_to(self.root)
        except ValueError:
            return True
        if rel == Path("."):
            return False
        if any(part in HARD_EXCLUDES for part in rel.parts):
            return True
        return self._spec.match_file(rel.as_posix())

    def list_files(self, *, refresh: bool = False) -> list[Path]:
        """Return non-excluded files as paths relative to the root (cached)."""
        if self._files is None or refresh:
            self._files = self._scan()
        return self._files

    def _scan(self) -> list[Path]:
        results: list[Path] = []
        for dirpath, dirnames, filenames in os.walk(self.root):
            base = Path(dirpath)
            dirnames[:] = [d for d in dirnames if not self.is_excluded(base / d)]
            for filename in filenames:
                candidate = base / filename
                if not self.is_excluded(candidate):
                    results.append(candidate.relative_to(self.root))
        results.sort()
        return results
