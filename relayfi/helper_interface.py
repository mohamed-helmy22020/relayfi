"""Interface management helpers for the privileged helper."""

from __future__ import annotations

import time
from pathlib import Path

from .commands import command, nmcli, run
from .constants import AP_IFACE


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
        deadline = time.monotonic() + 8
        while time.monotonic() < deadline:
            if Path(f"/sys/class/net/{AP_IFACE}").exists():
                break
            time.sleep(0.15)
        if not Path(f"/sys/class/net/{AP_IFACE}").exists():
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

    deadline = time.monotonic() + 8
    while time.monotonic() < deadline:
        result = nmcli("device", "set", AP_IFACE, "managed", "yes", check=False, timeout=5)
        if result.returncode == 0:
            break
        time.sleep(0.25)
    # device ready check
    deadline = time.monotonic() + 10
    ready = False
    while time.monotonic() < deadline:
        try:
            result = nmcli("-t", "-f", "DEVICE,STATE", "device", "status", check=False, timeout=5)
        except Exception:
            result = None
        state = ""
        if result is not None and result.returncode == 0:
            for line in result.stdout.splitlines():
                fields = line.split(":", 1)
                if len(fields) == 2 and fields[0] == AP_IFACE:
                    state = fields[1]
        if state and state not in {"unmanaged", "unavailable"}:
            ready = True
            break
        time.sleep(0.2)
    if not ready:
        raise RuntimeError("NetworkManager did not take control of the hotspot interface.")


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
