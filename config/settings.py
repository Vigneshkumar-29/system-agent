"""Application settings loaded from environment variables."""

from __future__ import annotations

import os
from pydantic import BaseModel, Field, field_validator

try:
    from dotenv import load_dotenv
except ImportError:  # pragma: no cover - optional if python-dotenv is absent
    load_dotenv = None


class Settings(BaseModel):
    """Runtime configuration for HardwareMind."""

    ollama_base_url: str = Field(default="http://localhost:11434")
    ollama_model: str = Field(default="llama3.1")
    command_timeout_seconds: float = Field(default=5.0, gt=0.0, le=60.0)
    max_command_output_bytes: int = Field(default=65536, gt=0, le=1048576)
    debug_logging: bool = Field(default=False)

    @field_validator("ollama_base_url")
    @classmethod
    def validate_ollama_base_url(cls, value: str) -> str:
        cleaned = value.strip().rstrip("/")
        if not cleaned.startswith(("http://", "https://")):
            raise ValueError("OLLAMA_BASE_URL must start with http:// or https://")
        return cleaned

    @field_validator("ollama_model")
    @classmethod
    def validate_ollama_model(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("OLLAMA_MODEL must not be empty")
        return cleaned


def _parse_bool(raw_value: str | None, default: bool) -> bool:
    if raw_value is None:
        return default
    normalized = raw_value.strip().lower()
    if normalized in {"1", "true", "yes", "on"}:
        return True
    if normalized in {"0", "false", "no", "off"}:
        return False
    return default


def load_settings(*, load_env_file: bool = True) -> Settings:
    """Load and validate application settings from environment variables."""
    if load_env_file and load_dotenv is not None:
        load_dotenv()

    return Settings(
        ollama_base_url=os.getenv("OLLAMA_BASE_URL", "http://localhost:11434"),
        ollama_model=os.getenv("OLLAMA_MODEL", "llama3.1"),
        command_timeout_seconds=float(os.getenv("COMMAND_TIMEOUT_SECONDS", "5.0")),
        max_command_output_bytes=int(os.getenv("MAX_COMMAND_OUTPUT_BYTES", "65536")),
        debug_logging=_parse_bool(os.getenv("DEBUG_LOGGING"), default=False),
    )
