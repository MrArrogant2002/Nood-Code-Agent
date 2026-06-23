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

## Phase 2 — File reading & workspace isolation ⏳ (not started)

Awaiting your sign-off on Phase 1. Will deliver: `read_file`/`list_files`, `.gitignore`-aware
workspace exclusion, and `@`-mention file picker. Gate: reads files into context; excluded paths
(`node_modules`, `.git`, gitignored) never appear.
