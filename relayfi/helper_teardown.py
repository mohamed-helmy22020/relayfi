"""Teardown helpers for the privileged helper."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from .commands import nmcli, run
from .constants import AP_IFACE, PROFILE_ID
from .common import AP_ADDRESS, active_connection_names, network_of
from .helper_firewall import _remove_firewall_rules, _ip_forward, _set_ip_forward
from .helper_interface import _delete_ap_interface
from .helper_state import _unlink_state


def _teardown(state: dict[str, Any] | None) -> list[str]:
    warnings: list[str] = []
    state = state or {}

    if PROFILE_ID in active_connection_names():
        result = nmcli("connection", "down", PROFILE_ID, check=False, timeout=30)
        if result.returncode != 0:
            detail = (result.stderr or result.stdout).strip()
            if detail:
                warnings.append(f"Could not deactivate the hotspot profile: {detail}")

    rules = state.get("firewall_rules", [])
    if isinstance(rules, list):
        warnings.extend(_remove_firewall_rules(rules))

    previous = state.get("ip_forward_previous")
    if previous == 0 and _ip_forward() == 1:
        if not _set_ip_forward(0):
            warnings.append("Could not restore the IPv4 forwarding setting.")

    device = state.get("station_power_save_device")
    saved_power_save = state.get("station_power_save")
    if isinstance(device, str) and saved_power_save in {"on", "off"}:
        if Path(f"/sys/class/net/{device}").exists():
            from .helper_device import _set_power_save

            if not _set_power_save(device, str(saved_power_save)):
                warnings.append(
                    f"Could not restore the Wi-Fi power-saving setting on {device}."
                )

    warnings.extend(_delete_ap_interface())
    _unlink_state()
    return warnings


def _fallback_state(upstream: Any, address: str | None) -> dict[str, Any]:
    return {
        "profile": PROFILE_ID,
        "ap_iface": AP_IFACE,
        "upstream": getattr(upstream, "device", None),
        "address": address,
        "network": network_of(address or AP_ADDRESS),
        "firewall_rules": [],
        "ip_forward_previous": _ip_forward(),
    }
