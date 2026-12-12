# HardwareMind — Fresher-Friendly Implementation Plan & File Structure

> **Status:** Phase 0 Deliverable (Planning Only — no application code written yet)  
> **Source Spec:** [HARDWAREMIND_DEVELOPMENT_SPEC.md](./HARDWAREMIND_DEVELOPMENT_SPEC.md)

---

## 1. Project Goal in Plain English

**HardwareMind** is a local AI chatbot built with Python + Streamlit + Ollama that answers questions about a Linux machine's hardware and OS (for example: *"How much RAM do I have?"*, *"What CPU is this?"*, *"Is my SSD NVMe or SATA?"*).

### The #1 Rule (Why This Project Stands Out in Interviews)
The LLM **never** writes or runs Linux shell commands (`bash`, `subprocess` strings, `sudo`, etc.). Instead:
1. The LLM picks one of our **pre-approved Python functions** (like `get_cpu_info` or `get_memory_info`).
2. Our **Tool Registry** checks that the tool name is on an **allow-list** and validates any arguments with Pydantic.
3. Our **Hardware Inspector** runs fixed, read-only Linux commands (`shell=False`, timeout, output size cap) or reads `/proc` & `/sys` files.
4. Every tool returns a clean, standard **JSON envelope** (`status`, `data`, `source`, `observed_at`, `warnings`), using `null` (`None`) for anything unknown.
5. The LLM writes a clear answer **only from that evidence**—no guessing, no hallucinating.

---

## 2. Phase 0 — Environment Findings & Limitations

Checked on this workspace (`D:\Code\system agent`):

| Check | Observed Result | What This Means for Development |
| :--- | :--- | :--- |
| **Operating System** | `Microsoft Windows NT 10.0.26300.0` (Windows 11) | The target app inspects **Linux** (`/proc`, `/sys`, `lscpu`, `lsblk`, `lspci`). On Windows, you can build & run unit tests with mocked fixtures, and use **WSL2 (Ubuntu)** or a real Linux laptop/VM to test real inspection. |
| **Python Version** | `Python 3.14.7` | Newer than `3.11+`. Verify `streamlit`, `ollama`, `pydantic`, and `pytest` install cleanly inside a virtual environment (`.venv`) on Python 3.14 (or use Python 3.11/3.12 in WSL2 if any package lacks 3.14 wheels). |
| **Git** | `git version 2.55.0.windows.3` | Git is installed, but `.git` is **not initialized yet** in `D:\Code\system agent`. Run `git init` before Phase 1. |
| **Ollama CLI & Server** | Binary found at `C:\Users\vigne\AppData\Local\Programs\Ollama\ollama.exe`; `ollama list` failed to connect to `127.0.0.1:11434` inside the sandbox. | Either the Ollama service is not running right now or localhost network access was blocked in the sandbox. Before Phase 4, run `ollama list` in your normal terminal to confirm Ollama is running and check which tool-capable model (e.g., `llama3.1`) is pulled. |
| **Linux CLI Utilities** | `lscpu`, `lsblk`, `lspci` not found on Windows PATH. | Expected on Windows. All unit tests will mock these outputs; real command execution should be tested inside WSL2 Ubuntu and/or a physical Linux laptop. |
| **WSL Status** | `wsl` returned `Wsl/E_ACCESSDENIED` inside the sandbox. | Check `wsl -l -v` directly from your regular Windows terminal to see if Ubuntu is installed. Note per Spec Section 15: WSL2 virtualizes hardware, so final validation must be done on a real Linux laptop (or WSL2 limitations must be clearly documented in `README.md`). |

---

## 3. Fresher-Friendly File & Folder Structure

This layout matches Section 10 of `HARDWAREMIND_DEVELOPMENT_SPEC.md`, keeping each file small (~50–150 lines) with **one clear job** so it is easy to read, test, and explain in an interview.

```text
system agent/                         # Project root (init git here)
├── HARDWAREMIND_DEVELOPMENT_SPEC.md  # Project specification (existing)
├── IMPLEMENTATION_PLAN.md            # This plan (Phase 0 deliverable)
├── app.py                            # [MVP] Streamlit UI entry point (chat + sidebar + overview cards)
├── requirements.txt                  # [MVP] Minimal packages: streamlit, ollama, pydantic, pytest
├── README.md                         # [MVP] Setup guide, architecture diagram, WSL2/Linux limitations, screenshots
├── .env.example                      # [MVP] Sample config (OLLAMA_BASE_URL, OLLAMA_MODEL, timeouts)
├── .gitignore                        # [MVP] Ignore .venv/, __pycache__/, .env, .pytest_cache/
│
├── config/
│   ├── __init__.py                   # [MVP] Package marker
│   └── settings.py                   # [MVP] Loads env vars with safe defaults (URL, model, timeout, max output)
│
├── safety/                           # Security boundary — keeps the LLM away from the shell
│   ├── __init__.py                   # [MVP]
│   ├── command_runner.py             # [MVP] ONLY place allowed to call subprocess.run(..., shell=False)
│   └── tool_registry.py              # [MVP] Allow-list mapping tool names -> Python functions + validation
│
├── hardware/                         # Pure Linux inspection + parsing (no LLM or UI code here)
│   ├── __init__.py                   # [MVP]
│   ├── cpu.py                        # [MVP] get_cpu_info() using lscpu + /proc/cpuinfo fallback
│   ├── memory.py                     # [MVP] get_memory_info() using /proc/meminfo
│   ├── storage.py                    # [MVP] get_storage_info() using lsblk --json + /sys/block + disk_usage
│   ├── gpu.py                        # [MVP] get_gpu_info() using lspci + /sys/class/drm
│   ├── os_info.py                    # [MVP] get_os_info() using /etc/os-release + uname
│   ├── battery.py                    # [MVP] get_battery_info() using /sys/class/power_supply/
│   └── firmware.py                   # [Optional Post-MVP] get_firmware_memory_info() (dmidecode / SMBIOS)
│
├── ai/                               # LLM orchestration — connects user questions to safe tools
│   ├── __init__.py                   # [MVP]
│   ├── schemas.py                    # [MVP] Pydantic models for ToolCall, ToolResult envelope, and statuses
│   ├── prompts.py                    # [MVP] System prompt & evidence-only answer instructions
│   ├── ollama_client.py              # [MVP] Wrapper around local Ollama API + health/model checks
│   └── orchestrator.py               # [MVP] Chat loop: question -> tool selection -> registry -> final answer
│
├── utils/
│   ├── __init__.py                   # [MVP]
│   └── formatting.py                 # [MVP] Helper functions (e.g., bytes -> GiB/GB formatting)
│
└── tests/                            # Automated pytest suite (100% runnable on Windows & Linux via mocks)
    ├── conftest.py                   # [MVP] Shared sample outputs (fake lscpu, meminfo, lsblk, lspci, etc.)
    ├── test_command_runner.py        # [MVP] Timeouts, missing binary, non-zero exit, output size limit, shell=False
    ├── test_cpu.py                   # [MVP] Valid, partial, and fallback CPU parsing
    ├── test_memory.py                # [MVP] /proc/meminfo parsing + available vs free distinction
    ├── test_storage.py               # [MVP] Valid/malformed lsblk JSON + NVMe/SATA evidence rules
    ├── test_gpu.py                   # [MVP] No GPU, single GPU, multi-GPU parsing
    ├── test_os_info.py               # [MVP] /etc/os-release & uname parsing
    ├── test_battery.py               # [MVP] Present battery vs desktop (unavailable)
    ├── test_tool_registry.py         # [MVP] Security tests: unknown tool rejected, bad args rejected
    └── test_orchestrator.py          # [MVP] Mocked LLM round-trip, follow-up context, shell-injection refusal
```

### Why This Structure Works Well for a Fresher
1. **Clear Separation of Concerns:** If Streamlit breaks, `hardware/` still works. If Ollama is offline, `pytest` still tests every parser and security check.
2. **Easy Mental Model (4 Layers):**
   - `app.py` = **Screen** (shows chat & cards)
   - `ai/` = **Brain** (talks to Ollama, picks tools, formats answers)
   - `safety/` = **Guard** (validates tool calls & runs fixed commands safely)
   - `hardware/` = **Sensors** (reads Linux files/commands & normalizes data)
3. **Optional Features Stay Isolated:** `hardware/firmware.py` and extra enhancements are not built until all MVP acceptance tests pass.

---

## 4. Core Data Contracts (Before Writing Code)

### A. Tool Result Envelope (`ai/schemas.py`)
Every `get_*_info()` function returns the exact same shape:
```json
{
  "tool": "get_memory_info",
  "status": "success",
  "data": {
    "total_bytes": 17179869184,
    "available_bytes": 8000000000
  },
  "source": ["/proc/meminfo"],
  "observed_at": "2026-12-12T18:00:00+00:00",
  "warnings": []
}
```
Allowed `status` values: `"success"`, `"partial"`, `"unavailable"`, `"permission_denied"`, `"error"`.

### B. Tool Call Contract
The LLM may only select a registered tool name and arguments (empty `{}` for most MVP tools):
```json
{
  "name": "get_memory_info",
  "arguments": {}
}
```

---

## 5. Step-by-Step Development Plan (Phases 1–7)

Work **one phase at a time**. Never start the next phase until the current phase's tests pass.

### Phase 1 — Project Scaffold & Safe Command Runner
- **Goal:** Set up the repo skeleton, config, and the single safe `subprocess` wrapper.
- **Files to create:**
  - `.gitignore`, `.env.example`, `requirements.txt`
  - `config/__init__.py`, `config/settings.py`
  - `ai/__init__.py`, `ai/schemas.py` (standard `ToolResult`, `ToolCall`, `ToolStatus`)
  - `safety/__init__.py`, `safety/command_runner.py`
  - `tests/conftest.py`, `tests/test_command_runner.py`
- **Key Rules:**
  - `command_runner.py` accepts a fixed command key or fixed `list[str]` template—**never** a raw shell string.
  - Always `shell=False`, explicit `timeout` (e.g., 5s), capture `stdout`/`stderr`, enforce max output bytes, handle `FileNotFoundError`, `TimeoutExpired`, and `PermissionError`.
- **Verify:** `pytest tests/test_command_runner.py` passes.

### Phase 2 — Hardware Inspection Tools (MVP Sensors)
- **Goal:** Build the 6 read-only Linux inspectors + parsers + unit formatting helper.
- **Files to create:**
  - `utils/__init__.py`, `utils/formatting.py`
  - `hardware/__init__.py`, `hardware/cpu.py`, `hardware/memory.py`, `hardware/storage.py`, `hardware/gpu.py`, `hardware/os_info.py`, `hardware/battery.py`
  - `tests/test_cpu.py`, `tests/test_memory.py`, `tests/test_storage.py`, `tests/test_gpu.py`, `tests/test_os_info.py`, `tests/test_battery.py`
- **Fresher Watch-outs (from Spec Section 5):**
  - **CPU:** Don't mix up `logical_cpu_count`, `core_count`, and `sockets`. If physical cores can't be derived reliably, set `core_count: None` and add a warning.
  - **Memory:** Never label `MemAvailable` as `free`. Never guess DIMM slots from `/proc/meminfo`. Define `used_bytes` clearly (e.g., `total_bytes - available_bytes` or documented calculation).
  - **Storage:** Don't assume every disk is an SSD or NVMe/SATA without `/sys/block` or `lsblk` transport evidence; separate physical disk size from mounted filesystem free space.
  - **GPU:** Missing `nvidia-smi` does **not** mean no GPU—use `lspci` / `/sys/class/drm`.
  - **Battery:** Desktops have no battery; return `status="unavailable"` cleanly instead of crashing.
  - **Privacy:** Do not expose serial numbers, UUIDs, or MAC addresses.
- **Verify:** All `hardware/` unit tests pass using mocked command outputs and sample `/proc` & `/sys` fixtures.

### Phase 3 — Tool Registry & Security Boundary
- **Goal:** Create the allow-list gatekeeper between the LLM and `hardware/`.
- **Files to create:**
  - `safety/tool_registry.py`
  - `tests/test_tool_registry.py`
- **What it does:**
  - Registers the 6 MVP tools (`get_cpu_info`, `get_memory_info`, `get_storage_info`, `get_gpu_info`, `get_os_info`, `get_battery_info`) with their JSON schemas/descriptions.
  - Rejects any unknown tool name (`"run_shell"`, `"bash"`, etc.) or unexpected arguments with a controlled error envelope.
- **Verify:** Security tests confirm unknown tools, shell strings (`"lscpu | grep Model"`, `"sudo dmidecode"`), and extra arguments are blocked cleanly.

### Phase 4 — Ollama Integration & Orchestrator (Terminal-Level Flow)
- **Goal:** Connect local Ollama so a question selects a tool, runs it safely, and generates an evidence-based answer.
- **Files to create:**
  - `ai/prompts.py`
  - `ai/ollama_client.py`
  - `ai/orchestrator.py`
  - `tests/test_orchestrator.py`
- **Key Design Decision:**
  - Support native Ollama tool calling if the local model supports it reliably, **plus** a constrained JSON fallback (`{"name": "...", "arguments": {}}`) validated by Pydantic.
  - If the model returns malformed JSON or an unknown tool, retry once or return a safe error—never execute shell text.
  - Pass only the original question, relevant tool output(s), and bounded recent history to generate the final answer.
- **Verify:**
  - Automated tests with mocked Ollama pass (`test_orchestrator.py`: valid tool call, invalid tool call, Ollama down, model missing, follow-up context).
  - Manual test with real local Ollama in terminal.

### Phase 5 — Streamlit Chat UI
- **Goal:** Build a clean, responsive local web interface.
- **Files to create:**
  - `app.py`
- **UI Features (Spec Section 9):**
  - Main area: Title (*HardwareMind*), subtitle (*"Your local AI hardware assistant"*), chat history, chat input, **Sources / Inspected Data** expander under answers, and **Clear chat** button.
  - Sidebar: Ollama connection status, active model name, tool availability status, local-inference privacy note, and **Inspect hardware** button.
  - Hardware Overview: 4 clean summary cards (CPU, Memory, Storage, GPU) populated directly from the inspection tools (never hard-coded; unknown fields labeled `"Unavailable"`).
  - Graceful error banners when Ollama is stopped or the configured model isn't pulled yet.
- **Verify:** `streamlit run app.py` starts cleanly and renders all UI states without crashing.

### Phase 6 — Context, Accuracy & Hardening
- **Goal:** Polish follow-up conversations, dynamic refresh, and safety edge cases.
- **Tasks:**
  - Keep chat history in `st.session_state` with a bounded window (e.g., last N turns) so context doesn't grow unbounded.
  - Separate cached stable facts (CPU model, OS) from dynamic facts (available RAM, free disk space, battery %) so dynamic questions always trigger fresh inspection.
  - Add regression tests for prompt injection / shell command requests (e.g., *"run `rm -rf`"* or *"change my BIOS fan curve"* -> polite refusal).
- **Verify:** Full `pytest` suite passes + manual interview demo walkthrough works end-to-end.

### Phase 7 — Documentation, Real Linux Validation & Release
- **Goal:** Make the repository GitHub-ready and interview-ready.
- **Tasks:**
  - Write `README.md` (project overview, architecture diagram, setup steps, `.env` configuration, supported OS, WSL2 vs real Linux limitations, interview Q&A notes, and real run screenshots).
  - Test on a Linux environment (WSL2 Ubuntu + real Linux laptop if available).
  - Re-run the full `pytest` suite and commit cleanly to Git.
- *(Only after Phase 7 / MVP acceptance passes: optionally add `hardware/firmware.py` for SMBIOS/DIMM info.)*

---

## 6. Testing Strategy Summary

| Test Layer | How It Runs | What It Proves |
| :--- | :--- | :--- |
| **Unit Tests** (`tests/test_*.py`) | `pytest` (offline, mocked outputs & sample files) | Parsers handle real, incomplete, malformed, and missing outputs without crashing. |
| **Security Tests** (`test_command_runner.py`, `test_tool_registry.py`) | `pytest` | No `shell=True`, unknown tools rejected, extra args rejected, `sudo`/pipes/redirects never run. |
| **Orchestrator Integration** (`test_orchestrator.py`) | `pytest` (mocked Ollama client) | Tool-call round trip, Ollama offline/missing model handling, follow-up context, dynamic refresh. |
| **Manual E2E Check** | `streamlit run app.py` on Linux / WSL2 + local Ollama | Live interview demo script (CPU, RAM, GPU follow-up, unavailable data honesty, refusal test). |

---

## 7. Open Questions / Clarifications Before Starting Phase 1

1. **Workspace Location:** Should we initialize Git and create all project folders directly inside `D:\Code\system agent\` alongside `HARDWAREMIND_DEVELOPMENT_SPEC.md`, or inside a `hardwaremind-ai/` subfolder?
2. **Local Ollama Model:** Which Ollama model do you currently have installed (or plan to pull, e.g., `llama3.1:8b` or `qwen2.5:7b`)?
3. **Linux Test Environment:** Do you have WSL2 Ubuntu working from your regular terminal, or a Linux laptop/VM we will test Phases 2–7 on?

---
*Ready for your review. Once you confirm the questions above (or approve the plan), we will start **Phase 1 — Project Scaffold & Safe Command Runner**.*
