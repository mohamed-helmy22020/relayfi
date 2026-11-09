"""Domain dataclasses."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass(frozen=True)
class Upstream:
    device: str
    kind: str
    connection: str
    ssid: str | None = None
    channel: int | None = None
    frequency_mhz: int | None = None
    default_route: bool = False

    @property
    def label(self) -> str:
        if self.kind == "wifi":
            return self.ssid or self.connection or "Wi-Fi"
        return self.connection or "Ethernet"

    @property
    def kind_label(self) -> str:
        return "Wi-Fi" if self.kind == "wifi" else "Ethernet"


@dataclass(frozen=True)
class Client:
    mac: str
    ip: str | None = None
    signal_dbm: int | None = None
    rx_bytes: int = 0
    tx_bytes: int = 0
    inactive_ms: int = 0

    @property
    def title(self) -> str:
        return self.ip or self.mac

    @property
    def signal_label(self) -> str:
        if self.signal_dbm is None:
            return "unknown signal"
        return f"{self.signal_dbm} dBm"


@dataclass
class HotspotStatus:
    running: bool = False
    interface_exists: bool = False
    ssid: str = ""
    channel: int | None = None
    frequency_mhz: int | None = None
    address: str | None = None
    upstream: Upstream | None = None
    clients: tuple[Client, ...] = ()
    supports_ap: bool = True
    same_channel_only: bool = False
    errors: list[str] = field(default_factory=list)
