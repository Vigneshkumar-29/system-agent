"""Storage device and mounted filesystem inspection using lsblk and /sys/block."""

from __future__ import annotations

import json
import shutil
from pathlib import Path
from typing import Any

from ai.schemas import ToolResult, ToolStatus
from hardware import read_system_file
from safety.command_runner import run_fixed_command


def _parse_int(value: Any) -> int | None:
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, str) and value.strip().isdigit():
        return int(value.strip())
    return None


def _parse_rotational(value: Any) -> bool | None:
    if isinstance(value, bool):
        return value
    if isinstance(value, int):
        if value in (0, 1):
            return bool(value)
        return None
    if isinstance(value, str):
        cleaned = value.strip().lower()
        if cleaned in {"1", "true"}:
            return True
        if cleaned in {"0", "false"}:
            return False
    return None


def _extract_mountpoints(entry: dict[str, Any]) -> list[str]:
    mountpoints: list[str] = []
    if isinstance(entry.get("mountpoints"), list):
        for item in entry["mountpoints"]:
            if isinstance(item, str) and item.strip():
                mountpoints.append(item.strip())
    elif isinstance(entry.get("mountpoint"), str) and entry["mountpoint"].strip():
        mountpoints.append(entry["mountpoint"].strip())
    return mountpoints


def _read_sysfs_storage_hints(
    device_name: str,
    sys_block_root: Path,
) -> tuple[bool | None, str | None]:
    """Read rotational and transport evidence from /sys/block/<dev> when available."""
    block_dir = sys_block_root / device_name
    if not block_dir.exists():
        return None, None

    rotational: bool | None = None
    rota_outcome = read_system_file(block_dir / "queue" / "rotational", max_bytes=64)
    if rota_outcome.status == "success":
        rotational = _parse_rotational(rota_outcome.content)

    transport: str | None = None
    tran_outcome = read_system_file(block_dir / "device" / "transport", max_bytes=128)
    if tran_outcome.status == "success" and tran_outcome.content.strip():
        transport = tran_outcome.content.strip().lower()
    else:
        subsystem_link = block_dir / "device" / "subsystem"
        if subsystem_link.is_symlink():
            target_name = subsystem_link.resolve().name.lower()
            if target_name in {"nvme", "usb", "virtio", "mmc", "scsi", "ata"}:
                transport = target_name

    return rotational, transport


def _flatten_lsblk_entries(
    entries: list[dict[str, Any]],
    *,
    sys_block_root: Path,
    parent_transport: str | None = None,
) -> list[dict[str, Any]]:
    devices: list[dict[str, Any]] = []
    for entry in entries:
        if not isinstance(entry, dict):
            continue
        name = entry.get("name")
        if not isinstance(name, str) or not name.strip():
            continue
        device_name = name.strip()

        raw_tran = entry.get("tran")
        transport = raw_tran.strip().lower() if isinstance(raw_tran, str) and raw_tran.strip() else None
        rotational = _parse_rotational(entry.get("rota"))

        sys_rotational, sys_transport = _read_sysfs_storage_hints(device_name, sys_block_root)
        if rotational is None:
            rotational = sys_rotational
        if transport is None:
            transport = sys_transport
        if transport is None and parent_transport is not None:
            transport = parent_transport

        raw_model = entry.get("model")
        model = raw_model.strip() if isinstance(raw_model, str) and raw_model.strip() else None

        raw_type = entry.get("type")
        device_type = raw_type.strip() if isinstance(raw_type, str) and raw_type.strip() else None

        devices.append(
            {
                "device_name": device_name,
                "device_type": device_type,
                "size_bytes": _parse_int(entry.get("size")),
                "model": model,
                "rotational": rotational,
                "transport": transport,
                "mountpoints": _extract_mountpoints(entry),
            }
        )

        children = entry.get("children")
        if isinstance(children, list) and children:
            devices.extend(
                _flatten_lsblk_entries(
                    children,
                    sys_block_root=sys_block_root,
                    parent_transport=transport,
                )
            )
    return devices


def parse_lsblk_json(
    raw_json: str,
    *,
    sys_block_root: Path = Path("/sys/block"),
) -> tuple[list[dict[str, Any]], list[str]]:
    """Parse `lsblk --json --bytes` output without inventing transport/SSD claims."""
    try:
        parsed = json.loads(raw_json)
    except json.JSONDecodeError as exc:
        return [], [f"Malformed lsblk JSON output: {exc}"]

    if not isinstance(parsed, dict) or not isinstance(parsed.get("blockdevices"), list):
        return [], ["lsblk JSON output did not contain a 'blockdevices' list."]

    devices = _flatten_lsblk_entries(parsed["blockdevices"], sys_block_root=sys_block_root)
    warnings: list[str] = []
    if not devices:
        warnings.append("lsblk reported zero block devices.")
    return devices, warnings


def collect_filesystem_usage(mountpoints: list[str]) -> tuple[list[dict[str, Any]], list[str]]:
    """Measure mounted filesystem usage separately from physical disk capacity."""
    filesystems: list[dict[str, Any]] = []
    warnings: list[str] = []
    seen: set[str] = set()

    for mountpoint in mountpoints:
        if mountpoint in seen or mountpoint.startswith("["):
            continue
        seen.add(mountpoint)
        try:
            usage = shutil.disk_usage(mountpoint)
        except OSError as exc:
            warnings.append(f"Could not read disk usage for '{mountpoint}': {exc}")
            continue
        filesystems.append(
            {
                "mountpoint": mountpoint,
                "total_bytes": usage.total,
                "used_bytes": usage.used,
                "free_bytes": usage.free,
            }
        )
    return filesystems, warnings


def get_storage_info(sys_block_root: str = "/sys/block") -> ToolResult:
    """Inspect physical block devices (`lsblk`, `/sys/block`) and mounted filesystems."""
    sources: list[str] = []
    warnings: list[str] = []
    sys_root = Path(sys_block_root)

    cmd_result = run_fixed_command("lsblk_json")
    if cmd_result.status != "success":
        if cmd_result.error_message:
            warnings.append(cmd_result.error_message)
        status: ToolStatus = (
            "permission_denied" if cmd_result.status == "permission_denied" else "unavailable"
        )
        if cmd_result.status == "error":
            status = "error"
        return ToolResult(
            tool="get_storage_info",
            status=status,
            data={},
            source=sources,
            warnings=warnings or ["Storage inspection failed."],
        )

    sources.append("lsblk --json --bytes")
    if sys_root.exists():
        sources.append(str(sys_root))
    if cmd_result.truncated:
        warnings.append("lsblk output was truncated to the configured byte limit.")

    devices, parse_warnings = parse_lsblk_json(cmd_result.stdout, sys_block_root=sys_root)
    warnings.extend(parse_warnings)

    if not devices and parse_warnings:
        return ToolResult(
            tool="get_storage_info",
            status="error" if "Malformed" in parse_warnings[0] else "unavailable",
            data={"devices": [], "filesystems": []},
            source=sources,
            warnings=warnings,
        )

    all_mountpoints = [mp for dev in devices for mp in dev.get("mountpoints", [])]
    filesystems, fs_warnings = collect_filesystem_usage(all_mountpoints)
    warnings.extend(fs_warnings)
    if filesystems:
        sources.append("shutil.disk_usage")

    return ToolResult(
        tool="get_storage_info",
        status="partial" if fs_warnings else "success",
        data={
            "devices": devices,
            "filesystems": filesystems,
        },
        source=sources,
        warnings=warnings,
    )
