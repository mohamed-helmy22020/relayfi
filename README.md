<div align="center">
  <img src="data/io.github.mohamed-helmy22020.RelayFi.svg" width="96" alt="RelayFi icon">

  <h1>RelayFi</h1>

  <p><strong>Share your Wi-Fi. Stay connected.</strong></p>

  <p>A Linux desktop app that turns your Wi-Fi card into a hotspot<br>without dropping the Wi-Fi connection you already have.</p>

  [![License: GPLv3](https://img.shields.io/badge/license-GPLv3-blue?style=flat-square)](LICENSE)
  ![Platform: Linux](https://img.shields.io/badge/platform-Linux-2ea44f?style=flat-square&logo=linux&logoColor=white)
  ![Python 3.10+](https://img.shields.io/badge/python-3.10%2B-3776ab?style=flat-square&logo=python&logoColor=white)
  ![NetworkManager](https://img.shields.io/badge/NetworkManager-required-2ea44f?style=flat-square)

  [Preview](#preview) • [Features](#features) • [Requirements](#requirements) • [Install](#install) • [Usage](#usage) • [How it works](#how-it-works) • [Troubleshooting](#troubleshooting) • [Development](#development)
</div>

Most Linux hotspot tools switch the Wi-Fi card into access-point mode and drop the current Wi-Fi link. RelayFi creates a **second virtual AP interface on the same radio** and shares the existing connection through it, so the station link stays up. It works like Mobile Hotspot on Android or Windows.

> [!NOTE]
> The hotspot runs in the background. Closing the RelayFi window does not stop it; reopen the app and press **Stop Hotspot** when you are done.

## Preview

| Hotspot off | Hotspot on |
| :---: | :---: |
| <img src="docs/images/relayfi-idle.png" alt="RelayFi with the hotspot off" width="420"> | <img src="docs/images/relayfi-active.png" alt="RelayFi with the hotspot on and connected devices" width="420"> |

*Screenshots show the real app interface with sample network names and connected devices.*

## Features

- **Keeps your Wi-Fi connection** — the station interface stays connected while the AP broadcasts.
- **Single-radio friendly** — when the adapter supports only one channel at a time, the AP automatically follows the station's channel.
- **WPA2-Personal (AES)** — password generation, copy button, and an optional QR code for phones.
- **Live client view** — see each connected device's IP address, signal strength, and traffic counters.
- **Automatic sharing** — NetworkManager provides DHCP and NAT; RelayFi adds the matching firewall and forwarding rules.
- **Clean teardown** — stopping restores the firewall, IPv4 forwarding, and the original Wi-Fi power-saving setting. The undo log in `/run/relayfi` also lets Stop work after the window closes or the app restarts.
- **Built-in diagnostics** — one command captures interfaces, routes, firewall rules, DHCP, DNS, and logs while the problem is happening.

## Requirements

| Requirement | Details |
| --- | --- |
| Linux | A distribution with **NetworkManager** managing the Wi-Fi device |
| Wi-Fi driver | Must support **station (managed) + AP mode at the same time** |
| Python | 3.10 or newer, with PyGObject, GTK 4, and libadwaita |
| Tools | `iw`, `iptables`, `pkexec` (PolicyKit) |
| Optional | `qrencode` for the setup QR code |

Install the dependencies on your distribution:

```bash
# Arch / CachyOS
sudo pacman -S networkmanager iw iptables python-gobject gtk4 libadwaita polkit qrencode

# Fedora
sudo dnf install NetworkManager iw iptables python3-gobject gtk4 libadwaita polkit qrencode

# Ubuntu / Debian
sudo apt install network-manager iw iptables python3-gi gir1.2-gtk-4.0 gir1.2-adw-1 policykit-1 qrencode
```

Check whether your adapter can run both modes at once:

```bash
iw list | sed -n '/valid interface combinations/,/^[^ \t]/p'
```

Look for a combination containing both `managed` and `AP`. If it also says `#channels <= 1`, that is fine: the hotspot simply uses the same channel as your Wi-Fi connection.

> [!IMPORTANT]
> Some Wi-Fi cards cannot run station and AP mode simultaneously. No userspace app can work around that hardware limitation. RelayFi detects the situation and reports it instead of leaving you with a broken connection.

### Supported systems

| Environment | Status |
| --- | --- |
| CachyOS / Arch, GNOME on Wayland, MediaTek MT7921 | Tested |
| Fedora, Ubuntu, Debian, Mint, Pop!_OS, RHEL 10+, openSUSE with NetworkManager | Should work; not tested on every release |
| Systems using firewalld, UFW, or another firewall manager | Works, but the manager may need to allow forwarding and NAT for `10.42.0.0/24` |
| Distributions without NetworkManager | Not supported |
| Immutable distributions (Silverblue, NixOS, SteamOS) | Manual packaging is required for the install paths and polkit policy |

## Install

```bash
git clone https://github.com/mohamed-helmy22020/relayfi.git
cd relayfi
sudo ./install.sh
```

The installer places the app under `/usr/local`, adds the desktop entry, icon, and polkit policy, then makes `relayfi` available on your `PATH`.

Launch **RelayFi** from the application menu, or run:

```bash
relayfi
```

Starting and stopping the hotspot requires administrator approval through `pkexec`.

To remove the app:

```bash
sudo ./uninstall.sh
```

Your saved network name and password are kept in `~/.config/relayfi` unless you delete them.

## Usage

1. Open RelayFi and choose a **network name** and **password** (8–63 printable characters).
2. RelayFi detects the active Wi-Fi connection and falls back to Ethernet if there is no Wi-Fi upstream.
3. Press **Start Hotspot** and authenticate when prompted.
4. Connect phones, TVs, or other devices to the new network. Use the QR button for a quick phone setup.
5. Press **Stop Hotspot** to tear everything down.

The main window shows the upstream connection, the hotspot channel and address, and every connected device with its signal and traffic.

> [!TIP]
> On a single-radio card, hotspot clients share airtime with the upstream Wi-Fi link. Expect lower throughput than a direct connection, especially while large downloads or video streams are running.

## How it works

```mermaid
flowchart LR
    C[Phone / TV] -->|WPA2| AP[hotspot_ap<br/>10.42.0.1]
    AP --> ST[wlan0<br/>station mode]
    ST --> R[Upstream router]
```

1. RelayFi detects the active upstream connection and, for Wi-Fi, its channel and band.
2. It creates a virtual AP interface named `hotspot_ap` with `iw`, leaving the station interface untouched.
3. NetworkManager activates a WPA2 AP profile named `RelayFi` on `hotspot_ap` with `ipv4.method shared`.
4. RelayFi adds firewall rules for DHCP, DNS, forwarding, and masquerading, and enables IPv4 forwarding if needed.
5. Wi-Fi power saving is disabled on both interfaces for the hotspot lifetime. Stop restores the saved station setting.

Client addressing and other fixed values:

| Setting | Value |
| --- | --- |
| Hotspot interface | `hotspot_ap` |
| NetworkManager profile | `RelayFi` |
| Gateway / subnet | `10.42.0.1/24` (`10.42.0.0/24`) |
| DHCP range | `10.42.0.10` – `10.42.0.200` |
| Security | WPA2-Personal, AES (CCMP) |
| Client IP version | IPv4 only; IPv6 is ignored on the hotspot |
| Saved settings | `~/.config/relayfi/config.json` (mode `0600`) |
| Runtime state | `/run/relayfi/state.json` |
| Diagnostics output | `/tmp/relayfi-diagnose.txt` |

The privileged helper records the changes it needs to undo in the runtime state file before applying them. Stop uses that file as an undo log, which is why it can clean up even after a crash or a restart of the GUI.

## Troubleshooting

**The existing Wi-Fi connection drops when I start the hotspot**

The adapter cannot run station and AP mode at the same time. Check the interface-combination output in [Requirements](#requirements). If `managed` and `AP` do not appear together, the hardware cannot do this.

**Clients connect but have no internet**

Check that the upstream connection has a default route (`ip route show default`) and that RelayFi's firewall rules are present. Another firewall manager can override them:

```bash
sudo iptables -S
sudo iptables -t nat -S
```

If you use firewalld, UFW, or another manager, allow forwarding and NAT for `10.42.0.0/24` on the upstream interface.

**The hotspot works for a while, then clients stall**

Run the diagnostic snapshot while the problem is happening:

```bash
sudo ./diagnose.sh
```

It writes `/tmp/relayfi-diagnose.txt` with interface state, routes, firewall rules, DHCP/DNS listeners, power-save state, and recent logs.

Common causes:

- **Upstream Wi-Fi is weak.** Below about −70 dBm every hotspot client inherits the packet loss. Move closer to the router, switch to a stronger network, or use Ethernet.
- **Power saving came back.** While running, `iw dev wlan0 get power_save` should report `off`. RelayFi disables it, but a reconnect can reset it; stop and start the hotspot again to re-assert it.
- **Bluetooth audio is active.** Wi-Fi and Bluetooth usually share the 2.4 GHz radio on combo cards. Pause the audio or use wired output while the hotspot is busy.
- **The upstream connection roams.** With a `#channels <= 1` card, the AP must stay on the station's channel, so a roam can briefly break every client.

**The app warns that the upstream signal is weak**

That warning means the shared link is marginal. It is an RF problem, not a configuration problem. Improve the upstream link before expecting the hotspot to be stable.

**The 5 GHz hotspot takes a while to appear**

DFS channels require a radar check before the AP starts. Using a 2.4 GHz upstream avoids that wait.

**The QR button is missing**

Install `qrencode`.

**I want to reset the saved network name and password**

```bash
rm ~/.config/relayfi/config.json
```

RelayFi regenerates a name and password the next time it starts.

## Development

Run directly from the repository without installing:

```bash
./run.sh
```

The GUI calls `bin/relayfi-helper` through `pkexec`, so start and stop still require authentication.

Run the test suite:

```bash
python3 -m unittest discover -s tests -v
```

The tests use mocks and do not touch the real network configuration.

Project layout:

- `relayfi/app.py` — GTK 4 / libadwaita interface and pkexec calls
- `relayfi/common.py` — nmcli/iw parsing, detection, status, validation, config
- `relayfi/helper.py` — privileged start/stop, interface, profile, firewall, power save
- `bin/` — GUI and root-helper launchers
- `data/` — desktop entry, icon, and polkit policy
- `docs/images/` — screenshots used in this README
- `tests/` — unit tests

## Limitations

- One radio means shared airtime; throughput is lower than a direct Wi-Fi connection.
- Upstream 6 GHz connections are not supported on the hotspot interface.
- The hotspot is IPv4-only and uses WPA2-Personal rather than WPA3.
- The adapter must support concurrent station and AP mode.
