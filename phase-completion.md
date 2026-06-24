# nood-code-agent — Phase Completion Log

Tracks each phase from [implementation-plan.md](implementation-plan.md): what was built, the gate
result, and exactly what **you** should test before approving the next phase.

---

## Phase 0 — Scaffold & Ollama client ✅ (gate green)

**Goal:** a typed, configured, testable skeleton that can talk to Ollama.

### What was built
| Area | Files |
|---|---|
| Project / tooling | `pyproject.toml`, `requirements.txt` (pinned), `config.yaml`, `.env.example`, `.gitignore`, `.pre-commit-config.yaml`, `README.md` |
| Package skeleton | `nood/{cli,config,llm,orchestration,memory,ops,sandbox,tui}/` |
| Settings | [nood/config/settings.py](nood/config/settings.py) — Pydantic-Settings + custom YAML source; precedence **args > env (`NOOD_*`) > `.env` > `config.yaml`** |
| Ollama client | [nood/llm/ollama_client.py](nood/llm/ollama_client.py) — async client (`/api/tags`, `/api/ps`, streaming `/api/chat`, `/api/embed`); typed `OllamaError` / `OllamaConnectionError`; `FakeOllamaClient` for offline tests |
| CLI + logging | [nood/cli/main.py](nood/cli/main.py) (`nood --health`, `--version`), [nood/logging_config.py](nood/logging_config.py) |
| Tests | [tests/test_settings.py](tests/test_settings.py), [tests/test_ollama_client.py](tests/test_ollama_client.py), [tests/conftest.py](tests/conftest.py) |

### Gate result (as run by me)
| Check | Result |
|---|---|
| `ruff check .` | ✅ passed |
| `black --check .` | ✅ unchanged |
| `mypy nood/` (`--strict`) | ✅ no issues (15 files) |
| `pytest` | ✅ 11 passed (10 unit + 1 live) |
| `nood --health` | ✅ exit 0; lists `qwen3:1.7b`, `qwen2.5-coder:7b`, `nomic-embed-text`, `codellama` |
| Failure-path tests | ✅ connection error, invalid config value, invalid log level |
| Deps pinned | ✅ `requirements.txt` frozen |

### Decisions / notes
- **Form factor:** CLI/TUI. **Models:** `qwen3:1.7b` (router) + `qwen2.5-coder:7b` (coder), `nomic-embed-text` (embed).
- Settings stay zero-config (sensible defaults); validation failure paths are tested via invalid
  values rather than a forced required key, so `nood --health` works out of the box.
- Ollama auto-unloads after `keep_alive` (default 5 min) and the server may not be running. Start it with
  `ollama serve` (or launch the Ollama app). `nood --health` reports clearly when it is unreachable.
- Nothing has been committed to git yet (branch `master`); commit happens only on your request.

### ✅ What YOU should test
Run from the project root (`nood-code-agent/`). Make sure Ollama is running first.

```powershell
# 0. Ensure Ollama is up (separate terminal, or the Ollama app)
ollama serve            # if not already running
ollama list             # should show qwen3:1.7b and qwen2.5-coder:7b

# 1. Health check — THE phase gate. Expect a config table, model list, RAM, "Health check passed.", exit 0
.\.venv\Scripts\nood.exe --health
echo $LASTEXITCODE      # expect 0

# 2. Version
.\.venv\Scripts\nood.exe --version     # expect 0.1.0

# 3. Full test suite
.\.venv\Scripts\python.exe -m pytest -q            # expect 11 passed
.\.venv\Scripts\python.exe -m pytest -m "not live" # offline only, expect 10 passed, 1 deselected

# 4. Quality gates
.\.venv\Scripts\python.exe -m ruff check .
.\.venv\Scripts\python.exe -m black --check .
.\.venv\Scripts\python.exe -m mypy nood/
```

**Optional negative test** (confirms graceful failure): stop Ollama, then run `nood --health` —
expect a red "Ollama unreachable" message and a **non-zero** exit code (no crash/traceback).

**Pass criteria:** steps 1–4 all succeed (`--health` exits 0, 11 tests pass, all gates clean).

---

## Phase 1 — Inline chat REPL (Claude-Code style, prompt_toolkit) ✅ (gate green)

**Goal:** an **inline** terminal chat (no full-screen takeover) that streams from
`qwen2.5-coder:7b`, with `/` slash commands for every operation.

> **Framework note:** Textual's inline mode is Linux/macOS-only (the inline driver is gated
> `not WINDOWS`), so on Windows it always took over the screen — the opposite of what you wanted.
> The UI was rebuilt on **prompt_toolkit + Rich**, which renders inline on Windows: the banner +
> replies flow into normal scrollback and stay there after you quit, exactly like Claude Code.

### What was built
| Area | Files |
|---|---|
| Inline REPL | [nood/tui/app.py](nood/tui/app.py) — `NoodREPL` (prompt_toolkit input + Rich output): rounded **banner** (✻, model/mode/cwd), `> you` / `⏺` replies streamed into scrollback, bordered **bottom toolbar**, black + blue theme. **Enter** sends, **Ctrl-C** interrupts a reply, **/exit** quits. |
| Slash dropdown | `SlashCompleter` — typing `/` opens an **arrow-navigable** completion menu (name + description). |
| Model picker | `NoodREPL.select_model` — `/model` opens an **inline, arrow-navigable** picker (`WordCompleter`, ↑/↓ + Enter); `/model <name>` switches directly. (Replaced the old Textual modal; `screens.py` deleted.) |
| Slash commands | [nood/tui/commands.py](nood/tui/commands.py) — `SlashCommand` registry: `/help`, `/model`, `/mode`, `/clear`, `/health`, `/exit`. Future phases register here. |
| CLI wiring | [nood/cli/main.py](nood/cli/main.py) — `nood` runs the REPL; forces **UTF-8 stdio** (banner glyphs) and degrades gracefully off a TTY. |
| Tests | [tests/test_tui.py](tests/test_tui.py) — stream, empty input, `/help`, **unknown-command error**, `/clear`, `/model` switch + **not-found**, `/mode`, `/exit` + `/quit`, **Ctrl-C interrupt**, **OllamaError path**, and a **full run-loop integration test** (pipe-driven PromptSession). |

### Gate result (as run by me)
| Check | Result |
|---|---|
| `ruff check .` | ✅ passed |
| `black --check .` | ✅ unchanged |
| `mypy nood/` (`--strict`) | ✅ no issues (17 files) |
| `pytest` | ✅ **26 passed** (24 unit + 2 live) |
| Inline run loop (real PromptSession) | ✅ `test_run_loop_dispatches_and_exits` |
| Model picker selects via run loop | ✅ `test_model_picker_selects_via_run_loop` |
| `/exit` + `/quit` quit | ✅ `test_exit_command_returns_false`, `test_quit_alias_returns_false` |
| Ctrl-C interrupt + error path | ✅ `test_stream_interrupt_is_caught`, `test_command_handles_ollama_error` |
| Deps pinned | ✅ `requirements.txt` (prompt_toolkit 3.0.52; textual removed) |

### Design notes
- **Inline rendering:** Rich prints the banner + replies into the terminal's normal buffer (they
  scroll into history and remain after exit); prompt_toolkit owns only the live input line + the
  `/`-completion dropdown + bottom toolbar. No alternate screen.
- **Interrupt:** Ctrl-C during a stream is caught → the partial reply is kept and tagged `(stopped)`;
  the REPL stays alive (Ctrl-C at an empty prompt just clears the line).
- **UTF-8 + TTY guard:** `_ensure_utf8()` reconfigures stdio so the ✻/box glyphs render on Windows;
  off a TTY, nood prints a one-line hint instead of a traceback.
- **`/clear`** resets in-memory history and clears the screen (interactive only); replies already in
  scrollback stay (that's the inline model). Real context-budgeting/compaction arrives in Phase 6.
- **Model picker fix:** the dropdown opens with an empty buffer (`pre_run` → `start_completion`) and a
  `match_middle` `WordCompleter`, so every model is listed and ↑/↓-navigable; type to filter; only a
  valid model is accepted.
- **Quiet logs:** httpx/httpcore logging is capped at WARNING and routed to **stderr**, so request
  lines no longer clutter the inline chat on stdout.

### ⚠️ Terminal note (important for your setup)
prompt_toolkit needs an interactive console. It works cleanly in **Windows Terminal, PowerShell, and
cmd**. In **Git Bash (mintty)** it may not attach to a console — if `nood` shows the "needs an
interactive terminal" hint there, run it as **`winpty nood`**, or just use Windows Terminal/PowerShell.

### ✅ What YOU should test
Make sure Ollama is running (`ollama serve`). **Prefer Windows Terminal or PowerShell** for the
interactive run:

```powershell
# 1. Launch the REPL (THE phase gate — interactive)
nood            # (in the venv) — or  .\.venv\Scripts\nood.exe
#   - banner + replies render INLINE; your previous shell history stays visible above
#   - type a prompt → Enter → watch it stream; press Ctrl-C mid-reply → "(stopped)", REPL continues
#   - type "/" → arrow-navigable command dropdown; try /help, /health, /clear
#   - type "/model" → inline picker; ↑/↓ to move, Enter to select (Esc cancels)
#   - type "/exit"  → quits; the whole session stays in your scrollback (Claude-Code style)
#   (Git Bash only: if it says "needs an interactive terminal", run `winpty nood`)

# 2. Automated suite
.\.venv\Scripts\python.exe -m pytest -q             # expect 26 passed
.\.venv\Scripts\python.exe -m pytest -m "not live"  # offline, expect 24 passed, 2 deselected

# 3. Quality gates
.\.venv\Scripts\python.exe -m ruff check .
.\.venv\Scripts\python.exe -m black --check .
.\.venv\Scripts\python.exe -m mypy nood/
```

**Pass criteria:** the REPL renders **inline** (history stays above, session remains after exit); a
reply streams; Ctrl-C interrupts it; `/` commands + `/model` picker work; `/exit` quits; 25 tests pass.

---

## Phase 2 — File reading & workspace isolation ✅ (gate green)

**Goal:** the agent can read files and reference them with `@`-mentions; indexing/access respects
`.gitignore` and hard exclusions.

### What was built
| Area | Files |
|---|---|
| Workspace isolation | [nood/memory/workspace.py](nood/memory/workspace.py) — `Workspace`: `is_excluded()` honors `.gitignore` (via `GitIgnoreSpec`) **plus** hard excludes (`.git`, `node_modules`, venvs, caches, …); `list_files()` walks the tree, prunes excluded dirs, returns relative paths (cached). |
| Encoding-aware reader | [nood/ops/fs_read.py](nood/ops/fs_read.py) — `read_file()` detects encoding (UTF-8/UTF-16 via `charset-normalizer`), refuses binaries (NUL without a text BOM), truncates to a byte cap; typed `FileReadError` / `BinaryFileError`. |
| `@`-mention completer | [nood/tui/completion.py](nood/tui/completion.py) — `NoodCompleter`: one completer for both `/commands` (line start) and **`@file`** mentions (anywhere); never lists excluded paths. |
| REPL integration | [nood/tui/app.py](nood/tui/app.py) — `@file` references in a chat message are read and **prepended to the model context** ("attached … N chars"); excluded/unreadable ones are skipped with a note. New `/files [filter]` command. |
| Tests | [tests/test_workspace.py](tests/test_workspace.py), [tests/test_fs_read.py](tests/test_fs_read.py), additions in [tests/test_tui.py](tests/test_tui.py). |

### Gate result (as run by me)
| Check | Result |
|---|---|
| `ruff` / `black` / `mypy --strict` | ✅ clean (20 files) |
| `pytest` | ✅ **38 passed** (36 unit + 2 live) |
| Excluded paths never read/listed | ✅ `test_is_excluded`, `test_list_files_skips_excluded`, `test_mention_excluded_is_skipped` |
| `read_file` UTF-8/UTF-16 + failure paths | ✅ `test_reads_utf8/utf16`, `test_missing_file_raises`, `test_binary_file_raises` |
| `@`-mention reads file into context | ✅ `test_mention_attaches_file_content` |
| Completer lists commands + non-excluded files | ✅ `test_completer_offers_commands_and_files` |
| Deps pinned | ✅ `requirements.txt` (pathspec, charset-normalizer) |

### Design notes
- **Isolation is two-layered:** hard-excluded dir names (always) + `.gitignore` patterns. `is_excluded`
  also rejects anything resolving outside the workspace root.
- **`@`-mentions** are expanded at send time: the file body is prepended to *this turn's* user message
  (and kept in history). Real context-budgeting/trimming of large attachments arrives in Phase 6.
- **Binary detection** keys off NUL bytes *except* when a UTF text BOM is present, so UTF-16 files
  (which contain NULs) are still read correctly.

### ✅ What YOU should test
With Ollama running, in Windows Terminal/PowerShell (or `winpty nood` in Git Bash):

```powershell
nood
#   - type "@" → a file dropdown appears; confirm node_modules/.git/gitignored files are NOT listed
#   - "summarize @README.md"  → see "attached README.md (… chars)", then a grounded answer
#   - "/files"        → lists workspace files (excludes .git/node_modules/.gitignore)
#   - "/files .py"    → filters to Python files
#   - try "@node_modules/<x>"  → shows "(skipped …)" and does NOT attach it

.\.venv\Scripts\python.exe -m pytest -q             # expect 38 passed
```

**Pass criteria:** `@`-mention reads a chosen file into the reply context; the `@`/`/files` listings
never include excluded paths; 38 tests pass; gates clean.

---

## Phase 3 — Reversible edits + file manipulation ✅ (gate green)

**Goal:** mutate files safely and reversibly, with deletion gated behind confirmation.

> **Plan deviation (intentional):** the plan specified a git hidden-branch model for undo. For
> *interactive* single ops that switches your git branch and blocks on a dirty tree (your project
> repo is dirty), so Phase 3 uses **byte-exact in-memory snapshots** instead — same `/undo`
> guarantee, no branch surprises, works in any dir, no new deps. The git hidden-branch model is
> moved to **Phase 5**, where the autonomous agent makes multi-step edits that benefit from it.

### What was built
| Area | Files |
|---|---|
| FS primitives | [nood/ops/fs_write.py](nood/ops/fs_write.py) — `write_file`, `copy_file`, `move_file`, `delete_file(confirm=)`; typed `FileOpError`; deletion **requires** `confirm=True`; directory deletes refused. |
| Reversible editor | [nood/ops/editor.py](nood/ops/editor.py) — `SafeEditor`: snapshots each file's bytes before mutating; `undo()` restores **byte-for-byte** (recreates deleted, removes new); exposes `git_backed`. |
| Commands | [nood/tui/commands.py](nood/tui/commands.py) — `/mv`, `/cp`, `/rm` (asks y/N), `/undo`. |
| REPL | [nood/tui/app.py](nood/tui/app.py) — `editor` property + async `confirm()` (y/N prompt). |
| Tests | [tests/test_fs_write.py](tests/test_fs_write.py), [tests/test_editor.py](tests/test_editor.py), additions in [tests/test_tui.py](tests/test_tui.py). |

### Gate result (as run by me)
| Check | Result |
|---|---|
| `ruff` / `black` / `mypy --strict` | ✅ clean (22 files) |
| `pytest` | ✅ **57 passed** (55 unit + 2 live) |
| Undo restores byte-for-byte | ✅ `test_write_existing_then_undo_restores_bytes`, `test_delete_then_undo_restores`, `test_mv_then_undo` |
| Delete gated by confirmation | ✅ `test_delete_requires_confirmation`, `test_rm_without_confirmation_cancels` |
| Confirmed delete via real run loop | ✅ `test_rm_confirmed_via_run_loop` (pipe sends "y") |

### Design notes
- **Snapshot journal:** every mutating op records the affected files' prior bytes (or "absent");
  `/undo` reverts the whole nood edit session in one step.
- **Confirmation** lives at the command layer (`app.confirm`) *and* is enforced in `delete_file`
  (`confirm=True`), so the dangerous op is double-gated and unit-testable without UI.
- Files only (dirs refused) so undo is always exact; recursive/dir ops can come later.

### ✅ What YOU should test
With Ollama running, in Windows Terminal/PowerShell (or `winpty nood`):

```powershell
nood
#   - "/cp README.md copy.md"     → "copied …"
#   - "/mv copy.md renamed.md"    → "moved …"
#   - "/rm renamed.md"            → asks "delete renamed.md? [y/N]"; press y
#   - "/undo"                     → restores everything you just changed (check the files)
#   - "/undo" again               → "nothing to undo"

.\.venv\Scripts\python.exe -m pytest -q             # expect 57 passed
```

**Pass criteria:** `/mv`,`/cp`,`/rm` work; `/rm` asks before deleting; `/undo` restores byte-for-byte;
57 tests pass; gates clean.

---

## Phase 4 — Retrieval engine (the GraphRAG replacement) ✅ (gate green)

**Goal:** fresh, incremental, hybrid retrieval that returns *minimized* relevant code — replacing
the blueprint's slow, stale LLM-GraphRAG with deterministic tree-sitter + lexical + vector.

### What was built
| Area | Files |
|---|---|
| Symbol extraction | [nood/memory/index/symbols.py](nood/memory/index/symbols.py) — tree-sitter (language-pack) → functions/classes/methods with line ranges, full code, and a **skeleton** (signature, no body). Python/JS/TS/Go/Rust/Java/C/C++/Ruby/C#. |
| Index store | [nood/memory/index/store.py](nood/memory/index/store.py) — SQLite: `symbols` + **FTS5** lexical + embedding blobs + per-file content hash; `replace_file` swaps one file's rows transactionally. |
| Incremental indexer | [nood/memory/indexer.py](nood/memory/indexer.py) — `index_all`/`index_file`; **skips unchanged files by SHA**; embeds `name+skeleton` via `nomic-embed-text` (lexical-only fallback if embedding fails). |
| Hybrid retriever | [nood/memory/retrieve.py](nood/memory/retrieve.py) — lexical ∥ vector(cosine) → **RRF** fusion → top-k seeds → **1-hop structural expansion** (referenced symbols) → skeletonize + **char-budget** truncation. |
| Live re-index | [nood/memory/watch.py](nood/memory/watch.py) — watchdog re-indexes only the changed file on save. |
| REPL | [nood/tui/app.py](nood/tui/app.py) — `/index`, `/search <q>`; chat **auto-retrieves** workspace code once indexed (codebase-aware answers). |
| Tests | [tests/test_symbols.py](tests/test_symbols.py), [tests/test_retrieval.py](tests/test_retrieval.py), + REPL/`fixture_codebase`. |

### Gate result (as run by me)
| Check | Result |
|---|---|
| `ruff` / `black` / `mypy --strict` | ✅ clean (28 files) |
| `pytest` | ✅ **69 passed** (66 unit + 3 live) |
| Class skeleton lists real method names | ✅ `test_class_skeleton_lists_method_signatures` |
| Relevant symbol in top-k | ✅ `test_lexical_search_finds_symbol`, live `test_live_vector_search` |
| Structural expansion pulls referenced def | ✅ `test_structural_expansion_pulls_referenced_def` |
| Incremental: only changed file re-indexed | ✅ `test_incremental_reindex_only_touches_changed_file` |
| Skeleton drops body / budget respected | ✅ `test_skeleton_drops_body_keeps_signature`, `test_context_respects_budget` |
| Excluded paths never indexed | ✅ `test_index_all_skips_excluded` |
| Deps pinned | ✅ tree-sitter, language-pack, watchdog, numpy |

### Design notes
- **No LLM in the index path** — tree-sitter (deterministic) extracts structure; the LLM only embeds
  and answers. Re-indexing one file is O(that file), keyed by content hash → never stale.
- **Vector search** is numpy brute-force cosine over stored float32 embeddings (no native sqlite-vss
  extension → Windows-friendly). Fine for small/medium repos; an ANN index is a later optimization.
- **RRF** fuses lexical + vector ranks; **structural expansion** recovers GraphRAG's value (related
  defs) cheaply and always-fresh; **skeleton + budget** keep the model's context small.
- The language-pack's runtime node API (methods, not the canonical stubs) is handled by treating
  nodes as `Any` in `symbols.py`.
- **Anti-hallucination grounding (added after live testing):** the `qwen2.5-coder:7b` model was
  inventing fake APIs (e.g. `Store.get_conversation`) when summarizing retrieved code. Two fixes:
  (1) the system prompt + retrieval preamble now instruct "answer ONLY from the provided code, cite
  real identifiers, never invent — say so if it's not present"; (2) **class skeletons now list their
  member method signatures**, so a retrieved class grounds the model on real method names instead of
  inviting invention. Verified live: asked to list `IndexStore`'s methods, the model returned the
  exact 12 real methods with zero hallucination.

### ✅ What YOU should test
With Ollama running (needs `nomic-embed-text` — `ollama pull nomic-embed-text` if missing):

```powershell
nood
#   - "/index"                          → "indexed N symbols …"
#   - "/search retrieve"                → ranked symbols (name, file:line) + related
#   - "where is the Ollama client defined?"  → answer cites real files (auto-retrieval kicks in)
#   - edit a .py file in another editor, save, then "/search <new symbol>"  → it's already there

#   - "tell me about the memory system"  → answer cites real classes/methods, not invented ones

.\.venv\Scripts\python.exe -m pytest -q             # expect 69 passed
```

**Pass criteria:** `/index` builds the index; `/search` returns relevant symbols + related defs;
chat becomes codebase-aware after indexing; edits re-index incrementally; answers stay grounded in
real code (no invented APIs); 69 tests pass; gates clean.

---

## Phase 5 — Agent: tool-calling + agent modes ✅ (gate green)

**Goal:** nood actually *acts* — type a request and it reads/searches/edits files itself, gated by
an agent mode. (This is the phase that makes "create a file" work.)

> **Plan deviations (both justified by evidence):**
> 1. **No LangGraph.** A probe showed `qwen2.5-coder` emits tool calls as **JSON-in-content**, not
>    native Ollama `tool_calls` — which LangGraph's `create_react_agent` depends on. A custom
>    structured-output loop is more reliable for this local model and needs no heavy deps.
> 2. **No separate `qwen3:1.7b` router.** The 7B coder is the agent/router (it emits the tool
>    calls), per objection 2.4 ("7B + structured output beats a fragile tiny router"). No new deps.

### What was built
| Area | Files |
|---|---|
| Tools | [nood/agent/tools.py](nood/agent/tools.py) — `list_files`, `read_file`, `search_code` (read-only) + `write_file`, `edit_file`, `delete_file` (mutating, **undoable** via `SafeEditor`, **path-jailed** to the workspace). |
| Modes | [nood/agent/modes.py](nood/agent/modes.py) — `chat` / `plan` (read-only) / `ask` (confirm each edit) / `auto` (auto-apply) / `dnd` (autonomous + retrospective log) with per-mode permission policy. |
| Agent loop | [nood/agent/agent.py](nood/agent/agent.py) — `parse_tool_call` (native `tool_calls` **or** JSON-in-content, code-fence tolerant) → gate by mode → execute → feed result back → loop to a step cap. |
| Client | [nood/llm/ollama_client.py](nood/llm/ollama_client.py) — `chat_once` (non-streaming, tools); scriptable `responses` on the fake for deterministic loop tests. |
| REPL | [nood/tui/app.py](nood/tui/app.py) — non-`chat` modes route through the agent; `/mode` switches; tool actions print live; DND prints a retrospective log. |
| Tests | [tests/test_agent.py](tests/test_agent.py) (+ updated mode test). |

### Gate result (as run by me)
| Check | Result |
|---|---|
| `ruff` / `black` / `mypy --strict` | ✅ clean (32 files) |
| `pytest` | ✅ **82 passed** (78 unit + 4 live) |
| Auto mode creates a file (real model) | ✅ live `test_live_agent_creates_file` + manual demo (made `hello.py`) |
| Plan mode refuses writes | ✅ `test_plan_mode_refuses_write` |
| Ask mode honors decline | ✅ `test_ask_mode_declined_does_not_write` |
| Tool-call parsing (native / JSON / fenced) | ✅ `test_parse_*` |
| Path-jail blocks `../escape` | ✅ `test_path_jail_blocks_escape` |
| Step-limit terminates loops | ✅ `test_max_steps_terminates` |

### Design notes
- **Structured-output tool calling:** the model replies with `{"name","arguments"}`; we parse from
  either native `tool_calls` or the content JSON (fence-tolerant), execute, and append the result as
  a `tool` message — looping until it answers in prose or hits the step cap.
- **Mutations are double-safe:** routed through `SafeEditor` (so `/undo` reverts the agent's whole
  session) and **jailed** to the workspace root (`../` escapes refused).
- **Modes are a permission policy**, not separate code paths: `plan` hides mutating tools entirely;
  `ask` calls the REPL's `confirm()`; `auto` applies; `dnd` applies silently + logs.
- The git hidden-branch model (deferred from Phase 3) can layer under `SafeEditor` later; snapshot
  undo already makes agent edits reversible.
- **Robustness fixes (from live testing on a `requirements.txt` edit task):** the 7B exposed several
  real bugs, now fixed + tested: (1) it would *narrate* "I edited the file" without calling a tool →
  the system prompt now forbids claiming a change without an actual tool call; (2) it copied the `@`
  from a mention into the path arg (`@requirements.txt`) → tool paths are normalized (strip `@`,
  quotes); (3) `@file,` with trailing punctuation wasn't recognized → mentions strip trailing
  punctuation, and `@mentions` now work in agent mode; (4) "delete the **line**" made it call
  `delete_file` (whole file!) → tool descriptions + prompt steer line-removal to `edit_file`;
  (5) a repeat-call guard stops it from burning all steps re-issuing the same failing call.
  **Caveat:** with a *vague* request the 7B may still misidentify the target; an explicit instruction
  ("remove the line containing X") works reliably — verified live.

### ✅ What YOU should test
With Ollama running, in Windows Terminal/PowerShell (or `winpty nood`):

```powershell
nood
/mode auto
create a file hello.py with a function that prints hello world   → it writes the file
/undo                                                            → reverts the agent's change
/mode plan
add error handling to @hello.py                                 → describes a plan, writes nothing
/mode ask
rename greet to main in hello.py                                → asks before each edit

.\.venv\Scripts\python.exe -m pytest -q             # expect 80 passed
```

**Pass criteria:** in `auto`/`ask`/`dnd` the agent reads/edits files to fulfill requests; `plan`
never writes; `/undo` reverts agent edits; path escapes are blocked; 80 tests pass; gates clean.
