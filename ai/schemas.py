"""Pydantic schemas for tool calls and normalized tool result envelopes."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

ToolStatus = Literal[
    "success",
    "partial",
    "unavailable",
    "permission_denied",
    "error",
]


def utc_now_iso() -> str:
    """Return the current UTC timestamp in ISO-8601 format."""
    return datetime.now(timezone.utc).isoformat()


class ToolCall(BaseModel):
    """Validated request selecting a single registered inspection tool."""

    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1)
    arguments: dict[str, Any] = Field(default_factory=dict)


class ToolResult(BaseModel):
    """Standard response envelope returned by every hardware inspection tool."""

    model_config = ConfigDict(extra="forbid")

    tool: str = Field(min_length=1)
    status: ToolStatus
    data: dict[str, Any] = Field(default_factory=dict)
    source: list[str] = Field(default_factory=list)
    observed_at: str = Field(default_factory=utc_now_iso)
    warnings: list[str] = Field(default_factory=list)
