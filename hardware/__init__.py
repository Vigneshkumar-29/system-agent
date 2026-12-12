"""Read-only Linux hardware and OS inspection modules."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Literal

ReadStatus = Literal["success", "unavailable", "permission_denied", "error"]


@dataclass(frozen=True)
class FileReadOutcome:
    """Structured result for reading a read-only Linux system file."""

    path: str
    status: ReadStatus
    content: str = ""
    truncated: bool = False
    error_message: str | None = None


def read_system_file(path: str | Path, *, max_bytes: int = 65536) -> FileReadOutcome:
    """Safely read a small read-only text file (e.g., under /proc, /sys, /etc)."""
    target = Path(path)
    try:
        with target.open("rb") as handle:
            raw = handle.read(max_bytes + 1)
    except FileNotFoundError:
        return FileReadOutcome(
            path=str(target),
            status="unavailable",
            error_message=f"File '{target}' does not exist.",
        )
    except PermissionError:
        return FileReadOutcome(
            path=str(target),
            status="permission_denied",
            error_message=f"Permission denied reading '{target}'.",
        )
    except OSError as exc:
        return FileReadOutcome(
            path=str(target),
            status="error",
            error_message=f"Could not read '{target}': {exc}",
        )

    truncated = len(raw) > max_bytes
    if truncated:
        raw = raw[:max_bytes]
    text = raw.decode("utf-8", errors="replace")
    return FileReadOutcome(
        path=str(target),
        status="success",
        content=text,
        truncated=truncated,
    )
