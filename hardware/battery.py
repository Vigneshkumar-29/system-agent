"""Battery inspection using /sys/class/power_supply/."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from ai.schemas import ToolResult, ToolStatus
from hardware import read_system_file


def _read_optional_text(path: Path) -> str | None:
    outcome = read_system_file(path, max_bytes=256)
    if outcome.status != "success":
        return None
    cleaned = outcome.content.strip()
    return cleaned or None


def _read_optional_int(path: Path) -> int | None:
    raw = _read_optional_text(path)
    if raw is None:
        return None
    try:
        return int(raw)
    except ValueError:
        return None


def parse_battery_sysfs_dir(battery_dir: Path) -> tuple[dict[str, Any] | None, list[str]]:
    """Inspect a single `/sys/class/power_supply/<entry>` directory if it is a battery."""
    warnings: list[str] = []
    supply_type = _read_optional_text(battery_dir / "type")
    if supply_type is not None:
        if supply_type.lower() != "battery":
            return None, warnings
    elif not battery_dir.name.upper().startswith("BAT"):
        return None, warnings

    present_raw = _read_optional_text(battery_dir / "present")
    present = present_raw == "1" if present_raw in {"0", "1"} else True

    status = _read_optional_text(battery_dir / "status")
    capacity = _read_optional_int(battery_dir / "capacity")

    # Linux exposes either energy_* (uWh) or charge_* (uAh) depending on hardware.
    energy_now_uwh = _read_optional_int(battery_dir / "energy_now")
    energy_full_uwh = _read_optional_int(battery_dir / "energy_full")
    energy_full_design_uwh = _read_optional_int(battery_dir / "energy_full_design")
    charge_now_uah = _read_optional_int(battery_dir / "charge_now")
    charge_full_uah = _read_optional_int(battery_dir / "charge_full")
    power_now_uw = _read_optional_int(battery_dir / "power_now")

    if capacity is None:
        warnings.append(f"Battery '{battery_dir.name}' did not report capacity_percent.")

    entry = {
        "name": battery_dir.name,
        "present": present,
        "status": status,
        "capacity_percent": capacity,
        "energy_now_uwh": energy_now_uwh,
        "energy_full_uwh": energy_full_uwh,
        "energy_full_design_uwh": energy_full_design_uwh,
        "charge_now_uah": charge_now_uah,
        "charge_full_uah": charge_full_uah,
        "power_now_uw": power_now_uw,
    }
    return entry, warnings


def get_battery_info(power_supply_root: str = "/sys/class/power_supply") -> ToolResult:
    """Inspect laptop battery status from `/sys/class/power_supply/`."""
    root = Path(power_supply_root)
    if not root.exists() or not root.is_dir():
        return ToolResult(
            tool="get_battery_info",
            status="unavailable",
            data={"present": False, "batteries": []},
            source=[],
            warnings=[
                f"'{power_supply_root}' is unavailable (expected on non-Linux hosts or desktops without ACPI power_supply)."
            ],
        )

    try:
        entries = sorted(root.iterdir(), key=lambda p: p.name)
    except PermissionError:
        return ToolResult(
            tool="get_battery_info",
            status="permission_denied",
            data={"present": False, "batteries": []},
            source=[power_supply_root],
            warnings=[f"Permission denied reading '{power_supply_root}'."],
        )
    except OSError as exc:
        return ToolResult(
            tool="get_battery_info",
            status="error",
            data={"present": False, "batteries": []},
            source=[power_supply_root],
            warnings=[f"Error listing '{power_supply_root}': {exc}"],
        )

    batteries: list[dict[str, Any]] = []
    warnings: list[str] = []
    for entry in entries:
        if not entry.is_dir():
            continue
        parsed, entry_warnings = parse_battery_sysfs_dir(entry)
        warnings.extend(entry_warnings)
        if parsed is not None:
            batteries.append(parsed)

    if not batteries:
        return ToolResult(
            tool="get_battery_info",
            status="unavailable",
            data={"present": False, "batteries": []},
            source=[power_supply_root],
            warnings=[
                "No battery device was found under /sys/class/power_supply (normal for desktops or VMs)."
            ],
        )

    primary = batteries[0]
    data: dict[str, Any] = {
        "present": any(b["present"] for b in batteries),
        "status": primary["status"],
        "capacity_percent": primary["capacity_percent"],
        "energy_now_uwh": primary["energy_now_uwh"],
        "energy_full_uwh": primary["energy_full_uwh"],
        "charge_now_uah": primary["charge_now_uah"],
        "charge_full_uah": primary["charge_full_uah"],
        "batteries": batteries,
    }
    final_status: ToolStatus = "partial" if warnings else "success"
    return ToolResult(
        tool="get_battery_info",
        status=final_status,
        data=data,
        source=[power_supply_root],
        warnings=warnings,
    )
