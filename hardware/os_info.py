"""Operating system inspection using /etc/os-release and uname."""

from __future__ import annotations

from typing import Any

from ai.schemas import ToolResult, ToolStatus
from hardware import read_system_file
from safety.command_runner import run_fixed_command


def parse_os_release(text: str) -> dict[str, str | None]:
    """Parse `/etc/os-release` key=value pairs safely."""
    values: dict[str, str] = {}
    for raw_line in text.splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, val = line.split("=", 1)
        cleaned = val.strip()
        if len(cleaned) >= 2 and cleaned[0] == cleaned[-1] and cleaned[0] in {'"', "'"}:
            cleaned = cleaned[1:-1]
        values[key.strip()] = cleaned

    return {
        "distribution": values.get("NAME") or values.get("ID") or None,
        "version": values.get("VERSION_ID") or values.get("VERSION") or None,
        "pretty_name": values.get("PRETTY_NAME") or None,
    }


def parse_uname_output(text: str) -> dict[str, str | None]:
    """Parse `uname -s -r -m` output."""
    parts = text.strip().split()
    if len(parts) < 3:
        return {
            "kernel_name": parts[0] if len(parts) >= 1 else None,
            "kernel_release": parts[1] if len(parts) >= 2 else None,
            "machine_architecture": None,
        }
    return {
        "kernel_name": parts[0],
        "kernel_release": parts[1],
        "machine_architecture": parts[2],
    }


def get_os_info(os_release_path: str = "/etc/os-release") -> ToolResult:
    """Inspect Linux distribution and kernel details."""
    sources: list[str] = []
    warnings: list[str] = []

    data: dict[str, Any] = {
        "distribution": None,
        "version": None,
        "pretty_name": None,
        "kernel_name": None,
        "kernel_release": None,
        "machine_architecture": None,
    }

    os_outcome = read_system_file(os_release_path)
    if os_outcome.status == "success" and os_outcome.content.strip():
        sources.append(os_release_path)
        data.update(parse_os_release(os_outcome.content))
    elif os_outcome.error_message:
        warnings.append(os_outcome.error_message)

    uname_cmd = run_fixed_command("uname")
    if uname_cmd.status == "success" and uname_cmd.stdout.strip():
        sources.append("uname -s -r -m")
        data.update(parse_uname_output(uname_cmd.stdout))
    elif uname_cmd.error_message:
        warnings.append(uname_cmd.error_message)

    if not sources:
        status: ToolStatus = "unavailable"
        if "permission_denied" in (os_outcome.status, uname_cmd.status):
            status = "permission_denied"
        return ToolResult(
            tool="get_os_info",
            status=status,
            data={},
            source=[],
            warnings=warnings or ["OS inspection sources are unavailable on this system."],
        )

    final_status: ToolStatus = "partial" if warnings else "success"
    return ToolResult(
        tool="get_os_info",
        status=final_status,
        data=data,
        source=sources,
        warnings=warnings,
    )
