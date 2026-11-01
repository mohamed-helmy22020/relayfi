import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from hotspot_share import common


class ParsingTests(unittest.TestCase):
    def test_terse_split(self):
        self.assertEqual(common.terse_split(r"a:b\:c:d"), ["a", "b:c", "d"])

    def test_parse_iw_info(self):
        output = "Interface wlan0\n\tchannel 11 (2462 MHz), width: 20 MHz\n"
        self.assertEqual(common.parse_iw_info(output), (11, 2462))

    def test_parse_power_save(self):
        self.assertEqual(common.parse_power_save("Power save: on\n"), "on")
        self.assertEqual(common.parse_power_save("Power save: off\n"), "off")
        self.assertIsNone(common.parse_power_save("nonsense"))

    def test_parse_station_dump(self):
        output = """Station 74:b5:7e:35:c3:88 (on hotspot_ap)
\tinactive time:\t120 ms
\trx bytes:\t1024
\ttx bytes:\t2048
\tsignal:  \t-65 [-65, -70] dBm
Station aa:bb:cc:dd:ee:ff (on hotspot_ap)
\trx bytes:\t10
\ttx bytes:\t20
\tsignal:  \t-80 [-80, -85] dBm
"""
        clients = common.parse_station_dump(output)
        self.assertEqual(len(clients), 2)
        self.assertEqual(clients[0].mac, "74:b5:7e:35:c3:88")
        self.assertEqual(clients[0].signal_dbm, -65)
        self.assertEqual(clients[0].rx_bytes, 1024)
        self.assertEqual(clients[0].tx_bytes, 2048)
        self.assertEqual(clients[0].inactive_ms, 120)
        self.assertEqual(clients[1].mac, "aa:bb:cc:dd:ee:ff")

    def test_parse_devices(self):
        output = "wlan0:wifi:connected\nlo:loopback:connected (externally)\n"
        devices = common.parse_devices(output)
        self.assertEqual(devices[0]["device"], "wlan0")
        self.assertEqual(devices[1]["state"], "connected (externally)")

    def test_parse_ipv4(self):
        output = "3: hotspot_ap    inet 10.42.0.1/24 brd 10.42.0.255 scope global hotspot_ap\n"
        self.assertEqual(common.parse_ipv4_address(output), "10.42.0.1/24")

    def test_network(self):
        self.assertEqual(common.network_of("10.42.0.1/24"), "10.42.0.0/24")
        self.assertEqual(common.network_of("nonsense"), common.AP_NETWORK)


class ValidationTests(unittest.TestCase):
    def test_ssid_bytes(self):
        self.assertTrue(common.valid_ssid("My Hotspot"))
        self.assertFalse(common.valid_ssid(""))
        self.assertFalse(common.valid_ssid("x" * 33))
        self.assertFalse(common.valid_ssid("é" * 17))

    def test_password(self):
        self.assertTrue(common.valid_password("12345678"))
        self.assertFalse(common.valid_password("short"))
        self.assertFalse(common.valid_password("x" * 64))
        self.assertFalse(common.valid_password("password\t"))

    def test_credential_error(self):
        self.assertIsNotNone(common.credential_error("", "12345678"))
        self.assertIsNotNone(common.credential_error("ssid", "short"))
        self.assertIsNone(common.credential_error("ssid", "12345678"))

    def test_generated_password(self):
        password = common.generate_password()
        self.assertTrue(common.valid_password(password))
        self.assertEqual(len(password), 14)


class FormattingTests(unittest.TestCase):
    def test_bytes(self):
        self.assertEqual(common.format_bytes(0), "0 B")
        self.assertEqual(common.format_bytes(1024), "1.0 KiB")
        self.assertEqual(common.format_bytes(1536), "1.5 KiB")


if __name__ == "__main__":
    unittest.main()
