# BluePrint: Local Agentic Developer System

I want to build a local agentic system using ollama models (any user preferred model that supports tools, user ram) that supports user to build or code or chat or discover.

## Framework and Orchestration

* **Core Architecture:** Utilize a hybrid approach—**LangGraph** for system operations/routing and **LlamaIndex** strictly for the memory engine.
* **The Supervisor Pattern:** Build a LangGraph state machine with a central 'supervisor' node. This node uses a fast, lightweight Ollama model simply to read the user's prompt and decide which tool or sub-agent to invoke next (e.g., call memory, execute terminal, write code).
* **State Manager & Trimming:** Implement a custom LangGraph reducer that constantly monitors the conversation state dictionary. To ensure standard laptop hardware doesn't hit a RAM bottleneck, this reducer will automatically compress older state messages into a tiny summary block before the next node executes.
* **Dynamic Model Allocation & Residency Optimization:** Optimize hardware limits by establishing a dual-model residency strategy where possible. Keep a tiny, ultra-fast model permanently resident for supervisor routing, while allocating remaining memory to a heavily quantized 7B/8B model (e.g., DeepSeek-Coder, Llama-3) loaded specifically for complex code generation. For highly constrained setups, fallback to a single 4-bit quantized 7B model using modified system prompts to switch modes instantly.
* **Tool Wrapping:** Treat all LlamaIndex memory pipelines and system operation functions as isolated Python tools wrapped with LangChain's `@tool` decorator, allowing the Supervisor to call them seamlessly.

## Memory System

* **Global Profiling:** Creates a global memory map about how the user is using it and understands the user's overall preferences.
* **Workspace Ledger:** Maintain a `noob.md` file in the user's working codebase to store high-level structural overviews, active task history, recent modifications, and previous system operations.
* **GraphRAG Codebase Mapping:** Use **LlamaIndex** to build a `PropertyGraphIndex` (GraphRAG map) of the complete codebase within the workspace itself. When the user asks a question, retrieve the structurally related files and send them directly to the LLM input.
* **Lightweight Semantic Layer:** Implement a lightweight vector database on the current codebase using a **LlamaIndex** node parser and an Ollama embedding model. Use this vector layer for fast semantic chunk retrieval instead of flooding the context window with raw files.
* **Context Conversation Decay:** Implement a background process that periodically compresses and summarizes older conversation turns into a highly condensed working memory block.
* **Local Semantic Caching:** Integrate a local semantic cache (e.g., using a local SQLite instance) to instantly intercept and retrieve identical or highly similar previous codebase queries, skipping the full RAG pipeline to save processing cycles.
* **Hierarchical Workspace Summarization:** Run a lightweight background worker to generate structural Markdown summaries at every directory level. LlamaIndex will parse these folder-level summaries first to rapidly pinpoint target files without wasting context space.

## System Operations

* **Codebase Comprehension:** Understand the user's codebase, regardless of the language, framework, or folder structure.
* **Read Files:** Native file-reading tools optimized to extract text from code documents cleanly.
* **Git-Native Write/Update Operations:** Enable robust version control with automatic rollbacks. Before any file modification is committed, programmatically verify uncommitted changes, check out a hidden local git branch (e.g., `agent/patch-...`), and commit the baseline state. Allow an instant checkout rollback (`git reset --hard`) via an "Undo" button in the UI.
* **Basic File Manipulation:** Copy, paste, delete (with user permission), rename, and manage all standard filesystem operations.
* **Asynchronous Non-Blocking Inline Suggestions:** Implement a separate, parallel local inference engine (such as a lightweight `llama.cpp` instance running a highly optimized 1.5B model) specifically for the IDE autocomplete feature. This ensures typing suggestions remain instant and entirely independent of long-running LangGraph agent cycles or Ollama queues.
* **Controlled Web Access:** Access the internet strictly upon explicit user permission via an interface toggle. All data scraped from external sources must be systematically validated for malicious syntax patterns before processing.
* **Sandboxed Terminal Execution:** Default to the user's native terminal environment only when the internet access toggle is off. If internet access is enabled, route all terminal commands through a custom LangGraph tool that pipes execution into an isolated, network-restricted Docker sandbox container.

## Agent Mode

* **Auto Edit:** Has permission to automatically scan and edit multiple files across the codebase, but must prompt the user for final approval before writing changes to disk.
* **Full Permission ("Do Not Disturb"):** Executes complex engineering tasks autonomously from start to finish without interrupting the user, presenting a detailed retrospective log of all actions taken upon completion.
* **Ask Before Edit:** Describes the exact architectural change and targeted lines of code textually, pausing execution to wait for explicit user permission before touching the file.
* **Plan Mode:** A read-only analytical mode that maps out structural architectural suggestions, step-by-step development plans, or debugging paths without executing file writes.

## Smart Thinking

* **Resource Cost Calculation:** Dynamically calculate the active model's context length and real-time RAM/VRAM load to prioritize fast execution speeds and prevent system crashes.
* **Strategic Context Compactor:** Force all LlamaIndex memory queries to output highly compressed, structurally optimized string summaries before LangGraph passes them back to the main LLM context window.
* **Input Minimization:** Intelligently tokenize and compress raw user input prompts before inference to shorten time-to-first-token processing overhead.
* **VRAM Layer Balancing:** Smartly load and unload layers within Ollama based on real-time hardware telemetry to keep RAM consumption well beneath host ceilings.
* **Diagnostic Telemetry UI:** Show a real-time context limit and VRAM allocation status bar inside the chat interface.
* **Aggressive Quantization Standard:** Enforce strict utilization of 4-bit or 5-bit GGUF configurations along with fine-tuned layer offloading tactics to guarantee smooth compatibility with lower-end consumer computers.

## UI and UX Design

* **Minimalist Developer Layout:** Design the primary interface to look and feel like a modern side-panel extension (inspired by the Claude Code VS Code layout).
* **Control Dashboard:** Include built-in UI components for local model selection (populating available Ollama endpoints), active agent mode selectors, dynamic context length limits, and a combined send/stop execution button.
* **State-Mapped Diagnostic Animations:** Animate thinking status indicators using clear, context-aware phrases mapped directly to the active LangGraph execution node (e.g., displaying `Compacting State...` during a reducer run, `Querying GraphRAG Map...` when LlamaIndex is processing, or `Running Sandbox Build...` during Docker execution).
* **Workspace `@` Mentions:** Support standard autocomplete inside the chat input box, listing all project files dynamically upon typing the `@` symbol.
* **Interception Modals:** A prominent, non-blocking modal window to gather user validation before executing any restricted system tool.

## Security

* **Air-Gapped Privacy:** Enforce total local isolation by default; zero external telemetry or cloud dependencies unless web access is explicitly switched on by the user.
* **Isolate Outbound Runtime:** Mandate strict Docker container sandboxing for any file validation, package installation, or terminal execution triggered while the internet is active.
* **Network-Level Domain Whitelisting:** Configure firewall and routing boundaries within the Docker container network configuration to block all outbound traffic except for explicit developer documentation and package registries (e.g., `*.python.org`, `*.npmjs.org`, `docs.github.com`).
* **Workspace Isolation:** Automatically exclude `node_modules`, `venv` environments, `.git` configurations, and any file match rules declared inside the workspace `.gitignore` from being parsed, indexed, or accessed by the agent.