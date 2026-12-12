"""Fixed, read-only subprocess command runner with timeouts and output limits.

This module is the ONLY place in HardwareMind allowed to invoke subprocess.run.
Callers pass a fixed command key from ALLOWED_COMMANDS—never a raw shell string,
executable path, or user/LLM-supplied argument list.
"""

from __future__ import annotations

import subprocess
from types import MappingProxyType
from typing import Literal

from pydantic import BaseModel, ConfigDict

from config.settings import load_settings

CommandStatus = Literal["success", "unavailable", "permission_denied", "error"]

# Immutable map of approved read-only command templates.
ALLOWED_COMMANDS: MappingProxyType[str, tuple[str, ...]] = MappingProxyType(
    {
        "lscpu": ("lscpu",),
        "lsblk_json": ("lsblk", "--json", "--bytes"),
        "lspci": ("lspci", "-nnk"),
        "uname": ("uname", "-s", "-r", "-m"),
        "free_bytes": ("free", "-b"),
        "df_bytes": ("df", "-B1", "-P"),
    }
)


class CommandResult(BaseModel):
    """Structured result returned by run_fixed_command."""

    model_config = ConfigDict(extra="forbid")

    command_key: str
    executable: str | None = None
    status: CommandStatus
    returncode: int | None = None
    stdout: str = ""
    stderr: str = ""
    truncated: bool = False
    error_type: str | None = None
    error_message: str | None = None


def _truncate_utf8(text: str, max_bytes: int) -> tuple[str, bool]:
    """Truncate text so its UTF-8 encoding does not exceed max_bytes."""
    encoded = text.encode("utf-8", errors="replace")
    if len(encoded) <= max_bytes:
        return text, False
    clipped = encoded[:max_bytes].decode("utf-8", errors="ignore")
    return clipped, True


def _looks_like_permission_error(stderr: str, returncode: int) -> bool:
    lowered = stderr.lower()
    return returncode == 126 or "permission denied" in lowered or "operation not permitted" in lowered


def run_fixed_command(
    command_key: str,
    *,
    timeout_seconds: float | None = None,
    max_output_bytes: int | None = None,
) -> CommandResult:
    """Execute one pre-approved read-only command template safely.

    Args:
        command_key: Key in ALLOWED_COMMANDS (e.g. "lscpu").
        timeout_seconds: Optional override for command timeout (> 0).
        max_output_bytes: Optional override for stdout/stderr byte cap (> 0).
    """
    if not isinstance(command_key, str) or command_key not in ALLOWED_COMMANDS:
        return CommandResult(
            command_key=str(command_key),
            status="error",
            error_type="disallowed_command",
            error_message=f"Command key '{command_key}' is not in ALLOWED_COMMANDS.",
        )

    settings = load_settings(load_env_file=False)
    timeout = timeout_seconds if timeout_seconds is not None else settings.command_timeout_seconds
    output_limit = max_output_bytes if max_output_bytes is not None else settings.max_command_output_bytes

    if timeout <= 0 or output_limit <= 0:
        return CommandResult(
            command_key=command_key,
            executable=ALLOWED_COMMANDS[command_key][0],
            status="error",
            error_type="invalid_limits",
            error_message="Timeout and output limit must be positive numbers.",
        )

    argv = list(ALLOWED_COMMANDS[command_key])
    executable = argv[0]

    try:
        completed = subprocess.run(
            argv,
            shell=False,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
            check=False,
        )
    except FileNotFoundError:
        return CommandResult(
            command_key=command_key,
            executable=executable,
            status="unavailable",
            error_type="missing_executable",
            error_message=f"Executable '{executable}' was not found on this system.",
        )
    except PermissionError:
        return CommandResult(
            command_key=command_key,
            executable=executable,
            status="permission_denied",
            error_type="permission_denied",
            error_message=f"Permission denied while running '{executable}'.",
        )
    except subprocess.TimeoutExpired as exc:
        raw_out = exc.stdout if isinstance(exc.stdout, str) else ""
        raw_err = exc.stderr if isinstance(exc.stderr, str) else ""
        stdout, out_trunc = _truncate_utf8(raw_out, output_limit)
        stderr, err_trunc = _truncate_utf8(raw_err, output_limit)
        return CommandResult(
            command_key=command_key,
            executable=executable,
            status="error",
            stdout=stdout,
            stderr=stderr,
            truncated=out_trunc or err_trunc,
            error_type="timeout",
            error_message=f"Command '{executable}' timed out after {timeout}s.",
        )
    except OSError as exc:
        return CommandResult(
            command_key=command_key,
            executable=executable,
            status="error",
            error_type="os_error",
            error_message=f"OS error while running '{executable}': {exc}",
        )

    stdout, out_trunc = _truncate_utf8(completed.stdout or "", output_limit)
    stderr, err_trunc = _truncate_utf8(completed.stderr or "", output_limit)
    truncated = out_trunc or err_trunc

    if completed.returncode != 0:
        if _looks_like_permission_error(stderr, completed.returncode):
            return CommandResult(
                command_key=command_key,
                executable=executable,
                status="permission_denied",
                returncode=completed.returncode,
                stdout=stdout,
                stderr=stderr,
                truncated=truncated,
                error_type="permission_denied",
                error_message=f"Permission denied running '{executable}' (exit {completed.returncode}).",
            )
        return CommandResult(
            command_key=command_key,
            executable=executable,
            status="error",
            returncode=completed.returncode,
            stdout=stdout,
            stderr=stderr,
            truncated=truncated,
            error_type="non_zero_exit",
            error_message=f"Command '{executable}' exited with code {completed.returncode}.",
        )

    return CommandResult(
        command_key=command_key,
        executable=executable,
        status="success",
        returncode=0,
        stdout=stdout,
        stderr=stderr,
        truncated=truncated,
    )
