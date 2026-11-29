"""UI Package for DATA PROTECT v3.0.

Exposes design tokens, vector icons, worker threads, formatters, system tray,
and main window views.
"""

from .theme import (
    COLOR_DANGER,
    COLOR_INFO,
    COLOR_SUCCESS,
    COLOR_WARNING,
    DARK_CANVAS,
    DARK_SURFACE_BASE,
    DARK_SURFACE_CARD,
    FONT_BODY_MD,
    FONT_METRIC_SM,
    FONT_TITLE_MD,
    get_icon,
)
from .tray import SystemTrayManager
from .viewmodels import (
    calculate_progress_ratio,
    format_bytes,
    format_eta,
    format_file_counter,
    format_relative_time_ms,
    format_speed,
    get_status_presentation,
    truncate_path,
)
from .views import (
    AppLockView,
    ConnectionsView,
    DataProtectView,
    DecoyAntivirusView,
    JobEditorDialog,
    MainWindow,
    NasProfilesView,
    SettingsView,
    TestConnectionDialog,
    ZaloVaultView,
)
from .workers import (
    AsyncTaskResult,
    AsyncTaskRunner,
    MultiVaultWorkerThread,
    RecoveryUnlockResult,
    VaultSnapshotEvent,
)

__all__ = [
    "MainWindow",
    "AppLockView",
    "DataProtectView",
    "ZaloVaultView",
    "ConnectionsView",
    "NasProfilesView",
    "SettingsView",
    "DecoyAntivirusView",
    "JobEditorDialog",
    "TestConnectionDialog",
    "MultiVaultWorkerThread",
    "AsyncTaskRunner",
    "AsyncTaskResult",
    "VaultSnapshotEvent",
    "RecoveryUnlockResult",
    "SystemTrayManager",
    "format_bytes",
    "format_speed",
    "format_eta",
    "format_file_counter",
    "format_relative_time_ms",
    "calculate_progress_ratio",
    "truncate_path",
    "get_status_presentation",
    "get_icon",
    "COLOR_SUCCESS",
    "COLOR_INFO",
    "COLOR_WARNING",
    "COLOR_DANGER",
    "DARK_CANVAS",
    "DARK_SURFACE_BASE",
    "DARK_SURFACE_CARD",
    "FONT_TITLE_MD",
    "FONT_BODY_MD",
    "FONT_METRIC_SM",
]
