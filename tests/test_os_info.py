"""Unit tests for hardware.os_info."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from hardware.os_info import get_os_info, parse_os_release, parse_uname_output
from safety.command_runner import CommandResult

SAMPLE_OS_RELEASE = """PRETTY_NAME="Ubuntu 24.04.1 LTS"
NAME="Ubuntu"
VERSION_ID="24.04"
VERSION="24.04.1 LTS (Noble Numbat)"
ID=ubuntu
"""


class TestOsInspector(unittest.TestCase):
    """Verify /etc/os-release and uname parsing."""

    def test_parse_os_release_and_uname(self) -> None:
        os_data = parse_os_release(SAMPLE_OS_RELEASE)
        self.assertEqual(os_data["distribution"], "Ubuntu")
        self.assertEqual(os_data["version"], "24.04")
        self.assertEqual(os_data["pretty_name"], "Ubuntu 24.04.1 LTS")

        uname_data = parse_uname_output("Linux 6.6.36-microsoft-standard-WSL2 x86_64\n")
        self.assertEqual(uname_data["kernel_name"], "Linux")
        self.assertEqual(uname_data["kernel_release"], "6.6.36-microsoft-standard-WSL2")
        self.assertEqual(uname_data["machine_architecture"], "x86_64")

    @patch("hardware.os_info.run_fixed_command")
    def test_get_os_info_success(self, mock_cmd: object) -> None:
        mock_cmd.return_value = CommandResult(  # type: ignore[attr-defined]
            command_key="uname",
            executable="uname",
            status="success",
            returncode=0,
            stdout="Linux 6.8.0-45-generic x86_64\n",
        )
        with tempfile.TemporaryDirectory() as tmpdir:
            os_rel = Path(tmpdir) / "os-release"
            os_rel.write_text(SAMPLE_OS_RELEASE, encoding="utf-8")
            result = get_os_info(os_release_path=str(os_rel))

        self.assertEqual(result.status, "success")
        self.assertEqual(result.data["distribution"], "Ubuntu")
        self.assertEqual(result.data["kernel_release"], "6.8.0-45-generic")

    @patch("hardware.os_info.run_fixed_command")
    def test_get_os_info_unavailable_when_both_missing(self, mock_cmd: object) -> None:
        mock_cmd.return_value = CommandResult(  # type: ignore[attr-defined]
            command_key="uname",
            executable="uname",
            status="unavailable",
            error_type="missing_executable",
            error_message="Executable 'uname' was not found.",
        )
        result = get_os_info(os_release_path="/nonexistent/os-release")
        self.assertEqual(result.status, "unavailable")
        self.assertEqual(result.data, {})


if __name__ == "__main__":
    unittest.main()
