"""UI and helper tests for the Streamlit application (app.py)."""

from __future__ import annotations

from pathlib import Path
import unittest
from unittest.mock import MagicMock, patch

from streamlit.testing.v1 import AppTest

import app
from ai.ollama_client import OllamaHealth
from ai.orchestrator import OrchestratorResponse
from ai.schemas import ToolCall, ToolResult

APP_PATH = str(Path(__file__).resolve().parent.parent / "app.py")


class TestAppCardSummaries(unittest.TestCase):
    """Verify hardware overview card formatters handle ready, valid, and unavailable states."""

    def test_cards_handle_none_and_unavailable(self) -> None:
        self.assertEqual(app.summarize_cpu_card(None)[0], "Not inspected")
        self.assertEqual(app.summarize_memory_card(None)[0], "Not inspected")
        self.assertEqual(app.summarize_storage_card(None)[0], "Not inspected")
        self.assertEqual(app.summarize_gpu_card(None)[0], "Not inspected")

        unavail = ToolResult(
            tool="get_gpu_info",
            status="unavailable",
            data={"gpus": []},
            warnings=["No GPU devices found."],
        )
        head, sub = app.summarize_gpu_card(unavail)
        self.assertEqual(head, "Unavailable")
        self.assertIn("No GPU", sub)

    def test_cards_format_populated_results(self) -> None:
        cpu_res = ToolResult(
            tool="get_cpu_info",
            status="success",
            data={
                "model_name": "Ryzen 7 5800U",
                "core_count": 8,
                "logical_cpu_count": 16,
                "architecture": "x86_64",
            },
        )
        head, sub = app.summarize_cpu_card(cpu_res)
        self.assertEqual(head, "Ryzen 7 5800U")
        self.assertIn("8 cores", sub)
        self.assertIn("16 logical CPUs", sub)

        mem_res = ToolResult(
            tool="get_memory_info",
            status="success",
            data={"total_bytes": 16 * 1024**3, "available_bytes": 8 * 1024**3},
        )
        m_head, m_sub = app.summarize_memory_card(mem_res)
        self.assertEqual(m_head, "16.00 GiB total")
        self.assertEqual(m_sub, "Available: 8.00 GiB")


class TestStreamlitAppRendering(unittest.TestCase):
    """Verify Streamlit app.py renders cleanly across Ollama offline and online states."""

    @patch("ai.ollama_client.LocalOllamaClient")
    def test_renders_ollama_offline_state_without_crashing(self, mock_client_cls: MagicMock) -> None:
        instance = mock_client_cls.return_value
        instance.check_health.return_value = OllamaHealth(
            connected=False,
            model_available=False,
            configured_model="llama3.1",
            error_message="Cannot connect to local Ollama at http://localhost:11434.",
        )

        at = AppTest.from_file(APP_PATH)
        at.run()

        self.assertFalse(at.exception)
        titles = [t.value for t in at.title]
        self.assertIn("HardwareMind", titles)
        errors = [e.value for e in at.error]
        self.assertTrue(any("Cannot connect to local Ollama" in msg for msg in errors))

    @patch("ai.orchestrator.HardwareOrchestrator")
    @patch("safety.tool_registry.execute_tool")
    @patch("ai.ollama_client.LocalOllamaClient")
    def test_inspect_button_and_chat_round_trip(
        self,
        mock_client_cls: MagicMock,
        mock_exec: MagicMock,
        mock_orch_cls: MagicMock,
    ) -> None:
        instance = mock_client_cls.return_value
        instance.check_health.return_value = OllamaHealth(
            connected=True,
            model_available=True,
            configured_model="llama3.1",
            available_models=["llama3.1:latest"],
        )
        mock_exec.side_effect = lambda name, _args: ToolResult(
            tool=name,
            status="success",
            data={
                "model_name": "Test CPU",
                "total_bytes": 16 * 1024**3,
                "available_bytes": 10 * 1024**3,
                "devices": [{"device_type": "disk", "size_bytes": 500 * 1024**3}],
                "filesystems": [{"mountpoint": "/", "free_bytes": 250 * 1024**3}],
                "gpus": [{"model": "Intel Iris Xe", "driver": "i915"}],
            },
            source=["mock"],
        )
        mock_orch_cls.return_value.answer_question.return_value = OrchestratorResponse(
            answer="You have 16.00 GiB total RAM and 10.00 GiB available.",
            tool_calls=[ToolCall(name="get_memory_info", arguments={})],
            tool_results=[
                ToolResult(
                    tool="get_memory_info",
                    status="success",
                    data={"total_bytes": 16 * 1024**3, "available_bytes": 10 * 1024**3},
                    source=["/proc/meminfo"],
                )
            ],
        )

        at = AppTest.from_file(APP_PATH)
        at.run()
        self.assertFalse(at.exception)

        # Click "Inspect hardware" in sidebar
        inspect_btn = next(b for b in at.sidebar.button if b.label == "Inspect hardware")
        inspect_btn.click().run()
        self.assertFalse(at.exception)
        self.assertEqual(mock_exec.call_count, 4)

        # Submit a chat question
        at.chat_input[0].set_value("How much RAM do I have?").run()
        self.assertFalse(at.exception)
        self.assertEqual(len(at.session_state["messages"]), 2)
        self.assertIn("16.00 GiB", at.session_state["messages"][1]["content"])


if __name__ == "__main__":
    unittest.main()
