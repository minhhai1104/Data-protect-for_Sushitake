# -*- mode: python ; coding: utf-8 -*-
import re
from pathlib import Path
from PyInstaller.utils.hooks import collect_data_files
from PyInstaller.utils.win32.versioninfo import (
    FixedFileInfo,
    StringFileInfo,
    StringStruct,
    StringTable,
    VarFileInfo,
    VarStruct,
    VSVersionInfo,
)

BASE_DIR = Path(globals().get("SPECPATH", ".")).resolve()


def _read_app_version() -> str:
    init_text = (BASE_DIR / "src" / "__init__.py").read_text(encoding="utf-8")
    m = re.search(r'__version__\s*=\s*"([^"]+)"', init_text)
    return m.group(1) if m else "3.1.2"


APP_VERSION = _read_app_version()
_ver_parts = ([int(x) for x in APP_VERSION.split(".") if x.isdigit()] + [0, 0, 0, 0])[:4]
_ver_tuple = (_ver_parts[0], _ver_parts[1], _ver_parts[2], _ver_parts[3])

VERSION_INFO = VSVersionInfo(
    ffi=FixedFileInfo(
        filevers=_ver_tuple,
        prodvers=_ver_tuple,
        mask=0x3F,
        flags=0x0,
        OS=0x40004,
        fileType=0x1,
        subtype=0x0,
        date=(0, 0),
    ),
    kids=[
        StringFileInfo(
            [
                StringTable(
                    "040904B0",
                    [
                        StringStruct("CompanyName", "DATA PROTECT Security"),
                        StringStruct("FileDescription", f"DATA PROTECT v{APP_VERSION}"),
                        StringStruct("FileVersion", f"{APP_VERSION}.0"),
                        StringStruct("InternalName", "DataProtect"),
                        StringStruct("OriginalFilename", "DataProtect.exe"),
                        StringStruct("ProductName", "DATA PROTECT"),
                        StringStruct("ProductVersion", APP_VERSION),
                    ],
                )
            ]
        ),
        VarFileInfo([VarStruct("Translation", [1033, 1200])]),
    ],
)

datas = [
    (str(BASE_DIR / "src" / "ui" / "theme"), "src/ui/theme"),
    (str(BASE_DIR / "assets"), "assets"),
]
datas += collect_data_files("customtkinter")

hiddenimports = [
    # Third-party runtime dependencies
    "customtkinter",
    "pystray",
    "pystray._win32",
    "PIL",
    "PIL.Image",
    "PIL.ImageDraw",
    "PIL._tkinter_finder",
    "paramiko",
    "cryptography",
    "send2trash",
    "send2trash.plat_win",
    "requests",
    "keyring",
    "keyring.backends.Windows",
    "sqlite3",
    "winsound",
    "win32api",
    "win32con",
    "win32gui",
    # Domain
    "src.domain.enums",
    "src.domain.models",
    "src.domain.exceptions",
    "src.domain.protocols",
    # Storage & Persistence Adapters
    "src.adapters.storage.base",
    "src.adapters.storage.factory",
    "src.adapters.storage.local_fs",
    "src.adapters.storage.smb_nas",
    "src.adapters.storage.ftp_nas",
    "src.adapters.storage.sftp_nas",
    "src.adapters.persistence.sqlite_db",
    "src.adapters.persistence.catalog_repo",
    # Security Adapters
    "src.adapters.security.app_paths",
    "src.adapters.security.hardware_key",
    "src.adapters.security.multi_vault_adapter",
    "src.adapters.security.app_auth_guard",
    "src.adapters.security.keyring_store",
    "src.adapters.security.delta_buffer",
    # System Adapters
    "src.adapters.system.app_logging",
    "src.adapters.system.windows_startup",
    "src.adapters.system.single_instance",
    "src.adapters.system.cloud_relay_listener",
    "src.adapters.system.telegram_bot_listener",
    "src.adapters.system.process_ctl",
    "src.adapters.system.tailscale_monitor",
    "src.adapters.system.zalo_shield",
    "src.adapters.system.zalo_network_guard",
    "src.adapters.system.zalo_sync_guard",
    "src.adapters.system.ota_updater",
    "src.adapters.system.nas_session_guard",
    "src.adapters.system.wol",
    "src.adapters.system.notifier",
    "src.adapters.system.uninstaller",
    # Services
    "src.services.multi_vault_service",
    "src.services.filter_engine",
    "src.services.verification",
    "src.services.cleanup_service",
    "src.services.backup_engine",
    "src.services.restore_service",
    "src.services.zalo_vault_service",
    "src.services.scheduler",
    # UI v3.0.0
    "src.ui.theme.tokens",
    "src.ui.theme.icons",
    "src.ui.workers.multi_vault_worker",
    "src.ui.viewmodels.formatters",
    "src.ui.views.main_window",
    "src.ui.views.data_protect_view",
    "src.ui.views.zalo_vault_view",
    "src.ui.views.connections_view",
    "src.ui.views.nas_profiles_view",
    "src.ui.views.settings_view",
    "src.ui.views.job_editor_dialog",
    "src.ui.views.test_connection_dialog",
    "src.ui.views.app_lock_view",
    "src.ui.views.decoy_antivirus_view",
    "src.ui.tray.system_tray",
]

a = Analysis(
    [str(BASE_DIR / "main.py")],
    pathex=[str(BASE_DIR)],
    binaries=[],
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[],
    noarchive=False,
    optimize=0,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="DataProtect",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    version=VERSION_INFO,
    icon=[str(BASE_DIR / "assets" / "icon.ico")],
)
coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=True,
    upx_exclude=[],
    name="DataProtect",
)
