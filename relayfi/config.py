"""Configuration persistence."""

from __future__ import annotations

import json
import os
import tempfile
from pathlib import Path

from .constants import AP_NETWORK
from .validation import generate_password, valid_password, valid_ssid


def config_path() -> Path:
    base = Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config"))
    return base / "relayfi" / "config.json"


def load_config() -> dict[str, str]:
    path = config_path()
    config = {"ssid": _default_ssid_value(), "password": generate_password()}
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


def _default_ssid_value() -> str:
    from .validation import default_ssid

    return default_ssid()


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
