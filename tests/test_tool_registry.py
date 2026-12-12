"""Security and validation tests for safety.tool_registry."""

from __future__ import annotations

import unittest
from unittest.mock import MagicMock, patch

from ai.schemas import ToolResult
from safety.tool_registry import (
    TOOL_REGISTRY,
    RegisteredTool,
    execute_tool,
    get_ollama_tools,
    is_dynamic_tool,
    list_tool_names,
    validate_tool_call,
)


class TestToolRegistry(unittest.TestCase):
    """Verify allow-list enforcement, schema generation, and rejection of unsafe inputs."""

    def test_expected_mvp_tools_are_registered_and_immutable(self) -> None:
        names = set(list_tool_names())
        self.assertEqual(
            names,
            {
                "get_cpu_info",
                "get_memory_info",
                "get_storage_info",
                "get_gpu_info",
                "get_os_info",
                "get_battery_info",
            },
        )
        with self.assertRaises(TypeError):
            TOOL_REGISTRY["run_shell"] = TOOL_REGISTRY["get_cpu_info"]  # type: ignore[index]

    def test_ollama_tool_schemas_forbid_additional_properties(self) -> None:
        schemas = get_ollama_tools()
        self.assertEqual(len(schemas), 6)
        for item in schemas:
            self.assertEqual(item["type"], "function")
            fn = item["function"]
            self.assertIn(fn["name"], TOOL_REGISTRY)
            self.assertTrue(fn["description"])
            self.assertFalse(fn["parameters"]["additionalProperties"])

    def test_dynamic_tool_classification(self) -> None:
        self.assertTrue(is_dynamic_tool("get_memory_info"))
        self.assertTrue(is_dynamic_tool("get_storage_info"))
        self.assertTrue(is_dynamic_tool("get_battery_info"))
        self.assertFalse(is_dynamic_tool("get_cpu_info"))
        self.assertFalse(is_dynamic_tool("get_gpu_info"))
        self.assertFalse(is_dynamic_tool("get_os_info"))
        self.assertFalse(is_dynamic_tool("nonexistent_tool"))

    def test_valid_dispatch_executes_registered_handler(self) -> None:
        fake_result = ToolResult(
            tool="get_cpu_info",
            status="success",
            data={"model_name": "Test CPU"},
            source=["lscpu"],
        )
        patched_handler = MagicMock(return_value=fake_result)
        orig_spec = TOOL_REGISTRY["get_cpu_info"]
        fake_registry = {
            **dict(TOOL_REGISTRY),
            "get_cpu_info": RegisteredTool(
                name=orig_spec.name,
                description=orig_spec.description,
                args_model=orig_spec.args_model,
                handler=patched_handler,
                is_dynamic=orig_spec.is_dynamic,
            ),
        }

        with patch("safety.tool_registry.TOOL_REGISTRY", fake_registry):
            res_empty = execute_tool("get_cpu_info", {})
            res_none = execute_tool("get_cpu_info", None)

        self.assertEqual(res_empty.status, "success")
        self.assertEqual(res_empty.data["model_name"], "Test CPU")
        self.assertEqual(res_none.status, "success")
        self.assertEqual(patched_handler.call_count, 2)

    def test_unknown_and_shell_like_tool_names_are_rejected(self) -> None:
        unsafe_names: list[object] = [
            "run_command",
            "bash",
            "sh",
            "sudo",
            "rm -rf /",
            "lscpu | grep Model",
            "/usr/bin/lscpu",
            "get_firmware_memory_info",
            "",
            "   ",
            None,
            42,
        ]
        for bad_name in unsafe_names:
            call, err = validate_tool_call(bad_name, {})
            self.assertIsNone(call)
            self.assertIsNotNone(err)

            result = execute_tool(bad_name, {})
            self.assertEqual(result.status, "error")
            self.assertTrue(result.warnings)

    def test_unexpected_or_malformed_arguments_are_rejected(self) -> None:
        bad_args: list[object] = [
            {"command": "whoami"},
            {"executable": "/bin/sh"},
            {"sudo": True},
            {"extra_flag": 1},
            "--help",
            ["arg1"],
            123,
        ]
        for args in bad_args:
            call, err = validate_tool_call("get_memory_info", args)
            self.assertIsNone(call)
            self.assertIsNotNone(err)

            result = execute_tool("get_memory_info", args)
            self.assertEqual(result.status, "error")
            self.assertEqual(result.tool, "get_memory_info")
            self.assertTrue(result.warnings)


if __name__ == "__main__":
    unittest.main()
