"""Local Ollama client wrapper and connection/model verification."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Mapping, Sequence

import ollama


class OllamaClientError(Exception):
    """Base error raised by LocalOllamaClient."""


class OllamaConnectionError(OllamaClientError):
    """Raised when the local Ollama service cannot be reached."""


class OllamaModelNotFoundError(OllamaClientError):
    """Raised when the configured model is not installed in Ollama."""


class ToolCallingUnsupportedError(OllamaClientError):
    """Raised when the selected model does not support native Ollama tool calling."""


@dataclass(frozen=True)
class OllamaHealth:
    """Snapshot of local Ollama connectivity and model availability."""

    connected: bool
    model_available: bool
    configured_model: str
    available_models: list[str] = field(default_factory=list)
    error_message: str | None = None


def _extract_model_name(entry: Any) -> str | None:
    if isinstance(entry, Mapping):
        raw = entry.get("model") or entry.get("name")
    else:
        raw = getattr(entry, "model", None) or getattr(entry, "name", None)
    return str(raw).strip() if raw else None


def _model_matches(configured: str, installed_models: list[str]) -> bool:
    target = configured.strip()
    if not target:
        return False
    if target in installed_models:
        return True
    if ":" not in target and f"{target}:latest" in installed_models:
        return True
    return False


def _normalize_tool_calls(raw_tool_calls: Any) -> list[dict[str, Any]]:
    normalized: list[dict[str, Any]] = []
    if not raw_tool_calls:
        return normalized

    for item in raw_tool_calls:
        if isinstance(item, Mapping):
            fn = item.get("function", {})
            name = fn.get("name") if isinstance(fn, Mapping) else getattr(fn, "name", None)
            args = fn.get("arguments", {}) if isinstance(fn, Mapping) else getattr(fn, "arguments", {})
        else:
            fn = getattr(item, "function", None)
            name = getattr(fn, "name", None) if fn is not None else None
            args = getattr(fn, "arguments", {}) if fn is not None else {}

        if isinstance(args, Mapping):
            args_dict = dict(args)
        else:
            args_dict = args  # Preserve malformed non-dict type so validator can reject it
        normalized.append({"name": name, "arguments": args_dict})
    return normalized


class LocalOllamaClient:
    """Thin wrapper around the official `ollama.Client` for local inference."""

    def __init__(
        self,
        base_url: str,
        model: str,
        *,
        client: Any | None = None,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.model = model
        self._client = client if client is not None else ollama.Client(host=self.base_url)

    def check_health(self) -> OllamaHealth:
        """Verify local Ollama connectivity and whether the configured model is installed."""
        try:
            response = self._client.list()
        except Exception as exc:
            return OllamaHealth(
                connected=False,
                model_available=False,
                configured_model=self.model,
                error_message=(
                    f"Cannot connect to local Ollama at {self.base_url}. "
                    f"Ensure Ollama is running (`ollama serve`). Details: {exc}"
                ),
            )

        raw_models = (
            response.get("models", [])
            if isinstance(response, Mapping)
            else getattr(response, "models", [])
        )
        available = [
            name for item in (raw_models or []) if (name := _extract_model_name(item)) is not None
        ]
        found = _model_matches(self.model, available)
        error_msg = None
        if not found:
            error_msg = (
                f"Model '{self.model}' is not installed in Ollama. "
                f"Run `ollama pull {self.model}` or choose an installed model."
            )

        return OllamaHealth(
            connected=True,
            model_available=found,
            configured_model=self.model,
            available_models=available,
            error_message=error_msg,
        )

    def chat(
        self,
        messages: Sequence[Mapping[str, Any]],
        *,
        tools: Sequence[Mapping[str, Any]] | None = None,
        json_format: bool = False,
    ) -> dict[str, Any]:
        """Send a chat request to the local Ollama model and normalize the response."""
        kwargs: dict[str, Any] = {
            "model": self.model,
            "messages": list(messages),
            "stream": False,
        }
        if tools:
            kwargs["tools"] = list(tools)
        if json_format:
            kwargs["format"] = "json"

        try:
            response = self._client.chat(**kwargs)
        except ollama.ResponseError as exc:
            err_text = str(exc).lower()
            if "does not support tools" in err_text or "tool" in err_text and exc.status_code == 400:
                raise ToolCallingUnsupportedError(str(exc)) from exc
            if exc.status_code == 404 or "not found" in err_text:
                raise OllamaModelNotFoundError(
                    f"Model '{self.model}' was not found in local Ollama. Run `ollama pull {self.model}`."
                ) from exc
            raise OllamaClientError(f"Ollama returned an error: {exc}") from exc
        except ollama.RequestError as exc:
            raise OllamaConnectionError(
                f"Failed to reach local Ollama at {self.base_url}: {exc}"
            ) from exc
        except OSError as exc:
            raise OllamaConnectionError(
                f"Connection error reaching local Ollama at {self.base_url}: {exc}"
            ) from exc

        message = (
            response.get("message", {})
            if isinstance(response, Mapping)
            else getattr(response, "message", None)
        )
        if isinstance(message, Mapping):
            content = str(message.get("content") or "")
            raw_calls = message.get("tool_calls") or []
        else:
            content = str(getattr(message, "content", "") or "")
            raw_calls = getattr(message, "tool_calls", None) or []

        return {
            "content": content,
            "tool_calls": _normalize_tool_calls(raw_calls),
        }
