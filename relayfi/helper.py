"""Privileged NetworkManager backend for RelayFi."""

from __future__ import annotations

import argparse
import fcntl
import json
import os
import sys
import time
from pathlib import Path
from typing import Any

from .commands import CommandError, command, nmcli, run
from .constants import LOCK_FILE, RULE_COMMENT, STATE_DIR
from .helper_device import (
    _device_state,
    _disable_power_save,
    _power_save,
    _record_power_save,
    _set_power_save,
    _upstream_signal,
    _wait_for_device_ready,
    _wait_for_ipv4,
    _wait_for_profile_active,
    _wait_for_station,
    _wait_for_sysfs,
)
from .helper_emit import _emit, _fail, _ok
from .helper_firewall import (
    _add_firewall_rules,
    _firewall_rules,
    _ip_forward,
    _iptables_add,
    _iptables_base,
    _iptables_check,
    _iptables_delete,
    _remove_firewall_rules,
    _rule,
    _set_ip_forward,
)
from .helper_interface import _delete_ap_interface, _derived_mac, _ensure_ap_interface
from .helper_profile import _activate_profile, _configure_profile, _profile_is_active
from .helper_start import start, stop
from .helper_state import _read_state, _unlink_state, _write_state
from .helper_teardown import _fallback_state, _teardown


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Privileged helper for RelayFi")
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
