"""Unit tests for hardware.cpu."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from hardware.cpu import get_cpu_info, parse_lscpu_output, parse_proc_cpuinfo
from safety.command_runner import CommandResult

SAMPLE_LSCPU = """Architecture:            x86_64
CPU op-mode(s):          32-bit, 64-bit
Vendor ID:               GenuineIntel
Model name:              12th Gen Intel(R) Core(TM) i7-1260P
CPU(s):                  16
Thread(s) per core:      2
Core(s) per socket:      12
Socket(s):               1
Virtualization:          VT-x
CPU max MHz:             4700.0000
CPU min MHz:             400.0000
"""

INCOMPLETE_LSCPU = """Architecture:            aarch64
Vendor ID:               ARM
Model name:              Cortex-A72
CPU(s):                  4
Core(s) per socket:      -
Socket(s):               1
"""

SAMPLE_PROC_CPUINFO = """processor\t: 0
vendor_id\t: AuthenticAMD
model name\t: AMD Ryzen 7 5800U
cpu MHz\t\t: 1900.123
physical id\t: 0
cpu cores\t: 8

processor\t: 1
vendor_id\t: AuthenticAMD
model name\t: AMD Ryzen 7 5800U
cpu MHz\t\t: 2100.456
physical id\t: 0
cpu cores\t: 8
"""


class TestCpuInspector(unittest.TestCase):
    """Verify CPU parsing, fallback behavior, and core-count safety."""

    def test_parse_valid_lscpu_output(self) -> None:
        data, warnings = parse_lscpu_output(SAMPLE_LSCPU)
        self.assertEqual(warnings, [])
        self.assertEqual(data["vendor"], "GenuineIntel")
        self.assertEqual(data["model_name"], "12th Gen Intel(R) Core(TM) i7-1260P")
        self.assertEqual(data["architecture"], "x86_64")
        self.assertEqual(data["logical_cpu_count"], 16)
        self.assertEqual(data["core_count"], 12)
        self.assertEqual(data["threads_per_core"], 2)
        self.assertEqual(data["sockets"], 1)
        self.assertEqual(data["virtualization"], "VT-x")
        self.assertEqual(data["frequency"]["max_mhz"], 4700.0)
        self.assertEqual(data["frequency"]["source"], "lscpu")

    def test_incomplete_lscpu_returns_null_core_count_with_warning(self) -> None:
        data, warnings = parse_lscpu_output(INCOMPLETE_LSCPU)
        self.assertEqual(data["logical_cpu_count"], 4)
        self.assertIsNone(data["core_count"])
        self.assertTrue(any("Physical core count" in w for w in warnings))

    @patch("hardware.cpu.run_fixed_command")
    def test_get_cpu_info_uses_proc_cpuinfo_fallback(self, mock_cmd: object) -> None:
        mock_cmd.return_value = CommandResult(  # type: ignore[attr-defined]
            command_key="lscpu",
            executable="lscpu",
            status="unavailable",
            error_type="missing_executable",
            error_message="Executable 'lscpu' was not found.",
        )
        with tempfile.TemporaryDirectory() as tmpdir:
            cpuinfo = Path(tmpdir) / "cpuinfo"
            cpuinfo.write_text(SAMPLE_PROC_CPUINFO, encoding="utf-8")

            result = get_cpu_info(proc_cpuinfo_path=str(cpuinfo))

        self.assertEqual(result.status, "partial")
        self.assertEqual(result.data["model_name"], "AMD Ryzen 7 5800U")
        self.assertEqual(result.data["logical_cpu_count"], 2)
        self.assertEqual(result.data["core_count"], 8)
        self.assertEqual(result.data["frequency"]["source"], "/proc/cpuinfo")

    @patch("hardware.cpu.run_fixed_command")
    def test_get_cpu_info_unavailable_when_both_sources_missing(self, mock_cmd: object) -> None:
        mock_cmd.return_value = CommandResult(  # type: ignore[attr-defined]
            command_key="lscpu",
            executable="lscpu",
            status="unavailable",
            error_type="missing_executable",
            error_message="Executable 'lscpu' was not found.",
        )
        result = get_cpu_info(proc_cpuinfo_path="/nonexistent/proc/cpuinfo")
        self.assertEqual(result.status, "unavailable")
        self.assertEqual(result.data, {})

    def test_parse_proc_cpuinfo_without_cores_keeps_core_count_null(self) -> None:
        minimal = "processor\t: 0\nmodel name\t: Virtual CPU\n"
        data, warnings = parse_proc_cpuinfo(minimal)
        self.assertEqual(data["logical_cpu_count"], 1)
        self.assertIsNone(data["core_count"])
        self.assertTrue(any("Physical core count" in w for w in warnings))


if __name__ == "__main__":
    unittest.main()
