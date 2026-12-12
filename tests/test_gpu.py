"""Unit tests for hardware.gpu."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from hardware.gpu import get_gpu_info, parse_lspci_output
from safety.command_runner import CommandResult

SAMPLE_MULTI_GPU_LSPCI = """00:00.0 Host bridge [0600]: Intel Corporation Device [8086:4621] (rev 02)
\tSubsystem: Lenovo Device [17aa:22f0]
00:02.0 VGA compatible controller [0300]: Intel Corporation Alder Lake-P Integrated Graphics Controller [8086:46a6] (rev 0c)
\tSubsystem: Lenovo Device [17aa:22f0]
\tKernel driver in use: i915
01:00.0 3D controller [0302]: NVIDIA Corporation GA107M [GeForce RTX 3050 Mobile] [10de:25a2] (rev a1)
\tKernel driver in use: nvidia
"""

NO_GPU_LSPCI = """00:00.0 Host bridge [0600]: Intel Corporation Device [8086:1234]
00:1f.3 Audio device [0403]: Intel Corporation Audio [8086:51c8]
"""


class TestGpuInspector(unittest.TestCase):
    """Verify GPU parsing for multi-GPU, no-GPU, and sysfs fallback cases."""

    def test_parse_multiple_gpus(self) -> None:
        gpus = parse_lspci_output(SAMPLE_MULTI_GPU_LSPCI)
        self.assertEqual(len(gpus), 2)

        self.assertEqual(gpus[0]["vendor"], "Intel")
        self.assertEqual(gpus[0]["pci_id"], "8086:46a6")
        self.assertEqual(gpus[0]["driver"], "i915")
        self.assertIsNone(gpus[0]["classification"])

        self.assertEqual(gpus[1]["vendor"], "NVIDIA")
        self.assertEqual(gpus[1]["pci_id"], "10de:25a2")
        self.assertEqual(gpus[1]["driver"], "nvidia")
        self.assertEqual(gpus[1]["classification"], "discrete")

    @patch("hardware.gpu.run_fixed_command")
    def test_no_gpu_returns_unavailable(self, mock_cmd: object) -> None:
        mock_cmd.return_value = CommandResult(  # type: ignore[attr-defined]
            command_key="lspci",
            executable="lspci",
            status="success",
            returncode=0,
            stdout=NO_GPU_LSPCI,
        )
        result = get_gpu_info(drm_root="/nonexistent/drm")
        self.assertEqual(result.status, "unavailable")
        self.assertEqual(result.data["gpus"], [])

    @patch("hardware.gpu.run_fixed_command")
    def test_sysfs_drm_fallback_when_lspci_missing(self, mock_cmd: object) -> None:
        mock_cmd.return_value = CommandResult(  # type: ignore[attr-defined]
            command_key="lspci",
            executable="lspci",
            status="unavailable",
            error_type="missing_executable",
            error_message="Executable 'lspci' was not found.",
        )
        with tempfile.TemporaryDirectory() as tmpdir:
            dev_dir = Path(tmpdir) / "card0" / "device"
            dev_dir.mkdir(parents=True)
            (dev_dir / "vendor").write_text("0x1002\n", encoding="utf-8")
            (dev_dir / "device").write_text("0x73df\n", encoding="utf-8")
            (dev_dir / "uevent").write_text(
                "DRIVER=amdgpu\nPCI_SLOT_NAME=0000:03:00.0\n", encoding="utf-8"
            )

            result = get_gpu_info(drm_root=tmpdir)

        self.assertEqual(result.status, "partial")
        self.assertEqual(len(result.data["gpus"]), 1)
        gpu = result.data["gpus"][0]
        self.assertEqual(gpu["vendor"], "AMD")
        self.assertEqual(gpu["driver"], "amdgpu")
        self.assertEqual(gpu["pci_id"], "1002:73df")
        self.assertIsNone(gpu["model"])


if __name__ == "__main__":
    unittest.main()
