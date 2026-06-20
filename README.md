# nood-code-agent

A local, air-gapped, Ollama-powered agentic developer **CLI/TUI** — chat, code, build, and
discover across a codebase with git-safe writes, sandboxed execution, and a hybrid retrieval
engine that stays fresh on a continuously-changing repository.

See [new-plan.md](new-plan.md) for the architecture and [implementation-plan.md](implementation-plan.md)
for the test-gated, phase-by-phase build.

## Status

Phase 0 — scaffold & Ollama client. Run the health check:

```bash
nood --health
```

## Development

```bash
python -m venv .venv
.venv\Scripts\activate          # Windows
pip install -e ".[dev]"

pytest -m "not live"            # unit tests (offline)
pytest -m live                  # integration tests (requires Ollama)
mypy nood/
ruff check .
black --check .
```

## Requirements

- Python 3.11+
- A running [Ollama](https://ollama.com) instance with `qwen3:1.7b` and `qwen2.5-coder:7b` pulled.
