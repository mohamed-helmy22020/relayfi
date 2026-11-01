# RelayFi

**Share your Wi-Fi. Stay connected.**

A small Linux app that turns your Wi-Fi card into a real hotspot **without disconnecting your existing Wi-Fi connection**.

Most Linux hotspot tools put the Wi-Fi card into AP mode and drop the current Wi-Fi link. This app creates a second virtual access-point interface on the same card and shares the existing connection through it — similar to Mobile Hotspot on Android or Windows.

## Features

- Keeps `wlan0` connected to your existing Wi-Fi.
- Creates a WPA2 hotspot through a virtual AP interface.
- Disables the host Wi-Fi power saving while the hotspot runs (restores it on stop).
- Shares Wi-Fi (or Ethernet) with NAT and DHCP.
- Shows connected devices, signal strength, and traffic.
- Optional QR code for joining from a phone.
- Saves the SSID and password locally in `~/.config/relayfi/config.json`.
- Adds the firewall rules needed for forwarding, DHCP, and DNS.

## Requirements

- Linux with NetworkManager (`nmcli`)
- `iw`
- `iptables`
- Python 3 with PyGObject, GTK 4, and libadwaita
- `pkexec` (PolicyKit) for administrator approval
- Optional: `qrencode` for the setup QR code

On Arch/CachyOS:

```bash
sudo pacman -S networkmanager iw iptables python-gobject gtk4 libadwaita polkit qrencode
```

Your Wi-Fi driver must support **AP + managed mode on one channel**. You can check:

```bash
iw list | sed -n '/valid interface combinations/,/^[^ \t]/p'
```

Look for a line containing both `managed` and `AP`. If it says `#channels <= 1`, that is fine: the hotspot simply follows the same channel as your Wi-Fi connection. This is how a single-radio card shares Wi-Fi.

## Install

```bash
git clone https://github.com/mohamed-helmy22020/relayfi.git
cd relayfi
sudo ./install.sh
```

Then launch **RelayFi** from the application menu, or run:

```bash
relayfi
```

## Development / run without installing

```bash
chmod +x bin/relayfi bin/relayfi-helper run.sh
./run.sh
```

The start/stop operations are performed by `relayfi-helper` through `pkexec`, so you will get a normal administrator authentication prompt.

## How it works

1. `relayfi-helper` detects the active Wi-Fi connection and its channel.
2. It creates `hotspot_ap` with `iw dev wlan0 interface add hotspot_ap type __ap`.
3. NetworkManager activates a WPA2 AP profile on `hotspot_ap` with `ipv4.method shared`.
4. Forwarding rules and a masquerade rule are added so clients can reach the internet.
5. `wlan0` stays connected. The AP is forced onto the same channel because the card has one radio.

The hotspot keeps running when the window is closed. Open the app again and press **Stop Hotspot** to turn it off.

## Troubleshooting

- **"Adapter dropped the existing Wi-Fi connection"** — the driver does not support simultaneous station + AP mode. No userspace app can work around that.
- **Clients connect but have no internet** — check that the upstream connection has a default route and that no other firewall is overriding the helper's rules.
- **The hotspot works for a while, then everything loses internet** — the station and AP share one radio on most laptop cards. The helper turns off station Wi-Fi power saving for the hotspot lifetime; check it with `iw dev wlan0 get power_save` (it should say `off` while running). Also make sure the upstream Wi-Fi does not roam to another access point or band: with a `#channels <= 1` card the AP must stay on the station's channel, so a roam can briefly break every client. `sudo ./diagnose.sh` captures a snapshot while the problem is happening.
- **The app warns that the upstream signal is weak** — below about -70 dBm the shared link is marginal and every hotspot client inherits its packet loss. Move the computer closer to the router, use Ethernet as the upstream, or connect to a stronger Wi-Fi network before starting the hotspot.
- **Stalls while Bluetooth headphones are playing** — Wi-Fi and Bluetooth usually share the same 2.4 GHz radio on laptop combo cards. Active Bluetooth audio can cause periodic Wi-Fi dropouts. Pause the audio, use wired speakers, or use Ethernet while the hotspot is busy.
- **5 GHz hotspot takes a while to appear** — DFS channels need a radar check. Using a 2.4 GHz Wi-Fi connection avoids that wait.
- **No QR button** — install `qrencode`.
- **Reset saved settings** — remove `~/.config/relayfi/config.json`.

## Uninstall

```bash
sudo ./uninstall.sh
```

Your saved settings are kept unless you delete `~/.config/relayfi` yourself.
