"""Shared, unprivileged logic for the hotspot app and its root helper."""

from __future__ import annotations

from .commands import (
    CommandError,
    _command_env,
    _redact_argv,
    command,
    nmcli,
    nmcli_value,
    run,
)
from .config import config_path, load_config, save_config
from .constants import (
    AP_ADDRESS,
    AP_IFACE,
    AP_NETWORK,
    DHCP_RANGE,
    LOCK_FILE,
    PROFILE_ID,
    STATE_DIR,
    STATE_FILE,
)
from .detection import (
    active_connection_names,
    ap_mode_support,
    default_route_devices,
    detect_upstream,
    iw_interface_info,
    profile_exists,
)
from .formatting import format_bytes, network_of
from .models import Client, HotspotStatus, Upstream
from .parsers import (
    parse_devices,
    parse_iw_info,
    parse_ipv4_address,
    parse_power_save,
    parse_station_dump,
    terse_split,
    terse_unescape,
)
from .spec import read_and_remove_start_spec, write_start_spec
from .status import (
    get_status,
    interface_ipv4,
    neighbour_ips,
    station_clients,
)
from .validation import (
    credential_error,
    default_ssid,
    generate_password,
    valid_password,
    valid_ssid,
)

__all__ = [
    "AP_ADDRESS",
    "AP_IFACE",
    "AP_NETWORK",
    "DHCP_RANGE",
    "LOCK_FILE",
    "PROFILE_ID",
    "STATE_DIR",
    "STATE_FILE",
    "Client",
    "CommandError",
    "HotspotStatus",
    "Upstream",
    "active_connection_names",
    "ap_mode_support",
    "command",
    "config_path",
    "credential_error",
    "default_route_devices",
    "default_ssid",
    "detect_upstream",
    "format_bytes",
    "generate_password",
    "get_status",
    "interface_ipv4",
    "iw_interface_info",
    "load_config",
    "neighbour_ips",
    "network_of",
    "nmcli",
    "nmcli_value",
    "parse_devices",
    "parse_iw_info",
    "parse_ipv4_address",
    "parse_power_save",
    "parse_station_dump",
    "profile_exists",
    "read_and_remove_start_spec",
    "run",
    "save_config",
    "station_clients",
    "terse_split",
    "terse_unescape",
    "valid_password",
    "valid_ssid",
    "write_start_spec",
]
