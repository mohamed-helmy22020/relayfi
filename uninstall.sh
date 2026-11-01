#!/usr/bin/env bash
set -euo pipefail

if [[ ${EUID} -ne 0 ]]; then
  echo "Please run the uninstaller with sudo: sudo ./uninstall.sh" >&2
  exit 1
fi

LIBDIR="/usr/local/lib/relayfi"
BINDIR="/usr/local/bin"

if [[ -x "${LIBDIR}/relayfi-helper" ]]; then
  "${LIBDIR}/relayfi-helper" stop >/dev/null 2>&1 || true
fi

rm -f "${BINDIR}/relayfi"
rm -rf "${LIBDIR}"
rm -f /usr/share/applications/io.github.mohamed-helmy22020.RelayFi.desktop
rm -f /usr/share/icons/hicolor/scalable/apps/io.github.mohamed-helmy22020.RelayFi.svg
rm -f /usr/share/polkit-1/actions/io.github.mohamed-helmy22020.RelayFi.policy
rm -rf /run/relayfi

if command -v update-desktop-database >/dev/null 2>&1; then
  update-desktop-database /usr/share/applications >/dev/null 2>&1 || true
fi

echo "RelayFi removed. Your saved settings in ~/.config/relayfi were kept."
