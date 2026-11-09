"""Privileged operation runner for the GUI."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import threading
from dataclasses import dataclass, field
from pathlib import Path

from .common import command, run


def _helper_path() -> Path | None:
    here = Path(__file__).resolve().parent
    candidates = [
        here.parent / "bin" / "relayfi-helper",
        Path("/usr/local/lib/relayfi/relayfi-helper"),
        Path("/usr/lib/relayfi/relayfi-helper"),
    ]
    for candidate in candidates:
        if candidate.is_file():
            return candidate
    return None


def _parse_helper_output(stdout: str) -> dict | None:
    for line in reversed(stdout.splitlines()):
        line = line.strip()
        if not line.startswith("{"):
            continue
        try:
            data = json.loads(line)
        except json.JSONDecodeError:
            continue
        if isinstance(data, dict):
            return data
    return None


@dataclass
class OperationResult:
    ok: bool
    message: str
    warnings: list[str] = field(default_factory=list)


def run_privileged(action: str, spec_path: Path | None = None) -> OperationResult:
    helper = _helper_path()
    if helper is None:
        return OperationResult(False, "The privileged helper could not be found. Reinstall the app.")

    args = [str(helper), action]
    if spec_path is not None:
        args.append(str(spec_path))

    if os.geteuid() == 0:
        argv = [sys.executable, *args]
    else:
        pkexec = command("pkexec")
        if not pkexec:
            return OperationResult(
                False, "pkexec is required for administrator access but was not found."
            )
        argv = [pkexec, *args]

    try:
        completed = run(argv, check=False, timeout=180)
    except Exception as exc:
        return OperationResult(False, str(exc))
    finally:
        if spec_path is not None:
            try:
                spec_path.unlink()
            except OSError:
                pass

    payload = _parse_helper_output(completed.stdout)
    if payload is not None:
        if payload.get("ok"):
            warnings = payload.get("warnings") or []
            return OperationResult(
                True,
                str(payload.get("message") or "Done."),
                [str(item) for item in warnings if item],
            )
        return OperationResult(False, str(payload.get("error") or "The operation failed."))

    stderr = completed.stderr.strip()
    lowered = stderr.lower()
    if completed.returncode in (126, 127) or "dismissed" in lowered or "not authorized" in lowered:
        return OperationResult(False, "Authentication was cancelled.")
    if "no authentication agent" in lowered:
        return OperationResult(False, "No authentication agent is available in this session.")
    message = stderr or completed.stdout.strip() or f"The helper exited with status {completed.returncode}."
    return OperationResult(False, message[:600])
