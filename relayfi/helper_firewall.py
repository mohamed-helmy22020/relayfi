"""Firewall helpers for the privileged helper."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from .commands import command, run
from .constants import AP_IFACE, RULE_COMMENT


def _rule(table: str, chain: str, args: list[str]) -> dict[str, Any]:
    return {"table": table, "chain": chain, "args": args}


def _iptables_base(table: str) -> list[str] | None:
    binary = command("iptables")
    if not binary:
        return None
    base = [binary]
    if table != "filter":
        base.extend(["-t", table])
    return base


def _iptables_check(rule: dict[str, Any]) -> bool:
    base = _iptables_base(str(rule["table"]))
    if not base:
        return False
    result = run(
        (*base, "-C", str(rule["chain"]), *[str(part) for part in rule["args"]]),
        check=False,
        timeout=10,
    )
    return result.returncode == 0


def _iptables_add(rule: dict[str, Any]) -> None:
    base = _iptables_base(str(rule["table"]))
    if not base:
        raise RuntimeError("iptables is not installed.")
    if _iptables_check(rule):
        return
    result = run(
        (*base, "-I", str(rule["chain"]), "1", *[str(part) for part in rule["args"]]),
        check=False,
        timeout=10,
    )
    if result.returncode != 0:
        raise RuntimeError((result.stderr or result.stdout).strip() or "iptables failed")


def _iptables_delete(rule: dict[str, Any]) -> None:
    base = _iptables_base(str(rule["table"]))
    if not base:
        return
    for _ in range(8):
        result = run(
            (*base, "-C", str(rule["chain"]), *[str(part) for part in rule["args"]]),
            check=False,
            timeout=10,
        )
        if result.returncode != 0:
            return
        run(
            (*base, "-D", str(rule["chain"]), *[str(part) for part in rule["args"]]),
            check=False,
            timeout=10,
        )


def _firewall_rules(upstream: str, network: str) -> list[dict[str, Any]]:
    return [
        _rule(
            "filter",
            "INPUT",
            [
                "-i",
                AP_IFACE,
                "-p",
                "udp",
                "-m",
                "multiport",
                "--dports",
                "53,67",
                "-m",
                "comment",
                "--comment",
                RULE_COMMENT,
                "-j",
                "ACCEPT",
            ],
        ),
        _rule(
            "filter",
            "INPUT",
            [
                "-i",
                AP_IFACE,
                "-p",
                "tcp",
                "--dport",
                "53",
                "-m",
                "comment",
                "--comment",
                RULE_COMMENT,
                "-j",
                "ACCEPT",
            ],
        ),
        _rule(
            "filter",
            "FORWARD",
            [
                "-i",
                AP_IFACE,
                "-o",
                upstream,
                "-m",
                "comment",
                "--comment",
                RULE_COMMENT,
                "-j",
                "ACCEPT",
            ],
        ),
        _rule(
            "filter",
            "FORWARD",
            [
                "-i",
                upstream,
                "-o",
                AP_IFACE,
                "-m",
                "conntrack",
                "--ctstate",
                "RELATED,ESTABLISHED",
                "-m",
                "comment",
                "--comment",
                RULE_COMMENT,
                "-j",
                "ACCEPT",
            ],
        ),
        _rule(
            "nat",
            "POSTROUTING",
            [
                "-s",
                network,
                "-o",
                upstream,
                "-m",
                "comment",
                "--comment",
                RULE_COMMENT,
                "-j",
                "MASQUERADE",
            ],
        ),
    ]


def _add_firewall_rules(
    upstream: str, network: str, state: dict[str, Any]
) -> tuple[list[dict[str, Any]], list[str]]:
    warnings: list[str] = []
    if not command("iptables"):
        return [], ["iptables is not installed; your firewall may block shared internet."]

    added: list[dict[str, Any]] = []
    for rule in _firewall_rules(upstream, network):
        try:
            _iptables_add(rule)
            added.append(rule)
        except Exception as exc:
            warnings.append(f"Could not add a firewall rule: {exc}")
        state["firewall_rules"] = added
        try:
            from .helper_state import _write_state

            _write_state(state)
        except OSError:
            pass
    return added, warnings


def _remove_firewall_rules(rules: list[Any]) -> list[str]:
    warnings: list[str] = []
    for raw in rules:
        if not isinstance(raw, dict):
            continue
        try:
            _iptables_delete(raw)
        except Exception as exc:
            warnings.append(f"Could not remove a firewall rule: {exc}")
    return warnings


def _ip_forward() -> int | None:
    try:
        return int(Path("/proc/sys/net/ipv4/ip_forward").read_text(encoding="utf-8").strip())
    except (OSError, ValueError):
        return None


def _set_ip_forward(value: int) -> bool:
    try:
        Path("/proc/sys/net/ipv4/ip_forward").write_text(str(value), encoding="utf-8")
        return True
    except OSError:
        return False
