"""Upstream detection helpers."""

from __future__ import annotations

import json
import re
import subprocess
from functools import lru_cache
from pathlib import Path
from typing import Any

from .commands import command, nmcli, nmcli_value, run
from .constants import AP_IFACE, PROFILE_ID
from .models import Upstream
from .parsers import parse_devices, terse_unescape


def _json_command(argv: list[str], timeout: float = 5) -> Any:
    result = run(argv, check=False, timeout=timeout)
    if result.returncode != 0 or not result.stdout.strip():
        return None
    try:
        return json.loads(result.stdout)
    except json.JSONDecodeError:
        return None


def default_route_devices() -> set[str]:
    """Return devices carrying an IPv4 default route."""
    ip = command("ip")
    if not ip:
        return set()
    data = _json_command([ip, "-j", "route", "show", "default"])
    devices: set[str] = set()
    if isinstance(data, list):
        for route in data:
            if isinstance(route, dict) and route.get("dev"):
                devices.add(str(route["dev"]))
    return devices


def iw_interface_info(device: str) -> tuple[int | None, int | None]:
    from .parsers import parse_iw_info

    iw = command("iw")
    if not iw:
        return None, None
    result = run((iw, "dev", device, "info"), check=False, timeout=5)
    if result.returncode != 0:
        return None, None
    return parse_iw_info(result.stdout)


def detect_upstream() -> Upstream | None:
    """Pick the connected Wi-Fi connection, falling back to Ethernet."""
    try:
        result = nmcli("-t", "-f", "DEVICE,TYPE,STATE", "device", "status", check=False, timeout=5)
    except Exception:
        return None
    if result.returncode != 0:
        return None

    defaults = default_route_devices()
    wifi: list[dict[str, str]] = []
    ethernet: list[dict[str, str]] = []
    for device in parse_devices(result.stdout):
        if device["state"] != "connected":
            continue
        if device["device"] in {AP_IFACE, "lo"}:
            continue
        if device["type"] == "wifi":
            wifi.append(device)
        elif device["type"] == "ethernet":
            ethernet.append(device)

    candidates = wifi or ethernet
    if not candidates:
        return None

    chosen = next((item for item in candidates if item["device"] in defaults), candidates[0])
    device = chosen["device"]
    kind = "wifi" if chosen["type"] == "wifi" else "ethernet"
    connection = nmcli_value("-t", "-g", "GENERAL.CONNECTION", "device", "show", device)
    ssid = ""
    if kind == "wifi" and connection:
        ssid = nmcli_value(
            "-t", "-g", "802-11-wireless.ssid", "connection", "show", connection
        )
    channel, frequency = iw_interface_info(device) if kind == "wifi" else (None, None)
    return Upstream(
        device=device,
        kind=kind,
        connection=connection,
        ssid=ssid or None,
        channel=channel,
        frequency_mhz=frequency,
        default_route=device in defaults,
    )


def active_connection_names() -> set[str]:
    try:
        result = nmcli("-t", "-f", "NAME", "connection", "show", "--active", check=False, timeout=5)
    except Exception:
        return set()
    if result.returncode != 0:
        return set()
    return {terse_unescape(line) for line in result.stdout.splitlines() if line}


def profile_exists(profile: str = PROFILE_ID) -> bool:
    try:
        result = nmcli("-t", "-g", "connection.id", "connection", "show", profile, check=False, timeout=5)
    except Exception:
        return False
    return result.returncode == 0


@lru_cache(maxsize=1)
def ap_mode_support() -> tuple[bool, bool]:
    """Return (supports AP, limited to one channel for concurrency)."""
    iw = command("iw")
    if not iw:
        return True, False
    result = run((iw, "list",), check=False, timeout=10)
    if result.returncode != 0:
        return True, False
    output = result.stdout
    modes = re.search(r"Supported interface modes:(.*?)(?:\n\S|\Z)", output, re.S)
    supports_ap = bool(modes and re.search(r"^\s*\*\s+AP\s*$", modes.group(1), re.M))
    combinations = re.search(r"valid interface combinations:(.*?)(?:\n\S|\Z)", output, re.S)
    same_channel = bool(combinations and "#channels <= 1" in combinations.group(1))
    return supports_ap, same_channel
