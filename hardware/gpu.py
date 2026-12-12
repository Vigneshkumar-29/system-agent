"""GPU inspection using lspci and /sys/class/drm."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from ai.schemas import ToolResult, ToolStatus
from hardware import read_system_file
from safety.command_runner import run_fixed_command

_PCI_HEADER_RE = re.compile(
    r"^([0-9a-fA-F]{2,4}:[0-9a-fA-F]{2}\.[0-9a-fA-F])\s+([^:]+):\s+(.+)$"
)
_PCI_ID_RE = re.compile(r"\[([0-9a-fA-F]{4}:[0-9a-fA-F]{4})\]")
_DRM_CARD_RE = re.compile(r"^card\d+$")

_DISPLAY_CLASSES = (
    "vga compatible controller",
    "3d controller",
    "display controller",
)

_VENDOR_MAP = {
    "8086": "Intel",
    "10de": "NVIDIA",
    "1002": "AMD",
    "1022": "AMD",
    "1414": "Microsoft",
    "15ad": "VMware",
    "1af4": "Red Hat",
}


def _infer_vendor(description: str, pci_id: str | None) -> str | None:
    if pci_id and ":" in pci_id:
        vendor_hex = pci_id.split(":", 1)[0].lower()
        if vendor_hex in _VENDOR_MAP:
            return _VENDOR_MAP[vendor_hex]

    lowered = description.lower()
    for keyword, label in (
        ("nvidia", "NVIDIA"),
        ("intel", "Intel"),
        ("advanced micro devices", "AMD"),
        ("amd", "AMD"),
        ("ati ", "AMD"),
        ("microsoft", "Microsoft"),
        ("vmware", "VMware"),
    ):
        if keyword in lowered:
            return label
    return None


def parse_lspci_output(text: str) -> list[dict[str, Any]]:
    """Parse `lspci -nnk` output and extract display/GPU controller blocks."""
    gpus: list[dict[str, Any]] = []
    current: dict[str, Any] | None = None

    for raw_line in text.splitlines():
        if not raw_line.strip():
            continue

        header_match = _PCI_HEADER_RE.match(raw_line)
        if header_match:
            if current is not None:
                gpus.append(current)
                current = None

            slot, dev_class, rest = header_match.groups()
            class_lower = dev_class.lower()
            if not any(cls in class_lower for cls in _DISPLAY_CLASSES):
                continue

            pci_id_match = _PCI_ID_RE.search(rest)
            pci_id = pci_id_match.group(1).lower() if pci_id_match else None
            cleaned_model = _PCI_ID_RE.sub("", rest).strip()
            cleaned_model = re.sub(r"\s*\(rev\s+[0-9a-fA-F]+\)\s*$", "", cleaned_model).strip()

            classification: str | None = None
            if "3d controller" in class_lower:
                # 3D controllers without display outputs are typically discrete co-GPUs.
                classification = "discrete"

            current = {
                "vendor": _infer_vendor(cleaned_model, pci_id),
                "model": cleaned_model or None,
                "pci_slot": slot,
                "pci_id": pci_id,
                "driver": None,
                "classification": classification,
            }
            continue

        if current is not None and raw_line.startswith(("\t", " ")):
            stripped = raw_line.strip()
            if stripped.lower().startswith("kernel driver in use:"):
                driver = stripped.split(":", 1)[1].strip()
                current["driver"] = driver or None

    if current is not None:
        gpus.append(current)

    return gpus


def inspect_sysfs_drm(drm_root: Path = Path("/sys/class/drm")) -> list[dict[str, Any]]:
    """Inspect `/sys/class/drm/card*` entries as supplementary or fallback GPU evidence."""
    if not drm_root.exists() or not drm_root.is_dir():
        return []

    cards: list[dict[str, Any]] = []
    try:
        entries = sorted(drm_root.iterdir(), key=lambda p: p.name)
    except OSError:
        return []

    for entry in entries:
        if not _DRM_CARD_RE.match(entry.name):
            continue
        device_dir = entry / "device"
        if not device_dir.exists():
            continue

        vendor_out = read_system_file(device_dir / "vendor", max_bytes=64)
        device_out = read_system_file(device_dir / "device", max_bytes=64)
        uevent_out = read_system_file(device_dir / "uevent", max_bytes=2048)

        vendor_hex = vendor_out.content.strip().lower().removeprefix("0x") if vendor_out.status == "success" else ""
        device_hex = device_out.content.strip().lower().removeprefix("0x") if device_out.status == "success" else ""
        pci_id = f"{vendor_hex}:{device_hex}" if vendor_hex and device_hex else None

        driver: str | None = None
        pci_slot: str | None = None
        if uevent_out.status == "success":
            for line in uevent_out.content.splitlines():
                if line.startswith("DRIVER="):
                    driver = line.split("=", 1)[1].strip() or None
                elif line.startswith("PCI_SLOT_NAME="):
                    pci_slot = line.split("=", 1)[1].strip() or None

        vendor_name = _VENDOR_MAP.get(vendor_hex) if vendor_hex else None
        if any((vendor_name, pci_id, driver, pci_slot)):
            cards.append(
                {
                    "vendor": vendor_name,
                    "model": None,
                    "pci_slot": pci_slot,
                    "pci_id": pci_id,
                    "driver": driver,
                    "classification": None,
                }
            )
    return cards


def get_gpu_info(drm_root: str = "/sys/class/drm") -> ToolResult:
    """Inspect GPU devices using `lspci -nnk` and `/sys/class/drm`."""
    sources: list[str] = []
    warnings: list[str] = []
    gpus: list[dict[str, Any]] = []

    cmd_result = run_fixed_command("lspci")
    if cmd_result.status == "success":
        sources.append("lspci -nnk")
        if cmd_result.truncated:
            warnings.append("lspci output was truncated to the configured byte limit.")
        gpus = parse_lspci_output(cmd_result.stdout)
    elif cmd_result.error_message:
        warnings.append(cmd_result.error_message)

    drm_cards = inspect_sysfs_drm(Path(drm_root))
    if drm_cards:
        sources.append(drm_root)
        if not gpus:
            gpus = drm_cards
            warnings.append("GPU details gathered from /sys/class/drm; model names may be unavailable.")
        else:
            # Fill missing driver/pci_id from sysfs if slots match
            drm_by_slot = {c["pci_slot"]: c for c in drm_cards if c.get("pci_slot")}
            for gpu in gpus:
                slot = gpu.get("pci_slot")
                if slot and slot in drm_by_slot:
                    match = drm_by_slot[slot]
                    if gpu.get("driver") is None:
                        gpu["driver"] = match.get("driver")
                    if gpu.get("pci_id") is None:
                        gpu["pci_id"] = match.get("pci_id")

    if not gpus:
        status: ToolStatus = (
            "permission_denied" if cmd_result.status == "permission_denied" else "unavailable"
        )
        warnings.append("No GPU devices were reported by lspci or /sys/class/drm.")
        return ToolResult(
            tool="get_gpu_info",
            status=status,
            data={"gpus": []},
            source=sources,
            warnings=warnings,
        )

    has_incomplete = any(g.get("model") is None or g.get("driver") is None for g in gpus)
    final_status: ToolStatus = "partial" if (warnings or has_incomplete) else "success"
    return ToolResult(
        tool="get_gpu_info",
        status=final_status,
        data={"gpus": gpus},
        source=sources,
        warnings=warnings,
    )
