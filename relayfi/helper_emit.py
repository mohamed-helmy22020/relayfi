"""Emit helpers for the privileged helper."""

from __future__ import annotations

import json
from typing import Any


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
