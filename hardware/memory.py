"""Memory inspection and parsing using /proc/meminfo and optional free -b."""

from __future__ import annotations

import re
from typing import Any

from ai.schemas import ToolResult, ToolStatus
from hardware import read_system_file
from safety.command_runner import run_fixed_command

_MEMINFO_LINE_RE = re.compile(r"^([A-Za-z0-9_()]+):\s+(\d+)(?:\s+([A-Za-z]+))?$")


def parse_proc_meminfo(text: str) -> tuple[dict[str, Any], list[str]]:
    """Parse `/proc/meminfo` into normalized byte counts."""
    values_bytes: dict[str, int] = {}
    warnings: list[str] = []

    for raw_line in text.splitlines():
        match = _MEMINFO_LINE_RE.match(raw_line.strip())
        if not match:
            continue
        key, num_str, unit = match.groups()
        value = int(num_str)
        if unit is None or unit.lower() == "kb":
            # Linux /proc/meminfo reports kB in KiB (1024 bytes).
            values_bytes[key] = value * 1024
        elif unit.lower() == "b":
            values_bytes[key] = value
        elif unit.lower() == "mb":
            values_bytes[key] = value * 1024 * 1024

    total_bytes = values_bytes.get("MemTotal")
    available_bytes = values_bytes.get("MemAvailable")
    free_bytes = values_bytes.get("MemFree")
    swap_total_bytes = values_bytes.get("SwapTotal")
    swap_free_bytes = values_bytes.get("SwapFree")

    used_bytes: int | None = None
    used_calculation: str | None = None
    if total_bytes is not None and available_bytes is not None:
        used_bytes = max(0, total_bytes - available_bytes)
        used_calculation = "MemTotal - MemAvailable"
    elif total_bytes is not None and free_bytes is not None:
        used_bytes = max(0, total_bytes - free_bytes)
        used_calculation = "MemTotal - MemFree (MemAvailable unavailable)"
        warnings.append(
            "MemAvailable was absent; used_bytes was calculated from MemFree instead."
        )

    if total_bytes is None:
        warnings.append("MemTotal was not found in /proc/meminfo.")

    warnings.append(
        "Physical DIMM slot count and upgrade capacity are not available from /proc/meminfo."
    )

    data: dict[str, Any] = {
        "total_bytes": total_bytes,
        "available_bytes": available_bytes,
        "free_bytes": free_bytes,
        "used_bytes": used_bytes,
        "used_calculation": used_calculation,
        "swap_total_bytes": swap_total_bytes,
        "swap_free_bytes": swap_free_bytes,
        "dimm_slots": None,
    }
    return data, warnings


def parse_free_bytes(text: str) -> dict[str, int | None]:
    """Parse `free -b` output as a cross-check or fallback."""
    mem_total: int | None = None
    mem_free: int | None = None
    mem_available: int | None = None
    swap_total: int | None = None
    swap_free: int | None = None

    for line in text.splitlines():
        parts = line.split()
        if not parts:
            continue
        label = parts[0].rstrip(":").lower()
        if label == "mem" and len(parts) >= 7:
            mem_total = int(parts[1]) if parts[1].isdigit() else None
            mem_free = int(parts[3]) if parts[3].isdigit() else None
            mem_available = int(parts[6]) if parts[6].isdigit() else None
        elif label == "swap" and len(parts) >= 4:
            swap_total = int(parts[1]) if parts[1].isdigit() else None
            swap_free = int(parts[3]) if parts[3].isdigit() else None

    used_bytes: int | None = None
    used_calculation: str | None = None
    if mem_total is not None and mem_available is not None:
        used_bytes = max(0, mem_total - mem_available)
        used_calculation = "MemTotal - MemAvailable (from free -b)"

    return {
        "total_bytes": mem_total,
        "available_bytes": mem_available,
        "free_bytes": mem_free,
        "used_bytes": used_bytes,
        "used_calculation": used_calculation,
        "swap_total_bytes": swap_total,
        "swap_free_bytes": swap_free,
        "dimm_slots": None,
    }


def get_memory_info(meminfo_path: str = "/proc/meminfo") -> ToolResult:
    """Inspect memory and swap statistics from `/proc/meminfo`."""
    sources: list[str] = []
    warnings: list[str] = []

    mem_outcome = read_system_file(meminfo_path)
    if mem_outcome.status == "success" and mem_outcome.content.strip():
        sources.append(meminfo_path)
        if mem_outcome.truncated:
            warnings.append("/proc/meminfo was truncated to the configured byte limit.")
        data, parse_warnings = parse_proc_meminfo(mem_outcome.content)
        warnings.extend(parse_warnings)

        if data.get("total_bytes") is not None:
            return ToolResult(
                tool="get_memory_info",
                status="success",
                data=data,
                source=sources,
                warnings=warnings,
            )
        return ToolResult(
            tool="get_memory_info",
            status="partial",
            data=data,
            source=sources,
            warnings=warnings,
        )

    if mem_outcome.error_message:
        warnings.append(mem_outcome.error_message)

    # Optional fallback to `free -b` if /proc/meminfo could not be read
    free_cmd = run_fixed_command("free_bytes")
    if free_cmd.status == "success" and free_cmd.stdout.strip():
        sources.append("free -b")
        fallback_data = parse_free_bytes(free_cmd.stdout)
        warnings.append(
            "Collected from `free -b` fallback because /proc/meminfo was unavailable."
        )
        warnings.append(
            "Physical DIMM slot count and upgrade capacity are not available from `free -b`."
        )
        if fallback_data.get("total_bytes") is not None:
            return ToolResult(
                tool="get_memory_info",
                status="partial",
                data=fallback_data,
                source=sources,
                warnings=warnings,
            )
    elif free_cmd.error_message:
        warnings.append(free_cmd.error_message)

    final_status: ToolStatus = "unavailable"
    if "permission_denied" in (mem_outcome.status, free_cmd.status):
        final_status = "permission_denied"

    return ToolResult(
        tool="get_memory_info",
        status=final_status,
        data={},
        source=sources,
        warnings=warnings or ["Memory inspection sources are unavailable on this system."],
    )
