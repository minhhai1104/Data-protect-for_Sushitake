"""Wake-on-LAN (WoL) system adapter for waking Synology NAS devices.

Constructs RFC-compliant Magic Packets (6x 0xFF followed by 16 repetitions of
the 6-byte target MAC address) and broadcasts them via UDP socket according to
docs/ARCHITECTURE_CONTRACT.md section 1 & 2.
"""

import logging
import re
import socket

logger = logging.getLogger(__name__)

DEFAULT_BROADCAST_IP = "255.255.255.255"
DEFAULT_WOL_PORT = 9
MAGIC_PACKET_HEADER_BYTES = b"\xff" * 6
MAGIC_PACKET_MAC_REPETITIONS = 16
EXPECTED_MAGIC_PACKET_LENGTH = 102


def normalize_mac_address(mac_address: str) -> bytes:
    """Normalize and validate a MAC address string into 6 raw bytes.

    Accepts formats:
    - Colon-delimited: "00:11:32:AA:BB:CC"
    - Hyphen-delimited: "00-11-32-AA-BB-CC"
    - Dot-delimited: "0011.32aa.bbcc"
    - Raw hex without delimiters: "001132AABBCC"

    Args:
        mac_address: Target network card hardware address.

    Returns:
        6 bytes representing the MAC address.

    Raises:
        ValueError: If MAC address string is invalid or cannot be parsed.
    """
    if not mac_address or not isinstance(mac_address, str):
        raise ValueError(f"Invalid MAC address: expected non-empty string, got {mac_address!r}")

    # Remove all standard delimiters (: - . space)
    clean = re.sub(r"[:\-\.\s]", "", mac_address)

    if len(clean) != 12:
        raise ValueError(
            f"Invalid MAC address '{mac_address}': expected 12 hexadecimal characters, got {len(clean)}"
        )

    try:
        mac_bytes = bytes.fromhex(clean)
    except ValueError as exc:
        raise ValueError(f"Invalid MAC address '{mac_address}': contains non-hexadecimal characters") from exc

    return mac_bytes


def create_magic_packet(mac_address: str) -> bytes:
    """Create a 102-byte Wake-on-LAN magic packet for the specified MAC address.

    Args:
        mac_address: Target network card hardware address.

    Returns:
        102-byte Magic Packet binary payload.
    """
    mac_bytes = normalize_mac_address(mac_address)
    packet = MAGIC_PACKET_HEADER_BYTES + (mac_bytes * MAGIC_PACKET_MAC_REPETITIONS)
    assert len(packet) == EXPECTED_MAGIC_PACKET_LENGTH
    return packet


def send_wake_on_lan(
    mac_address: str,
    broadcast_ip: str = DEFAULT_BROADCAST_IP,
    port: int = DEFAULT_WOL_PORT,
    custom_socket: socket.socket | None = None,
) -> bool:
    """Send a Wake-on-LAN Magic Packet via UDP broadcast to wake a Synology NAS.

    Args:
        mac_address: Hardware address of the NAS Ethernet card (e.g. "00:11:32:1A:2B:3C").
        broadcast_ip: IPv4 subnet broadcast address (defaults to 255.255.255.255).
        port: UDP destination port (standard WoL port is 9, alternate is 7).
        custom_socket: Optional pre-configured socket for unit testing/dependency injection.

    Returns:
        True if the packet was successfully sent, False if a socket/network error occurred.

    Raises:
        ValueError: If the MAC address string is malformed or invalid.
    """
    packet = create_magic_packet(mac_address)

    if custom_socket is not None:
        try:
            custom_socket.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
            custom_socket.sendto(packet, (broadcast_ip, port))
            logger.info("Wake-on-LAN Magic Packet sent to %s via %s:%d", mac_address, broadcast_ip, port)
            return True
        except OSError as exc:
            logger.warning("Failed to transmit WoL Magic Packet to %s: %s", mac_address, exc)
            return False

    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
            sock.sendto(packet, (broadcast_ip, port))
            logger.info("Wake-on-LAN Magic Packet broadcasted to %s via %s:%d", mac_address, broadcast_ip, port)
            return True
    except OSError as exc:
        logger.warning("Failed to send Wake-on-LAN broadcast to %s: %s", mac_address, exc)
        return False
