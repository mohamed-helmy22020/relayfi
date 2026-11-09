"""QR code dialog helper."""

from __future__ import annotations

import os
import tempfile
from pathlib import Path

from .common import command, run


def build_qr_payload(ssid: str, password: str) -> str:
    def escape(value: str) -> str:
        for char in ("\\", ";", ",", ":", '"'):
            value = value.replace(char, "\\" + char)
        return value

    return f"WIFI:T:WPA;S:{escape(ssid)};P:{escape(password)};H:false;;"


def generate_qr_png(ssid: str, password: str) -> Path | None:
    qrencode = command("qrencode")
    if not qrencode:
        return None
    payload = build_qr_payload(ssid, password)
    fd, name = tempfile.mkstemp(prefix="relayfi-qr-", suffix=".png")
    os.close(fd)
    path = Path(name)
    try:
        run(
            (qrencode, "-o", name, "-s", "8", "-m", "2", "-l", "M", payload),
            timeout=15,
        )
    except Exception:
        try:
            path.unlink()
        except OSError:
            pass
        raise
    return path
