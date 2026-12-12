"""Unit tests for hardware.battery."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from hardware.battery import get_battery_info


class TestBatteryInspector(unittest.TestCase):
    """Verify sysfs battery inspection for laptops and desktops."""

    def test_laptop_battery_detected_and_ac_ignored(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)

            ac_dir = root / "AC"
            ac_dir.mkdir()
            (ac_dir / "type").write_text("Mains\n", encoding="utf-8")
            (ac_dir / "online").write_text("0\n", encoding="utf-8")

            bat_dir = root / "BAT0"
            bat_dir.mkdir()
            (bat_dir / "type").write_text("Battery\n", encoding="utf-8")
            (bat_dir / "present").write_text("1\n", encoding="utf-8")
            (bat_dir / "status").write_text("Discharging\n", encoding="utf-8")
            (bat_dir / "capacity").write_text("74\n", encoding="utf-8")
            (bat_dir / "energy_now").write_text("37000000\n", encoding="utf-8")
            (bat_dir / "energy_full").write_text("50000000\n", encoding="utf-8")

            result = get_battery_info(power_supply_root=tmpdir)

        self.assertEqual(result.status, "success")
        self.assertTrue(result.data["present"])
        self.assertEqual(result.data["status"], "Discharging")
        self.assertEqual(result.data["capacity_percent"], 74)
        self.assertEqual(result.data["energy_now_uwh"], 37000000)
        self.assertEqual(len(result.data["batteries"]), 1)

    def test_desktop_without_battery_returns_unavailable(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            ac_dir = Path(tmpdir) / "ADP1"
            ac_dir.mkdir()
            (ac_dir / "type").write_text("Mains\n", encoding="utf-8")

            result = get_battery_info(power_supply_root=tmpdir)

        self.assertEqual(result.status, "unavailable")
        self.assertFalse(result.data["present"])
        self.assertEqual(result.data["batteries"], [])

    def test_missing_power_supply_dir_returns_unavailable(self) -> None:
        result = get_battery_info(power_supply_root="/nonexistent/power_supply")
        self.assertEqual(result.status, "unavailable")
        self.assertFalse(result.data["present"])


if __name__ == "__main__":
    unittest.main()
