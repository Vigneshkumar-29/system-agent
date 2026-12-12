"""Unit tests for hardware.storage."""

from __future__ import annotations

import json
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from hardware.storage import get_storage_info, parse_lsblk_json
from safety.command_runner import CommandResult

VALID_LSBLK_JSON = json.dumps(
    {
        "blockdevices": [
            {
                "name": "nvme0n1",
                "type": "disk",
                "size": 512110190592,
                "model": "Samsung SSD 980",
                "rota": False,
                "tran": "nvme",
                "mountpoints": [None],
                "children": [
                    {
                        "name": "nvme0n1p1",
                        "type": "part",
                        "size": 511000000000,
                        "model": None,
                        "rota": False,
                        "tran": "nvme",
                        "mountpoints": ["/"],
                    }
                ],
            },
            {
                "name": "sda",
                "type": "disk",
                "size": 1000204886016,
                "model": "WDC WD10EZEX",
                "rota": True,
                "tran": "sata",
                "mountpoint": None,
            },
            {
                "name": "vda",
                "type": "disk",
                "size": 42949672960,
                "model": None,
                "rota": None,
                "tran": None,
                "mountpoint": None,
            },
        ]
    }
)


class TestStorageInspector(unittest.TestCase):
    """Verify lsblk JSON parsing, transport evidence rules, and error handling."""

    def test_parse_valid_lsblk_json_preserves_evidence_and_unknowns(self) -> None:
        devices, warnings = parse_lsblk_json(VALID_LSBLK_JSON, sys_block_root=Path("/nonexistent"))
        self.assertEqual(warnings, [])
        self.assertEqual(len(devices), 4)

        nvme = devices[0]
        self.assertEqual(nvme["device_name"], "nvme0n1")
        self.assertEqual(nvme["transport"], "nvme")
        self.assertIs(nvme["rotational"], False)

        part = devices[1]
        self.assertEqual(part["device_name"], "nvme0n1p1")
        self.assertEqual(part["mountpoints"], ["/"])

        hdd = devices[2]
        self.assertEqual(hdd["transport"], "sata")
        self.assertIs(hdd["rotational"], True)

        # Virtual/unknown disk must NOT be guessed as SSD/NVMe/SATA
        unknown_disk = devices[3]
        self.assertEqual(unknown_disk["device_name"], "vda")
        self.assertIsNone(unknown_disk["transport"])
        self.assertIsNone(unknown_disk["rotational"])

    def test_malformed_lsblk_json_handled_cleanly(self) -> None:
        devices, warnings = parse_lsblk_json("{not valid json")
        self.assertEqual(devices, [])
        self.assertTrue(any("Malformed lsblk JSON" in w for w in warnings))

    @patch("hardware.storage.shutil.disk_usage")
    @patch("hardware.storage.run_fixed_command")
    def test_get_storage_info_separates_disks_and_filesystems(
        self,
        mock_cmd: object,
        mock_disk_usage: object,
    ) -> None:
        mock_cmd.return_value = CommandResult(  # type: ignore[attr-defined]
            command_key="lsblk_json",
            executable="lsblk",
            status="success",
            returncode=0,
            stdout=VALID_LSBLK_JSON,
        )
        mock_disk_usage.return_value = SimpleNamespace(
            total=500_000_000_000,
            used=200_000_000_000,
            free=300_000_000_000,
        )

        result = get_storage_info(sys_block_root="/nonexistent")
        self.assertEqual(result.status, "success")
        self.assertEqual(len(result.data["devices"]), 4)
        self.assertEqual(len(result.data["filesystems"]), 1)
        self.assertEqual(result.data["filesystems"][0]["mountpoint"], "/")
        self.assertEqual(result.data["filesystems"][0]["free_bytes"], 300_000_000_000)

    @patch("hardware.storage.run_fixed_command")
    def test_get_storage_info_missing_lsblk(self, mock_cmd: object) -> None:
        mock_cmd.return_value = CommandResult(  # type: ignore[attr-defined]
            command_key="lsblk_json",
            executable="lsblk",
            status="unavailable",
            error_type="missing_executable",
            error_message="Executable 'lsblk' was not found.",
        )
        result = get_storage_info(sys_block_root="/nonexistent")
        self.assertEqual(result.status, "unavailable")


if __name__ == "__main__":
    unittest.main()
