"""Shared, unprivileged logic for the hotspot app and its root helper."""

from __future__ import annotations

import ipaddress
import json
import os
import re
import secrets
import shutil
import socket
import subprocess
import tempfile
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path
from typing import Any, Iterable

PROFILE_ID = "HotspotShare"
AP_IFACE = "hotspot_ap"
AP_ADDRESS = "10.42.0.1/24"
AP_NETWORK = "10.42.0.0/24"
DHCP_RANGE = "10.42.0.10,10.42.0.200"

STATE_DIR = Path("/run/hotspot-share")
STATE_FILE = STATE_DIR / "state.json"
LOCK_FILE = STATE_DIR / "lock"

_SECRET_MARKERS = ("psk", "password", "wep-key", "secret")


def _redact_argv(argv: Iterable[str]) -> list[str]:
    redacted: list[str] = []
    hide_next = False
    for part in argv:
        text = str(part)
        if hide_next:
            redacted.append("<redacted>")
            hide_next = False
            continue
        redacted.append(text)
        lowered = text.lower()
        if any(marker in lowered for marker in _SECRET_MARKERS) and "=" not in text:
            hide_next = True
    return redacted


class CommandError(RuntimeError):
    """A command failed."""

    def __init__(self, argv: Iterable[str], returncode: int, stderr: str, stdout: str = ""):
        self.argv = tuple(str(part) for part in argv)
        self.returncode = returncode
        self.stderr = stderr.strip()
        self.stdout = stdout.strip()
        detail = self.stderr or self.stdout or f"exit status {returncode}"
        super().__init__(f"{' '.join(_redact_argv(self.argv))}: {detail}")


def command(name: str) -> str | None:
    """Return an executable's path, or None."""
    return shutil.which(name)


def _command_env() -> dict[str, str]:
    env = os.environ.copy()
    env["LC_ALL"] = "C"
    env["LANG"] = "C"
    return env


def run(argv: Iterable[str], *, check: bool = True, timeout: float = 30) -> subprocess.CompletedProcess[str]:
    """Run a command with stable output and no shell."""
    argv = [str(part) for part in argv]
    try:
        result = subprocess.run(
            argv,
            capture_output=True,
            text=True,
            timeout=timeout,
            env=_command_env(),
        )
    except FileNotFoundError as exc:
        raise CommandError(argv, 127, f"{argv[0]} was not found") from exc
    except subprocess.TimeoutExpired as exc:
        raise CommandError(argv, 124, "command timed out") from exc

    if check and result.returncode != 0:
        raise CommandError(argv, result.returncode, result.stderr, result.stdout)
    return result


def nmcli(*args: str, check: bool = True, timeout: float = 30) -> subprocess.CompletedProcess[str]:
    binary = command("nmcli")
    if not binary:
        raise CommandError(("nmcli",), 127, "NetworkManager's nmcli was not found")
    return run((binary, *args), check=check, timeout=timeout)


def nmcli_value(*args: str) -> str:
    """Read one escaped terse value from nmcli."""
    result = nmcli(*args, check=False)
    if result.returncode != 0:
        return ""
    return terse_unescape(result.stdout.strip())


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


def iw_interface_info(device: str) -> tuple[int | None, int | None]:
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
    except CommandError:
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

    # Prefer the device that currently carries the default route.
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
    except CommandError:
        return set()
    if result.returncode != 0:
        return set()
    return {terse_unescape(line) for line in result.stdout.splitlines() if line}


def profile_exists(profile: str = PROFILE_ID) -> bool:
    try:
        result = nmcli("-t", "-g", "connection.id", "connection", "show", profile, check=False, timeout=5)
    except CommandError:
        return False
    return result.returncode == 0


def parse_ipv4_address(output: str) -> str | None:
    match = re.search(r"\binet\s+([0-9.]+/\d+)", output)
    return match.group(1) if match else None


def interface_ipv4(device: str = AP_IFACE) -> str | None:
    ip = command("ip")
    if not ip:
        return None
    result = run((ip, "-4", "-o", "addr", "show", "dev", device), check=False, timeout=5)
    if result.returncode != 0:
        return None
    return parse_ipv4_address(result.stdout)


def parse_station_dump(output: str) -> list[Client]:
    """Parse `iw dev ... station dump`."""
    clients: list[Client] = []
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


def get_status() -> HotspotStatus:
    supports_ap, same_channel = ap_mode_support()
    status = HotspotStatus(supports_ap=supports_ap, same_channel_only=same_channel)

    try:
        status.upstream = detect_upstream()
    except Exception as exc:  # keep the UI responsive even on odd systems
        status.errors.append(str(exc))

    try:
        active = active_connection_names()
        status.running = PROFILE_ID in active
    except Exception as exc:
        status.errors.append(str(exc))

    status.interface_exists = Path(f"/sys/class/net/{AP_IFACE}").exists()

    if profile_exists():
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


def valid_ssid(ssid: str) -> bool:
    try:
        size = len(ssid.encode("utf-8"))
    except UnicodeEncodeError:
        return False
    return 1 <= size <= 32 and "\x00" not in ssid


def valid_password(password: str) -> bool:
    if not 8 <= len(password) <= 63:
        return False
    return all(32 <= ord(char) <= 126 for char in password)


def credential_error(ssid: str, password: str) -> str | None:
    if not ssid.strip():
        return "Enter a network name."
    if not valid_ssid(ssid):
        return "The network name must be 1–32 bytes."
    if not valid_password(password):
        return "The password must be 8–63 printable ASCII characters."
    return None


def default_ssid() -> str:
    hostname = socket.gethostname().split(".")[0].strip() or "Linux"
    hostname = re.sub(r"[\x00-\x1f]", "", hostname)
    candidate = f"{hostname} Hotspot"
    while len(candidate.encode("utf-8")) > 32:
        candidate = candidate[:-1]
    return candidate


_PASSWORD_ALPHABET = "abcdefghijkmnopqrstuvwxyzABCDEFGHJKLMNPQRSTUVWXYZ23456789"


def generate_password(length: int = 14) -> str:
    return "".join(secrets.choice(_PASSWORD_ALPHABET) for _ in range(length))


def config_path() -> Path:
    base = Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config"))
    return base / "hotspot-share" / "config.json"


def load_config() -> dict[str, str]:
    path = config_path()
    config = {"ssid": default_ssid(), "password": generate_password()}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return config
    if isinstance(data, dict):
        ssid = data.get("ssid")
        password = data.get("password")
        if isinstance(ssid, str) and valid_ssid(ssid):
            config["ssid"] = ssid
        if isinstance(password, str) and valid_password(password):
            config["password"] = password
    return config


def save_config(ssid: str, password: str) -> None:
    path = config_path()
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    try:
        path.parent.chmod(0o700)
    except OSError:
        pass

    fd, temporary = tempfile.mkstemp(prefix=".config-", dir=path.parent)
    try:
        os.fchmod(fd, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump({"ssid": ssid, "password": password}, handle)
            handle.write("\n")
        os.replace(temporary, path)
    except Exception:
        try:
            os.unlink(temporary)
        except OSError:
            pass
        raise
    try:
        path.chmod(0o600)
    except OSError:
        pass


def write_start_spec(ssid: str, password: str) -> Path:
    fd, name = tempfile.mkstemp(prefix=f"hotspot-share-{os.getuid()}-", suffix=".json", dir="/tmp")
    path = Path(name)
    try:
        os.fchmod(fd, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump({"ssid": ssid, "password": password}, handle)
        return path
    except Exception:
        try:
            os.unlink(path)
        except OSError:
            pass
        raise


def read_and_remove_start_spec(path: str) -> dict[str, str]:
    spec_path = Path(path)
    try:
        stat = spec_path.stat()
        expected_uid = os.environ.get("PKEXEC_UID")
        if expected_uid and stat.st_uid != int(expected_uid):
            raise ValueError("The start request was not created by the requesting user.")
        if stat.st_mode & 0o077:
            raise ValueError("The start request has unsafe permissions.")
        data = json.loads(spec_path.read_text(encoding="utf-8"))
    finally:
        try:
            spec_path.unlink()
        except OSError:
            pass
    if not isinstance(data, dict):
        raise ValueError("Invalid start request.")
    ssid = data.get("ssid")
    password = data.get("password")
    if not isinstance(ssid, str) or not isinstance(password, str):
        raise ValueError("Invalid start request.")
    return {"ssid": ssid, "password": password}


def format_bytes(value: int) -> str:
    size = float(max(0, value))
    for unit in ("B", "KiB", "MiB", "GiB", "TiB"):
        if size < 1024 or unit == "TiB":
            if unit == "B":
                return f"{int(size)} {unit}"
            return f"{size:.1f} {unit}"
        size /= 1024
    return f"{value} B"


def network_of(address: str) -> str:
    try:
        return str(ipaddress.ip_interface(address).network)
    except ValueError:
        return AP_NETWORK
