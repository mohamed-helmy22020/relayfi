"""Command execution helpers."""

from __future__ import annotations

import os
import shutil
import subprocess
from typing import Iterable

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


def run(
    argv: Iterable[str], *, check: bool = True, timeout: float = 30
) -> subprocess.CompletedProcess[str]:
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
    from .parsers import terse_unescape

    result = nmcli(*args, check=False)
    if result.returncode != 0:
        return ""
    return terse_unescape(result.stdout.strip())
