# nood-code-agent — Phase-by-Phase Implementation Plan (test-gated)

This refines `new-plan.md` §11 into an executable sequence. **Every phase ends in a runnable
artifact with an explicit test gate. You do not start phase N+1 until phase N's gate is green.**

---

## Testing strategy (applies to all phases)

- **Runner:** `pytest` + `pytest-asyncio` (Textual is async).
- **Two test tiers, separated by marker:**
  - **Unit** (default, no models, no network) — use a **`FakeOllamaClient`** that returns canned
    responses. These must pass offline and in CI.
  - **Integration** (`@pytest.mark.live`) — hit the real Ollama (`qwen3:1.7b`,
    `qwen2.5-coder:7b`, `nomic-embed-text`). Run with `pytest -m live`. These are the "does it
    actually work on the machine" gate.
- **TUI tests:** Textual's `App.run_test()` + `Pilot` to drive keypresses and assert widget state.
- **Shared fixtures** (`tests/conftest.py`): `temp_repo` (a `git init`'d `tmp_path`),
  `fixture_codebase` (a small polyglot repo with known symbols/call edges for retrieval tests),
  `fake_ollama`, and a `live_ollama` guard that skips if Ollama is unreachable.

### Definition of Done — enforced on **every** phase before its gate counts
- [ ] `pytest -m "not live"` green; `pytest -m live` green (phase-relevant suites)
- [ ] `mypy --strict nood/` clean
- [ ] `ruff check` + `black --check` clean
- [ ] No `print` in library code (logging only); no bare `except`; no hardcoded secrets
- [ ] Every new fail-able function has a **failure-path** test
- [ ] New deps pinned (`pip freeze` / `uv lock` committed)

---

## Phase overview

| # | Phase | Demoable artifact | Gate in one line |
|---|---|---|---|
| 0 | Scaffold & Ollama client | `nood --health` | connects to Ollama, lists models, tooling green |
| 1 | TUI chat loop | chat with the coder model | streamed reply + working stop button |
| 2 | File reading & workspace isolation | `@`-file read in chat | reads files, honors `.gitignore`/excludes |
| 3 | Git-safe write + undo | agent edits a file, you undo it | write on hidden branch, `reset --hard` reverts |
| 4 | Retrieval engine | "where is X?" returns right code | hybrid retrieval + structural expansion, incremental |
| 5 | Supervisor + agent modes | routing + 4 modes + approval gate | routing accuracy ≥ target, interrupt/resume works |
| 6 | Memory depth | long chat stays cheap | compaction, cache hit/invalidate, ledger written |
| 7 | Sandbox, web, telemetry | run a command safely; status bar | egress blocked by default, telemetry reads `/api/ps` |
| 8 | Hardening | full e2e on target machine | security/audit clean, residency stress passes |

---

## Phase 0 — Scaffold & Ollama client

**Goal:** a typed, configured, testable skeleton that can talk to Ollama.

**Build**
- Package layout: `nood/{cli,config,llm,orchestration,memory,ops,sandbox,tui}/` + `tests/`.
- `nood/config/settings.py` — Pydantic-Settings, loads `config.yaml` + `.env` (model names,
  `keep_alive`, context limits, paths).
- `nood/llm/ollama_client.py` — thin async client over `/api/chat`, `/api/embed`, `/api/ps`,
  `/api/tags`; plus `FakeOllamaClient` for unit tests.
- `nood/cli/__main__.py` — `nood --health` (ping Ollama, list models, print resolved config).
- Logging config; `pyproject.toml` (ruff/black/mypy); `.pre-commit-config.yaml` (ruff, black,
  detect-secrets).

**Deps:** `pydantic`, `pydantic-settings`, `httpx`, `pyyaml`, `rich`, `pytest`,
`pytest-asyncio`, `pytest-cov`, `mypy`, `ruff`, `black`, `detect-secrets`.

**Automated tests**
- `settings` loads from yaml, env overrides yaml, missing required key → `ValidationError`.
- `OllamaClient.list_models()` parses `/api/tags`; network error → typed exception (failure path).
- `@live`: `list_models()` actually returns `qwen3:1.7b` and `qwen2.5-coder:7b`.

**Manual verification**
```
nood --health        # prints config + reachable models + RAM snapshot
```

**✅ Exit gate**
- [ ] `nood --health` lists both models and exits 0
- [ ] Unit + `-m live` suites green; DoD checklist green

---

## Phase 1 — TUI chat loop

**Goal:** a Textual chat that streams from `qwen2.5-coder:7b`, with stop.

**Build**
- `nood/tui/app.py` — header (model • mode • context) / chat log / input / footer.
- Streaming token render; **combined send/stop** (cancels the in-flight request).
- Wire input → `OllamaClient.chat(stream=True)` → render.

**Deps:** `textual`.

**Automated tests**
- `run_test()` + `Pilot`: type a message, submit, assert assistant bubble appears (fake client
  streams canned tokens).
- Stop mid-stream cancels the task and leaves the UI responsive (failure/cancel path).
- `@live`: a real prompt returns a non-empty streamed reply.

**Manual verification**
```
nood             # launch TUI; ask "write a python function to reverse a string"; watch it stream; press Stop mid-reply
```

**✅ Exit gate**
- [ ] Streamed reply renders; Stop actually halts generation
- [ ] TUI stays responsive after stop/cancel; DoD green

---

## Phase 2 — File reading & workspace isolation

**Goal:** the agent can read files; indexing/access respects exclusions.

**Build**
- `nood/ops/fs_read.py` — `read_file` (encoding-aware, binary-skip), `list_files`.
- `nood/memory/workspace.py` — `is_excluded(path)` honoring `.gitignore` + hard excludes
  (`node_modules`, `venv`, `.git`).
- `nood/tui/mentions.py` — `@` fuzzy file picker (lists non-excluded files).

**Deps:** `pathspec` (gitignore matching), `chardet`/`charset-normalizer`.

**Automated tests**
- `read_file` on UTF-8/UTF-16; missing file → typed error; binary → skipped (failure paths).
- `is_excluded`: `node_modules/x.js`, a `.gitignore`'d path, and `.git/` all excluded; a normal
  source file is not.
- `@`-picker returns ranked matches and never lists excluded files.

**Manual verification**
```
nood    # type "@", confirm the picker excludes node_modules/.git; pick a file and ask "summarize @file"
```

**✅ Exit gate**
- [ ] `@`-mention reads a chosen file into context; excluded paths never appear
- [ ] DoD green

---

## Phase 3 — Git-safe write + undo + file manipulation

**Goal:** the highest-value capability — the agent edits files, reversibly.

**Build**
- `nood/ops/git_write.py` — preflight (verify tree state) → checkout hidden
  `agent/patch-<ts>` → commit baseline → apply edit. `undo()` = `git reset --hard <baseline>`.
- `nood/ops/fs_write.py` — copy/move/rename/delete; **delete requires explicit confirmation**.
- Minimal **Ask-Before-Edit** modal: show diff, require approval before disk write.

**Deps:** `GitPython`.

**Automated tests** (use `temp_repo` fixture)
- Write creates `agent/patch-*` branch, baseline commit, then applies change; file content updated.
- `undo()` restores exact pre-edit content (byte-equal).
- Dirty-tree preflight blocks/stashes per policy (failure path).
- `delete` without confirmation raises; with confirmation removes (failure + happy path).

**Manual verification**
```
nood   # ask: "add a docstring to function foo in @bar.py" → approve in modal → file changes → run Undo command → file reverts
```

**✅ Exit gate**
- [ ] Edit applies on a hidden branch and **Undo restores byte-for-byte**
- [ ] Delete is gated behind explicit confirmation; DoD green

---

## Phase 4 — Retrieval engine (the GraphRAG replacement)

**Goal:** fresh, incremental, hybrid retrieval that returns *minimized* relevant code.

**Build**
- `nood/memory/index/treesitter.py` — parse → symbol table + call/import graph → SQLite;
  AST-aware chunking; **skeleton** extraction (signatures only).
- `nood/memory/index/lexical.py` — SQLite FTS5 over code tokens.
- `nood/memory/index/vector.py` — per-symbol embeddings (`nomic-embed-text`) → sqlite-vss.
- `nood/memory/retrieve.py` — symbol lookup + (BM25 ∥ vector) **RRF** → top-k → **1-hop
  structural expansion** → **skeletonize + budget-truncate**.
- `nood/memory/watch.py` — watchdog: on save, re-index **only the changed file** (content-hash).

**Deps:** `tree-sitter`, `tree-sitter-language-pack`, `sqlite-vss` (or `chromadb`), `watchdog`,
`rank-bm25` (if not using FTS5 scoring), a tokenizer for budgeting.

**Automated tests** (use `fixture_codebase`)
- Symbol table finds a known function's definition location; call graph has a known edge.
- Query for a known concept returns the correct symbol in top-3 (lexical and vector each).
- **Structural expansion** pulls a callee/definition not matched by the seed query.
- **Incremental:** editing one file changes only that file's index rows (hash/timestamp check);
  others untouched.
- **Skeletonize** drops bodies but keeps signatures; **budget-truncate** never exceeds the cap.
- `@live`: embeddings produce sensible nearest-neighbors on the fixture.

**Manual verification**
```
nood   # in a real repo ask "where is auth handled?" → confirm it returns the right files + related defs, not whole-file dumps
```

**✅ Exit gate**
- [ ] Relevant symbol in top-k; expansion adds the right related code
- [ ] Re-index after an edit touches only the changed file; output respects token budget
- [ ] DoD green

---

## Phase 5 — Supervisor + dual-model residency + agent modes

**Goal:** the LangGraph brain — routing, residency, and the four modes with approval gating.

**Build**
- `nood/orchestration/graph.py` — `StateGraph` with `SqliteSaver` checkpointer; nodes:
  supervisor (router), retrieve, coder, read/write/file-ops; conditional routing.
- `nood/orchestration/router.py` — `qwen3:1.7b` structured-output routing; **confidence
  fallback to 7B** routing.
- `nood/orchestration/modes.py` — Plan / Ask-Before-Edit / Auto-Edit / Full-Permission via
  `interrupt()` + resume from checkpoint; `retrospective_log` for DND.
- `nood/llm/residency.py` — `keep_alive` mgmt + `OLLAMA_MAX_LOADED_MODELS=2`; evict via
  `keep_alive:0`.

**Deps:** `langgraph`, `langchain-core` (for `@tool`).

**Automated tests**
- **Router eval set** (`tests/data/routes.jsonl`, ~25 labeled prompt→tool): assert accuracy
  ≥ target (start at 0.85); below-confidence cases trigger 7B fallback (failure path).
- Plan mode performs **zero** disk writes (assert no write tool invoked).
- Ask-Before-Edit: graph **pauses** with `pending_action`; resume applies; reject discards.
- DND emits a complete `retrospective_log`.
- `@live`: residency check — after a coder call, `/api/ps` shows both models loaded.

**Manual verification**
```
nood   # switch modes in the dashboard; in Ask-Before-Edit confirm it pauses; in DND confirm the end-of-run log
```

**✅ Exit gate**
- [ ] Router accuracy ≥ target on the eval set; fallback fires when unsure
- [ ] All four modes behave per spec; interrupt/resume works; DoD green

---

## Phase 6 — Memory depth

**Goal:** long sessions stay cheap; repeat queries are instant; the workspace remembers.

**Build**
- `nood/orchestration/compactor.py` — **token-budget-triggered** node summarizing old turns
  (pure-append reducer stays untouched).
- `nood/memory/cache.py` — SQLite semantic cache; **invalidate** entries whose source files
  changed (hash check).
- `nood/memory/ledger.py` — `nood.md` (overview, task history, recent mods, prior ops).
- `nood/memory/profile.py` — global `~/.nood/profile.json`.
- `nood/memory/summaries.py` — background per-directory one-line summaries (router prior).

**Automated tests**
- Compactor fires only above the threshold; below it, messages pass through unchanged.
- Cache: identical query → hit (RAG pipeline **not** called); after editing a referenced file →
  miss/invalidated (failure path).
- `nood.md` updated after an operation; `profile.json` round-trips.

**Manual verification**
```
nood   # hold a long conversation, watch context stay bounded; repeat a question and see the cache-hit speedup; inspect nood.md
```

**✅ Exit gate**
- [ ] Compaction triggers on budget; cache hit + correct invalidation; ledger written; DoD green

---

## Phase 7 — Sandbox, controlled web, telemetry & polish

**Goal:** safe execution and the diagnostic surface.

**Build**
- `nood/sandbox/runner.py` — **sandbox by default**: Docker (network-restricted, egress
  allowlist) when available; **restricted-subprocess fallback** (cwd-jailed, no network) with an
  honest Windows degradation notice. Internet toggle gates **egress only**.
- `nood/ops/web.py` — off by default; on → fetch in sandbox, treat as **data only**, structured
  extraction, never re-injected as instructions.
- `nood/tui/telemetry.py` — status bar from `/api/ps` + context usage (resource-cost calc).
- `nood/tui/animations.py` — spinner text bound to the active LangGraph node.

**Deps:** `docker` (SDK), optional.

**Automated tests**
- Command runs in sandbox and returns output; non-whitelisted egress **blocked** when web off;
  whitelisted domain reachable only when web on (failure + happy paths).
- Subprocess fallback cannot write outside the jailed cwd (failure path).
- Web fetch output is wrapped as data and never enters the instruction channel.
- Telemetry parser maps a sample `/api/ps` payload to the status model.

**Manual verification**
```
nood   # toggle internet off → ask to run a command that needs network → blocked; toggle on → whitelisted install works; watch status bar + node animations
```

**✅ Exit gate**
- [ ] Egress blocked by default; sandbox isolation holds; telemetry + animations live; DoD green

---

## Phase 8 — Hardening & end-to-end

**Goal:** prove it on the real machine and close security gaps.

**Build / run**
- `/secure-review` pass on the diff; `pip-audit`; secret-scan in pre-commit verified.
- **Residency stress test** on the 15.6 GB target: long context + both models, assert no swap
  thrash / OOM; tune `keep_alive` + token budget.
- Re-run the **router eval** at the final threshold; expand the labeled set.
- One scripted **e2e scenario**: open a repo → ask a question (retrieval) → request a multi-file
  edit (Auto-Edit, approve) → run a sandboxed test → undo → verify clean.

**✅ Exit gate (project DoD)**
- [ ] `pip-audit` clean (or documented), no secrets, security review addressed
- [ ] e2e scenario passes start-to-finish; residency stress passes on the target machine
- [ ] Full suite (`pytest` + `pytest -m live`) green

---

## Notes on sequencing & risk

- **Phases 1→3 are the demo spine** — after Phase 3 you have a genuinely useful, safe code
  editor, independent of the heavy retrieval/orchestration work. Good checkpoint to show.
- **Phase 4 is the highest-effort phase** and the one most worth its own thorough gate; budget
  extra time there.
- **Phase 5 carries the main correctness risk** (router reliability) — the eval set is the
  safety net; do not skip it.
- Keep `pytest -m live` runnable at every phase so "works on the actual machine" is continuously
  verified, not deferred to Phase 8.
```
