# nood-code-agent — Build Plan (v2)

> A local, air-gapped, Ollama-powered agentic developer **CLI/TUI** that lets a user chat,
> code, build, and discover across their codebase — with git-safe writes, sandboxed execution,
> and a hybrid retrieval engine that stays fresh on a continuously-changing repo.

This plan supersedes `plan.md`. It retains the **maximum** of the original features, corrects
the ones that were infeasible or backwards (see `objection-by-claude.md`), and **drops the
inline code-completion engine** per decision. A full original-feature → status map is in §10.

---

## 1. Fixed decisions (already settled)

| Decision | Value | Rationale |
|---|---|---|
| Form factor | **Terminal CLI + TUI** (not a VS Code extension) | Chosen by user; gives @-mentions, modals, status bar without an editor host |
| Language | **Python 3.11+** | LangGraph + LlamaIndex are Python-native |
| Target HW floor | **15.6 GB RAM, Intel Arc iGPU → CPU-bound inference** | Verified on the actual machine |
| Router model | **`qwen3:1.7b`** (1.4 GB) | Verified resident; hybrid-reasoning, usable structured output |
| Coder model | **`qwen2.5-coder:7b`** (4.7 GB, Q4_K_M) | Verified resident; ~6.1 GB co-resident with router |
| Embedder | **`nomic-embed-text`** (~270 MB) | Loaded transiently for indexing; optionally resident for query embedding |
| Ledger filename | **`nood.md`** | Standardized to match project name (was `noob.md`) |
| **Excluded** | **Inline code completion** | Per decision; no editor buffer in a CLI, double-stacks runtimes |

---

## 2. Design principles (the corrections, baked in)

1. **Code has a free, exact graph — never pay an LLM to rediscover it.** Static analysis
   (tree-sitter) builds the structure index; the LLM only generates/answers.
2. **Everything incremental, keyed by content hash.** On file save, re-index only the changed
   file. Nothing goes stale beyond what you just touched.
3. **Sandbox is independent of network.** All agent-executed commands are sandboxed by default;
   the internet toggle gates *egress*, not whether a sandbox exists.
4. **Web content is untrusted data, never instructions.** No regex "malicious-syntax" filter
   (false confidence) — isolate, extract structurally, never re-inject as a directive.
5. **Reducers stay pure; LLM work lives in nodes.** Compaction is a token-budget-triggered
   node, not an LLM call inside a LangGraph reducer.
6. **Two-model residency is the core; do not stack a 3rd+4th model on 16 GB.** Embedder loads
   transiently. Single-model fallback (7B with mode-switch prompts) for tighter machines.
7. **Minimize *retrieved context*, not the user's prompt.** Skeletonize + budget-truncate code;
   TTFT on CPU is dominated by context size, so this is where the win is.

---

## 3. Tech stack

| Concern | Choice | Notes |
|---|---|---|
| Orchestration | **LangGraph** (StateGraph + `SqliteSaver` checkpointer) | Checkpointer enables `interrupt()`-based approval gating |
| Memory engine | **LlamaIndex** | Node parsing, vector index, retrievers only |
| Inference | **Ollama** (`/api/chat`, `/api/embed`, `/api/ps`) | `keep_alive` + `OLLAMA_MAX_LOADED_MODELS=2` |
| Code structure | **tree-sitter** (`tree-sitter-language-pack`) | Symbols, call/import graph, AST-aware chunking, skeletons |
| Lexical search | **SQLite FTS5** | Exact identifier/keyword match |
| Vector store | **sqlite-vss** (or `chromadb`) | Per-symbol embeddings |
| File watching | **watchdog** | Triggers incremental re-index |
| Git | **GitPython** (+ subprocess fallback) | Hidden branch + baseline commit + reset |
| Sandbox | **Docker SDK** (optional) → restricted subprocess fallback | Network-restricted container when available |
| TUI | **Textual** (Rich) | Async, modals, status bar, fuzzy pickers |
| Config / secrets | **Pydantic Settings + YAML** | No hardcoded values; `.env` for any secret |
| Quality | type hints, `mypy --strict`, `ruff` + `black`, `logging` (no `print`), pinned deps | Per global standards |

---

## 4. Architecture overview

```
                         ┌──────────────────────────────┐
   user (TUI input) ───► │        SUPERVISOR node        │  qwen3:1.7b, structured output
                         │  read prompt → choose action  │  (fallback: 7B structured)
                         └───────────────┬──────────────┘
                  ┌──────────────┬───────┼───────┬───────────────┬───────────────┐
                  ▼              ▼       ▼        ▼               ▼               ▼
            retrieve(memory) coder/gen read_file write_file   terminal        web_fetch
            hybrid pipeline   qwen2.5  (clean    (git-guarded  (sandboxed       (sandboxed,
            (§5)              -coder    extract) + permission)  by default)      data-only)
                  │              │        │        │               │               │
                  └──────────────┴────────┴────┬───┴───────────────┴───────────────┘
                                               ▼
                        ┌───────────────────────────────────────┐
                        │  COMPACTOR node (conditional edge):    │
                        │  if tokens > budget → summarize old    │
                        │  messages into a working-memory block  │
                        └───────────────────────────────────────┘
            PERMISSION GATE: LangGraph interrupt() pauses before any disk write / exec,
            resumed from SqliteSaver checkpoint after TUI modal approval (agent-mode dependent).
```

**State channels:** `messages` (pure append/merge reducer), `retrieved_context`, `mode`,
`pending_action`, `token_count`, `telemetry`, `retrospective_log`.

---

## 5. Memory & Retrieval — the GraphRAG replacement

GraphRAG (`PropertyGraphIndex`) is **removed** as the primary index: LLM-extracted graphs are
hours-slow to build on CPU, go stale on every edit, and re-derive structure that code already
encodes. Replaced by a deterministic, incremental, hybrid pipeline that keeps the *goal*
("retrieve structurally-related code") while killing the cost and staleness.

### 5.1 Index layer (incremental, content-hash keyed, watchdog-triggered)

| Index | Built with | Gives | Update cost |
|---|---|---|---|
| Symbol table + call/import graph | tree-sitter → SQLite | exact defs/refs, structural edges | re-parse changed file (ms) |
| Lexical | SQLite FTS5 | exact identifier/keyword hits | append-only |
| Semantic | AST-aware chunks → `nomic-embed-text` → sqlite-vss | fuzzy NL queries | re-embed changed symbols only |
| Directory summaries | 7B in background (cheap, one-line) | **router prior** to narrow file set | regenerate on dir change |

Embedder is loaded **only during re-indexing**, then unloaded — keeps the two-model residency
intact. (Optionally keep `nomic-embed-text` resident for query embedding; it is small.)

### 5.2 Query-time flow

```
query → extract symbols+intent
      → directory-summary prior narrows candidate files
      → (FTS5 BM25  ∥  vector) → Reciprocal Rank Fusion (RRF)
      → top-k seed chunks
      → 1-hop structural expansion along tree-sitter call/import graph
        (pull definitions of referenced symbols + direct callers/callees)  ← recovers GraphRAG's value, fresh
      → [optional rerank: bge-reranker-base]
      → SKELETONIZE + budget-truncate (§5.3)
      → qwen2.5-coder:7b
```

### 5.3 Context minimization (the "Strategic Context Compactor" / "Input Minimization", done right)

- **Skeletonize:** emit signatures only (function/class/type headers) for related code; full
  bodies only for top hits. Single biggest token saver.
- **Greedy budget-fill by rank:** budget computed from residency math (fits without swap);
  full-body top hits → signature-only tail → drop the rest.
- **Window large functions** to the relevant span ± a few lines.
- **Dedup** chunks reached by multiple retrieval paths.
- *(Dropped: compressing the user's raw prompt — negligible TTFT gain, risks losing intent.)*

### 5.4 Other memory features (retained)

- **Global Profiling** — `~/.nood/profile.json`: cross-project usage patterns + preferences.
- **Workspace Ledger `nood.md`** — structural overview, active task history, recent
  modifications, prior system operations.
- **Context Conversation Decay** — the COMPACTOR node: token-budget-triggered summarization of
  old turns into a condensed working-memory block (background where possible).
- **Local Semantic Cache** — SQLite; intercept identical/similar prior queries to skip the RAG
  pipeline. **Invalidate** any cached result whose source files changed (hash check).
- **Hierarchical Workspace Summarization** — the directory summaries above, used as a routing
  *prior* (not a 3rd retrieval index).

---

## 6. System Operations (retained, corrected)

- **Codebase Comprehension** — language/framework-agnostic via tree-sitter grammars.
- **Read Files** — clean text extraction, encoding-aware, respects workspace isolation (§9).
- **Git-Native Write/Update (kept as-is — it was good):** verify clean tree → checkout hidden
  `agent/patch-<ts>` branch → commit baseline → apply edit. **Undo** = `git reset --hard` to
  baseline, exposed as a TUI command/keybinding (not a button).
- **Basic File Manipulation** — copy/move/delete/rename, delete requires explicit permission.
- **Controlled Web Access** — off by default; toggle on → fetch inside sandbox, treat result as
  **data only**, structured extraction, never re-injected as instructions.
- **Sandboxed Terminal Execution (corrected):** **all** agent commands sandboxed by default.
  Docker (network-restricted) when available; restricted-subprocess fallback otherwise
  (cwd-jailed, no network) with honest degradation notice on Windows. Internet toggle controls
  *egress only*.

---

## 7. Agent Modes (all four retained) + permission system

Implemented via LangGraph `interrupt()` + `SqliteSaver` (pause → TUI modal → resume):

| Mode | Behavior |
|---|---|
| **Plan Mode** | Read-only; maps architecture/steps/debug paths, no writes. |
| **Ask Before Edit** | Describes exact change + targeted lines, pauses for explicit approval before touching disk. |
| **Auto Edit** | Scans/edits multiple files autonomously, but one final approval gate before writing to disk. |
| **Full Permission ("Do Not Disturb")** | Runs end-to-end without interruption; emits a detailed `retrospective_log` of every action on completion. |

---

## 8. Smart Thinking (retained, corrected)

- **Resource Cost Calculation** — compute live context length + RAM load; refuse/trim before
  crossing a swap threshold.
- **Strategic Context Compactor** — §5.3 (skeletonize + budget-truncate retrieval output).
- **Diagnostic Telemetry** — status bar via Ollama `/api/ps` (loaded models, size, CPU/GPU
  split) + context usage. **Feasible** (only the original *layer-rebalancing* claim was not).
- **Model Residency Control (was "VRAM Layer Balancing")** — RAM-level, not per-layer: set
  `num_gpu`/`keep_alive` at load; evict via `keep_alive:0`. Worded as "RAM residency" since the
  iGPU has no dedicated VRAM to balance.
- **Aggressive Quantization Standard** — Q4_K_M / Q5 GGUF models (already in use).

---

## 9. UI / UX — Textual TUI (side-panel layout reinterpreted for terminal)

- **Minimalist Developer Layout** — header (model • mode • context bar) / scrollable chat log /
  input box / footer telemetry; styled after the Claude Code CLI.
- **Control Dashboard** — model picker populated from `ollama list`; agent-mode selector;
  context-length control; combined **send/stop** action.
- **State-Mapped Diagnostic Animations** — spinner text bound to the active LangGraph node
  (`Querying index…`, `Expanding call graph…`, `Compacting state…`, `Running sandbox…`).
- **Workspace `@` Mentions** — fuzzy file picker on `@` in the input box.
- **Interception Modals** — Textual modal screens for every restricted-tool approval.

## 9b. Security (all four retained, corrected)

- **Air-Gapped Privacy** — fully local by default; zero telemetry/cloud unless web toggle on.
- **Isolate Outbound Runtime** — sandbox by default for all execution/validation/installs.
- **Network-Level Domain Whitelisting** — when Docker is used, egress allowlist
  (`*.python.org`, `*.npmjs.org`, `docs.github.com`, …) via container network config / proxy.
- **Workspace Isolation** — exclude `node_modules`, `venv`, `.git`, and all `.gitignore`
  matches from parsing/indexing/access.

---

## 10. Original-feature → status traceability

| `plan.md` feature | Status | Where |
|---|---|---|
| Hybrid LangGraph + LlamaIndex | ✅ Kept | §3, §4 |
| Supervisor pattern (light router) | ✅ Kept + validate empirically | §4 |
| State manager / trimming | ✅ Fixed → compaction *node* | §4, §5.4 |
| Dual-model residency | ✅ Kept (2-model core) | §1, §8 |
| Tool wrapping (`@tool`) | ✅ Kept | §3, §4 |
| Global profiling | ✅ Kept | §5.4 |
| Workspace ledger | ✅ Kept (`nood.md`) | §5.4 |
| GraphRAG codebase map | 🔁 Replaced → tree-sitter + hybrid | §5 |
| Lightweight semantic layer | ✅ Kept | §5.1 |
| Context conversation decay | ✅ Kept | §5.4 |
| Local semantic caching | ✅ Kept + invalidation | §5.4 |
| Hierarchical summarization | ✅ Kept as router prior | §5.1 |
| Codebase comprehension | ✅ Kept | §6 |
| Read files | ✅ Kept | §6 |
| Git-native write + undo | ✅ Kept as-is | §6 |
| Basic file manipulation | ✅ Kept | §6 |
| **Inline code completion** | ❌ **Dropped (per decision)** | — |
| Controlled web access | ✅ Fixed (data-only, no regex filter) | §6 |
| Sandboxed terminal | ✅ Fixed (sandbox by default) | §6 |
| 4 agent modes | ✅ Kept | §7 |
| Resource cost calculation | ✅ Kept | §8 |
| Strategic context compactor | ✅ Kept | §5.3 |
| Input minimization | 🔁 Reframed → context (not prompt) | §5.3 |
| VRAM layer balancing | 🔁 Reframed → RAM residency | §8 |
| Diagnostic telemetry UI | ✅ Kept (feasible) | §8, §9 |
| Aggressive quantization | ✅ Kept | §8 |
| Minimalist layout | ✅ Kept (TUI) | §9 |
| Control dashboard | ✅ Kept | §9 |
| State-mapped animations | ✅ Kept | §9 |
| `@` mentions | ✅ Kept | §9 |
| Interception modals | ✅ Kept | §9 |
| Air-gapped privacy | ✅ Kept | §9b |
| Isolate outbound runtime | ✅ Kept | §9b |
| Domain whitelisting | ✅ Kept (Docker) | §9b |
| Workspace isolation | ✅ Kept | §9b |

**Retained: 33 of 34 original features. Dropped: 1 (inline completion). Replaced/reframed: 4.**

---

## 11. Build order (vertical-slice first — demoable early)

> Each phase ends in a runnable, demoable state. Follow global standards from the start: typed,
> `mypy --strict`, `ruff`/`black`, `logging`, Pydantic-Settings config, pinned deps, failure-path tests.

- **Phase 0 — Scaffold.** Python project, pinned `requirements.txt`, `config.yaml`, `.env`,
  package layout (`nood/{orchestration,memory,ops,tui,sandbox,config}`), logging, pre-commit
  (ruff/black/secret-scan).
- **Phase 1 — Vertical slice (the demo spine).** Textual chat ↔ `qwen2.5-coder:7b`; `read_file`
  tool; **git-native write with undo**. Ship something that edits a file safely on day one.
- **Phase 2 — Retrieval engine.** tree-sitter index + FTS5 + vector + RRF + 1-hop structural
  expansion + skeletonization; replace naive context with retrieved context; watchdog re-index.
- **Phase 3 — Orchestration depth.** Supervisor (qwen3:1.7b) + structured routing; dual-model
  residency mgmt; 4 agent modes via `interrupt()` + checkpointer; permission modals.
- **Phase 4 — Memory depth.** Global profile, `nood.md` ledger, compactor node, semantic cache
  (+invalidation), directory summaries.
- **Phase 5 — Ops & telemetry.** Sandboxed terminal (Docker + subprocess fallback), controlled
  web access (data-only), telemetry status bar, state-mapped animations, `@`-mentions.
- **Phase 6 — Hardening.** `secure-review` pass, `pip-audit`, failure-path test coverage,
  residency stress test on the 15.6 GB target, router-accuracy eval set.

---

## 12. Open decisions (sensible defaults chosen; override if desired)

1. Vector store: **sqlite-vss** (single-file, no server) vs `chromadb` (richer, heavier).
2. Keep `nomic-embed-text` resident for query embedding, or lean on BM25 + structural and use
   vectors as enhancement only (saves ~270 MB).
3. Router validation threshold: define the fixed prompt→tool eval set and the misroute rate at
   which to fall back to 7B routing.
4. Sandbox baseline on Windows: Docker Desktop required, or ship the restricted-subprocess
   fallback as the default with Docker as opt-in.
```
