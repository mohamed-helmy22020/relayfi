"""NetworkManager profile helpers for the privileged helper."""

from __future__ import annotations

import time
from typing import Any

from .commands import command, nmcli, run
from .common import AP_ADDRESS, AP_IFACE, DHCP_RANGE, PROFILE_ID, active_connection_names, detect_upstream
from .constants import AP_IFACE as _AP
from .constants import PROFILE_ID as _PID


def _profile_is_active() -> bool:
    return PROFILE_ID in active_connection_names()


def _configure_profile(ssid: str, password: str, band: str, channel: int) -> None:
    exists = False
    try:
        result = nmcli(
            "-t", "-g", "connection.id", "connection", "show", PROFILE_ID, check=False, timeout=5
        )
        exists = result.returncode == 0
    except Exception:
        exists = False

    if not exists:
        nmcli(
            "connection",
            "add",
            "type",
            "wifi",
            "ifname",
            AP_IFACE,
            "con-name",
            PROFILE_ID,
            "ssid",
            ssid,
            "autoconnect",
            "no",
        )

    nmcli(
        "connection",
        "modify",
        PROFILE_ID,
        "connection.interface-name",
        AP_IFACE,
        "connection.autoconnect",
        "no",
        "802-11-wireless.ssid",
        ssid,
        "802-11-wireless.mode",
        "ap",
        "802-11-wireless.band",
        band,
        "802-11-wireless.channel",
        str(channel),
        "802-11-wireless.powersave",
        "2",
        "802-11-wireless.ap-isolation",
        "0",
        "802-11-wireless-security.key-mgmt",
        "wpa-psk",
        "802-11-wireless-security.psk",
        password,
        "802-11-wireless-security.proto",
        "rsn",
        "802-11-wireless-security.pairwise",
        "ccmp",
        "802-11-wireless-security.group",
        "ccmp",
        "ipv4.method",
        "shared",
        "ipv4.addresses",
        AP_ADDRESS,
        "ipv4.shared-dhcp-range",
        DHCP_RANGE,
        "ipv4.never-default",
        "yes",
        "ipv6.method",
        "ignore",
    )


def _activate_profile() -> None:
    result = nmcli(
        "--wait",
        "90",
        "connection",
        "up",
        PROFILE_ID,
        "ifname",
        AP_IFACE,
        check=False,
        timeout=100,
    )
    if result.returncode != 0:
        detail = (result.stderr or result.stdout).strip()
        raise RuntimeError(f"NetworkManager could not start the hotspot. {detail}".strip())
    deadline = time.monotonic() + 10
    while time.monotonic() < deadline:
        if PROFILE_ID in active_connection_names():
            return
        time.sleep(0.2)
    raise RuntimeError("The hotspot profile did not become active.")
