"""GTK 4 / libadwaita front-end for Wi-Fi Hotspot Share."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import threading
from dataclasses import dataclass, field
from pathlib import Path

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")

from gi.repository import Adw, Gdk, Gio, GLib, Gtk  # noqa: E402

from . import APP_ID, APP_NAME, __version__
from .common import (  # noqa: E402
    AP_ADDRESS,
    AP_IFACE,
    Client,
    HotspotStatus,
    Upstream,
    command,
    credential_error,
    format_bytes,
    generate_password,
    get_status,
    load_config,
    run,
    save_config,
    valid_password,
    write_start_spec,
)

CSS = """
.hotspot-card {
  background-color: @card_bg_color;
  border: 1px solid alpha(@borders, 0.75);
  border-radius: 18px;
  padding: 18px;
}

.hotspot-icon {
  min-width: 64px;
  min-height: 64px;
  border-radius: 20px;
  background-color: alpha(@accent_bg_color, 0.16);
  color: @accent_bg_color;
}

.hotspot-card.active .hotspot-icon {
  background-color: @accent_bg_color;
  color: @accent_fg_color;
}

.hotspot-title {
  font-size: 1.18rem;
  font-weight: 700;
}

.hotspot-subtitle {
  font-size: 0.95rem;
}

.caption {
  font-size: 0.84rem;
}

.footer-note {
  font-size: 0.85rem;
}

.action-bar {
  padding: 10px 18px;
  border-top: 1px solid @borders;
  background-color: @window_bg_color;
}

.action-button {
  min-height: 46px;
  font-weight: 600;
}

.qr-picture {
  border-radius: 12px;
  background-color: white;
  padding: 12px;
}
"""


def _helper_path() -> Path | None:
    here = Path(__file__).resolve().parent
    candidates = [
        here.parent / "hotspot-helper",
        Path("/usr/local/lib/hotspot-share/hotspot-helper"),
        Path("/usr/lib/hotspot-share/hotspot-helper"),
    ]
    for candidate in candidates:
        if candidate.is_file():
            return candidate
    return None


def _parse_helper_output(stdout: str) -> dict | None:
    for line in reversed(stdout.splitlines()):
        line = line.strip()
        if not line.startswith("{"):
            continue
        try:
            data = json.loads(line)
        except json.JSONDecodeError:
            continue
        if isinstance(data, dict):
            return data
    return None


@dataclass
class OperationResult:
    ok: bool
    message: str
    warnings: list[str] = field(default_factory=list)


def _run_privileged(action: str, spec_path: Path | None = None) -> OperationResult:
    helper = _helper_path()
    if helper is None:
        return OperationResult(False, "The privileged helper could not be found. Reinstall the app.")

    args = [str(helper), action]
    if spec_path is not None:
        args.append(str(spec_path))

    if os.geteuid() == 0:
        argv = [sys.executable, *args]
    else:
        pkexec = command("pkexec")
        if not pkexec:
            return OperationResult(
                False, "pkexec is required for administrator access but was not found."
            )
        argv = [pkexec, *args]

    try:
        completed = run(argv, check=False, timeout=180)
    except Exception as exc:
        return OperationResult(False, str(exc))
    finally:
        if spec_path is not None:
            try:
                spec_path.unlink()
            except OSError:
                pass

    payload = _parse_helper_output(completed.stdout)
    if payload is not None:
        if payload.get("ok"):
            warnings = payload.get("warnings") or []
            return OperationResult(
                True,
                str(payload.get("message") or "Done."),
                [str(item) for item in warnings if item],
            )
        return OperationResult(False, str(payload.get("error") or "The operation failed."))

    stderr = completed.stderr.strip()
    lowered = stderr.lower()
    if completed.returncode in (126, 127) or "dismissed" in lowered or "not authorized" in lowered:
        return OperationResult(False, "Authentication was cancelled.")
    if "no authentication agent" in lowered:
        return OperationResult(False, "No authentication agent is available in this session.")
    message = stderr or completed.stdout.strip() or f"The helper exited with status {completed.returncode}."
    return OperationResult(False, message[:600])


class HotspotWindow(Adw.ApplicationWindow):
    def __init__(self, application: Adw.Application):
        super().__init__(application=application, title=APP_NAME)
        self.set_default_size(560, 730)
        self.set_size_request(420, 540)

        self._config = load_config()
        self._status = HotspotStatus()
        self._busy = False
        self._refreshing = False
        self._timeout_id: int | None = None
        self._client_rows: dict[str, Adw.ActionRow] = {}
        self._client_icons: dict[str, Gtk.Image] = {}
        self._qr_temp: Path | None = None

        self._install_css()
        self._build_ui()
        self._connect_events()

        self._timeout_id = GLib.timeout_add_seconds(2, self._poll_status)
        self._refresh_now()

    # ------------------------------------------------------------------ UI

    def _install_css(self) -> None:
        display = Gdk.Display.get_default()
        if display is None:
            return
        provider = Gtk.CssProvider()
        provider.load_from_data(CSS, -1)
        Gtk.StyleContext.add_provider_for_display(
            display, provider, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION
        )

    def _build_ui(self) -> None:
        self._toast_overlay = Adw.ToastOverlay()
        toolbar = Adw.ToolbarView()

        header = Adw.HeaderBar()
        title = Adw.WindowTitle()
        title.set_title(APP_NAME)
        title.set_subtitle("Share your connection")
        header.set_title_widget(title)

        about_button = Gtk.Button()
        about_button.set_icon_name("help-about-symbolic")
        about_button.set_tooltip_text("About")
        about_button.add_css_class("flat")
        header.pack_end(about_button)
        toolbar.add_top_bar(header)

        scrolled = Gtk.ScrolledWindow()
        scrolled.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        scrolled.set_vexpand(True)

        clamp = Adw.Clamp()
        clamp.set_maximum_size(620)
        clamp.set_tightening_threshold(480)

        content = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=18)
        content.set_margin_top(18)
        content.set_margin_bottom(18)
        content.set_margin_start(18)
        content.set_margin_end(18)

        content.append(self._build_status_card())

        self._banner = Adw.Banner()
        self._banner.set_revealed(False)
        self._banner.set_button_label("Dismiss")
        content.append(self._banner)

        content.append(self._build_settings_group())
        content.append(self._build_connection_group())
        content.append(self._build_clients_group())

        self._footer = Gtk.Label()
        self._footer.set_wrap(True)
        self._footer.set_xalign(0)
        self._footer.add_css_class("footer-note")
        self._footer.add_css_class("dim-label")
        content.append(self._footer)

        clamp.set_child(content)
        scrolled.set_child(clamp)
        toolbar.set_content(scrolled)

        action_bar = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        action_bar.add_css_class("action-bar")

        self._qr_button = Gtk.Button()
        self._qr_button.set_label("QR Code")
        self._qr_button.set_icon_name("view-grid-symbolic")
        self._qr_button.add_css_class("pill")
        self._qr_button.set_visible(False)
        action_bar.append(self._qr_button)

        self._action_button = Gtk.Button()
        self._action_button.set_hexpand(True)
        self._action_button.add_css_class("action-button")
        self._action_button.add_css_class("pill")
        self._action_button.add_css_class("suggested-action")
        action_bar.append(self._action_button)

        toolbar.add_bottom_bar(action_bar)
        self._toast_overlay.set_child(toolbar)
        self.set_content(self._toast_overlay)

        self._about_button = about_button
        self._update_action_button()
        self._update_controls()

    def _build_status_card(self) -> Gtk.Widget:
        self._status_card = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=16)
        self._status_card.add_css_class("hotspot-card")

        icon_box = Gtk.Box()
        icon_box.add_css_class("hotspot-icon")
        icon_box.set_size_request(64, 64)
        icon_box.set_halign(Gtk.Align.CENTER)
        icon_box.set_valign(Gtk.Align.CENTER)
        self._status_icon = Gtk.Image.new_from_icon_name("network-wireless-hotspot-symbolic")
        self._status_icon.set_pixel_size(32)
        self._status_icon.set_hexpand(True)
        self._status_icon.set_vexpand(True)
        self._status_icon.set_halign(Gtk.Align.CENTER)
        self._status_icon.set_valign(Gtk.Align.CENTER)
        icon_box.append(self._status_icon)
        self._status_card.append(icon_box)

        labels = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=3)
        labels.set_hexpand(True)
        labels.set_valign(Gtk.Align.CENTER)

        title_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        self._status_title = Gtk.Label(label="Hotspot is off")
        self._status_title.set_xalign(0)
        self._status_title.set_hexpand(True)
        self._status_title.add_css_class("hotspot-title")
        title_row.append(self._status_title)

        self._spinner = Gtk.Spinner()
        self._spinner.set_visible(False)
        title_row.append(self._spinner)
        labels.append(title_row)

        self._status_subtitle = Gtk.Label()
        self._status_subtitle.set_xalign(0)
        self._status_subtitle.set_wrap(True)
        self._status_subtitle.add_css_class("hotspot-subtitle")
        self._status_subtitle.add_css_class("dim-label")
        labels.append(self._status_subtitle)

        self._status_details = Gtk.Label()
        self._status_details.set_xalign(0)
        self._status_details.set_wrap(True)
        self._status_details.add_css_class("caption")
        self._status_details.add_css_class("dim-label")
        labels.append(self._status_details)

        self._status_card.append(labels)
        return self._status_card

    def _build_settings_group(self) -> Adw.PreferencesGroup:
        group = Adw.PreferencesGroup()
        group.set_title("Hotspot")
        group.set_description("WPA2-Personal. Your settings stay on this computer.")

        self._ssid_row = Adw.EntryRow()
        self._ssid_row.set_title("Network name")
        self._ssid_row.set_text(self._config["ssid"])
        self._ssid_row.set_max_length(32)
        group.add(self._ssid_row)

        self._password_row = Adw.PasswordEntryRow()
        self._password_row.set_title("Password")
        self._password_row.set_text(self._config["password"])
        self._password_row.set_max_length(63)

        generate_button = Gtk.Button()
        generate_button.set_icon_name("view-refresh-symbolic")
        generate_button.set_tooltip_text("Generate a new password")
        generate_button.add_css_class("flat")
        generate_button.connect("clicked", self._on_generate_password)
        self._password_row.add_suffix(generate_button)

        self._copy_password_button = Gtk.Button()
        self._copy_password_button.set_icon_name("edit-copy-symbolic")
        self._copy_password_button.set_tooltip_text("Copy password")
        self._copy_password_button.add_css_class("flat")
        self._copy_password_button.connect("clicked", self._on_copy_password)
        self._password_row.add_suffix(self._copy_password_button)

        group.add(self._password_row)

        security = Adw.ActionRow()
        security.set_title("Security")
        security.set_subtitle("WPA2-Personal (AES)")
        security.set_activatable(False)
        security.add_prefix(self._icon("network-wireless-encrypted-symbolic"))
        group.add(security)
        return group

    def _build_connection_group(self) -> Adw.PreferencesGroup:
        group = Adw.PreferencesGroup()
        group.set_title("Connection")

        self._share_row = Adw.ActionRow()
        self._share_row.set_title("Share from")
        self._share_row.set_activatable(False)
        self._share_icon = self._icon("network-wireless-symbolic")
        self._share_row.add_prefix(self._share_icon)
        group.add(self._share_row)

        self._channel_row = Adw.ActionRow()
        self._channel_row.set_title("Channel")
        self._channel_row.set_activatable(False)
        self._channel_row.add_prefix(self._icon("network-transmit-receive-symbolic"))
        group.add(self._channel_row)

        self._address_row = Adw.ActionRow()
        self._address_row.set_title("Hotspot address")
        self._address_row.set_activatable(False)
        self._address_row.add_prefix(self._icon("network-server-symbolic"))
        self._address_copy_button = Gtk.Button()
        self._address_copy_button.set_icon_name("edit-copy-symbolic")
        self._address_copy_button.set_tooltip_text("Copy hotspot address")
        self._address_copy_button.add_css_class("flat")
        self._address_copy_button.connect("clicked", self._on_copy_address)
        self._address_row.add_suffix(self._address_copy_button)
        group.add(self._address_row)
        return group

    def _build_clients_group(self) -> Adw.PreferencesGroup:
        self._clients_group = Adw.PreferencesGroup()
        self._clients_group.set_title("Connected devices")
        self._clients_count = Gtk.Label()
        self._clients_count.add_css_class("dim-label")
        self._clients_count.add_css_class("caption")
        self._clients_group.set_header_suffix(self._clients_count)
        self._clients_group.set_visible(False)

        self._empty_clients_row = Adw.ActionRow()
        self._empty_clients_row.set_title("No devices connected")
        self._empty_clients_row.set_activatable(False)
        self._empty_clients_row.add_prefix(self._icon("network-wireless-offline-symbolic"))
        return self._clients_group

    @staticmethod
    def _icon(name: str) -> Gtk.Image:
        image = Gtk.Image.new_from_icon_name(name)
        image.set_pixel_size(16)
        return image

    # -------------------------------------------------------------- events

    def _connect_events(self) -> None:
        self._action_button.connect("clicked", self._on_action_clicked)
        self._qr_button.connect("clicked", self._on_show_qr)
        self._about_button.connect("clicked", self._on_about)
        self._banner.connect("button-clicked", lambda banner: banner.set_revealed(False))
        self._ssid_row.connect("changed", self._on_fields_changed)
        self._password_row.connect("changed", self._on_fields_changed)
        self.connect("close-request", self._on_close_request)

    def _on_fields_changed(self, _row: Gtk.Widget) -> None:
        self._update_controls()

    def _on_generate_password(self, _button: Gtk.Button) -> None:
        if self._busy or self._status.running:
            return
        self._password_row.set_text(generate_password())
        self._toast("New password generated.")

    def _on_copy_password(self, _button: Gtk.Button) -> None:
        self._copy_text(self._password_row.get_text(), "Password")

    def _on_copy_address(self, _button: Gtk.Button) -> None:
        address = (self._status.address or AP_ADDRESS).split("/")[0]
        self._copy_text(address, "Address")

    def _on_action_clicked(self, _button: Gtk.Button) -> None:
        if self._busy:
            return
        if self._status.running:
            self._stop_hotspot()
        else:
            self._start_hotspot()

    def _on_show_qr(self, _button: Gtk.Button) -> None:
        ssid = self._ssid_row.get_text()
        password = self._password_row.get_text()
        if not ssid or not valid_password(password):
            self._show_error("Set a network name and a valid password first.")
            return
        self._show_qr_dialog(ssid, password)

    def _on_about(self, _button: Gtk.Button) -> None:
        dialog = Adw.AboutDialog()
        dialog.set_application_name(APP_NAME)
        dialog.set_application_icon(APP_ID)
        dialog.set_version(__version__)
        dialog.set_developer_name("Hotspot Share")
        dialog.set_developers(["Hotspot Share contributors"])
        dialog.set_comments(
            "Keep your Wi-Fi connection and broadcast it as a hotspot using a second "
            "virtual access-point interface."
        )
        dialog.set_license_type(Gtk.License.MIT)
        dialog.present(self)

    def _on_close_request(self, _window: Gtk.Window) -> bool:
        if self._timeout_id is not None:
            GLib.source_remove(self._timeout_id)
            self._timeout_id = None
        ssid = self._ssid_row.get_text()
        password = self._password_row.get_text()
        if not credential_error(ssid, password):
            try:
                save_config(ssid, password)
            except OSError:
                pass
        if self._qr_temp is not None:
            try:
                self._qr_temp.unlink()
            except OSError:
                pass
        return False

    # ------------------------------------------------------------ actions

    def _start_hotspot(self) -> None:
        ssid = self._ssid_row.get_text()
        password = self._password_row.get_text()
        error = credential_error(ssid, password)
        if error:
            self._show_error(error)
            return
        try:
            save_config(ssid, password)
            spec = write_start_spec(ssid, password)
        except OSError as exc:
            self._show_error(f"Could not prepare the hotspot request: {exc}")
            return

        self._set_busy(True, "Starting hotspot…")
        self._banner.set_revealed(False)

        def worker() -> None:
            result = _run_privileged("start", spec)
            GLib.idle_add(self._finish_operation, result)

        threading.Thread(target=worker, daemon=True).start()

    def _stop_hotspot(self) -> None:
        self._set_busy(True, "Stopping hotspot…")
        self._banner.set_revealed(False)

        def worker() -> None:
            result = _run_privileged("stop")
            GLib.idle_add(self._finish_operation, result)

        threading.Thread(target=worker, daemon=True).start()

    def _finish_operation(self, result: OperationResult) -> bool:
        self._set_busy(False)
        if result.ok:
            self._toast(result.message)
            if result.warnings:
                self._banner.set_title(result.warnings[0])
                self._banner.set_revealed(True)
            else:
                self._banner.set_revealed(False)
        else:
            self._show_error(result.message)
        self._refresh_now()
        return False

    def _set_busy(self, busy: bool, message: str | None = None) -> None:
        self._busy = busy
        if busy:
            self._spinner.set_visible(True)
            self._spinner.start()
            if message:
                self._status_subtitle.set_text(message)
        else:
            self._spinner.stop()
            self._spinner.set_visible(False)
        self._update_controls()

    def _update_controls(self) -> None:
        running = self._status.running
        editable = not running and not self._busy
        self._ssid_row.set_sensitive(editable)
        self._password_row.set_sensitive(editable)
        self._copy_password_button.set_sensitive(not self._busy)
        self._copy_password_button.set_visible(not running)
        self._address_copy_button.set_visible(running)
        self._qr_button.set_visible(running and command("qrencode") is not None)

        ssid = self._ssid_row.get_text()
        password = self._password_row.get_text()
        ready = bool(ssid) and valid_password(password) and self._status.upstream is not None
        self._action_button.set_sensitive(not self._busy and (running or ready))

    def _update_action_button(self) -> None:
        running = self._status.running
        self._action_button.remove_css_class("suggested-action")
        self._action_button.remove_css_class("destructive-action")
        if running:
            self._action_button.set_label("Stop Hotspot")
            self._action_button.set_icon_name("process-stop-symbolic")
            self._action_button.add_css_class("destructive-action")
        else:
            self._action_button.set_label("Start Hotspot")
            self._action_button.set_icon_name("network-wireless-hotspot-symbolic")
            self._action_button.add_css_class("suggested-action")

    # -------------------------------------------------------- status view

    def _poll_status(self) -> bool:
        self._refresh_now()
        return GLib.SOURCE_CONTINUE

    def _refresh_now(self) -> None:
        if self._refreshing or self._busy:
            return
        self._refreshing = True

        def worker() -> None:
            try:
                status = get_status()
            except Exception as exc:
                GLib.idle_add(self._status_failed, str(exc))
                return
            GLib.idle_add(self._apply_status, status)

        threading.Thread(target=worker, daemon=True).start()

    def _status_failed(self, message: str) -> bool:
        self._refreshing = False
        self._show_error(f"Could not read the network status: {message}")
        return False

    def _apply_status(self, status: HotspotStatus) -> bool:
        self._refreshing = False
        if self._busy:
            return False
        previous_running = self._status.running
        self._status = status

        if status.running and not previous_running:
            if status.ssid:
                self._ssid_row.set_text(status.ssid)

        self._update_action_button()
        self._update_controls()
        self._update_status_card()
        self._update_connection_group()
        self._update_clients(status.clients)
        self._update_footer()
        return False

    def _update_status_card(self) -> None:
        status = self._status
        running = status.running
        if running:
            self._status_card.add_css_class("active")
            title = "Hotspot is on"
            if status.upstream is not None:
                subtitle = f"{status.ssid or 'Your hotspot'} is sharing {status.upstream.label}."
            else:
                subtitle = f"{status.ssid or 'Your hotspot'} is ready for devices."
            details = []
            if status.channel:
                details.append(f"Channel {status.channel}")
            if status.address:
                details.append(status.address.split("/")[0])
            details.append(
                "1 device connected" if len(status.clients) == 1 else f"{len(status.clients)} devices connected"
            )
            self._status_details.set_text("  •  ".join(details))
            self._status_details.set_visible(True)
        else:
            self._status_card.remove_css_class("active")
            title = "Hotspot is off"
            if status.upstream is None:
                subtitle = "Connect to Wi-Fi or Ethernet first."
            elif status.upstream.kind == "wifi":
                subtitle = f"Share {status.upstream.label} without disconnecting from it."
            else:
                subtitle = f"Share {status.upstream.label} with other devices."
            self._status_details.set_text("")
            self._status_details.set_visible(False)
        self._status_title.set_text(title)
        self._status_subtitle.set_text(subtitle)

    def _update_connection_group(self) -> None:
        status = self._status
        upstream = status.upstream
        if upstream is None:
            self._share_row.set_subtitle("No active connection")
            self._share_icon.set_from_icon_name("network-offline-symbolic")
        else:
            if upstream.kind == "wifi":
                channel = f" • channel {upstream.channel}" if upstream.channel else ""
                self._share_row.set_subtitle(f"{upstream.label} (Wi-Fi{channel})")
                self._share_icon.set_from_icon_name("network-wireless-symbolic")
            else:
                self._share_row.set_subtitle(f"{upstream.label} (Ethernet)")
                self._share_icon.set_from_icon_name("network-wired-symbolic")

        if status.running and status.channel:
            self._channel_row.set_subtitle(f"{status.channel} (same as your Wi-Fi)")
        elif upstream is not None and upstream.kind == "wifi" and upstream.channel:
            self._channel_row.set_subtitle(
                f"Follows {upstream.label} • channel {upstream.channel}"
            )
        elif upstream is not None:
            self._channel_row.set_subtitle("2.4 GHz • channel 6")
        else:
            self._channel_row.set_subtitle("—")

        if status.running:
            address = (status.address or AP_ADDRESS).split("/")[0]
            self._address_row.set_subtitle(address)
            self._address_row.set_visible(True)
        else:
            self._address_row.set_visible(False)

    def _update_clients(self, clients: tuple[Client, ...]) -> None:
        running = self._status.running
        self._clients_group.set_visible(running)
        if not running:
            return

        self._clients_count.set_text(
            "1 connected" if len(clients) == 1 else f"{len(clients)} connected"
        )
        wanted = {client.mac for client in clients}
        for mac in list(self._client_rows):
            if mac not in wanted:
                row = self._client_rows.pop(mac)
                self._client_icons.pop(mac, None)
                self._clients_group.remove(row)

        if not clients:
            if self._empty_clients_row.get_parent() is None:
                self._clients_group.add(self._empty_clients_row)
        elif self._empty_clients_row.get_parent() is not None:
            self._clients_group.remove(self._empty_clients_row)

        for client in clients:
            row = self._client_rows.get(client.mac)
            if row is None:
                row = Adw.ActionRow()
                row.set_activatable(False)
                image = self._icon(self._signal_icon(client.signal_dbm))
                row.add_prefix(image)
                self._clients_group.add(row)
                self._client_rows[client.mac] = row
                self._client_icons[client.mac] = image

            row.set_title(client.title)
            signal = client.signal_label
            traffic = f"↓ {format_bytes(client.rx_bytes)}  ↑ {format_bytes(client.tx_bytes)}"
            if client.ip:
                row.set_subtitle(f"{client.mac}  •  {signal}  •  {traffic}")
            else:
                row.set_subtitle(f"{signal}  •  {traffic}")
            self._client_icons[client.mac].set_from_icon_name(
                self._signal_icon(client.signal_dbm)
            )

    @staticmethod
    def _signal_icon(signal_dbm: int | None) -> str:
        if signal_dbm is None:
            return "network-wireless-signal-none-symbolic"
        if signal_dbm >= -55:
            return "network-wireless-signal-excellent-symbolic"
        if signal_dbm >= -65:
            return "network-wireless-signal-good-symbolic"
        if signal_dbm >= -75:
            return "network-wireless-signal-ok-symbolic"
        return "network-wireless-signal-weak-symbolic"

    def _update_footer(self) -> None:
        status = self._status
        if not status.supports_ap:
            self._footer.set_text(
                "This Wi-Fi adapter does not report access-point support, so the hotspot cannot be created."
            )
        elif status.upstream is not None and status.upstream.kind == "wifi":
            self._footer.set_text(
                "Your Wi-Fi connection stays active. This adapter shares its radio, so the hotspot "
                "uses the same channel as your Wi-Fi connection."
            )
        else:
            self._footer.set_text(
                "The hotspot uses NetworkManager's shared connection mode and is protected with WPA2."
            )

    # -------------------------------------------------------------- misc

    def _copy_text(self, text: str, label: str) -> None:
        if not text:
            return
        display = Gdk.Display.get_default()
        if display is None:
            return
        display.get_clipboard().set(text)
        self._toast(f"{label} copied.")

    def _toast(self, message: str) -> None:
        toast = Adw.Toast.new(message)
        toast.set_timeout(3)
        self._toast_overlay.add_toast(toast)

    def _show_error(self, message: str) -> None:
        self._banner.set_title(message)
        self._banner.set_revealed(True)

    def _show_qr_dialog(self, ssid: str, password: str) -> None:
        qrencode = command("qrencode")
        if not qrencode:
            self._show_error("Install qrencode to display a setup QR code.")
            return

        def escape(value: str) -> str:
            for char in ("\\", ";", ",", ":", '"'):
                value = value.replace(char, "\\" + char)
            return value

        payload = f"WIFI:T:WPA;S:{escape(ssid)};P:{escape(password)};H:false;;"
        fd, name = tempfile.mkstemp(prefix="hotspot-share-qr-", suffix=".png")
        os.close(fd)
        self._qr_temp = Path(name)
        try:
            run(
                (qrencode, "-o", name, "-s", "8", "-m", "2", "-l", "M", payload),
                timeout=15,
            )
            texture = Gdk.Texture.new_from_filename(name)
        except Exception as exc:
            self._show_error(f"Could not create the QR code: {exc}")
            return

        picture = Gtk.Picture.new_for_paintable(texture)
        picture.set_content_fit(Gtk.ContentFit.CONTAIN)
        picture.set_size_request(260, 260)
        picture.add_css_class("qr-picture")
        picture.set_margin_top(12)

        dialog = Adw.MessageDialog()
        dialog.set_transient_for(self)
        dialog.set_heading("Scan to connect")
        dialog.set_body(f"Point your phone's camera at this code to join “{ssid}”.")
        dialog.set_extra_child(picture)
        dialog.add_response("close", "Done")
        dialog.set_close_response("close")
        dialog.set_default_response("close")
        dialog.present()


class HotspotApplication(Adw.Application):
    def __init__(self) -> None:
        super().__init__(application_id=APP_ID, flags=Gio.ApplicationFlags.DEFAULT_FLAGS)
        self.connect("startup", self._on_startup)

    def _on_startup(self, _application: Gio.Application) -> None:
        quit_action = Gio.SimpleAction.new("quit", None)
        quit_action.connect("activate", lambda *_args: self.quit())
        self.add_action(quit_action)
        self.set_accels_for_action("app.quit", ["<primary>q"])

    def do_activate(self) -> None:
        window = self.props.active_window
        if window is None:
            window = HotspotWindow(self)
        window.present()


def main(argv: list[str] | None = None) -> int:
    app = HotspotApplication()
    return app.run(argv if argv is not None else sys.argv)


if __name__ == "__main__":
    raise SystemExit(main())
