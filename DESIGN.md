# Design

## Overview

RelayFi is a GTK 4 / libadwaita desktop app that shares the machine's existing
Wi-Fi connection through a second virtual AP interface on the same radio. The
GUI is unprivileged; every mutating network operation runs in a root helper
launched through `pkexec`.

## Module layout (keep small)

Each module should stay focused on one concern and stay short. Prefer many
small modules over a few large ones. When a file grows past ~200 lines, split
it.

### `relayfi/`

- `constants.py` — shared constants (profile name, interface names, paths).
- `commands.py` — `run`, `nmcli`, `command`, `CommandError`, redaction.
- `parsers.py` — nmcli/iw text parsing.
- `models.py` — `Upstream`, `Client`, `HotspotStatus`.
- `formatting.py` — byte/network formatting.
- `validation.py` — SSID/password validation and generation.
- `config.py` — config persistence.
- `spec.py` — start-spec file handling.
- `detection.py` — upstream detection, AP support.
- `status.py` — status gathering.
- `common.py` — facade re-exporting the above (backward compatible).

### `relayfi/helper*.py`

- `helper_emit.py`, `helper_state.py`, `helper_device.py`, `helper_profile.py`,
  `helper_interface.py`, `helper_firewall.py`, `helper_teardown.py`,
  `helper_start.py` — one concern each.
- `helper.py` — facade + `main()` entry point.

### `relayfi/`

- `privileged.py` — pkexec invocation and result parsing.
- `qr.py` — QR payload generation.
- `app.py` — GTK UI only.

## Privilege boundary

The GUI writes a mode-0600 JSON start spec under `/tmp`, then runs
`pkexec relayfi-helper start <spec>`. The helper validates `PKEXEC_UID`,
rejects unsafe permissions, and always deletes the spec. Keep validation and
every mutating operation on the helper side; keep secrets out of argv and logs.

## Invariants

See `AGENTS.md`. Key points: one channel; station stays up; only manage the
`RelayFi` profile; state is the undo log; surgical firewall rules; power save.

## Small-module guidance for future work

- Add new behavior in a new small module rather than growing an existing one.
- Keep facades (`common.py`, `helper.py`) as re-export shims so callers and
  tests keep working.
- Mock at the defining module when patching in tests.
