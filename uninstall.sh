#!/usr/bin/env bash
set -euo pipefail

if [[ ${EUID} -ne 0 ]]; then
  echo "Please run the uninstaller with sudo: sudo ./uninstall.sh" >&2
  exit 1
fi

LIBDIR="/usr/local/lib/hotspot-share"
BINDIR="/usr/local/bin"

if [[ -x "${LIBDIR}/hotspot-helper" ]]; then
  "${LIBDIR}/hotspot-helper" stop >/dev/null 2>&1 || true
fi

rm -f "${BINDIR}/hotspot-share"
rm -rf "${LIBDIR}"
rm -f /usr/share/applications/io.github.hotspotshare.HotspotShare.desktop
rm -f /usr/share/icons/hicolor/scalable/apps/io.github.hotspotshare.HotspotShare.svg
rm -f /usr/share/polkit-1/actions/io.github.hotspotshare.HotspotShare.policy
rm -rf /run/hotspot-share

if command -v update-desktop-database >/dev/null 2>&1; then
  update-desktop-database /usr/share/applications >/dev/null 2>&1 || true
fi

echo "Wi-Fi Hotspot removed. Your saved settings in ~/.config/hotspot-share were kept."
