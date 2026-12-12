# HardwareMind --- AI Engineering Project Development Specification

**Project type:** Local AI-powered Linux hardware Q&A assistant\
**Primary user:** Individual Linux laptop user\
**Development approach:** Antigravity CLI (`agy`) with incremental,
reviewable implementation\
**Target:** A reliable MVP suitable for an AI Engineering interview

------------------------------------------------------------------------

## 1. Project Summary

Build **HardwareMind**, a local chatbot that answers natural-language
questions about the hardware and operating system of the Linux machine
on which it runs.

Examples: - How much RAM is installed? - What CPU do I have, and how
many cores and threads? - Is my SSD NVMe or SATA? - Which GPU is
installed? - How much disk space is available? - What Linux distribution
and kernel am I running? - What is my battery charge level? - Can I
upgrade my RAM?

The application must inspect the machine through explicitly implemented,
read-only Python tools. The LLM interprets the question, chooses from a
fixed tool registry, receives structured results, and explains those
results. It must never invent specifications or execute arbitrary shell
commands.

### Primary engineering objective

Demonstrate safe and reliable **LLM tool use**: 1. Understand the user's
question. 2. Select the smallest relevant inspection tool or tools. 3.
Validate the requested tool against an allow-list. 4. Execute a fixed,
read-only inspection implementation. 5. Normalize the result into
structured data. 6. Give the LLM only the collected evidence needed to
answer. 7. State uncertainty or unavailable information clearly.

This is not a general-purpose Linux command executor or a system
administration agent.

------------------------------------------------------------------------

## 2. Scope and Deliverables

### MVP --- required

-   Streamlit chat interface.
-   Local Ollama integration.
-   CPU, memory, storage, GPU and OS inspection.
-   Battery inspection where the machine exposes battery data.
-   Fixed tool registry and strict tool dispatch.
-   Structured JSON-compatible tool results.
-   Follow-up question support through conversation history.
-   Clear handling of missing commands, permission errors and
    unsupported hardware.
-   No arbitrary shell execution.
-   Unit tests for inspection and tool-dispatch logic.
-   README with setup, architecture, limitations and screenshots.

### Optional enhancements --- only after MVP is stable

-   Motherboard and DIMM slot information using SMBIOS data.
-   Storage transport classification (NVMe/SATA) with evidence.
-   Hardware report export.
-   CPU and memory utilization.
-   Temperature monitoring.
-   Cross-platform adapters for Windows and macOS.

Do not implement optional features before the MVP passes its acceptance
tests.

### Explicit non-goals

-   Changing BIOS/UEFI settings.
-   Installing drivers or packages automatically.
-   Overclocking or changing power settings.
-   Running arbitrary user- or model-generated commands.
-   Automatically invoking `sudo`.
-   Guaranteeing upgrade compatibility from incomplete SMBIOS data.
-   Sending hardware inventory to a remote API.

------------------------------------------------------------------------

## 3. Technology Choices

  -----------------------------------------------------------------------
  Layer                   Technology              Responsibility
  ----------------------- ----------------------- -----------------------
  Language                Python 3.11+            Application logic

  UI                      Streamlit               Chat and hardware
                                                  summary

  Local model runtime     Ollama                  Local LLM inference

  Model                   Llama 3.1 (or another   Intent interpretation
                          locally available       and response generation
                          tool-capable model)     

  System inspection       Linux utilities and     Hardware evidence
                          `/proc`, `/sys`         

  Validation              Pydantic or typed       Validate tool inputs
                          Python structures       and outputs

  Tests                   pytest                  Automated tests

  Version control         Git                     Source control
  -----------------------------------------------------------------------

Use a model available in the user's Ollama installation. Do not assume a
particular model tag is installed; document how to configure the model
name. Verify the chosen model's tool-calling support before depending on
native tool calls. If native tool calling is unavailable or unreliable,
use a constrained structured-JSON tool-selection step with schema
validation and deterministic dispatch.

### Suggested dependencies

Keep dependencies minimal. Candidate packages: - `streamlit` -
`ollama` - `pydantic` - `pytest` - `psutil` (optional, for
cross-checking resource metrics)

Prefer Python standard-library parsing and Linux system files where
practical. Do not add a dependency without a clear need.

------------------------------------------------------------------------

## 4. Architecture

``` text
User
 |
 v
Streamlit Chat UI
 |
 v
Conversation / Orchestration Layer
 |
 v
Local Ollama LLM ---- System instructions + tool schemas
 |
 v
Tool selection (tool name + validated arguments)
 |
 v
Allow-listed Tool Registry
 |
 +--> CPU inspector
 +--> Memory inspector
 +--> Storage inspector
 +--> GPU inspector
 +--> OS inspector
 +--> Battery inspector
 +--> Optional SMBIOS inspector
 |
 v
Fixed command runner / sysfs / procfs readers
 |
 v
Parser + normalizer
 |
 v
Structured tool result (JSON-compatible)
 |
 v
LLM evidence-based answer
 |
 v
Streamlit response
```

### Core design rule

The LLM may select a registered tool. It may not provide a shell
command, executable path, pipeline, script, or arbitrary arguments to a
shell.

Tool calls should look conceptually like:

``` json
{
  "name": "get_memory_info",
  "arguments": {}
}
```

The application validates the tool name and arguments, then invokes the
Python function already registered under that name.

### Suggested tool result envelope

Every tool should return a consistent structure:

``` json
{
  "tool": "get_memory_info",
  "status": "success",
  "data": {
    "total_bytes": 17179869184,
    "available_bytes": 8000000000
  },
  "source": ["/proc/meminfo"],
  "observed_at": "ISO-8601 timestamp",
  "warnings": []
}
```

Use `status` values such as: - `success` - `partial` - `unavailable` -
`permission_denied` - `error`

Use `null` for unknown values. Never replace unknown values with
fabricated defaults.

------------------------------------------------------------------------

## 5. Tool Specifications

Implement each tool as a Python function with a documented return
schema. Keep inspection, parsing and presentation separate.

### 5.1 CPU --- `get_cpu_info()`

Potential evidence: - `lscpu` output. - `/proc/cpuinfo` as a fallback.

Return fields where available: - vendor - model_name - architecture -
logical_cpu_count - core_count (only if reliably derivable) -
thread_count - sockets - maximum/current frequency (label the source and
meaning) - virtualization information, if available

Do not confuse logical CPUs, physical cores and sockets. If physical
core count cannot be determined reliably, return `null` and explain why.

### 5.2 Memory --- `get_memory_info()`

Potential evidence: - `/proc/meminfo` (primary). - `free -b` (optional
cross-check). - `dmidecode` only for optional physical DIMM information.

Return: - total_bytes - available_bytes - free_bytes - used_bytes
(define calculation clearly) - swap_total_bytes - swap_free_bytes -
source - optional DIMM/slot details as a separate field with a
permission warning

Do not describe currently available memory as free memory. Do not infer
physical slot count from `/proc/meminfo`.

### 5.3 Storage --- `get_storage_info()`

Potential evidence: - `lsblk` with explicit, fixed arguments and JSON
output. - `/sys/block` and `/sys/class/block` for transport details. -
`df` or `shutil.disk_usage` for mounted filesystem usage.

Return: - device_name - device_type - size_bytes - model (if
available) - rotational (if available) - transport (only if supported by
evidence) - mountpoints - filesystem usage as a separate concept from
physical disk capacity

Do not assume every `disk` reported by `lsblk` is an SSD. Do not label a
drive NVMe or SATA without evidence. Distinguish disk capacity from free
space on a mounted filesystem.

### 5.4 GPU --- `get_gpu_info()`

Potential evidence: - `lspci` with fixed arguments. - `/sys/class/drm`
where available. - Vendor-specific utilities only as optional
enhancements.

Return: - vendor - model - PCI identifier (if available) - driver (if
discoverable) - integrated/discrete classification only when supported
by evidence

A missing `nvidia-smi` does not mean there is no GPU. Report unavailable
details instead of guessing.

### 5.5 Operating system --- `get_os_info()`

Potential evidence: - `/etc/os-release` - `uname` using fixed arguments.

Return: - distribution - version - pretty_name - kernel_release -
machine_architecture

### 5.6 Battery --- `get_battery_info()`

Potential evidence: - `/sys/class/power_supply/`

Return: - present - status - capacity_percent - energy/charge values
when available

Desktop machines may not expose a battery. Return `unavailable` with a
useful explanation.

### 5.7 Optional motherboard / memory slots --- `get_firmware_memory_info()`

Potential evidence: - `dmidecode` or `dmidecode --type memory` with
fixed arguments. - SMBIOS data when accessible.

This may require elevated permissions. The app must not invoke sudo or
prompt for a password. If permission is denied, report that physical
DIMM details are unavailable. Never claim a maximum supported RAM
capacity unless it is established by reliable machine documentation or
another trustworthy source. SMBIOS values can be missing or inaccurate.

------------------------------------------------------------------------

## 6. Safe Command Execution Policy

Create one command-runner module. Do not scatter `subprocess` calls
throughout the project.

### Mandatory rules

1.  Use `subprocess.run()` with an argument list, never a shell command
    string.
2.  Set `shell=False` explicitly.
3.  Use a timeout for every external command.
4.  Capture stdout and stderr.
5.  Check return codes.
6.  Handle `FileNotFoundError`, `TimeoutExpired`, permission errors and
    malformed output.
7.  Do not accept executable paths or command arguments from the LLM.
8.  Define fixed command templates in code.
9.  Do not run `sudo`, package managers, scripts, pipes, redirects or
    write operations.
10. Apply output-size limits before parsing or sending data to the
    model.

Example pattern (adapt and test; do not expose a generic command runner
to the model):

``` python
subprocess.run(
    ["lscpu"],
    shell=False,
    capture_output=True,
    text=True,
    timeout=5,
    check=False,
)
```

The model should call `get_cpu_info`, not `run_command("lscpu")`.

### Permissions

-   Run ordinary inspection without elevated privileges.
-   Never request or store a sudo password.
-   If a tool cannot read a source, return `permission_denied` or
    `partial`.
-   Explain which optional information is missing and why.
-   Do not silently retry with elevated privileges.

### Privacy

-   Ollama should use a local endpoint.
-   Do not add telemetry, analytics or remote LLM APIs.
-   Do not log full hardware inventory by default.
-   Do not expose serial numbers, UUIDs, MAC addresses or other unique
    identifiers in the normal user-facing answer.
-   Document that the app is local-first and identify any network
    behavior of dependencies accurately.

------------------------------------------------------------------------

## 7. LLM Orchestration and Prompt Rules

Create a dedicated orchestration module.

### System prompt requirements

The assistant must: - Answer hardware questions only from tool evidence
or explicitly stated conversation evidence. - Select only tools from the
supplied registry. - Never create or execute shell commands. - Never
invent missing values. - Distinguish measured, reported, estimated and
unavailable information. - Include units. - Explain relevant
limitations. - Re-inspect dynamic values such as current memory
availability when needed. - Use prior results for stable facts only when
appropriate. - Ask a concise clarification if a question is ambiguous. -
Refuse requests to change system settings or execute commands.

### Tool selection

Use native Ollama tool calling if the selected model supports it
reliably. Validate every returned tool name and arguments before
execution.

If the model returns malformed JSON, an unknown tool, unexpected
arguments or no valid tool call: - Do not execute anything. - Return a
controlled error or ask the model to retry once using the declared
schema. - Do not fall back to shell execution.

### Answer generation

After tool execution, pass the model: - The original user question. -
The relevant tool result(s). - Any relevant conversation context. - A
strict instruction to answer only from those results.

The UI should optionally expose a "Sources / inspected data" expander so
users can see which tool and source files supported an answer.

------------------------------------------------------------------------

## 8. Follow-up Conversation Handling

Use Streamlit session state for chat history.

Example: 1. User: "How much RAM do I have?" 2. Assistant: "The system
reports 16 GiB of total memory." 3. User: "What about my processor?" 4.
Assistant selects `get_cpu_info`. 5. User: "Is it good for machine
learning?" 6. Assistant identifies that "it" refers to the CPU, but
should explain that a meaningful recommendation may also require GPU,
RAM and workload details.

Store conversation messages in session state. Keep tool outputs in a
separate structured state object. Avoid sending an unlimited
conversation history to the LLM; trim or summarize when needed.

Dynamic facts (available RAM, battery level, disk free space) should be
refreshed when the user asks for current values. Stable facts (CPU
model) may be reused during the session with their observation
timestamp.

------------------------------------------------------------------------

## 9. User Interface Requirements

Build a simple, polished Streamlit interface.

### Main view

-   Title: HardwareMind
-   Subtitle: "Your local AI hardware assistant"
-   Chat input and message history
-   Assistant responses with readable formatting
-   Optional source/evidence expander
-   Clear chat button

### Sidebar

-   Ollama connection status
-   Configured model name
-   Tool availability status
-   Privacy note: local inference
-   Optional "Inspect hardware" button

### Hardware overview

Show cards for CPU, memory, storage and GPU. Populate them from
inspection tools; do not hard-code sample specifications. Clearly label
unavailable fields.

### UI states

Handle: - Ollama not running. - Model not installed. - Tool inspection
in progress. - No relevant hardware evidence. - Tool error or permission
denial.

Keep the UI usable on a laptop display. Do not overbuild visualizations
for the MVP.

------------------------------------------------------------------------

## 10. Recommended Repository Structure

``` text
hardwaremind-ai/
├── app.py
├── requirements.txt
├── README.md
├── .env.example
├── .gitignore
├── config/
│   └── settings.py
├── ai/
│   ├── __init__.py
│   ├── ollama_client.py
│   ├── orchestrator.py
│   ├── prompts.py
│   └── schemas.py
├── hardware/
│   ├── __init__.py
│   ├── cpu.py
│   ├── memory.py
│   ├── storage.py
│   ├── gpu.py
│   ├── os_info.py
│   ├── battery.py
│   └── firmware.py
├── safety/
│   ├── __init__.py
│   ├── command_runner.py
│   └── tool_registry.py
├── utils/
│   ├── __init__.py
│   └── formatting.py
└── tests/
    ├── conftest.py
    ├── test_command_runner.py
    ├── test_cpu.py
    ├── test_memory.py
    ├── test_storage.py
    ├── test_tool_registry.py
    └── test_orchestrator.py
```

Keep modules small. Add files only when they have a clear
responsibility.

------------------------------------------------------------------------

## 11. Configuration

Use environment variables or a small settings module for: - Ollama base
URL (default local endpoint). - Model name. - Command timeout. - Maximum
captured output size. - Debug logging flag.

Provide `.env.example` with non-secret defaults. Do not commit `.env`,
credentials or machine-specific output.

If `python-dotenv` is used, include it explicitly in dependencies.
Otherwise use standard environment variables.

------------------------------------------------------------------------

## 12. Test Plan and Acceptance Criteria

### Unit tests

Use mocked command output. Tests must not depend on the developer's
actual laptop hardware.

Test at least: - CPU parser with valid and incomplete `lscpu` output. -
Memory parser with realistic `/proc/meminfo` samples. - Storage parser
with valid and malformed `lsblk` JSON. - GPU parser with no GPU output
and multiple devices. - Missing executable handling. - Command timeout
handling. - Non-zero exit code handling. - Permission-denied handling. -
Unknown tool rejection. - Unexpected tool arguments rejection. -
Null/unavailable values preserved correctly.

### Integration tests

-   Ollama unavailable.
-   Model unavailable.
-   Successful tool-call round trip.
-   Invalid model tool call.
-   Follow-up question uses context.
-   Current/dynamic information is refreshed.

Mock the LLM in automated tests where possible. Keep a separate optional
manual integration test for a real local Ollama model.

### Security acceptance tests

-   An LLM response containing `rm`, `sudo`, a pipe, redirect or
    arbitrary shell command must never execute.
-   An unknown tool name must be rejected.
-   A tool cannot supply an executable path.
-   No function accepts arbitrary shell text.
-   No automatic privilege escalation occurs.

### MVP is complete only when

1.  The app starts with the documented command.
2.  It connects to a local Ollama model or shows a clear actionable
    error.
3.  It answers CPU, RAM, storage, GPU and OS questions using actual
    inspection results.
4.  It handles missing tools and permission limitations without
    crashing.
5.  It supports at least one contextual follow-up.
6.  It never executes arbitrary LLM-generated shell commands.
7.  Unit tests pass.
8.  README setup steps are reproducible on a supported Linux
    environment.

------------------------------------------------------------------------

## 13. Development Phases

Work incrementally. Do not generate the whole repository in one large
step.

### Phase 0 --- Inspect environment and plan

-   Confirm operating system and Python version.
-   Check whether Ollama is installed and running.
-   Check whether the selected model is installed and supports tool
    calling.
-   Check availability of `lscpu`, `lsblk` and `lspci`.
-   Create an implementation plan and list environment limitations.
-   Do not write application code until the plan is reviewed.

Deliverable: `IMPLEMENTATION_PLAN.md`.

### Phase 1 --- Project scaffold and safe command runner

-   Create the folder structure.
-   Add settings and dependency files.
-   Implement fixed command execution with timeouts and robust errors.
-   Add tests for the command runner.
-   Verify that no shell execution is possible.

Deliverable: tested project skeleton.

### Phase 2 --- Hardware inspection tools

Implement CPU, memory, storage, GPU, OS and battery inspectors. Add
parsers and normalized result envelopes. Use fixtures/mocks for tests.

Deliverable: working hardware functions and tests.

### Phase 3 --- Tool registry and schemas

-   Define tool names and JSON schemas.
-   Validate tool arguments.
-   Dispatch only to registered Python functions.
-   Reject unknown tools and unexpected arguments.
-   Add security tests.

Deliverable: deterministic and safe tool execution layer.

### Phase 4 --- Ollama integration

-   Implement local Ollama client.
-   Add configurable model name.
-   Implement model tool calling or constrained JSON tool selection.
-   Validate every tool call.
-   Feed tool evidence back to the model for final answer generation.
-   Handle connection and model errors.

Deliverable: working terminal-level question → tool → evidence → answer
flow.

### Phase 5 --- Streamlit interface

-   Add chat UI and sidebar.
-   Add hardware summary.
-   Show loading and error states.
-   Add evidence/source expander.
-   Keep chat history in session state.

Deliverable: usable local web UI.

### Phase 6 --- Context, accuracy and hardening

-   Add follow-up support.
-   Refresh dynamic measurements.
-   Ensure unknown facts remain unknown.
-   Limit output size and conversation context.
-   Add safety regression tests.

Deliverable: robust MVP.

### Phase 7 --- Documentation and release

-   Write setup instructions.
-   Document architecture and tool contracts.
-   Add screenshots from a real run.
-   Document supported OS and known limitations.
-   Run the full test suite.
-   Create a clean Git commit.

Deliverable: GitHub-ready project.

------------------------------------------------------------------------

## 14. Antigravity CLI Workflow

Use the Antigravity CLI from the root of the repository. Review every
plan and diff; do not grant blanket permission to run arbitrary
commands.

Typical workflow:

``` bash
mkdir hardwaremind-ai
cd hardwaremind-ai
git init
agy
```

Inside the CLI: - Use `/plan` to ask for an implementation plan. - Use
`/grill-me` if requirements need clarification. - Use `/goal` only for a
clearly bounded phase with explicit acceptance criteria. - Review edits
and command execution details before approving. - Use `/diff` or the CLI
artifact/diff review features to inspect changes. - Use `/tasks` to
inspect running tasks if needed.

Do not use `--dangerously-skip-permissions`. Keep workspace trust and
command permissions enabled.

### First prompt to Antigravity CLI

Paste this as the first task:

> Read `HARDWAREMIND_DEVELOPMENT_SPEC.md` completely. Do not implement
> the application yet. Inspect the current operating system, Python
> version, installed Ollama status, available model names, and
> availability of the Linux utilities required by the specification. Do
> not run privileged commands and do not install anything. Then create
> `IMPLEMENTATION_PLAN.md` containing the proposed architecture,
> environment findings, risks, phase breakdown, test strategy and any
> requirements that need clarification. Follow the specification's
> security constraints. Ask me to review the plan before creating
> application code.

### Prompt template for each implementation phase

> Implement Phase \[N\] only from `HARDWAREMIND_DEVELOPMENT_SPEC.md`.
> First summarize the files you intend to create or modify. Follow all
> safety constraints. Do not implement later phases. Add or update tests
> for this phase, run the relevant tests, inspect the results, and
> report changed files, commands run, test results, known limitations
> and the next recommended phase. Do not use arbitrary shell execution,
> sudo, or permission-bypass flags.

------------------------------------------------------------------------

## 15. Windows 11 and Linux Development Note

The assignment specifically asks for an assistant running on a Linux
laptop. The developer's primary machine may be Windows 11, so
distinguish development convenience from hardware validation.

Recommended approach: 1. Use WSL2 with Ubuntu for Linux-oriented
development and initial tests, or use a native Linux machine/VM. 2. Do
not assume WSL2 exposes the host's physical motherboard, DIMM slots, PCI
devices, battery or storage topology accurately. 3. Validate
hardware-specific features on a physical Linux laptop before claiming
they work. 4. Clearly document any WSL2 limitations in the README. 5.
Keep Linux-specific inspection code behind a platform boundary so future
Windows/macOS adapters can be added without changing the UI or
orchestration layer.

If the target demonstration machine is Windows-only, do not present WSL2
virtual hardware data as the physical laptop's complete hardware
inventory.

------------------------------------------------------------------------

## 16. Interview Demonstration Script

Prepare a short demonstration:

1.  Start the app and show that Ollama is local.
2.  Ask: "What CPU does this machine have?"
3.  Show the selected `get_cpu_info` tool and its evidence.
4.  Ask: "How much RAM is installed and available?"
5.  Show the structured memory result.
6.  Ask: "What about my GPU?" to demonstrate follow-up context.
7.  Ask for information that is not available, such as physical RAM slot
    capacity when permission or firmware data is unavailable.
8.  Show that the assistant says it cannot verify the information rather
    than guessing.
9.  Demonstrate that unknown tools or arbitrary shell commands are
    rejected.
10. Show the automated test results.

Be ready to explain: - Why the LLM does not run shell commands
directly. - How tool selection is validated. - How errors and
permissions are handled. - Why structured outputs are used. - How you
prevent hallucinations. - Which information is measured versus reported
by firmware. - What changes would be needed for Windows/macOS support.

------------------------------------------------------------------------

## 17. Definition of Done

The project is ready to submit when: - The MVP acceptance criteria
pass. - All inspection functions return normalized, documented
structures. - Every executable command is fixed in trusted application
code. - No arbitrary shell execution path exists. - LLM tool calls are
validated and allow-listed. - Missing or uncertain information is
represented honestly. - Automated tests pass. - The README accurately
describes the environment and limitations. - A real Linux-machine
demonstration has been completed, or WSL2 limitations are explicitly
disclosed.

**Build principle:** correctness and safety first, AI features second,
visual polish third.
