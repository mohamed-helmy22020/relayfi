"""Network status helpers."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from .commands import command, run
from .constants import AP_ADDRESS, AP_IFACE, AP_NETWORK, PROFILE_ID
from .detection import active_connection_names, ap_mode_support, detect_upstream, iw_interface_info, profile_exists
from .models import Client, HotspotStatus, Upstream
from .parsers import parse_station_dump


def _json_command(argv: list[str], timeout: float = 5) -> Any:
    result = run(argv, check=False, timeout=timeout)
    if result.returncode != 0 or not result.stdout.strip():
        return None
    try:
        return json.loads(result.stdout)
    except json.JSONDecodeError:
        return None


def interface_ipv4(device: str = AP_IFACE) -> str | None:
    ip = command("ip")
    if not ip:
        return None
    result = run((ip, "-4", "-o", "addr", "show", "dev", device), check=False, timeout=5)
    if result.returncode != 0:
        return None
    from .parsers import parse_ipv4_address

    return parse_ipv4_address(result.stdout)


def neighbour_ips(device: str = AP_IFACE) -> dict[str, str]:
    """Map MAC addresses to IPv4 addresses from the neighbour table."""
    ip = command("ip")
    if not ip:
        return {}
    data = _json_command([ip, "-j", "neigh", "show", "dev", device])
    mapping: dict[str, str] = {}
    if isinstance(data, list):
        for entry in data:
            if not isinstance(entry, dict):
                continue
            mac = str(entry.get("lladdr", "")).lower()
            address = entry.get("dst")
            if mac and address:
                mapping[mac] = str(address)
    return mapping


def station_clients(device: str = AP_IFACE) -> tuple[Client, ...]:
    iw = command("iw")
    if not iw:
        return ()
    result = run((iw, "dev", device, "station", "dump"), check=False, timeout=5)
    if result.returncode != 0:
        return ()
    neighbours = neighbour_ips(device)
    clients = parse_station_dump(result.stdout)
    return tuple(
        Client(
            mac=client.mac,
            ip=neighbours.get(client.mac),
            signal_dbm=client.signal_dbm,
            rx_bytes=client.rx_bytes,
            tx_bytes=client.tx_bytes,
            inactive_ms=client.inactive_ms,
        )
        for client in clients
    )


def get_status() -> HotspotStatus:
    supports_ap, same_channel = ap_mode_support()
    status = HotspotStatus(supports_ap=supports_ap, same_channel_only=same_channel)

    try:
        status.upstream = detect_upstream()
    except Exception as exc:
        status.errors.append(str(exc))

    try:
        active = active_connection_names()
        status.running = PROFILE_ID in active
    except Exception as exc:
        status.errors.append(str(exc))

    status.interface_exists = Path(f"/sys/class/net/{AP_IFACE}").exists()

    if profile_exists():
        from .commands import nmcli_value

        status.ssid = nmcli_value(
            "-t", "-g", "802-11-wireless.ssid", "connection", "show", PROFILE_ID
        )
        channel_text = nmcli_value(
            "-t", "-g", "802-11-wireless.channel", "connection", "show", PROFILE_ID
        )
        try:
            configured_channel = int(channel_text) if channel_text else None
        except ValueError:
            configured_channel = None
    else:
        configured_channel = None

    if status.interface_exists:
        channel, frequency = iw_interface_info(AP_IFACE)
        status.channel = channel or configured_channel
        status.frequency_mhz = frequency
        status.address = interface_ipv4(AP_IFACE)
        if status.running:
            status.clients = station_clients(AP_IFACE)
    else:
        status.channel = configured_channel

    return status
