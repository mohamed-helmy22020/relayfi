#!/usr/bin/env bash
set -euo pipefail

if [[ ${EUID} -ne 0 ]]; then
  echo "Please run the installer with sudo: sudo ./install.sh" >&2
  exit 1
fi

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PREFIX="/usr/local"
LIBDIR="${PREFIX}/lib/relayfi"
BINDIR="${PREFIX}/bin"
APPDIR="/usr/share/applications"
ICONDIR="/usr/share/icons/hicolor/scalable/apps"
POLICYDIR="/usr/share/polkit-1/actions"

install -d "${LIBDIR}" "${BINDIR}" "${APPDIR}" "${ICONDIR}" "${POLICYDIR}"

rm -rf "${LIBDIR}/relayfi"
cp -a "${ROOT}/relayfi" "${LIBDIR}/relayfi"
find "${LIBDIR}/relayfi" -type d -name __pycache__ -prune -exec rm -rf {} +

install -m 755 "${ROOT}/bin/relayfi-helper" "${LIBDIR}/relayfi-helper"
install -m 755 "${ROOT}/bin/relayfi" "${BINDIR}/relayfi"
install -m 644 "${ROOT}/data/io.github.mohamed-helmy22020.RelayFi.desktop" \
  "${APPDIR}/io.github.mohamed-helmy22020.RelayFi.desktop"
install -m 644 "${ROOT}/data/io.github.mohamed-helmy22020.RelayFi.svg" \
  "${ICONDIR}/io.github.mohamed-helmy22020.RelayFi.svg"
install -m 644 "${ROOT}/data/io.github.mohamed-helmy22020.RelayFi.policy" \
  "${POLICYDIR}/io.github.mohamed-helmy22020.RelayFi.policy"

if command -v update-desktop-database >/dev/null 2>&1; then
  update-desktop-database "${APPDIR}" >/dev/null 2>&1 || true
fi
if command -v gtk-update-icon-cache >/dev/null 2>&1; then
  gtk-update-icon-cache -q /usr/share/icons/hicolor >/dev/null 2>&1 || true
fi

echo
echo "RelayFi installed."
echo "Launch it from your application menu, or run: relayfi"
