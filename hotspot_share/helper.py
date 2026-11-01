"""Privileged NetworkManager backend for Wi-Fi Hotspot Share."""

from __future__ import annotations

import argparse
import fcntl
import json
import os
import sys
import time
from pathlib import Path
from typing import Any

from .common import (
    AP_ADDRESS,
    AP_IFACE,
    AP_NETWORK,
    DHCP_RANGE,
    LOCK_FILE,
    PROFILE_ID,
    STATE_DIR,
    STATE_FILE,
    CommandError,
    active_connection_names,
    ap_mode_support,
    command,
    credential_error,
    detect_upstream,
    interface_ipv4,
    network_of,
    nmcli,
    parse_power_save,
    parse_station_dump,
    read_and_remove_start_spec,
    run,
)

RULE_COMMENT = "hotspot-share"


def _emit(payload: dict[str, Any], code: int = 0) -> int:
    print(json.dumps(payload))
    return code


def _ok(message: str, **extra: Any) -> int:
    payload: dict[str, Any] = {"ok": True, "message": message}
    payload.update(extra)
    return _emit(payload)


def _fail(message: str, code: int = 1, **extra: Any) -> int:
    payload: dict[str, Any] = {"ok": False, "error": message}
    payload.update(extra)
    return _emit(payload, code)


def _read_state() -> dict[str, Any] | None:
    try:
        data = json.loads(STATE_FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def _write_state(state: dict[str, Any]) -> None:
    STATE_DIR.mkdir(mode=0o755, parents=True, exist_ok=True)
    temporary = STATE_FILE.with_suffix(".tmp")
    with open(temporary, "w", encoding="utf-8") as handle:
        json.dump(state, handle, indent=2)
        handle.write("\n")
    os.chmod(temporary, 0o644)
    os.replace(temporary, STATE_FILE)


def _unlink_state() -> None:
    try:
        STATE_FILE.unlink()
    except OSError:
        pass


def _profile_is_active() -> bool:
    return PROFILE_ID in active_connection_names()


def _device_state(device: str) -> str:
    try:
        result = nmcli("-t", "-f", "DEVICE,STATE", "device", "status", check=False, timeout=5)
    except CommandError:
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
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if _profile_is_active():
            return True
        time.sleep(0.2)
    return False


def _wait_for_station(station: str, timeout: float = 12) -> bool:
    """Wait for the station interface to (re)connect after the AP comes up.

    Adding an AP interface can briefly bounce the station on single-radio
    adapters. Only treat the adapter as incapable if it never comes back.
    """
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if _device_state(station) == "connected":
            return True
        time.sleep(0.25)
    return False


def _wait_for_ipv4(device: str, timeout: float = 15) -> str | None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        address = interface_ipv4(device)
        if address:
            return address
        time.sleep(0.25)
    return None


def _power_save(device: str) -> str | None:
    """Return 'on', 'off', or None when the setting cannot be read."""
    iw = command("iw")
    if not iw:
        return None
    try:
        result = run((iw, "dev", device, "get", "power_save"), check=False, timeout=5)
    except CommandError:
        return None
    if result.returncode != 0:
        return None
    return parse_power_save(result.stdout)


def _set_power_save(device: str, value: str) -> bool:
    iw = command("iw")
    if not iw:
        return False
    try:
        result = run((iw, "dev", device, "set", "power_save", value), check=False, timeout=5)
    except CommandError:
        return False
    return result.returncode == 0


def _record_power_save(state: dict[str, Any], device: str) -> None:
    """Remember the station's power-save state so stop can restore it."""
    if state.get("station_power_save_device"):
        return
    previous = _power_save(device)
    if previous is not None:
        state["station_power_save"] = previous
        state["station_power_save_device"] = device


def _disable_power_save(device: str, warnings: list[str]) -> None:
    """Turn off power save for the shared radio.

    On single-radio adapters the station sleeps between DTIM beacons while the
    AP also needs the radio. That can stall upstream traffic for seconds, which
    looks like the whole hotspot losing internet.
    """
    if _power_save(device) == "off":
        return
    if not _set_power_save(device, "off"):
        message = (
            f"Could not turn off Wi-Fi power saving on {device}; "
            "the shared connection may occasionally stall."
        )
        if message not in warnings:
            warnings.append(message)


def _upstream_signal(device: str) -> int | None:
    """Return the signal of the AP the station is associated with."""
    iw = command("iw")
    if not iw:
        return None
    try:
        result = run((iw, "dev", device, "station", "dump"), check=False, timeout=5)
    except CommandError:
        return None
    if result.returncode != 0:
        return None
    stations = parse_station_dump(result.stdout)
    return stations[0].signal_dbm if stations else None


def _derived_mac(station: str) -> str | None:
    try:
        address = Path(f"/sys/class/net/{station}/address").read_text(encoding="utf-8").strip()
    except OSError:
        return None
    parts = address.split(":")
    if len(parts) != 6:
        return None
    try:
        numbers = [int(part, 16) for part in parts]
    except ValueError:
        return None
    numbers[0] = (numbers[0] | 0x02) & 0xFE
    numbers[-1] ^= 0x01
    return ":".join(f"{number:02x}" for number in numbers)


def _ensure_ap_interface(station: str) -> None:
    ip = command("ip")
    iw = command("iw")
    if not ip or not iw:
        raise RuntimeError("The ip and iw tools are required to create the hotspot interface.")

    interface_path = Path(f"/sys/class/net/{AP_IFACE}")
    if interface_path.exists():
        info = run((iw, "dev", AP_IFACE, "info"), check=False, timeout=5)
        if info.returncode == 0 and "type AP" not in info.stdout:
            raise RuntimeError(
                f"{AP_IFACE} already exists but is not an access-point interface."
            )
    else:
        result = run(
            (iw, "dev", station, "interface", "add", AP_IFACE, "type", "__ap"),
            check=False,
            timeout=15,
        )
        if result.returncode != 0:
            raise RuntimeError(
                "Could not create the virtual hotspot interface. "
                f"{(result.stderr or result.stdout).strip()}"
            )
        if not _wait_for_sysfs(AP_IFACE):
            raise RuntimeError("The virtual hotspot interface did not appear.")

    mac = _derived_mac(station)
    current_mac = ""
    try:
        current_mac = Path(f"/sys/class/net/{AP_IFACE}/address").read_text(encoding="utf-8").strip()
    except OSError:
        pass
    if mac and current_mac.lower() != mac.lower():
        run((ip, "link", "set", AP_IFACE, "down"), check=False, timeout=5)
        run((ip, "link", "set", AP_IFACE, "address", mac), check=False, timeout=5)

    # NetworkManager has to own the interface before a profile can activate it.
    deadline = time.monotonic() + 8
    while time.monotonic() < deadline:
        result = nmcli("device", "set", AP_IFACE, "managed", "yes", check=False, timeout=5)
        if result.returncode == 0:
            break
        time.sleep(0.25)
    if not _wait_for_device_ready(AP_IFACE):
        raise RuntimeError("NetworkManager did not take control of the hotspot interface.")


def _configure_profile(ssid: str, password: str, band: str, channel: int) -> None:
    exists = False
    try:
        result = nmcli(
            "-t", "-g", "connection.id", "connection", "show", PROFILE_ID, check=False, timeout=5
        )
        exists = result.returncode == 0
    except CommandError:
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
    if not _wait_for_profile_active():
        raise RuntimeError("The hotspot profile did not become active.")


def _rule(table: str, chain: str, args: list[str]) -> dict[str, Any]:
    return {"table": table, "chain": chain, "args": args}


def _iptables_base(table: str) -> list[str] | None:
    binary = command("iptables")
    if not binary:
        return None
    base = [binary]
    if table != "filter":
        base.extend(["-t", table])
    return base


def _iptables_check(rule: dict[str, Any]) -> bool:
    base = _iptables_base(str(rule["table"]))
    if not base:
        return False
    result = run(
        (*base, "-C", str(rule["chain"]), *[str(part) for part in rule["args"]]),
        check=False,
        timeout=10,
    )
    return result.returncode == 0


def _iptables_add(rule: dict[str, Any]) -> None:
    base = _iptables_base(str(rule["table"]))
    if not base:
        raise RuntimeError("iptables is not installed.")
    if _iptables_check(rule):
        return
    result = run(
        (*base, "-I", str(rule["chain"]), "1", *[str(part) for part in rule["args"]]),
        check=False,
        timeout=10,
    )
    if result.returncode != 0:
        raise RuntimeError((result.stderr or result.stdout).strip() or "iptables failed")


def _iptables_delete(rule: dict[str, Any]) -> None:
    base = _iptables_base(str(rule["table"]))
    if not base:
        return
    for _ in range(8):
        result = run(
            (*base, "-C", str(rule["chain"]), *[str(part) for part in rule["args"]]),
            check=False,
            timeout=10,
        )
        if result.returncode != 0:
            return
        run(
            (*base, "-D", str(rule["chain"]), *[str(part) for part in rule["args"]]),
            check=False,
            timeout=10,
        )


def _firewall_rules(upstream: str, network: str) -> list[dict[str, Any]]:
    return [
        _rule(
            "filter",
            "INPUT",
            [
                "-i",
                AP_IFACE,
                "-p",
                "udp",
                "-m",
                "multiport",
                "--dports",
                "53,67",
                "-m",
                "comment",
                "--comment",
                RULE_COMMENT,
                "-j",
                "ACCEPT",
            ],
        ),
        _rule(
            "filter",
            "INPUT",
            [
                "-i",
                AP_IFACE,
                "-p",
                "tcp",
                "--dport",
                "53",
                "-m",
                "comment",
                "--comment",
                RULE_COMMENT,
                "-j",
                "ACCEPT",
            ],
        ),
        _rule(
            "filter",
            "FORWARD",
            [
                "-i",
                AP_IFACE,
                "-o",
                upstream,
                "-m",
                "comment",
                "--comment",
                RULE_COMMENT,
                "-j",
                "ACCEPT",
            ],
        ),
        _rule(
            "filter",
            "FORWARD",
            [
                "-i",
                upstream,
                "-o",
                AP_IFACE,
                "-m",
                "conntrack",
                "--ctstate",
                "RELATED,ESTABLISHED",
                "-m",
                "comment",
                "--comment",
                RULE_COMMENT,
                "-j",
                "ACCEPT",
            ],
        ),
        _rule(
            "nat",
            "POSTROUTING",
            [
                "-s",
                network,
                "-o",
                upstream,
                "-m",
                "comment",
                "--comment",
                RULE_COMMENT,
                "-j",
                "MASQUERADE",
            ],
        ),
    ]


def _add_firewall_rules(
    upstream: str, network: str, state: dict[str, Any]
) -> tuple[list[dict[str, Any]], list[str]]:
    warnings: list[str] = []
    if not command("iptables"):
        return [], ["iptables is not installed; your firewall may block shared internet."]

    added: list[dict[str, Any]] = []
    for rule in _firewall_rules(upstream, network):
        try:
            _iptables_add(rule)
            added.append(rule)
        except Exception as exc:
            warnings.append(f"Could not add a firewall rule: {exc}")
        state["firewall_rules"] = added
        try:
            _write_state(state)
        except OSError:
            pass
    return added, warnings


def _remove_firewall_rules(rules: list[Any]) -> list[str]:
    warnings: list[str] = []
    for raw in rules:
        if not isinstance(raw, dict):
            continue
        try:
            _iptables_delete(raw)
        except Exception as exc:
            warnings.append(f"Could not remove a firewall rule: {exc}")
    return warnings


def _ip_forward() -> int | None:
    try:
        return int(Path("/proc/sys/net/ipv4/ip_forward").read_text(encoding="utf-8").strip())
    except (OSError, ValueError):
        return None


def _set_ip_forward(value: int) -> bool:
    try:
        Path("/proc/sys/net/ipv4/ip_forward").write_text(str(value), encoding="utf-8")
        return True
    except OSError:
        return False


def _delete_ap_interface() -> list[str]:
    warnings: list[str] = []
    if not Path(f"/sys/class/net/{AP_IFACE}").exists():
        return warnings
    ip = command("ip")
    iw = command("iw")
    if ip:
        run((ip, "link", "set", AP_IFACE, "down"), check=False, timeout=5)
    nmcli("device", "set", AP_IFACE, "managed", "no", check=False, timeout=5)
    if iw:
        result = run((iw, "dev", AP_IFACE, "del"), check=False, timeout=10)
        if result.returncode != 0 and ip:
            run((ip, "link", "del", AP_IFACE), check=False, timeout=10)
    elif ip:
        run((ip, "link", "del", AP_IFACE), check=False, timeout=10)
    if Path(f"/sys/class/net/{AP_IFACE}").exists():
        warnings.append("The virtual hotspot interface could not be removed.")
    return warnings


def _teardown(state: dict[str, Any] | None) -> list[str]:
    warnings: list[str] = []
    state = state or {}

    if _profile_is_active() or PROFILE_ID in active_connection_names():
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


def start(spec_path: str) -> int:
    spec = read_and_remove_start_spec(spec_path)
    ssid = spec["ssid"]
    password = spec["password"]
    error = credential_error(ssid, password)
    if error:
        return _fail(error)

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
        # Re-assert power saving off in case NetworkManager reset it after a
        # reconnect while the hotspot stayed active.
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
        "ip_forward_previous": _ip_forward(),
        "started_at": int(time.time()),
    }
    warnings: list[str] = []
    if not upstream.default_route:
        warnings.append(
            "This connection has no default internet route, so hotspot clients may not reach the internet."
        )

    was_connected = _device_state(upstream.device) == "connected"
    try:
        if upstream.kind == "wifi":
            _record_power_save(state, upstream.device)
        # Persist early so a failure below still restores the saved setting.
        _write_state(state)
        if upstream.kind == "wifi":
            _disable_power_save(upstream.device, warnings)

        _ensure_ap_interface(upstream.device)
        _configure_profile(ssid, password, band, channel)
        _activate_profile()

        if upstream.kind == "wifi":
            # Activating the AP can reset the station's power-save state.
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
    state = _read_state()
    warnings = _teardown(state)
    if warnings:
        return _ok("Hotspot stopped.", warnings=warnings)
    return _ok("Hotspot stopped.")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Privileged helper for Wi-Fi Hotspot Share")
    parser.add_argument("action", choices=("start", "stop"))
    parser.add_argument("spec", nargs="?")
    args = parser.parse_args(argv)

    if os.geteuid() != 0:
        return _fail("This helper must be run with administrator privileges.", code=126)
    if args.action == "start" and not args.spec:
        return _fail("A start request file is required.")

    try:
        STATE_DIR.mkdir(mode=0o755, parents=True, exist_ok=True)
        with open(LOCK_FILE, "w", encoding="utf-8") as lock:
            os.chmod(LOCK_FILE, 0o644)
            fcntl.flock(lock, fcntl.LOCK_EX)
            if args.action == "start":
                return start(args.spec)
            return stop()
    except (CommandError, ValueError, RuntimeError) as exc:
        return _fail(str(exc))
    except Exception as exc:
        return _fail(f"Unexpected error: {exc}")


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
