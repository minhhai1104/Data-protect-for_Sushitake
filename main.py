"""Application entry point for DATA PROTECT v3.0 Desktop GUI.

Initializes rotating diagnostic logging (with secret redaction) and safely
migrates legacy %APPDATA% runtime files once before launching MainWindow.
"""

import sys

from src.adapters.security.app_paths import migrate_legacy_appdata_once
from src.adapters.system.app_logging import setup_app_logging
from src.ui.views.main_window import main as _run_main_window


def main() -> None:
    # CLI Uninstall Mode: executes full uninstallation workflow (steps 0 to 7)
    if any(arg in sys.argv for arg in ("--uninstall", "-u")):
        auto_confirm = any(arg in sys.argv for arg in ("--yes", "-y"))
        from src.adapters.system.uninstaller import run_uninstaller_cli

        sys.exit(run_uninstaller_cli(auto_confirm=auto_confirm))

    # Standalone Background Guard Mode: keeps 3-layer Zalo Sync Guard alive after GUI exit
    if "--zalo-guard" in sys.argv:
        setup_app_logging()
        from src.adapters.system.zalo_sync_guard import run_standalone_zalo_guard_daemon

        sys.exit(run_standalone_zalo_guard_daemon())

    setup_app_logging()
    migrate_legacy_appdata_once()
    _run_main_window()


if __name__ == "__main__":
    main()
