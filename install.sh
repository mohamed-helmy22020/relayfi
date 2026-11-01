#!/usr/bin/env bash
set -euo pipefail

if [[ ${EUID} -ne 0 ]]; then
  echo "Please run the installer with sudo: sudo ./install.sh" >&2
  exit 1
fi

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PREFIX="/usr/local"
LIBDIR="${PREFIX}/lib/hotspot-share"
BINDIR="${PREFIX}/bin"
APPDIR="/usr/share/applications"
ICONDIR="/usr/share/icons/hicolor/scalable/apps"
POLICYDIR="/usr/share/polkit-1/actions"

install -d "${LIBDIR}" "${BINDIR}" "${APPDIR}" "${ICONDIR}" "${POLICYDIR}"

rm -rf "${LIBDIR}/hotspot_share"
cp -a "${ROOT}/hotspot_share" "${LIBDIR}/hotspot_share"
find "${LIBDIR}/hotspot_share" -type d -name __pycache__ -prune -exec rm -rf {} +

install -m 755 "${ROOT}/hotspot-helper" "${LIBDIR}/hotspot-helper"
install -m 755 "${ROOT}/hotspot-share" "${BINDIR}/hotspot-share"
install -m 644 "${ROOT}/data/io.github.hotspotshare.HotspotShare.desktop" \
  "${APPDIR}/io.github.hotspotshare.HotspotShare.desktop"
install -m 644 "${ROOT}/data/io.github.hotspotshare.HotspotShare.svg" \
  "${ICONDIR}/io.github.hotspotshare.HotspotShare.svg"
install -m 644 "${ROOT}/data/io.github.hotspotshare.HotspotShare.policy" \
  "${POLICYDIR}/io.github.hotspotshare.HotspotShare.policy"

if command -v update-desktop-database >/dev/null 2>&1; then
  update-desktop-database "${APPDIR}" >/dev/null 2>&1 || true
fi
if command -v gtk-update-icon-cache >/dev/null 2>&1; then
  gtk-update-icon-cache -q /usr/share/icons/hicolor >/dev/null 2>&1 || true
fi

echo
echo "Wi-Fi Hotspot installed."
echo "Launch it from your application menu, or run: hotspot-share"
