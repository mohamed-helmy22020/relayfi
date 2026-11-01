import subprocess
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from hotspot_share import helper


class PowerSaveTests(unittest.TestCase):
    def test_record_then_disable(self):
        state = {}
        warnings = []
        with mock.patch.object(helper, "_power_save", side_effect=["on", "on"]), mock.patch.object(
            helper, "_set_power_save", return_value=True
        ) as setter:
            helper._record_power_save(state, "wlan0")
            helper._disable_power_save("wlan0", warnings)
        self.assertEqual(state["station_power_save"], "on")
        self.assertEqual(state["station_power_save_device"], "wlan0")
        setter.assert_called_once_with("wlan0", "off")
        self.assertEqual(warnings, [])

    def test_existing_record_is_kept(self):
        state = {"station_power_save": "off", "station_power_save_device": "wlan0"}
        with mock.patch.object(helper, "_power_save") as getter:
            helper._record_power_save(state, "wlan0")
        getter.assert_not_called()
        self.assertEqual(state["station_power_save"], "off")

    def test_disable_failure_warns_once(self):
        warnings = []
        with mock.patch.object(helper, "_power_save", return_value="on"), mock.patch.object(
            helper, "_set_power_save", return_value=False
        ):
            helper._disable_power_save("wlan0", warnings)
            helper._disable_power_save("wlan0", warnings)
        self.assertEqual(len(warnings), 1)


class UpstreamSignalTests(unittest.TestCase):
    def test_reads_station_signal(self):
        output = (
            "Station 74:b5:7e:35:c3:88 (on wlan0)\n"
            "\tsignal:  \t-77 [-77, -84] dBm\n"
            "\ttx bitrate:\t6.5 MBit/s MCS 0\n"
        )
        completed = subprocess.CompletedProcess([], 0, stdout=output, stderr="")
        with mock.patch.object(helper, "command", return_value="/usr/bin/iw"), mock.patch.object(
            helper, "run", return_value=completed
        ):
            self.assertEqual(helper._upstream_signal("wlan0"), -77)

    def test_missing_station(self):
        completed = subprocess.CompletedProcess([], 0, stdout="", stderr="")
        with mock.patch.object(helper, "command", return_value="/usr/bin/iw"), mock.patch.object(
            helper, "run", return_value=completed
        ):
            self.assertIsNone(helper._upstream_signal("wlan0"))


if __name__ == "__main__":
    unittest.main()
