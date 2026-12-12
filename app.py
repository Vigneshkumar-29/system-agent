"""HardwareMind Streamlit chat interface and hardware overview dashboard."""

from __future__ import annotations

from typing import Any

import streamlit as st

from ai.ollama_client import LocalOllamaClient, OllamaHealth
from ai.orchestrator import HardwareOrchestrator
from ai.schemas import ToolResult
from config.settings import Settings, load_settings
from safety.tool_registry import execute_tool, list_tool_names
from utils.formatting import format_bytes


def _init_session_state() -> None:
    """Initialize chat history and structured tool cache in Streamlit session state."""
    if "messages" not in st.session_state:
        st.session_state["messages"] = []
    if "tool_cache" not in st.session_state:
        st.session_state["tool_cache"] = {}


def inspect_overview_tools(tool_cache: dict[str, ToolResult]) -> dict[str, ToolResult]:
    """Run the core inspection tools safely through the allow-listed registry."""
    for tool_name in ("get_cpu_info", "get_memory_info", "get_storage_info", "get_gpu_info"):
        tool_cache[tool_name] = execute_tool(tool_name, {})
    return tool_cache


def summarize_cpu_card(result: ToolResult | None) -> tuple[str, str]:
    """Build (headline, details) for the CPU overview card from a ToolResult."""
    if result is None:
        return "Not inspected", "Click 'Inspect hardware' in the sidebar."
    if result.status in {"unavailable", "permission_denied", "error"} or not result.data:
        reason = result.warnings[0] if result.warnings else result.status
        return "Unavailable", reason

    model = result.data.get("model_name") or "Unknown model"
    logical = result.data.get("logical_cpu_count")
    cores = result.data.get("core_count")
    parts: list[str] = []
    if cores is not None:
        parts.append(f"{cores} cores")
    if logical is not None:
        parts.append(f"{logical} logical CPUs")
    if result.data.get("architecture"):
        parts.append(str(result.data["architecture"]))
    return str(model), " | ".join(parts) if parts else "Details unavailable"


def summarize_memory_card(result: ToolResult | None) -> tuple[str, str]:
    """Build (headline, details) for the Memory overview card from a ToolResult."""
    if result is None:
        return "Not inspected", "Click 'Inspect hardware' in the sidebar."
    if result.status in {"unavailable", "permission_denied", "error"} or not result.data:
        reason = result.warnings[0] if result.warnings else result.status
        return "Unavailable", reason

    total = format_bytes(result.data.get("total_bytes"))
    available = format_bytes(result.data.get("available_bytes"))
    return f"{total} total", f"Available: {available}"


def summarize_storage_card(result: ToolResult | None) -> tuple[str, str]:
    """Build (headline, details) for the Storage overview card from a ToolResult."""
    if result is None:
        return "Not inspected", "Click 'Inspect hardware' in the sidebar."
    if result.status in {"unavailable", "permission_denied", "error"} or not result.data:
        reason = result.warnings[0] if result.warnings else result.status
        return "Unavailable", reason

    devices = result.data.get("devices") or []
    disks = [d for d in devices if d.get("device_type") == "disk"]
    filesystems = result.data.get("filesystems") or []
    root_fs = next((fs for fs in filesystems if fs.get("mountpoint") == "/"), None)

    headline = f"{len(disks)} disk(s)" if disks else f"{len(devices)} block device(s)"
    if root_fs is not None:
        free_str = format_bytes(root_fs.get("free_bytes"))
        details = f"/ free: {free_str}"
    elif disks and disks[0].get("size_bytes") is not None:
        details = f"Primary disk: {format_bytes(disks[0].get('size_bytes'))}"
    else:
        details = "Filesystem usage unavailable"
    return headline, details


def summarize_gpu_card(result: ToolResult | None) -> tuple[str, str]:
    """Build (headline, details) for the GPU overview card from a ToolResult."""
    if result is None:
        return "Not inspected", "Click 'Inspect hardware' in the sidebar."
    gpus = result.data.get("gpus") if result.data else None
    if result.status in {"unavailable", "permission_denied", "error"} or not gpus:
        reason = result.warnings[0] if result.warnings else result.status
        return "Unavailable", reason

    primary = gpus[0]
    headline = primary.get("model") or primary.get("vendor") or "GPU detected"
    details_parts: list[str] = []
    if primary.get("driver"):
        details_parts.append(f"Driver: {primary['driver']}")
    if len(gpus) > 1:
        details_parts.append(f"+{len(gpus) - 1} more")
    return str(headline), " | ".join(details_parts) if details_parts else "Driver unavailable"


def _render_sidebar(
    settings: Settings,
    health: OllamaHealth,
    tool_cache: dict[str, ToolResult],
) -> None:
    with st.sidebar:
        st.header("System Status")

        if health.connected:
            st.success(f"Ollama: Connected ({settings.ollama_base_url})")
        else:
            st.error("Ollama: Not running or unreachable")
            st.caption("Start Ollama locally with `ollama serve`.")

        if health.connected and health.model_available:
            st.info(f"Model: `{settings.ollama_model}` (Ready)")
        elif health.connected:
            st.warning(f"Model: `{settings.ollama_model}` (Not installed)")
            st.caption(f"Pull it with `ollama pull {settings.ollama_model}`.")
            if health.available_models:
                st.caption("Installed: " + ", ".join(f"`{m}`" for m in health.available_models[:5]))
        else:
            st.caption(f"Configured model: `{settings.ollama_model}`")

        st.divider()
        st.subheader("Actions")
        if st.button("Inspect hardware", use_container_width=True):
            with st.spinner("Running read-only hardware inspections..."):
                inspect_overview_tools(tool_cache)
            st.rerun()

        if st.button("Clear chat", use_container_width=True):
            st.session_state["messages"] = []
            st.session_state["tool_cache"] = {}
            st.rerun()

        st.divider()
        st.subheader("Tool Registry")
        for tool_name in list_tool_names():
            cached = tool_cache.get(tool_name)
            status_label = cached.status if cached is not None else "ready"
            st.caption(f"- `{tool_name}`: **{status_label}**")

        st.divider()
        st.caption(
            "Privacy: All inference runs locally via Ollama and read-only Python tools. "
            "No hardware inventory is sent to remote APIs."
        )


def _render_hardware_overview(tool_cache: dict[str, ToolResult]) -> None:
    st.subheader("Hardware Overview")
    col1, col2 = st.columns(2)
    col3, col4 = st.columns(2)

    cpu_head, cpu_sub = summarize_cpu_card(tool_cache.get("get_cpu_info"))
    mem_head, mem_sub = summarize_memory_card(tool_cache.get("get_memory_info"))
    sto_head, sto_sub = summarize_storage_card(tool_cache.get("get_storage_info"))
    gpu_head, gpu_sub = summarize_gpu_card(tool_cache.get("get_gpu_info"))

    with col1:
        with st.container(border=True):
            st.caption("CPU")
            st.markdown(f"**{cpu_head}**")
            st.caption(cpu_sub)

    with col2:
        with st.container(border=True):
            st.caption("Memory")
            st.markdown(f"**{mem_head}**")
            st.caption(mem_sub)

    with col3:
        with st.container(border=True):
            st.caption("Storage")
            st.markdown(f"**{sto_head}**")
            st.caption(sto_sub)

    with col4:
        with st.container(border=True):
            st.caption("GPU")
            st.markdown(f"**{gpu_head}**")
            st.caption(gpu_sub)


def _render_sources_expander(tool_results: list[dict[str, Any]]) -> None:
    if not tool_results:
        return
    with st.expander("Sources / inspected data"):
        for item in tool_results:
            tool_name = item.get("tool", "unknown")
            status = item.get("status", "unknown")
            sources = ", ".join(item.get("source") or []) or "None"
            observed_at = item.get("observed_at", "Unknown")
            st.markdown(f"**`{tool_name}`** — status: `{status}` | sources: `{sources}`")
            st.caption(f"Observed at: {observed_at}")
            warnings = item.get("warnings") or []
            for warn in warnings:
                st.warning(warn)
            st.json(item.get("data") or {})


def main() -> None:
    """Render the HardwareMind Streamlit application."""
    st.set_page_config(page_title="HardwareMind", layout="wide")
    _init_session_state()

    settings = load_settings()
    client = LocalOllamaClient(settings.ollama_base_url, settings.ollama_model)
    health = client.check_health()
    tool_cache: dict[str, ToolResult] = st.session_state["tool_cache"]

    _render_sidebar(settings, health, tool_cache)

    st.title("HardwareMind")
    st.caption("Your local AI hardware assistant")

    if not health.connected and health.error_message:
        st.error(health.error_message)
    elif not health.model_available and health.error_message:
        st.warning(health.error_message)

    _render_hardware_overview(tool_cache)
    st.divider()

    for message in st.session_state["messages"]:
        with st.chat_message(message["role"]):
            st.markdown(message["content"])
            if message["role"] == "assistant":
                _render_sources_expander(message.get("tool_results") or [])

    user_prompt = st.chat_input("Ask about your CPU, RAM, storage, GPU, OS, or battery...")
    if user_prompt:
        st.session_state["messages"].append({"role": "user", "content": user_prompt})
        with st.chat_message("user"):
            st.markdown(user_prompt)

        orchestrator = HardwareOrchestrator(client)
        with st.chat_message("assistant"):
            if not health.connected:
                reply = (
                    f"Cannot answer right now because local Ollama is unreachable at "
                    f"`{settings.ollama_base_url}`. Start Ollama with `ollama serve` and try again."
                )
                serialized_results: list[dict[str, Any]] = []
                st.error(reply)
            elif not health.model_available:
                reply = (
                    f"Configured model `{settings.ollama_model}` is not installed in Ollama. "
                    f"Run `ollama pull {settings.ollama_model}` and retry."
                )
                serialized_results = []
                st.warning(reply)
            else:
                with st.spinner("Inspecting hardware and generating response..."):
                    response = orchestrator.answer_question(
                        user_prompt,
                        history=st.session_state["messages"][:-1],
                        cached_results=tool_cache,
                    )
                reply = response.answer
                serialized_results = [r.model_dump() for r in response.tool_results]
                for res in response.tool_results:
                    tool_cache[res.tool] = res

                if response.error:
                    st.error(reply)
                else:
                    st.markdown(reply)
                _render_sources_expander(serialized_results)

        st.session_state["messages"].append(
            {
                "role": "assistant",
                "content": reply,
                "tool_results": serialized_results,
            }
        )


if __name__ == "__main__":
    main()
