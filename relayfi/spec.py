"""Start-spec file handling."""

from __future__ import annotations

import json
import os
import tempfile
from pathlib import Path


def write_start_spec(ssid: str, password: str) -> Path:
    fd, name = tempfile.mkstemp(prefix=f"relayfi-{os.getuid()}-", suffix=".json", dir="/tmp")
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
