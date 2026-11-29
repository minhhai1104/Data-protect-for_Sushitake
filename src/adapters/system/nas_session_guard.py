"""Windows NAS Session Guard Adapter.

Immediately severs all active application and Windows OS (SMB/Explorer) sessions
to the Synology NAS during an instant Panic Wipe so an inspector cannot browse
mounted NAS shares or cached network sessions from the PC.
"""

from __future__ import annotations

import logging
import subprocess
from typing import Any

logger = logging.getLogger(__name__)

CREATE_NO_WINDOW = 0x08000000


def sever_all_nas_sessions(
    nas_host: str | None = None,
    storage_adapter: Any | None = None,
) -> int:
    """Disconnect active storage adapter and sever all Windows SMB network sessions.

    Args:
        nas_host: Optional NAS hostname or IP address to specifically target.
        storage_adapter: Optional StorageAdapter instance to disconnect immediately.

    Returns:
        Number of disconnect actions executed.
    """
    actions = 0

    # 1. Disconnect active Python storage adapter socket (SMB/SFTP/FTPS)
    if storage_adapter is not None:
        try:
            storage_adapter.disconnect()
            actions += 1
        except Exception as exc:
            logger.debug("Storage adapter disconnect warning: %s", exc)

    # 2. Terminate Windows SMB / Explorer mapped sessions (net use)
    commands: list[list[str]] = []
    if nas_host and nas_host.strip():
        clean_host = nas_host.strip().strip("\\/")
        commands.append(["net", "use", rf"\\{clean_host}", "/delete", "/y"])
        commands.append(["net", "use", rf"\\{clean_host}\IPC$", "/delete", "/y"])

    # Also sever any wildcard mapped network drives/sessions on PC
    commands.append(["net", "use", "*", "/delete", "/y"])

    for cmd in commands:
        try:
            subprocess.run(
                cmd,
                capture_output=True,
                text=True,
                timeout=2.5,
                check=False,
                creationflags=CREATE_NO_WINDOW,
            )
            actions += 1
        except Exception as exc:
            logger.debug("Command %s ignored: %s", cmd, exc)

    logger.info("Severed NAS sessions on PC (%d actions executed)", actions)
    return actions
