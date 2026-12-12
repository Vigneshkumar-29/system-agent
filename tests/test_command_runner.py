"""Unit and security tests for Phase 1 (command runner, settings, and schemas).

Written using unittest.TestCase so both `pytest` and `python -m unittest`
can execute the exact same suite without extra dependencies.
"""

from __future__ import annotations

import os
import subprocess
import unittest
from unittest.mock import MagicMock, patch

from pydantic import ValidationError

from ai.schemas import ToolCall, ToolResult
from config.settings import load_settings
from safety.command_runner import ALLOWED_COMMANDS, run_fixed_command


class TestSafeCommandRunner(unittest.TestCase):
    """Verify fixed-template execution, error handling, and shell-safety rules."""

    def test_allowed_commands_is_immutable_and_shell_free(self) -> None:
        with self.assertRaises(TypeError):
            ALLOWED_COMMANDS["evil"] = ("rm", "-rf", "/")  # type: ignore[index]

        forbidden_tokens = {"sudo", "sh", "bash", "zsh", "|", ">", ">>", "<", "&&", ";"}
        for key, argv in ALLOWED_COMMANDS.items():
            self.assertIsInstance(argv, tuple, msg=f"{key} must use an immutable tuple")
            self.assertGreater(len(argv), 0)
            for token in argv:
                self.assertNotIn(token, forbidden_tokens)

    @patch("safety.command_runner.subprocess.run")
    def test_valid_fixed_command_runs_with_shell_false(self, mock_run: MagicMock) -> None:
        mock_run.return_value = subprocess.CompletedProcess(
            args=["lscpu"],
            returncode=0,
            stdout="Architecture: x86_64\n",
            stderr="",
        )

        result = run_fixed_command("lscpu", timeout_seconds=3.0, max_output_bytes=1024)

        self.assertEqual(result.status, "success")
        self.assertEqual(result.returncode, 0)
        self.assertEqual(result.executable, "lscpu")
        self.assertIn("x86_64", result.stdout)
        self.assertFalse(result.truncated)

        mock_run.assert_called_once()
        call_args, call_kwargs = mock_run.call_args
        self.assertEqual(call_args[0], ["lscpu"])
        self.assertIs(call_kwargs["shell"], False)
        self.assertEqual(call_kwargs["timeout"], 3.0)
        self.assertTrue(call_kwargs["capture_output"])

    @patch("safety.command_runner.subprocess.run")
    def test_disallowed_or_shell_like_commands_never_execute(self, mock_run: MagicMock) -> None:
        bad_inputs: list[object] = [
            "rm -rf /",
            "sudo dmidecode",
            "lscpu | grep Model",
            "lscpu && whoami",
            "/bin/sh",
            "",
            None,
            123,
        ]
        for bad_key in bad_inputs:
            result = run_fixed_command(bad_key)  # type: ignore[arg-type]
            self.assertEqual(result.status, "error")
            self.assertEqual(result.error_type, "disallowed_command")

        mock_run.assert_not_called()

    @patch("safety.command_runner.subprocess.run", side_effect=FileNotFoundError("not found"))
    def test_missing_executable_returns_unavailable(self, _mock_run: MagicMock) -> None:
        result = run_fixed_command("lscpu")

        self.assertEqual(result.status, "unavailable")
        self.assertEqual(result.error_type, "missing_executable")
        self.assertEqual(result.executable, "lscpu")

    @patch("safety.command_runner.subprocess.run", side_effect=PermissionError("denied"))
    def test_permission_error_returns_permission_denied(self, _mock_run: MagicMock) -> None:
        result = run_fixed_command("lspci")

        self.assertEqual(result.status, "permission_denied")
        self.assertEqual(result.error_type, "permission_denied")

    @patch(
        "safety.command_runner.subprocess.run",
        side_effect=subprocess.TimeoutExpired(cmd=["lsblk"], timeout=2.0),
    )
    def test_timeout_returns_error(self, _mock_run: MagicMock) -> None:
        result = run_fixed_command("lsblk_json", timeout_seconds=2.0)

        self.assertEqual(result.status, "error")
        self.assertEqual(result.error_type, "timeout")
        self.assertIn("timed out", result.error_message or "")

    @patch("safety.command_runner.subprocess.run")
    def test_non_zero_exit_code_returns_error(self, mock_run: MagicMock) -> None:
        mock_run.return_value = subprocess.CompletedProcess(
            args=["lspci", "-nnk"],
            returncode=1,
            stdout="",
            stderr="lspci: some error",
        )

        result = run_fixed_command("lspci")

        self.assertEqual(result.status, "error")
        self.assertEqual(result.returncode, 1)
        self.assertEqual(result.error_type, "non_zero_exit")

    @patch("safety.command_runner.subprocess.run")
    def test_non_zero_exit_with_permission_message_maps_to_permission_denied(
        self, mock_run: MagicMock
    ) -> None:
        mock_run.return_value = subprocess.CompletedProcess(
            args=["lspci", "-nnk"],
            returncode=1,
            stdout="",
            stderr="pcilib: Cannot open /sys/bus/pci/devices: Permission denied",
        )

        result = run_fixed_command("lspci")

        self.assertEqual(result.status, "permission_denied")
        self.assertEqual(result.error_type, "permission_denied")

    @patch("safety.command_runner.subprocess.run")
    def test_output_exceeding_limit_is_truncated(self, mock_run: MagicMock) -> None:
        mock_run.return_value = subprocess.CompletedProcess(
            args=["lscpu"],
            returncode=0,
            stdout="A" * 100,
            stderr="",
        )

        result = run_fixed_command("lscpu", max_output_bytes=20)

        self.assertEqual(result.status, "success")
        self.assertTrue(result.truncated)
        self.assertLessEqual(len(result.stdout.encode("utf-8")), 20)


class TestPhase1SettingsAndSchemas(unittest.TestCase):
    """Verify environment configuration and Pydantic envelope validation."""

    def test_load_settings_defaults_and_overrides(self) -> None:
        env_overrides = {
            "OLLAMA_BASE_URL": "http://127.0.0.1:11434/",
            "OLLAMA_MODEL": "qwen2.5:7b",
            "COMMAND_TIMEOUT_SECONDS": "8",
            "MAX_COMMAND_OUTPUT_BYTES": "4096",
            "DEBUG_LOGGING": "true",
        }
        with patch.dict(os.environ, env_overrides, clear=False):
            settings = load_settings(load_env_file=False)

        self.assertEqual(settings.ollama_base_url, "http://127.0.0.1:11434")
        self.assertEqual(settings.ollama_model, "qwen2.5:7b")
        self.assertEqual(settings.command_timeout_seconds, 8.0)
        self.assertEqual(settings.max_command_output_bytes, 4096)
        self.assertTrue(settings.debug_logging)

    def test_invalid_ollama_url_raises_validation_error(self) -> None:
        with patch.dict(os.environ, {"OLLAMA_BASE_URL": "ftp://invalid"}, clear=False):
            with self.assertRaises(ValidationError):
                load_settings(load_env_file=False)

    def test_tool_call_rejects_extra_fields(self) -> None:
        with self.assertRaises(ValidationError):
            ToolCall(name="get_cpu_info", arguments={}, shell_cmd="whoami")  # type: ignore[call-arg]

    def test_tool_result_envelope_validates_status(self) -> None:
        ok = ToolResult(tool="get_cpu_info", status="unavailable", warnings=["missing lscpu"])
        self.assertEqual(ok.status, "unavailable")
        self.assertTrue(ok.observed_at)

        with self.assertRaises(ValidationError):
            ToolResult(tool="get_cpu_info", status="unknown_status")  # type: ignore[arg-type]


if __name__ == "__main__":
    unittest.main()
