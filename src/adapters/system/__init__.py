"""System adapters: Wake-on-LAN, power control, notifications, process control, and VPN monitor."""

from .notifier import SystemNotifier
from .power_ctl import WindowsPowerController
from .process_ctl import (
    ZALO_PROCESS_NAMES,
    find_zalo_executable,
    launch_zalo_app,
    list_running_zalo_processes,
    terminate_zalo_processes,
)
from .tailscale_monitor import find_tailscale_binary, get_tailscale_status
from .wol import create_magic_packet, normalize_mac_address, send_wake_on_lan

__all__ = [
    "send_wake_on_lan",
    "normalize_mac_address",
    "create_magic_packet",
    "WindowsPowerController",
    "SystemNotifier",
    "ZALO_PROCESS_NAMES",
    "find_zalo_executable",
    "list_running_zalo_processes",
    "terminate_zalo_processes",
    "launch_zalo_app",
    "find_tailscale_binary",
    "get_tailscale_status",
]
