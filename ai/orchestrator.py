"""Conversation orchestration: question -> validated tool selection -> evidence -> answer."""

from __future__ import annotations

import json
from typing import Any, Mapping, Sequence

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from ai.ollama_client import (
    LocalOllamaClient,
    OllamaClientError,
    ToolCallingUnsupportedError,
)
from ai.prompts import (
    SYSTEM_PROMPT,
    build_answer_generation_prompt,
    build_json_tool_selection_prompt,
)
from ai.schemas import ToolCall, ToolResult
from safety.tool_registry import (
    TOOL_REGISTRY,
    execute_tool,
    get_ollama_tools,
    is_dynamic_tool,
    list_tool_names,
    validate_tool_call,
)


class _JsonToolPlan(BaseModel):
    """Schema for constrained JSON tool selection fallback."""

    model_config = ConfigDict(extra="forbid")

    needs_tool: bool = True
    tool_calls: list[dict[str, Any]] = Field(default_factory=list)
    direct_reply: str | None = None


class OrchestratorResponse(BaseModel):
    """Structured output from one assistant turn."""

    model_config = ConfigDict(extra="forbid")

    answer: str
    tool_calls: list[ToolCall] = Field(default_factory=list)
    tool_results: list[ToolResult] = Field(default_factory=list)
    used_fallback_json: bool = False
    error: str | None = None


def trim_history(
    history: Sequence[Mapping[str, Any]] | None,
    *,
    max_messages: int = 6,
    max_chars_per_message: int = 1200,
) -> list[dict[str, str]]:
    """Keep only recent user/assistant text turns with bounded message length."""
    if not history or max_messages <= 0:
        return []

    cleaned: list[dict[str, str]] = []
    for msg in history:
        role = msg.get("role")
        content = msg.get("content")
        if role in {"user", "assistant"} and isinstance(content, str) and content.strip():
            text = content.strip()
            if max_chars_per_message > 0 and len(text) > max_chars_per_message:
                text = text[:max_chars_per_message].rstrip() + "..."
            cleaned.append({"role": role, "content": text})
    return cleaned[-max_messages:]


def _requests_fresh_inspection(question: str) -> bool:
    """Detect when the user explicitly asks to re-run or refresh an inspection."""
    lowered = question.lower()
    refresh_markers = (
        "refresh",
        "re-inspect",
        "reinspect",
        "recheck",
        "re-check",
        "inspect again",
        "check again",
    )
    return any(marker in lowered for marker in refresh_markers)


def _cap_evidence_payload(tool_results: list[ToolResult], max_chars: int) -> str:
    """Serialize tool results cleanly while capping total payload characters."""
    payload = json.dumps([r.model_dump() for r in tool_results], indent=2)
    if max_chars > 0 and len(payload) > max_chars:
        suffix = "\n... [evidence truncated to configured limit]"
        keep = max(0, max_chars - len(suffix))
        return payload[:keep] + suffix
    return payload


def _validate_raw_calls(raw_calls: list[dict[str, Any]]) -> tuple[list[ToolCall], list[str]]:
    valid: list[ToolCall] = []
    errors: list[str] = []
    seen_names: set[str] = set()

    for raw in raw_calls:
        if not isinstance(raw, Mapping):
            errors.append("Tool call entry must be a JSON object.")
            continue
        call, err = validate_tool_call(raw.get("name"), raw.get("arguments"))
        if err is not None or call is None:
            errors.append(err or "Invalid tool call.")
            continue
        if call.name not in seen_names:
            seen_names.add(call.name)
            valid.append(call)
    return valid, errors


def _parse_json_selection(raw_text: str) -> tuple[bool, list[ToolCall], str | None, str | None]:
    """Parse constrained JSON output into (needs_tool, validated_calls, direct_reply, error)."""
    try:
        payload = json.loads(raw_text)
    except json.JSONDecodeError as exc:
        return False, [], None, f"Malformed JSON from model: {exc}"

    if not isinstance(payload, dict):
        return False, [], None, "Model JSON response must be an object."

    # Also handle single-call shape {"name": "...", "arguments": {}} gracefully
    if "name" in payload and "tool_calls" not in payload:
        payload = {"needs_tool": True, "tool_calls": [payload], "direct_reply": None}

    try:
        plan = _JsonToolPlan(**payload)
    except ValidationError as exc:
        return False, [], None, f"JSON did not match expected tool-selection schema: {exc.errors()}"

    if not plan.needs_tool and not plan.tool_calls:
        return False, [], (plan.direct_reply or "").strip() or None, None

    valid_calls, errors = _validate_raw_calls(plan.tool_calls)
    if errors:
        return True, [], None, "; ".join(errors)
    if not valid_calls:
        return True, [], None, "Model indicated a tool is needed but provided no tool calls."
    return True, valid_calls, None, None


class HardwareOrchestrator:
    """Coordinates tool selection, allow-listed execution, and evidence-based answers."""

    def __init__(
        self,
        client: LocalOllamaClient,
        *,
        max_history_messages: int = 6,
        max_tools_per_turn: int = 4,
        max_evidence_chars: int = 12000,
    ) -> None:
        self.client = client
        self.max_history_messages = max_history_messages
        self.max_tools_per_turn = max_tools_per_turn
        self.max_evidence_chars = max_evidence_chars

    def _select_via_json(
        self,
        user_question: str,
        bounded_history: list[dict[str, str]],
    ) -> tuple[list[ToolCall], str | None, str | None]:
        """Constrained JSON tool selection with at most one retry on invalid output."""
        descriptions = [(t.name, t.description) for t in TOOL_REGISTRY.values()]
        sys_prompt = build_json_tool_selection_prompt(descriptions)
        messages: list[dict[str, Any]] = [
            {"role": "system", "content": sys_prompt},
            *bounded_history,
            {"role": "user", "content": user_question},
        ]

        last_error: str | None = None
        for attempt in range(2):
            resp = self.client.chat(messages, json_format=True)
            needs_tool, calls, direct_reply, parse_err = _parse_json_selection(resp["content"])
            if parse_err is None:
                return calls, direct_reply, None

            last_error = parse_err
            if attempt == 0:
                messages.append({"role": "assistant", "content": resp["content"]})
                messages.append(
                    {
                        "role": "user",
                        "content": (
                            f"Invalid tool selection ({parse_err}). Retry using ONLY one of these "
                            f"registered tools: {', '.join(list_tool_names())}. Respond with valid JSON."
                        ),
                    }
                )

        return [], None, f"Could not select a valid tool safely: {last_error}"

    def _select_tools(
        self,
        user_question: str,
        bounded_history: list[dict[str, str]],
    ) -> tuple[list[ToolCall], str | None, bool, str | None]:
        """Select tools via native Ollama tool calling, with JSON fallback."""
        messages: list[dict[str, Any]] = [
            {"role": "system", "content": SYSTEM_PROMPT},
            *bounded_history,
            {"role": "user", "content": user_question},
        ]
        tools = get_ollama_tools()

        try:
            resp = self.client.chat(messages, tools=tools)
        except ToolCallingUnsupportedError:
            calls, direct_reply, err = self._select_via_json(user_question, bounded_history)
            return calls, direct_reply, True, err

        raw_calls = resp["tool_calls"]
        if raw_calls:
            valid_calls, errors = _validate_raw_calls(raw_calls)
            if not errors and valid_calls:
                return valid_calls, None, False, None

            # Retry once when the model returns an unknown tool or unexpected arguments
            retry_messages = [
                *messages,
                {"role": "assistant", "content": resp["content"] or ""},
                {
                    "role": "user",
                    "content": (
                        f"Tool validation failed ({'; '.join(errors)}). "
                        f"Select ONLY from registered tools ({', '.join(list_tool_names())}) "
                        "with empty arguments {}."
                    ),
                },
            ]
            retry_resp = self.client.chat(retry_messages, tools=tools)
            if retry_resp["tool_calls"]:
                retry_valid, retry_errors = _validate_raw_calls(retry_resp["tool_calls"])
                if not retry_errors and retry_valid:
                    return retry_valid, None, False, None
                return (
                    [],
                    None,
                    False,
                    f"Model repeatedly proposed invalid tool calls: {'; '.join(retry_errors)}",
                )

            return [], None, False, f"Model proposed an invalid tool call: {'; '.join(errors)}"

        content = resp["content"].strip()
        if content.startswith("{"):
            needs_tool, calls, direct_reply, parse_err = _parse_json_selection(content)
            if parse_err is None and (calls or direct_reply):
                return calls, direct_reply, True, None
            # Model emitted invalid/disallowed JSON directly in content; retry safely via JSON mode
            calls, direct_reply, err = self._select_via_json(user_question, bounded_history)
            return calls, direct_reply, True, err

        if content:
            return [], content, False, None

        # Empty content and no tool calls: try constrained JSON once
        calls, direct_reply, err = self._select_via_json(user_question, bounded_history)
        return calls, direct_reply, True, err

    def answer_question(
        self,
        user_question: str,
        *,
        history: Sequence[Mapping[str, Any]] | None = None,
        cached_results: dict[str, ToolResult] | None = None,
        force_refresh: bool = False,
    ) -> OrchestratorResponse:
        """Process one user question safely through tool selection, execution, and answer generation."""
        question = user_question.strip()
        if not question:
            return OrchestratorResponse(answer="Please ask a question about this machine's hardware or OS.")

        bounded_history = trim_history(history, max_messages=self.max_history_messages)

        try:
            selected_calls, direct_reply, used_json, selection_error = self._select_tools(
                question, bounded_history
            )
        except OllamaClientError as exc:
            return OrchestratorResponse(
                answer=str(exc),
                error=str(exc),
            )

        if selection_error is not None:
            return OrchestratorResponse(
                answer=(
                    "I could not safely process that request because no valid read-only "
                    f"inspection tool was selected. ({selection_error})"
                ),
                used_fallback_json=used_json,
                error=selection_error,
            )

        if not selected_calls:
            return OrchestratorResponse(
                answer=direct_reply or "Could you clarify what hardware detail you would like me to inspect?",
                used_fallback_json=used_json,
            )

        effective_refresh = force_refresh or _requests_fresh_inspection(question)
        calls_to_run = selected_calls[: self.max_tools_per_turn]
        tool_results: list[ToolResult] = []
        for call in calls_to_run:
            can_reuse = (
                not effective_refresh
                and cached_results is not None
                and not is_dynamic_tool(call.name)
                and call.name in cached_results
                and cached_results[call.name].status in {"success", "partial"}
            )
            if can_reuse and cached_results is not None:
                result = cached_results[call.name]
            else:
                result = execute_tool(call.name, call.arguments)
                if cached_results is not None and not is_dynamic_tool(call.name):
                    cached_results[call.name] = result
            tool_results.append(result)

        evidence_payload = _cap_evidence_payload(tool_results, self.max_evidence_chars)
        answer_messages: list[dict[str, Any]] = [
            {"role": "system", "content": build_answer_generation_prompt()},
            *bounded_history,
            {"role": "user", "content": question},
            {
                "role": "user",
                "content": (
                    "Read-only hardware inspection evidence (answer ONLY from this data and "
                    f"explicit conversation context):\n{evidence_payload}"
                ),
            },
        ]

        try:
            final_resp = self.client.chat(answer_messages)
        except OllamaClientError as exc:
            return OrchestratorResponse(
                answer=f"Hardware tools ran, but generating the final explanation failed: {exc}",
                tool_calls=calls_to_run,
                tool_results=tool_results,
                used_fallback_json=used_json,
                error=str(exc),
            )

        answer_text = final_resp["content"].strip()
        if not answer_text:
            answer_text = "The inspection ran, but the local model returned an empty explanation."

        return OrchestratorResponse(
            answer=answer_text,
            tool_calls=calls_to_run,
            tool_results=tool_results,
            used_fallback_json=used_json,
        )
