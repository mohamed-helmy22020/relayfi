"""Parsing helpers for nmcli/iw output."""

from __future__ import annotations

import re
from typing import Any


def terse_unescape(value: str) -> str:
    """Undo nmcli terse-mode backslash escaping."""
    out: list[str] = []
    escaped = False
    for char in value:
        if escaped:
            out.append(char)
            escaped = False
        elif char == "\\":
            escaped = True
        else:
            out.append(char)
    if escaped:
        out.append("\\")
    return "".join(out)


def terse_split(line: str) -> list[str]:
    """Split a terse nmcli line on unescaped colons."""
    fields: list[str] = []
    current: list[str] = []
    escaped = False
    for char in line:
        if escaped:
            current.append(char)
            escaped = False
        elif char == "\\":
            escaped = True
        elif char == ":":
            fields.append("".join(current))
            current = []
        else:
            current.append(char)
    fields.append("".join(current))
    return fields


def parse_devices(output: str) -> list[dict[str, str]]:
    devices: list[dict[str, str]] = []
    for line in output.splitlines():
        fields = terse_split(line)
        if len(fields) < 3:
            continue
        devices.append(
            {
                "device": fields[0],
                "type": fields[1],
                "state": fields[2],
            }
        )
    return devices


def parse_iw_info(output: str) -> tuple[int | None, int | None]:
    """Extract channel and frequency from `iw dev ... info`."""
    match = re.search(r"channel\s+(\d+)\s+\((\d+)\s+MHz\)", output)
    if not match:
        return None, None
    return int(match.group(1)), int(match.group(2))


def parse_power_save(output: str) -> str | None:
    """Extract the current power-save state from `iw dev ... get power_save`."""
    match = re.search(r"Power save:\s*(on|off)", output, re.IGNORECASE)
    return match.group(1).lower() if match else None


def parse_station_dump(output: str) -> list[Any]:
    """Parse `iw dev ... station dump`."""
    # Imported lazily to avoid circular imports? models independent. Import at module load via .models.
    from .models import Client

    clients: list[Any] = []
    pattern = re.compile(r"^Station\s+([0-9a-fA-F:]{17}).*?$(.*?)(?=^Station\s+|\Z)", re.M | re.S)
    for match in pattern.finditer(output):
        mac = match.group(1).lower()
        body = match.group(2)
        signal_match = re.search(r"^\s*signal:\s*(-?\d+)", body, re.M)
        rx_match = re.search(r"^\s*rx bytes:\s*(\d+)", body, re.M)
        tx_match = re.search(r"^\s*tx bytes:\s*(\d+)", body, re.M)
        inactive_match = re.search(r"^\s*inactive time:\s*(\d+)\s*ms", body, re.M)
        clients.append(
            Client(
                mac=mac,
                signal_dbm=int(signal_match.group(1)) if signal_match else None,
                rx_bytes=int(rx_match.group(1)) if rx_match else 0,
                tx_bytes=int(tx_match.group(1)) if tx_match else 0,
                inactive_ms=int(inactive_match.group(1)) if inactive_match else 0,
            )
        )
    clients.sort(key=lambda client: client.signal_dbm if client.signal_dbm is not None else -999, reverse=True)
    return clients


def parse_ipv4_address(output: str) -> str | None:
    match = re.search(r"\binet\s+([0-9.]+/\d+)", output)
    return match.group(1) if match else None
