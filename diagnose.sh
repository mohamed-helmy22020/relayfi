#!/usr/bin/env bash
# Collect read-only diagnostics while the hotspot is running.
set -uo pipefail

if [[ ${EUID} -ne 0 ]]; then
  echo "Run this with sudo while the hotspot is running:" >&2
  echo "  sudo ./diagnose.sh" >&2
  exit 1
fi

OUT="/tmp/hotspot-diagnose.txt"

run_section() {
  printf '\n===== %s =====\n' "$1"
  shift
  "$@" 2>&1 || true
}

main() {
  printf 'Hotspot Share diagnostics\n'
  date -Is
  printf 'kernel: %s\n' "$(uname -r)"

  run_section "nmcli version" nmcli --version
  run_section "device status" nmcli device status
  run_section "active connections" nmcli -t -f NAME,DEVICE,STATE connection show --active
  run_section "hotspot profile" nmcli connection show HotspotShare
  run_section "hotspot device details" nmcli -f GENERAL.STATE,GENERAL.CONNECTION,IP4.ADDRESS,IP4.GATEWAY,IP4.ROUTE device show hotspot_ap
  run_section "wlan0 device details" nmcli -f GENERAL.STATE,GENERAL.CONNECTION,IP4.ADDRESS,IP4.GATEWAY,IP4.ROUTE device show wlan0

  run_section "addresses" ip -br addr
  run_section "links" ip -d link show
  run_section "routes (all tables)" ip route show table all
  run_section "rules" ip rule show
  run_section "neighbours on hotspot_ap" ip neigh show dev hotspot_ap
  run_section "hotspot state file" cat /run/hotspot-share/state.json

  run_section "iw dev" iw dev
  run_section "hotspot_ap info" iw dev hotspot_ap info
  run_section "wlan0 info" iw dev wlan0 info
  run_section "wlan0 link" iw dev wlan0 link
  run_section "wlan0 power save" iw dev wlan0 get power_save
  run_section "hotspot_ap power save" iw dev hotspot_ap get power_save
  run_section "wlan0 station dump" iw dev wlan0 station dump
  run_section "hotspot_ap stations" iw dev hotspot_ap station dump
  run_section "phy combinations" iw phy phy0 info

  run_section "sysctls" sysctl \
    net.ipv4.ip_forward \
    net.ipv4.conf.all.forwarding \
    net.ipv4.conf.default.forwarding \
    net.ipv4.conf.wlan0.forwarding \
    net.ipv4.conf.hotspot_ap.forwarding \
    net.ipv4.conf.all.rp_filter \
    net.ipv4.conf.wlan0.rp_filter \
    net.ipv4.conf.hotspot_ap.rp_filter

  run_section "iptables filter" iptables -S
  run_section "iptables nat" iptables -t nat -S
  run_section "iptables mangle" iptables -t mangle -S
  run_section "iptables filter counters" iptables -L -v -n
  run_section "iptables nat counters" iptables -t nat -L -v -n
  if command -v iptables-legacy >/dev/null 2>&1; then
    run_section "iptables-legacy filter" iptables-legacy -S
    run_section "iptables-legacy nat" iptables-legacy -t nat -S
  fi
  run_section "nftables ruleset" nft list ruleset
  run_section "conntrack table" cat /proc/net/nf_conntrack
  run_section "interface counters" ip -s link show hotspot_ap
  run_section "wlan0 counters" ip -s link show wlan0
  if command -v ufw >/dev/null 2>&1; then
    run_section "ufw status" ufw status verbose
  fi

  run_section "listening DNS/DHCP" sh -c "ss -lunp | grep -E ':(53|67|68)\b' || true"
  run_section "listening TCP DNS" sh -c "ss -ltnp | grep -E ':53\b' || true"
  run_section "network processes" sh -c "ps -eo pid,args | grep -E 'dnsmasq|wpa_supplicant|NetworkManager' | grep -v grep || true"
  run_section "resolv.conf" cat /etc/resolv.conf
  run_section "resolvectl" resolvectl status

  run_section "ping gateway" ping -c 3 -W 2 192.168.1.1
  run_section "ping internet IP" ping -c 3 -W 2 1.1.1.1
  run_section "resolve example.com" timeout 8 getent ahostsv4 example.com
  if command -v curl >/dev/null 2>&1; then
    run_section "HTTP test" curl -sS -m 8 -o /dev/null -w 'HTTP %{http_code}\n' http://example.com
  fi

  run_section "NetworkManager log" journalctl -u NetworkManager -n 150 --no-pager
  run_section "kernel log tail" dmesg --ctime | tail -n 100
}

main 2>&1 | tee "${OUT}"
printf '\nSaved to %s\n' "${OUT}"
