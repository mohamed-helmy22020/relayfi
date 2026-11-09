"""Device and power-save helpers for the privileged helper."""

from __future__ import annotations

import time
from pathlib import Path
from typing import Any

from .commands import nmcli
from .common import parse_power_save
from .constants import AP_IFACE


def _device_state(device: str) -> str:
    try:
        result = nmcli("-t", "-f", "DEVICE,STATE", "device", "status", check=False, timeout=5)
    except Exception:
        return ""
    if result.returncode != 0:
        return ""
    for line in result.stdout.splitlines():
        fields = line.split(":", 1)
        if len(fields) == 2 and fields[0] == device:
            return fields[1]
    return ""


def _wait_for_sysfs(device: str, timeout: float = 8) -> bool:
    path = Path(f"/sys/class/net/{device}")
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if path.exists():
            return True
        time.sleep(0.15)
    return False


def _wait_for_device_ready(device: str, timeout: float = 10) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        state = _device_state(device)
        if state and state not in {"unmanaged", "unavailable"}:
            return True
        time.sleep(0.2)
    return False


def _wait_for_profile_active(timeout: float = 10) -> bool:
    from .common import active_connection_names

    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if "RelayFi" in active_connection_names():
            return True
        time.sleep(0.2)
    return False


def _wait_for_station(station: str, timeout: float = 12) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if _device_state(station) == "connected":
            return True
        time.sleep(0.25)
    return False


def _wait_for_ipv4(device: str, timeout: float = 15) -> str | None:
    from .common import interface_ipv4

    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        address = interface_ipv4(device)
        if address:
            return address
        time.sleep(0.25)
    return None


def _power_save(device: str) -> str | None:
    """Return 'on', 'off', or None when the setting cannot be read."""
    from . import helper as _helper
    iw = _helper.command("iw")
    if not iw:
        return None
    try:
        result = _helper.run((iw, "dev", device, "get", "power_save"), check=False, timeout=5)
    except Exception:
        return None
    if result.returncode != 0:
        return None
    return parse_power_save(result.stdout)


def _set_power_save(device: str, value: str) -> bool:
    from . import helper as _helper
    iw = _helper.command("iw")
    if not iw:
        return False
    try:
        result = _helper.run((iw, "dev", device, "set", "power_save", value), check=False, timeout=5)
    except Exception:
        return False
    return result.returncode == 0


def _record_power_save(state: dict[str, Any], device: str) -> None:
    if state.get("station_power_save_device"):
        return
    from . import helper as _helper
    previous = _helper._power_save(device)
    if previous is not None:
        state["station_power_save"] = previous
        state["station_power_save_device"] = device


def _disable_power_save(device: str, warnings: list[str]) -> None:
    from . import helper as _helper
    if _helper._power_save(device) == "off":
        return
    if not _helper._set_power_save(device, "off"):
        message = (
            f"Could not turn off Wi-Fi power saving on {device}; "
            "the shared connection may occasionally stall."
        )
        if message not in warnings:
            warnings.append(message)


def _upstream_signal(device: str) -> int | None:
    from . import helper as _helper
    iw = _helper.command("iw")
    if not iw:
        return None
    try:
        result = _helper.run((iw, "dev", device, "station", "dump"), check=False, timeout=5)
    except Exception:
        return None
    if result.returncode != 0:
        return None
    from .common import parse_station_dump

    stations = parse_station_dump(result.stdout)
    return stations[0].signal_dbm if stations else None
