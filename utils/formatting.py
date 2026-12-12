"""Formatting helpers for byte sizes and human-readable units."""

from __future__ import annotations

_BINARY_UNITS = ("B", "KiB", "MiB", "GiB", "TiB", "PiB")


def bytes_to_gib(num_bytes: int | None) -> float | None:
    """Convert a byte count to GiB rounded to 2 decimal places."""
    if num_bytes is None or num_bytes < 0:
        return None
    return round(num_bytes / (1024**3), 2)


def format_bytes(num_bytes: int | None) -> str:
    """Format a byte count using binary IEC units (KiB, MiB, GiB)."""
    if num_bytes is None:
        return "Unavailable"
    if num_bytes < 0:
        return "Invalid"

    value = float(num_bytes)
    for unit in _BINARY_UNITS[:-1]:
        if value < 1024.0:
            if unit == "B":
                return f"{int(value)} B"
            return f"{value:.2f} {unit}"
        value /= 1024.0
    return f"{value:.2f} {_BINARY_UNITS[-1]}"
