"""State file helpers for the privileged helper."""

from __future__ import annotations

import json
from typing import Any
import os
from pathlib import Path

from .constants import STATE_DIR, STATE_FILE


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
