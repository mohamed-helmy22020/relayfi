"""Start/stop orchestration for the privileged helper."""

from __future__ import annotations

import time
from pathlib import Path
from typing import Any

from .commands import nmcli
from .common import (
    AP_ADDRESS,
    AP_IFACE,
    AP_NETWORK,
    PROFILE_ID,
    credential_error,
    detect_upstream,
    network_of,
)
from .constants import AP_IFACE as _AP_IFACE
from .helper_device import (
    _disable_power_save,
    _power_save,
    _record_power_save,
    _set_power_save,
    _upstream_signal,
    _wait_for_ipv4,
    _wait_for_station,
)
from .helper_emit import _fail, _ok
from .helper_firewall import _add_firewall_rules
from .helper_interface import _ensure_ap_interface
from .helper_profile import _activate_profile, _configure_profile, _profile_is_active
from .helper_state import _read_state, _write_state
from .helper_teardown import _fallback_state, _teardown


def start(spec_path: str) -> int:
    from .common import read_and_remove_start_spec

    spec = read_and_remove_start_spec(spec_path)
    ssid = spec["ssid"]
    password = spec["password"]
    error = credential_error(ssid, password)
    if error:
        return _fail(error)

    from .common import ap_mode_support

    supports_ap, _ = ap_mode_support()
    if not supports_ap:
        return _fail("This Wi-Fi adapter does not support access-point mode.")

    upstream = detect_upstream()
    if upstream is None:
        return _fail("Connect to Wi-Fi or Ethernet first, then try again.")

    if upstream.kind == "wifi":
        if upstream.channel is None or upstream.frequency_mhz is None:
            return _fail("Could not determine the Wi-Fi channel. Reconnect to Wi-Fi and try again.")
        band = "bg" if upstream.frequency_mhz < 3000 else "a"
        channel = upstream.channel
        if upstream.frequency_mhz >= 5925:
            return _fail("Sharing a 6 GHz Wi-Fi connection is not supported on this adapter.")
    else:
        band = "bg"
        channel = 6

    if _profile_is_active():
        warnings = []
        existing = _read_state() or {}
        device = existing.get("station_power_save_device")
        if not isinstance(device, str) and upstream.kind == "wifi":
            device = upstream.device
        if isinstance(device, str) and Path(f"/sys/class/net/{device}").exists():
            _disable_power_save(device, warnings)
        return _ok("The hotspot is already running.", ssid=ssid, warnings=warnings)

    stale = _read_state()
    if stale:
        _teardown(stale)

    from .helper_firewall import _ip_forward as _ipf
    state: dict[str, Any] = {
        "profile": PROFILE_ID,
        "ap_iface": AP_IFACE,
        "upstream_device": upstream.device,
        "upstream_connection": upstream.connection,
        "upstream_kind": upstream.kind,
        "upstream_label": upstream.label,
        "band": band,
        "channel": channel,
        "firewall_rules": [],
        "ip_forward_previous": _ipf(),
        "started_at": int(time.time()),
    }
    warnings: list[str] = []
    if not upstream.default_route:
        warnings.append(
            "This connection has no default internet route, so hotspot clients may not reach the internet."
        )

    was_connected = None
    from .helper_device import _device_state

    was_connected = _device_state(upstream.device) == "connected"
    try:
        if upstream.kind == "wifi":
            _record_power_save(state, upstream.device)
        _write_state(state)
        if upstream.kind == "wifi":
            _disable_power_save(upstream.device, warnings)

        _ensure_ap_interface(upstream.device)
        _configure_profile(ssid, password, band, channel)
        _activate_profile()

        if upstream.kind == "wifi":
            _disable_power_save(upstream.device, warnings)
            _set_power_save(AP_IFACE, "off")

        if was_connected and not _wait_for_station(upstream.device):
            raise RuntimeError(
                "Your Wi-Fi adapter dropped the existing Wi-Fi connection while starting the hotspot. "
                "This adapter cannot run station and access-point mode at the same time."
            )

        if upstream.kind == "wifi":
            signal = _upstream_signal(upstream.device)
            if signal is not None and signal <= -70:
                warnings.append(
                    f"The upstream Wi-Fi signal is weak ({signal} dBm). "
                    "The hotspot may drop out; move closer to the router or use Ethernet."
                )

        address = _wait_for_ipv4(AP_IFACE)
        if not address:
            raise RuntimeError("The hotspot started, but it did not receive its gateway address.")
        state["address"] = address
        state["network"] = network_of(address)
        _write_state(state)

        previous_forward = None
        # ip forward via helper_firewall? Actually helper_firewall has _ip_forward/_set_ip_forward
        from .helper_firewall import _ip_forward, _set_ip_forward

        previous_forward = _ip_forward()
        state["ip_forward_previous"] = previous_forward
        if previous_forward == 0:
            if not _set_ip_forward(1):
                warnings.append(
                    "Could not enable IPv4 forwarding; hotspot clients may not get internet access."
                )
        _write_state(state)

        _, firewall_warnings = _add_firewall_rules(upstream.device, str(state["network"]), state)
        warnings.extend(firewall_warnings)

        if warnings:
            state["warnings"] = warnings
            _write_state(state)

        return _ok(
            "Hotspot started.",
            ssid=ssid,
            channel=channel,
            address=address,
            warnings=warnings,
        )
    except Exception as exc:
        current = _read_state() or _fallback_state(upstream, state.get("address"))
        current["firewall_rules"] = state.get("firewall_rules", [])
        current["ip_forward_previous"] = state.get("ip_forward_previous")
        try:
            _write_state(current)
        except OSError:
            pass
        _teardown(current)
        if was_connected and _device_state(upstream.device) != "connected":
            connection = upstream.connection
            if connection:
                nmcli("connection", "up", connection, check=False, timeout=60)
        raise RuntimeError(str(exc)) from exc


def stop() -> int:
    from .helper_state import _read_state as read_state

    state = read_state()
    warnings = _teardown(state)
    if warnings:
        return _ok("Hotspot stopped.", warnings=warnings)
    return _ok("Hotspot stopped.")
