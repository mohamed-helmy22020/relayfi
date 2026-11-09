"""Shared constants for RelayFi."""

from __future__ import annotations

from pathlib import Path

PROFILE_ID = "RelayFi"
AP_IFACE = "hotspot_ap"
AP_ADDRESS = "10.42.0.1/24"
AP_NETWORK = "10.42.0.0/24"
DHCP_RANGE = "10.42.0.10,10.42.0.200"

STATE_DIR = Path("/run/relayfi")
STATE_FILE = STATE_DIR / "state.json"
LOCK_FILE = STATE_DIR / "lock"

RULE_COMMENT = "relayfi"
