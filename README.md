# HardwareMind

**Your local AI hardware assistant** — a read-only Linux hardware and OS Q&A chatbot built with Python, Streamlit, Pydantic, and local Ollama inference.

---

## Overview

HardwareMind answers natural-language questions about the Linux machine it runs on (CPU, RAM, storage, GPU, OS, and battery) without inventing specifications or executing arbitrary shell commands.

### Core Safety & Architecture Rule

The LLM **never** receives shell access. Every question follows a strict, allow-listed pipeline:

```text
User Question
   │
   ▼
Streamlit Chat UI (app.py)
   │
   ▼
HardwareOrchestrator (ai/orchestrator.py)
   │   ├── Bounded history + evidence-only prompts (ai/prompts.py)
   │   └── Local Ollama inference (ai/ollama_client.py)
   ▼
Tool Selection (native tool calls or constrained JSON fallback)
   │
   ▼
Allow-listed Tool Registry (safety/tool_registry.py)
   │   ├── Rejects unknown tools, shell strings, and unexpected arguments
   │   └── Dispatches only to fixed read-only inspectors (hardware/*)
   ▼
Safe Command Runner (safety/command_runner.py: shell=False, timeout, byte cap)
   │   └── Fixed templates + /proc, /sys, /etc readers
   ▼
Normalized ToolResult Envelope (ai/schemas.py)
   │
   ▼
Evidence-Based Answer + "Sources / inspected data" Expander
```

---

## Registered Inspection Tools (MVP)

All 6 registered tools take empty arguments (`{}`) and return a normalized `ToolResult` envelope (`tool`, `status`, `data`, `source`, `observed_at`, `warnings`):

| Tool Name | Primary Sources | Dynamic? | Key Notes |
| :--- | :--- | :--- | :--- |
| `get_cpu_info` | `lscpu`, `/proc/cpuinfo` fallback | No | Separates logical CPUs, physical cores (`null` if indeterminate), threads, sockets, and labeled frequencies. |
| `get_memory_info` | `/proc/meminfo`, `free -b` fallback | Yes | Distinguishes `available_bytes` from `free_bytes`, documents `used_calculation`, sets `dimm_slots: null`. |
| `get_storage_info` | `lsblk --json --bytes`, `/sys/block`, `shutil.disk_usage` | Yes | Separates physical disk capacity from mounted filesystem free space; reports `transport` only with evidence. |
| `get_gpu_info` | `lspci -nnk`, `/sys/class/drm/card*` | No | Supports multi-GPU and headless/no-GPU machines; does not rely on `nvidia-smi`. |
| `get_os_info` | `/etc/os-release`, `uname -s -r -m` | No | Reports distribution, version, pretty name, kernel release, and architecture. |
| `get_battery_info` | `/sys/class/power_supply/` | Yes | Filters out AC mains adapters; returns `unavailable` cleanly on desktops and VMs. |

Allowed `status` values: `"success"`, `"partial"`, `"unavailable"`, `"permission_denied"`, `"error"`. Unknown values are kept as `null` (`None`) rather than guessed.

---

## Repository Structure

```text
.
├── app.py                            # Streamlit UI (chat, sidebar status, 2x2 overview cards, sources expander)
├── requirements.txt                  # streamlit, ollama, pydantic, python-dotenv, pytest
├── .env.example                      # Non-secret default configuration
├── config/settings.py                # Pydantic Settings loaded from environment variables
├── ai/
│   ├── schemas.py                    # ToolCall and ToolResult Pydantic contracts
│   ├── prompts.py                    # Evidence-only system, JSON selection, and answer prompts
│   ├── ollama_client.py              # Local Ollama health/model checks and chat wrapper
│   └── orchestrator.py               # Tool selection, JSON fallback, caching/refresh, and caps
├── safety/
│   ├── command_runner.py             # Single subprocess.run(..., shell=False) wrapper with fixed templates
│   └── tool_registry.py              # Immutable allow-list and argument validation
├── hardware/                         # Pure Linux inspection & parsing modules
│   ├── cpu.py
│   ├── memory.py
│   ├── storage.py
│   ├── gpu.py
│   ├── os_info.py
│   └── battery.py
├── utils/formatting.py               # IEC binary byte formatting (GiB, MiB, etc.)
└── tests/                            # Automated unit, security, orchestrator, and UI tests
```

---

## Setup & Running Locally (Ubuntu / WSL2 Ubuntu)

### 1. Prerequisites
- Python **3.11+**
- Local **Ollama** (`ollama serve`) with a model pulled (for example `ollama pull llama3.1`)
- Standard Linux inspection utilities (`util-linux` for `lscpu`/`lsblk`, `pciutils` for `lspci` on Ubuntu)

### 2. Install Dependencies
```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

### 3. Configure Environment
Copy `.env.example` to `.env` and adjust `OLLAMA_MODEL` to match a model installed in your local Ollama (`ollama list`):
```bash
cp .env.example .env
```

Default settings in `.env.example`:
- `OLLAMA_BASE_URL=http://localhost:11434`
- `OLLAMA_MODEL=llama3.1`
- `COMMAND_TIMEOUT_SECONDS=5`
- `MAX_COMMAND_OUTPUT_BYTES=65536`
- `DEBUG_LOGGING=false`

*(Note: If running Streamlit inside WSL2 while Ollama runs on the Windows host, ensure `OLLAMA_BASE_URL` points to an address reachable from WSL2.)*

### 4. Start the App
```bash
streamlit run app.py
```

---

## Running Tests

Run the full automated test suite (uses mocked command outputs, temporary sysfs/procfs fixtures, mocked Ollama, and Streamlit `AppTest`):

```bash
python -m unittest discover -s tests -v
```

Or with `pytest` installed:

```bash
pytest -v
```

---

## Privacy & Security Guarantees

- **100% Local Inference:** Connects only to the configured local Ollama endpoint (`OLLAMA_BASE_URL`). No remote LLM APIs or telemetry are used.
- **No Arbitrary Shell Execution:** Only `safety/command_runner.py` calls `subprocess.run`, strictly with `shell=False`, fixed immutable command tuples (`ALLOWED_COMMANDS`), timeouts, and UTF-8 output byte limits.
- **Allow-list Validation:** `safety/tool_registry.py` validates every tool name and enforces `EmptyToolArgs` (`extra="forbid"`). Unknown tools, shell pipes, redirects, and `sudo` requests are rejected without execution.
- **No Privilege Escalation & Identifier Minimization:** Never invokes `sudo`, prompts for passwords, or returns disk serial numbers/UUIDs in normal outputs.

---

## Supported Environments & Known Limitations

- **Supported Target OS:** Linux (validated via unit tests and a live run inside Ubuntu in VMware Workstation; designed for Ubuntu / standard Linux `/proc`, `/sys`, `lscpu`, `lsblk`, `lspci`).
- **VM / WSL2 Virtualization Limitations:** Running inside a VM (VMware/VirtualBox) or WSL2 virtualizes parts of the hardware—for example, the GPU may appear as `VMware SVGA II Adapter` (`vmwgfx`), virtual disks may omit NVMe/SATA transport details, and `/sys/class/power_supply` may not expose a physical battery. Treat VM/WSL2 hardware details as guest-visible hardware unless validated on a native Linux laptop.
- **Windows Native Host:** Running `app.py` directly on Windows will render the UI and chat safely, but Linux inspection tools and `/proc`/`/sys` paths will report `unavailable` as designed.
- **SMBIOS / DIMM Upgrade Capacity:** Physical RAM slot counts (`dmidecode`) are deferred post-MVP; `/proc/meminfo` cannot determine upgrade compatibility.

---

## Screenshots

Live run on **Ubuntu** (VMware Workstation) connected to local **Ollama (`llama3.1`)**, showing populated **Hardware Overview** cards, tool statuses, accurate RAM breakdown (`Available` vs `Free` vs `Used`), and honest reporting that physical DIMM slots are unavailable from `/proc/meminfo`:

![HardwareMind running on Ubuntu with local Ollama](docs/screenshots/hardwaremind-ubuntu-demo.png)
