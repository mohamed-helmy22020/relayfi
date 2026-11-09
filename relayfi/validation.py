"""Validation helpers."""

from __future__ import annotations

import re
import socket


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
    import secrets

    return "".join(secrets.choice(_PASSWORD_ALPHABET) for _ in range(length))
