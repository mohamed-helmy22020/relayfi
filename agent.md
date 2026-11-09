# AGENTS.md

Guidance for agents working on RelayFi.

## What this is

A GTK 4 / libadwaita desktop app that shares the machine's existing Wi-Fi connection through a second virtual AP interface on the same radio. `wlan0` stays a station; `hotspot_ap` runs the access point. The app is unprivileged; all network changes happen in a root helper launched through `pkexec`.

## Commands

```bash
python3 -m unittest discover -s tests -v   # unit tests; no root or network needed
./run.sh                                   # run from the project directory
sudo ./install.sh                          # install to /usr/local and the app menu
sudo ./diagnose.sh                         # read-only snapshot -> /tmp/relayfi-diagnose.txt
sudo ./uninstall.sh
```

Run the tests before committing. Live start/stop and installs need the user's authentication; ask before running them.

## Layout

- `relayfi/app.py` — GTK UI, status polling, pkexec invocation.
- `relayfi/common.py` — shared unprivileged logic: nmcli/iw parsing, detection, status, validation, config, start-spec files.
- `relayfi/helper.py` — root-only start/stop, interface/profile creation, firewall, forwarding, power save, teardown.
- `bin/relayfi`, `bin/relayfi-helper`, `run.sh` — launchers; `data/` — desktop file, icon, polkit policy.
- `tests/` — `unittest` tests mirroring the modules; mock `helper.command`/`helper.run`, never touch the real system.

## Privilege boundary

The GUI writes a mode-0600 JSON start spec under `/tmp`, then runs `pkexec relayfi-helper start <spec>`. The helper checks `PKEXEC_UID`, rejects unsafe permissions, and always deletes the spec. Keep validation and every mutating operation on the helper side; keep secrets out of argv and logs (`CommandError` redacts them).

## Invariants

- **One channel.** The AP follows the station's channel because the target card advertises `managed + AP` with `#channels <= 1`. Do not add channel selection or a second radio assumption.
- **Station stays up.** Create the AP with `iw dev <station> interface add hotspot_ap type __ap`; never put the station device itself into AP mode.
- **Profile namespace.** Only manage the `RelayFi` NM profile. Other profiles (for example a user's existing `Hotspot`) are off-limits: never modify, deactivate, or delete them.
- **State is the undo log.** `/run/relayfi/state.json` records firewall rules, the previous `ip_forward`, and the station's original power-save setting. Persist before mutating; `stop()` must restore from state and remain safe to run twice or after a crash.
- **Surgical firewall.** Every rule carries `RULE_COMMENT`; add/remove by exact rule dict, never by flushing tables or chains.
- **Power save.** Disable it on the station and AP for the hotspot lifetime; restore the recorded station value on stop. Re-assert it when Start is pressed while already running, since NetworkManager may reset it after a reconnect.
- **Link quality is environmental.** Weak upstream signal and Bluetooth coexistence are reported as warnings, not "fixed" in software. Don't add retry loops or channel hopping to mask RF problems.

## Style

- Python 3.10+ typing with `from __future__ import annotations`.
- Run commands through `common.run()` (no shell, `LC_ALL=C`, timeout); parse nmcli terse output with `terse_split`/`terse_unescape`.
- Keep user-facing messages short and actionable.
- Commits follow Conventional Commits (for example `fix(helper): restore saved power-save state`).

## Splitting code (required)

- Keep every module small and focused on one concern. Prefer many small modules over a few large ones.
- When a file grows beyond ~200 lines, split it into smaller modules.
- Keep facade modules (`relayfi/common.py`, `relayfi/helper.py`) as re-export shims so existing callers and tests keep working.
- Put new behavior in a new small module instead of growing an existing one.
- Mock at the defining module when patching in tests.
