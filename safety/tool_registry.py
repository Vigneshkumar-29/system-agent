"""Allow-listed tool registry, argument validation, and deterministic dispatch."""

from __future__ import annotations

from dataclasses import dataclass
from types import MappingProxyType
from typing import Any, Callable

from pydantic import BaseModel, ConfigDict, ValidationError

from ai.schemas import ToolCall, ToolResult
from hardware.battery import get_battery_info
from hardware.cpu import get_cpu_info
from hardware.gpu import get_gpu_info
from hardware.memory import get_memory_info
from hardware.os_info import get_os_info
from hardware.storage import get_storage_info


class EmptyToolArgs(BaseModel):
    """Strict empty-argument schema rejecting any unexpected parameters."""

    model_config = ConfigDict(extra="forbid")


@dataclass(frozen=True)
class RegisteredTool:
    """Metadata and implementation reference for one allow-listed inspection tool."""

    name: str
    description: str
    args_model: type[BaseModel]
    handler: Callable[[], ToolResult]
    is_dynamic: bool = False


TOOL_REGISTRY: MappingProxyType[str, RegisteredTool] = MappingProxyType(
    {
        "get_cpu_info": RegisteredTool(
            name="get_cpu_info",
            description=(
                "Inspect CPU model, vendor, architecture, logical CPUs, physical cores "
                "(when reliably derivable), sockets, clock limits, and virtualization."
            ),
            args_model=EmptyToolArgs,
            handler=get_cpu_info,
            is_dynamic=False,
        ),
        "get_memory_info": RegisteredTool(
            name="get_memory_info",
            description=(
                "Inspect total RAM, currently available RAM, free RAM, used RAM calculation, "
                "and swap totals from /proc/meminfo."
            ),
            args_model=EmptyToolArgs,
            handler=get_memory_info,
            is_dynamic=True,
        ),
        "get_storage_info": RegisteredTool(
            name="get_storage_info",
            description=(
                "Inspect physical block devices (disk capacity, model, rotational flag, "
                "evidenced transport such as nvme/sata) and mounted filesystem free space."
            ),
            args_model=EmptyToolArgs,
            handler=get_storage_info,
            is_dynamic=True,
        ),
        "get_gpu_info": RegisteredTool(
            name="get_gpu_info",
            description=(
                "Inspect GPU / display controllers (vendor, model, PCI ID, kernel driver) "
                "from lspci and /sys/class/drm."
            ),
            args_model=EmptyToolArgs,
            handler=get_gpu_info,
            is_dynamic=False,
        ),
        "get_os_info": RegisteredTool(
            name="get_os_info",
            description=(
                "Inspect Linux distribution name, version, kernel release, and machine "
                "architecture from /etc/os-release and uname."
            ),
            args_model=EmptyToolArgs,
            handler=get_os_info,
            is_dynamic=False,
        ),
        "get_battery_info": RegisteredTool(
            name="get_battery_info",
            description=(
                "Inspect laptop battery presence, charging status, capacity percentage, "
                "and energy/charge values from /sys/class/power_supply."
            ),
            args_model=EmptyToolArgs,
            handler=get_battery_info,
            is_dynamic=True,
        ),
    }
)


def list_tool_names() -> list[str]:
    """Return the sorted or registered allow-listed tool names."""
    return list(TOOL_REGISTRY.keys())


def is_dynamic_tool(tool_name: str) -> bool:
    """Return True if the tool measures dynamic state (RAM, disk free, battery)."""
    tool = TOOL_REGISTRY.get(tool_name)
    return bool(tool and tool.is_dynamic)


def get_ollama_tools() -> list[dict[str, Any]]:
    """Export registered tools in Ollama / OpenAI-compatible JSON tool schema format."""
    tools: list[dict[str, Any]] = []
    for tool in TOOL_REGISTRY.values():
        schema = tool.args_model.model_json_schema()
        parameters = {
            "type": "object",
            "properties": schema.get("properties", {}),
            "required": schema.get("required", []),
            "additionalProperties": False,
        }
        tools.append(
            {
                "type": "function",
                "function": {
                    "name": tool.name,
                    "description": tool.description,
                    "parameters": parameters,
                },
            }
        )
    return tools


def validate_tool_call(name: Any, arguments: Any = None) -> tuple[ToolCall | None, str | None]:
    """Validate a tool name and arguments against the allow-list and Pydantic schema."""
    if not isinstance(name, str) or not name.strip():
        return None, "Tool name must be a non-empty string."

    cleaned_name = name.strip()
    if cleaned_name not in TOOL_REGISTRY:
        return None, f"Unknown or disallowed tool '{cleaned_name}'."

    if arguments is None:
        normalized_args: dict[str, Any] = {}
    elif isinstance(arguments, dict):
        normalized_args = arguments
    else:
        return None, f"Tool arguments for '{cleaned_name}' must be a JSON object."

    spec = TOOL_REGISTRY[cleaned_name]
    try:
        validated_args = spec.args_model(**normalized_args)
    except ValidationError as exc:
        return None, f"Invalid arguments for tool '{cleaned_name}': {exc.errors()}"

    return ToolCall(name=cleaned_name, arguments=validated_args.model_dump()), None


def execute_tool(name: Any, arguments: Any = None) -> ToolResult:
    """Validate and deterministically dispatch an allow-listed inspection tool."""
    tool_call, error = validate_tool_call(name, arguments)
    if error is not None or tool_call is None:
        safe_name = name.strip() if isinstance(name, str) and name.strip() else "invalid_tool"
        return ToolResult(
            tool=safe_name,
            status="error",
            data={},
            source=[],
            warnings=[error or "Tool validation failed."],
        )

    spec = TOOL_REGISTRY[tool_call.name]
    try:
        return spec.handler()
    except Exception as exc:  # pragma: no cover - defensive guard
        return ToolResult(
            tool=spec.name,
            status="error",
            data={},
            source=[],
            warnings=[f"Unexpected tool execution error: {exc}"],
        )
