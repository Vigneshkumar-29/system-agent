"""CPU inspection and parsing using lscpu and /proc/cpuinfo."""

from __future__ import annotations

import re
from typing import Any

from ai.schemas import ToolResult, ToolStatus
from hardware import read_system_file
from safety.command_runner import run_fixed_command


def _parse_int(value: str | None) -> int | None:
    if not value:
        return None
    cleaned = value.strip()
    if cleaned.isdigit():
        return int(cleaned)
    return None


def _parse_float(value: str | None) -> float | None:
    if not value:
        return None
    cleaned = value.strip().replace(",", ".")
    try:
        return float(cleaned)
    except ValueError:
        return None


def parse_lscpu_output(text: str) -> tuple[dict[str, Any], list[str]]:
    """Parse key-value output from `lscpu` into structured CPU fields."""
    fields: dict[str, str] = {}
    for line in text.splitlines():
        if ":" not in line:
            continue
        key, raw_val = line.split(":", 1)
        fields[key.strip()] = raw_val.strip()

    warnings: list[str] = []
    logical_cpus = _parse_int(fields.get("CPU(s)"))
    threads_per_core = _parse_int(fields.get("Thread(s) per core"))
    cores_per_socket = _parse_int(fields.get("Core(s) per socket"))
    sockets = _parse_int(fields.get("Socket(s)"))

    core_count: int | None = None
    if cores_per_socket is not None and sockets is not None:
        if cores_per_socket > 0 and sockets > 0:
            core_count = cores_per_socket * sockets
    if core_count is None:
        warnings.append(
            "Physical core count could not be determined reliably because "
            "'Core(s) per socket' or 'Socket(s)' was missing or non-numeric."
        )

    current_mhz = _parse_float(fields.get("CPU MHz"))
    max_mhz = _parse_float(fields.get("CPU max MHz"))
    min_mhz = _parse_float(fields.get("CPU min MHz"))

    virtualization = fields.get("Virtualization") or fields.get("Hypervisor vendor") or None

    data: dict[str, Any] = {
        "vendor": fields.get("Vendor ID") or None,
        "model_name": fields.get("Model name") or None,
        "architecture": fields.get("Architecture") or None,
        "logical_cpu_count": logical_cpus,
        "core_count": core_count,
        "thread_count": logical_cpus,
        "threads_per_core": threads_per_core,
        "sockets": sockets,
        "frequency": {
            "current_mhz": current_mhz,
            "max_mhz": max_mhz,
            "min_mhz": min_mhz,
            "source": "lscpu" if any(v is not None for v in (current_mhz, max_mhz, min_mhz)) else None,
            "meaning": "Reported by lscpu (max/min are scaling limits; current is snapshot MHz when provided).",
        },
        "virtualization": virtualization,
    }
    return data, warnings


def parse_proc_cpuinfo(text: str) -> tuple[dict[str, Any], list[str]]:
    """Parse `/proc/cpuinfo` as a fallback when `lscpu` is unavailable."""
    blocks = [blk.strip() for blk in re.split(r"\n\s*\n", text.strip()) if blk.strip()]
    if not blocks:
        return {}, ["'/proc/cpuinfo' contained no processor blocks."]

    warnings: list[str] = [
        "Parsed from /proc/cpuinfo fallback because lscpu output was unavailable."
    ]
    logical_cpu_count = 0
    vendor: str | None = None
    model_name: str | None = None
    current_mhz: float | None = None
    physical_ids: set[str] = set()
    cores_per_pkg: int | None = None

    for block in blocks:
        entries: dict[str, str] = {}
        for line in block.splitlines():
            if ":" not in line:
                continue
            key, val = line.split(":", 1)
            entries[key.strip()] = val.strip()

        if "processor" in entries:
            logical_cpu_count += 1
        if vendor is None and entries.get("vendor_id"):
            vendor = entries["vendor_id"]
        if model_name is None and entries.get("model name"):
            model_name = entries["model name"]
        if current_mhz is None and entries.get("cpu MHz"):
            current_mhz = _parse_float(entries["cpu MHz"])
        if entries.get("physical id"):
            physical_ids.add(entries["physical id"])
        if cores_per_pkg is None and entries.get("cpu cores"):
            cores_per_pkg = _parse_int(entries["cpu cores"])

    sockets = len(physical_ids) if physical_ids else None
    core_count: int | None = None
    if sockets and cores_per_pkg and cores_per_pkg > 0:
        core_count = sockets * cores_per_pkg
    else:
        warnings.append(
            "Physical core count cannot be determined reliably from /proc/cpuinfo alone."
        )

    data: dict[str, Any] = {
        "vendor": vendor,
        "model_name": model_name,
        "architecture": None,
        "logical_cpu_count": logical_cpu_count if logical_cpu_count > 0 else None,
        "core_count": core_count,
        "thread_count": logical_cpu_count if logical_cpu_count > 0 else None,
        "threads_per_core": None,
        "sockets": sockets,
        "frequency": {
            "current_mhz": current_mhz,
            "max_mhz": None,
            "min_mhz": None,
            "source": "/proc/cpuinfo" if current_mhz is not None else None,
            "meaning": "Instantaneous CPU MHz reported by /proc/cpuinfo for processor 0.",
        },
        "virtualization": None,
    }
    return data, warnings


def get_cpu_info(proc_cpuinfo_path: str = "/proc/cpuinfo") -> ToolResult:
    """Inspect CPU hardware details using fixed `lscpu` and `/proc/cpuinfo` fallback."""
    warnings: list[str] = []
    sources: list[str] = []

    cmd_result = run_fixed_command("lscpu")
    if cmd_result.status == "success" and cmd_result.stdout.strip():
        sources.append("lscpu")
        if cmd_result.truncated:
            warnings.append("lscpu output was truncated to the configured byte limit.")
        data, parse_warnings = parse_lscpu_output(cmd_result.stdout)
        warnings.extend(parse_warnings)

        has_primary_data = any(
            data.get(field) is not None
            for field in ("model_name", "logical_cpu_count", "architecture")
        )
        if has_primary_data:
            status: ToolStatus = "partial" if warnings else "success"
            return ToolResult(
                tool="get_cpu_info",
                status=status,
                data=data,
                source=sources,
                warnings=warnings,
            )
        warnings.append("lscpu ran but did not report recognizable CPU fields.")
    elif cmd_result.error_message:
        warnings.append(cmd_result.error_message)

    proc_outcome = read_system_file(proc_cpuinfo_path)
    if proc_outcome.status == "success" and proc_outcome.content.strip():
        sources.append(proc_cpuinfo_path)
        if proc_outcome.truncated:
            warnings.append("/proc/cpuinfo output was truncated to the configured byte limit.")
        data, fallback_warnings = parse_proc_cpuinfo(proc_outcome.content)
        warnings.extend(fallback_warnings)
        if any(data.get(k) is not None for k in ("model_name", "logical_cpu_count")):
            return ToolResult(
                tool="get_cpu_info",
                status="partial",
                data=data,
                source=sources,
                warnings=warnings,
            )
    elif proc_outcome.error_message:
        warnings.append(proc_outcome.error_message)

    final_status: ToolStatus = "unavailable"
    if "permission_denied" in (cmd_result.status, proc_outcome.status):
        final_status = "permission_denied"

    return ToolResult(
        tool="get_cpu_info",
        status=final_status,
        data={},
        source=sources,
        warnings=warnings or ["CPU inspection sources are unavailable on this system."],
    )
