"""Shared pytest isolation safeguards for DATA PROTECT v3.0 test suite.

Guarantees no test accidentally touches real %APPDATA%\\DataProtect, real
%LOCALAPPDATA%, real %USERPROFILE% Zalo directories, or real D:\\DriverStore.
"""

from __future__ import annotations

import contextlib
import logging
import os
import sys
import tempfile
from collections.abc import Iterator
from pathlib import Path

import pytest

_COLLECTION_TMP: tempfile.TemporaryDirectory[str] | None = None
_ORIG_ENV: dict[str, str | None] = {}


def _ensure_tcl_tk_env() -> None:
    """Pin TCL_LIBRARY and TK_LIBRARY from base_prefix so temp APPDATA changes never break Tcl."""
    tcl_base = Path(sys.base_prefix) / "tcl"
    tcl_lib = tcl_base / "tcl8.6"
    tk_lib = tcl_base / "tk8.6"
    if tcl_lib.is_dir():
        os.environ.setdefault("TCL_LIBRARY", str(tcl_lib))
    if tk_lib.is_dir():
        os.environ.setdefault("TK_LIBRARY", str(tk_lib))


_ensure_tcl_tk_env()


def pytest_configure(config: pytest.Config) -> None:
    """Isolate Windows user paths even before test modules are imported during collection."""
    global _COLLECTION_TMP
    if _COLLECTION_TMP is not None:
        return
    _COLLECTION_TMP = tempfile.TemporaryDirectory(prefix="dp_pytest_collection_")
    base = Path(_COLLECTION_TMP.name)
    for var, sub in (
        ("APPDATA", "roaming"),
        ("LOCALAPPDATA", "local"),
        ("USERPROFILE", "profile"),
    ):
        _ORIG_ENV[var] = os.environ.get(var)
        sub_dir = base / sub
        sub_dir.mkdir(parents=True, exist_ok=True)
        os.environ[var] = str(sub_dir)


def pytest_unconfigure(config: pytest.Config) -> None:
    """Close any collection-time file handlers and remove collection temp directory."""
    global _COLLECTION_TMP
    logging.shutdown()
    relay_logger = logging.getLogger("src.adapters.system.cloud_relay_listener")
    for handler in list(relay_logger.handlers):
        with contextlib.suppress(Exception):
            handler.close()
        relay_logger.removeHandler(handler)

    for var, orig in _ORIG_ENV.items():
        if orig is None:
            os.environ.pop(var, None)
        else:
            os.environ[var] = orig
    _ORIG_ENV.clear()

    if _COLLECTION_TMP is not None:
        with contextlib.suppress(Exception):
            _COLLECTION_TMP.cleanup()
        _COLLECTION_TMP = None


@pytest.fixture(autouse=True)
def _isolate_windows_runtime_paths(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Redirect Windows user directories and default vault dir to tmp_path per test."""
    roaming = tmp_path / "_isolated_appdata_roaming"
    local = tmp_path / "_isolated_appdata_local"
    profile = tmp_path / "_isolated_userprofile"
    driverstore = tmp_path / "_isolated_driverstore"

    roaming.mkdir(parents=True, exist_ok=True)
    local.mkdir(parents=True, exist_ok=True)
    profile.mkdir(parents=True, exist_ok=True)
    driverstore.mkdir(parents=True, exist_ok=True)

    monkeypatch.setenv("APPDATA", str(roaming))
    monkeypatch.setenv("LOCALAPPDATA", str(local))
    monkeypatch.setenv("USERPROFILE", str(profile))
    monkeypatch.setattr(
        "src.services.multi_vault_service.MultiVaultService._get_default_vault_dir",
        staticmethod(lambda: driverstore),
    )

    # Isolate Tkinter clipboard in-memory so UI tests never pollute real Windows Clipboard
    import tkinter as tk

    clip_buf = [""]

    def _fake_clip_clear(_self: object, **_kw: object) -> None:
        clip_buf[0] = ""

    def _fake_clip_append(_self: object, string: str, **_kw: object) -> None:
        clip_buf[0] += str(string)

    def _fake_clip_get(_self: object, **_kw: object) -> str:
        if not clip_buf[0]:
            raise tk.TclError("CLIPBOARD selection doesn't exist or form \"STRING\" not defined")
        return clip_buf[0]

    monkeypatch.setattr(tk.Misc, "clipboard_clear", _fake_clip_clear)
    monkeypatch.setattr(tk.Misc, "clipboard_append", _fake_clip_append)
    monkeypatch.setattr(tk.Misc, "clipboard_get", _fake_clip_get)

    # Guard against real Windows UAC prompts (ShellExecuteExW) and real netsh firewall edits
    import subprocess as _sp

    _orig_sp_run = _sp.run
    _fake_fw_blocked = [False]

    def _safe_no_uac_elevated_bat(
        bat_path: Path, timeout_sec: float = 10.0  # noqa: ARG001
    ) -> tuple[bool, str]:
        with contextlib.suppress(OSError):
            bat_path.unlink(missing_ok=True)
        return False, "Blocked real UAC elevation in pytest environment."

    def _safe_netsh_subprocess_run(cmd: object, *args: object, **kwargs: object) -> object:
        if isinstance(cmd, (list, tuple)) and len(cmd) > 0 and str(cmd[0]).lower() == "netsh":
            joined = " ".join(str(c) for c in cmd).lower()
            if "show" in joined and "rule" in joined:
                rc = 0 if _fake_fw_blocked[0] else 1
                return _sp.CompletedProcess(cmd, rc, stdout="", stderr="")
            if "add" in joined and "rule" in joined:
                _fake_fw_blocked[0] = True
                return _sp.CompletedProcess(cmd, 0, stdout="Ok.", stderr="")
            if "delete" in joined and "rule" in joined:
                _fake_fw_blocked[0] = False
                return _sp.CompletedProcess(cmd, 0, stdout="Ok.", stderr="")
            return _sp.CompletedProcess(cmd, 1, stdout="", stderr="Blocked netsh in pytest")
        return _orig_sp_run(cmd, *args, **kwargs)  # type: ignore[call-overload]

    monkeypatch.setattr(
        "src.adapters.system.zalo_network_guard._run_elevated_bat",
        _safe_no_uac_elevated_bat,
    )
    monkeypatch.setattr(
        "src.adapters.system.zalo_network_guard.subprocess.run",
        _safe_netsh_subprocess_run,
    )


def _tk_window_alive(window: object) -> bool:
    try:
        return bool(window.winfo_exists())  # type: ignore[attr-defined]
    except Exception:
        return False


@pytest.fixture(autouse=True)
def _cleanup_customtkinter_state() -> Iterator[None]:
    """Prune destroyed Tk/CTk roots from global CustomTkinter trackers after each test."""
    yield
    if "customtkinter" not in sys.modules:
        return
    try:
        from customtkinter.windows.widgets.appearance_mode.appearance_mode_tracker import (
            AppearanceModeTracker,
        )
        from customtkinter.windows.widgets.scaling.scaling_tracker import ScalingTracker

        AppearanceModeTracker.app_list[:] = [
            app for app in AppearanceModeTracker.app_list if _tk_window_alive(app)
        ]
        if not AppearanceModeTracker.app_list:
            AppearanceModeTracker.update_loop_running = False

        dead_windows = [
            w for w in list(ScalingTracker.window_widgets_dict.keys()) if not _tk_window_alive(w)
        ]
        for w in dead_windows:
            ScalingTracker.window_widgets_dict.pop(w, None)
            ScalingTracker.window_dpi_scaling_dict.pop(w, None)
        if not ScalingTracker.window_widgets_dict:
            ScalingTracker.update_loop_running = False
    except Exception:
        pass

