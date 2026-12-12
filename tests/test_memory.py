"""Unit tests for hardware.memory and utils.formatting."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from hardware.memory import get_memory_info, parse_proc_meminfo
from safety.command_runner import CommandResult
from utils.formatting import bytes_to_gib, format_bytes

SAMPLE_MEMINFO = """MemTotal:       16384000 kB
MemFree:         2048000 kB
MemAvailable:    8192000 kB
Buffers:          512000 kB
Cached:          4096000 kB
SwapTotal:       4194304 kB
SwapFree:        4000000 kB
"""


class TestMemoryInspector(unittest.TestCase):
    """Verify /proc/meminfo parsing and available-vs-free semantics."""

    def test_parse_realistic_meminfo(self) -> None:
        data, warnings = parse_proc_meminfo(SAMPLE_MEMINFO)
        self.assertEqual(data["total_bytes"], 16384000 * 1024)
        self.assertEqual(data["available_bytes"], 8192000 * 1024)
        self.assertEqual(data["free_bytes"], 2048000 * 1024)
        self.assertNotEqual(data["available_bytes"], data["free_bytes"])
        self.assertEqual(data["used_bytes"], (16384000 - 8192000) * 1024)
        self.assertEqual(data["used_calculation"], "MemTotal - MemAvailable")
        self.assertEqual(data["swap_total_bytes"], 4194304 * 1024)
        self.assertEqual(data["swap_free_bytes"], 4000000 * 1024)
        self.assertIsNone(data["dimm_slots"])
        self.assertTrue(any("DIMM" in w for w in warnings))

    def test_missing_memavailable_falls_back_to_memfree_with_warning(self) -> None:
        old_kernel_meminfo = "MemTotal: 4096000 kB\nMemFree: 1024000 kB\n"
        data, warnings = parse_proc_meminfo(old_kernel_meminfo)
        self.assertEqual(data["used_bytes"], (4096000 - 1024000) * 1024)
        self.assertIn("MemFree", data["used_calculation"])
        self.assertTrue(any("MemAvailable was absent" in w for w in warnings))

    def test_get_memory_info_reads_file(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            meminfo = Path(tmpdir) / "meminfo"
            meminfo.write_text(SAMPLE_MEMINFO, encoding="utf-8")
            result = get_memory_info(meminfo_path=str(meminfo))

        self.assertEqual(result.status, "success")
        self.assertEqual(result.data["total_bytes"], 16384000 * 1024)

    @patch("hardware.memory.run_fixed_command")
    def test_get_memory_info_unavailable_when_missing(self, mock_cmd: object) -> None:
        mock_cmd.return_value = CommandResult(  # type: ignore[attr-defined]
            command_key="free_bytes",
            executable="free",
            status="unavailable",
            error_type="missing_executable",
            error_message="Executable 'free' was not found.",
        )
        result = get_memory_info(meminfo_path="/nonexistent/meminfo")
        self.assertEqual(result.status, "unavailable")
        self.assertEqual(result.data, {})


class TestFormatting(unittest.TestCase):
    """Verify human-readable byte formatting helpers."""

    def test_format_bytes_and_gib(self) -> None:
        self.assertEqual(format_bytes(None), "Unavailable")
        self.assertEqual(format_bytes(512), "512 B")
        self.assertEqual(format_bytes(16 * 1024**3), "16.00 GiB")
        self.assertEqual(bytes_to_gib(16 * 1024**3), 16.0)
        self.assertIsNone(bytes_to_gib(None))


if __name__ == "__main__":
    unittest.main()
