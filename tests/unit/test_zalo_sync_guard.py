"""Unit and integration tests for 3-Layer Zero-Binary-Patch ZaloSyncGuard (v3.2.0).

Covers:
1. Layer 1 — SelectiveLoopbackProxy (real loopback sockets on 127.0.0.1):
   - Blocks zcld.chat.zalo.me & zfml.chat.zalo.me with HTTP 403 Forbidden.
   - Allows CONNECT tunneling to a local echo server when block_all_network=False.
   - Blocks all hosts with HTTP 403 Forbidden when block_all_network=True.
2. Layer 2 — Zero False-Positive Context Gate & Real Native Win32 UIA Suppressor:
   - Rejects chat text containing dismiss label without sync dialog context.
   - Real offscreen Win32 window (-3000, -3000) with STATIC "Đồng bộ tin nhắn" +
     BUTTON "Không đồng bộ tin nhắn" is suppressed silently via COM IUIAutomation.
3. Layer 3 — SQLite SecureLocalstorage.db Auto-Suppressor:
   - Deletes z_needSyncMsg and writes dontSuggest=true for discovered UIDs.
4. MultiVaultService Integration (job_zalo_default):
   - lock_job seeds config.json (_dp_sync_guard: true) while keeping JobLockStatus.LOCKED.
   - unlock_job isolates & cleans decoy account session while restoring original vault 100%.
   - unlock_job rolls back cleanly if vault decryption fails (Zero Data Loss).
"""

from __future__ import annotations

import ctypes
import json
import os
import socket
import sqlite3
import sys
import threading
import time
from ctypes import wintypes
from pathlib import Path
from unittest.mock import patch

import pytest

from src.adapters.system.zalo_sync_guard import (
    GUARD_CONFIG_MARKER,
    SelectiveLoopbackProxy,
    _NativeWin32UIASuppressor,
    arm_zalo_sync_guard,
    disarm_zalo_sync_guard,
    is_guard_proxy_config_file,
    match_sync_dialog_context_and_button,
    should_block_proxy_host,
    suppress_zalo_sqlite_sync_flags,
)
from src.domain.enums import JobLockStatus
from src.services.multi_vault_service import MultiVaultService


def _get_free_port() -> int:
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])
    finally:
        s.close()


# ============================================================================
# Layer 1: SelectiveLoopbackProxy Real Socket Tests
# ============================================================================


def test_layer1_selective_loopback_proxy_blocks_zcloud_and_tunnels_allowed_hosts() -> None:
    """Verify real TCP CONNECT filtering for ZCloud vs allowed hosts and full offline mode."""
    assert should_block_proxy_host("zcld.chat.zalo.me", False) is True
    assert should_block_proxy_host("sub.zfml.chat.zalo.me:443", False) is True
    assert should_block_proxy_host("id.zalo.me:443", False) is False
    assert should_block_proxy_host("id.zalo.me:443", True) is True

    # Start a local TCP echo server to test bidirectional CONNECT tunnel
    echo_sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    echo_sock.bind(("127.0.0.1", 0))
    echo_port = int(echo_sock.getsockname()[1])
    echo_sock.listen(4)
    echo_sock.settimeout(3.0)
    echo_stop = threading.Event()

    def _echo_loop() -> None:
        while not echo_stop.is_set():
            try:
                conn, _ = echo_sock.accept()
            except OSError:
                break
            with conn:
                conn.settimeout(2.0)
                data = conn.recv(4096)
                if data:
                    conn.sendall(b"ECHO:" + data)

    echo_thread = threading.Thread(target=_echo_loop, daemon=True)
    echo_thread.start()

    proxy_port = _get_free_port()
    proxy = SelectiveLoopbackProxy(port=proxy_port, block_all_network=False)
    assert proxy.start() is True

    try:
        # 1. Blocked ZCloud hosts return HTTP/1.1 403 Forbidden immediately
        for blocked_host in ("zcld.chat.zalo.me:443", "zfml.chat.zalo.me:443"):
            with socket.create_connection(("127.0.0.1", proxy_port), timeout=3.0) as s:
                s.sendall(
                    f"CONNECT {blocked_host} HTTP/1.1\r\nHost: {blocked_host}\r\n\r\n".encode()
                )
                resp = s.recv(4096)
                assert b"403 Forbidden" in resp

        # 2. Allowed host tunnels bidirectionally when block_all_network=False
        with socket.create_connection(("127.0.0.1", proxy_port), timeout=3.0) as s:
            s.sendall(
                f"CONNECT 127.0.0.1:{echo_port} HTTP/1.1\r\nHost: 127.0.0.1:{echo_port}\r\n\r\n".encode()
            )
            hdr = s.recv(4096)
            assert b"200 Connection Established" in hdr
            s.sendall(b"hello_qr_login")
            echoed = s.recv(4096)
            assert echoed == b"ECHO:hello_qr_login"

        # 3. Full offline mode blocks even 127.0.0.1 echo target with 403 Forbidden
        proxy.set_block_all_network(True)
        with socket.create_connection(("127.0.0.1", proxy_port), timeout=3.0) as s:
            s.sendall(
                f"CONNECT 127.0.0.1:{echo_port} HTTP/1.1\r\nHost: 127.0.0.1:{echo_port}\r\n\r\n".encode()
            )
            resp_all = s.recv(4096)
            assert b"403 Forbidden" in resp_all
    finally:
        proxy.stop()
        echo_stop.set()
        echo_sock.close()
        echo_thread.join(timeout=1.5)


# ============================================================================
# Layer 2: Zero False-Positive Context Gate & Real Win32 UIA Suppressor
# ============================================================================


def test_layer2_context_gate_prevents_false_positives_and_matches_real_sync_dialog() -> None:
    """Never click a button unless sync dialog context is simultaneously present."""
    # Case 1: Chat message mentions dismiss phrase, but NO sync dialog context -> None
    chat_only_texts = [
        "Nguyễn Văn A",
        "Bạn nhớ bấm Không đồng bộ tin nhắn nhé",
        "Gửi",
    ]
    chat_buttons = [("Không đồng bộ tin nhắn", "btn_fake"), ("Gửi", "btn_send")]
    assert match_sync_dialog_context_and_button(chat_only_texts, chat_buttons) is None

    # Case 2: Real sync dialog context + dismiss button -> returns button payload
    dialog_texts = [
        "Đồng bộ tin nhắn gần đây",
        "Zalo sẽ đồng bộ toàn bộ các hội thoại từ điện thoại",
        "Không đồng bộ tin nhắn",
    ]
    dialog_buttons = [("Đồng bộ ngay", "btn_sync"), ("Không đồng bộ tin nhắn", "btn_reject")]
    assert match_sync_dialog_context_and_button(dialog_texts, dialog_buttons) == "btn_reject"


@pytest.mark.skipif(sys.platform != "win32", reason="Native Win32 UIA test requires Windows")
def test_layer2_native_win32_uia_suppresses_offscreen_sync_dialog() -> None:
    """Spawn a real offscreen Win32 window (-3000,-3000) and verify silent UIA Invoke."""
    user32 = ctypes.windll.user32
    kernel32 = ctypes.windll.kernel32

    lresult_t = ctypes.c_ssize_t
    wndproc_t = ctypes.WINFUNCTYPE(
        lresult_t, wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM
    )

    class WNDCLASSW(ctypes.Structure):
        _fields_ = [
            ("style", wintypes.UINT),
            ("lpfnWndProc", wndproc_t),
            ("cbClsExtra", ctypes.c_int),
            ("cbWndExtra", ctypes.c_int),
            ("hInstance", wintypes.HINSTANCE),
            ("hIcon", wintypes.HICON),
            ("hCursor", wintypes.HANDLE),
            ("hbrBackground", wintypes.HBRUSH),
            ("lpszMenuName", wintypes.LPCWSTR),
            ("lpszClassName", wintypes.LPCWSTR),
        ]

    kernel32.GetModuleHandleW.argtypes = [wintypes.LPCWSTR]
    kernel32.GetModuleHandleW.restype = wintypes.HMODULE
    user32.DefWindowProcW.argtypes = [
        wintypes.HWND,
        wintypes.UINT,
        wintypes.WPARAM,
        wintypes.LPARAM,
    ]
    user32.DefWindowProcW.restype = lresult_t
    user32.RegisterClassW.argtypes = [ctypes.POINTER(WNDCLASSW)]
    user32.RegisterClassW.restype = wintypes.ATOM
    user32.CreateWindowExW.argtypes = [
        wintypes.DWORD,
        wintypes.LPCWSTR,
        wintypes.LPCWSTR,
        wintypes.DWORD,
        ctypes.c_int,
        ctypes.c_int,
        ctypes.c_int,
        ctypes.c_int,
        wintypes.HWND,
        wintypes.HMENU,
        wintypes.HINSTANCE,
        wintypes.LPVOID,
    ]
    user32.CreateWindowExW.restype = wintypes.HWND
    user32.PostMessageW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
    user32.PostMessageW.restype = wintypes.BOOL
    user32.UnregisterClassW.argtypes = [wintypes.LPCWSTR, wintypes.HINSTANCE]

    wm_command = 0x0111
    wm_close = 0x0010
    wm_destroy = 0x0002
    ws_popup = 0x80000000
    ws_visible = 0x10000000
    ws_child = 0x40000000
    bs_pushbutton = 0x00000000
    btn_id = 1042

    clicked_event = threading.Event()
    ready_event = threading.Event()
    hwnd_holder: list[int] = []
    class_name = f"DPTestUIAWindow_{os.getpid()}_{int(time.time() * 1000)}"
    h_instance = kernel32.GetModuleHandleW(None)

    def _wnd_proc(hwnd: int, msg: int, wparam: int, lparam: int) -> int:
        if msg == wm_command and (wparam & 0xFFFF) == btn_id:
            clicked_event.set()
            return 0
        if msg == wm_destroy:
            user32.PostQuitMessage(0)
            return 0
        return int(user32.DefWindowProcW(hwnd, msg, wparam, lparam))

    wnd_proc_ref = wndproc_t(_wnd_proc)

    def _ui_thread() -> None:
        wc = WNDCLASSW()
        wc.lpfnWndProc = wnd_proc_ref
        wc.hInstance = h_instance
        wc.lpszClassName = class_name
        user32.RegisterClassW(ctypes.byref(wc))

        hwnd = user32.CreateWindowExW(
            0,
            class_name,
            "Zalo Test Sync Dialog",
            ws_popup | ws_visible,
            -3000,
            -3000,
            400,
            200,
            None,
            None,
            h_instance,
            None,
        )
        user32.CreateWindowExW(
            0,
            "STATIC",
            "Đồng bộ tin nhắn",
            ws_child | ws_visible,
            10,
            10,
            300,
            30,
            hwnd,
            None,
            h_instance,
            None,
        )
        user32.CreateWindowExW(
            0,
            "BUTTON",
            "Không đồng bộ tin nhắn",
            ws_child | ws_visible | bs_pushbutton,
            10,
            60,
            220,
            35,
            hwnd,
            wintypes.HMENU(btn_id),
            h_instance,
            None,
        )
        hwnd_holder.append(hwnd)
        ready_event.set()

        msg = wintypes.MSG()
        while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
            user32.TranslateMessage(ctypes.byref(msg))
            user32.DispatchMessageW(ctypes.byref(msg))

        user32.UnregisterClassW(class_name, h_instance)

    t = threading.Thread(target=_ui_thread, daemon=True)
    t.start()
    assert ready_event.wait(timeout=5.0) is True
    hwnd = hwnd_holder[0]
    assert hwnd != 0

    suppressor = _NativeWin32UIASuppressor()
    try:
        assert suppressor.initialize() is True
        suppressed = suppressor.scan_and_suppress_window(hwnd)
        assert suppressed is True
        assert clicked_event.wait(timeout=3.0) is True
    finally:
        suppressor.shutdown()
        user32.PostMessageW(hwnd, wm_close, 0, 0)
        t.join(timeout=3.0)


# ============================================================================
# Layer 3: SQLite SecureLocalstorage.db Auto-Suppressor
# ============================================================================


def test_layer3_suppress_zalo_sqlite_sync_flags(tmp_path: Path) -> None:
    """Verify z_needSyncMsg is deleted and dontSuggest=true is seeded for discovered UIDs."""
    zalo_data = tmp_path / "ZaloData"
    prod_dir = zalo_data / "Database" / "_production"
    uid_dir = prod_dir / "1794607613812562239"
    uid_dir.mkdir(parents=True)

    db_path = prod_dir / "SecureLocalstorage.db"
    conn = sqlite3.connect(str(db_path))
    conn.execute('CREATE TABLE "async-store" (key TEXT PRIMARY KEY, val TEXT)')
    conn.execute(
        'INSERT INTO "async-store" (key, val) VALUES (?, ?)',
        ("z_needSyncMsg", '"1"'),
    )
    conn.commit()
    conn.close()

    changed = suppress_zalo_sqlite_sync_flags(zalo_data)
    assert changed is True

    conn2 = sqlite3.connect(str(db_path))
    row_need = conn2.execute(
        'SELECT val FROM "async-store" WHERE key = ?', ("z_needSyncMsg",)
    ).fetchone()
    row_cfg = conn2.execute(
        'SELECT val FROM "async-store" WHERE key = ?',
        ("1794607613812562239_sync_cross_settings",),
    ).fetchone()
    conn2.close()

    assert row_need is None
    assert row_cfg is not None
    parsed = json.loads(row_cfg[0])
    assert parsed["dontSuggest"] is True
    assert parsed["hideProgress"] is True

    # Idempotent second run reports no further change needed
    assert suppress_zalo_sqlite_sync_flags(zalo_data) is False


# ============================================================================
# Layer 4: MultiVaultService Integration (LOCKED status, Decoy Wipe, Rollback)
# ============================================================================


def test_multi_vault_zalo_sync_guard_lock_status_decoy_wipe_and_rollback(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Verify config.json guard keeps LOCKED status, decoy session is wiped on unlock, and errors rollback."""
    zalo_data = Path(os.environ["APPDATA"]) / "ZaloData"
    zalo_orig_uid = zalo_data / "Database" / "_production" / "111222333444"
    zalo_orig_uid.mkdir(parents=True, exist_ok=True)
    (zalo_orig_uid / "orig_chat.db").write_text("ORIGINAL_SECRET_CHAT_DATA", encoding="utf-8")

    service = MultiVaultService(config_path=tmp_path / "sys_jobs.dat")
    monkeypatch.setattr("src.services.multi_vault_service.terminate_zalo_processes", lambda **_kw: True)
    monkeypatch.setattr("src.services.multi_vault_service.launch_zalo_app", lambda: True)

    # 1. Lock Zalo -> seeds config.json with _dp_sync_guard=True, yet status MUST stay LOCKED
    ok_lock, _msg = service.lock_job("job_zalo_default")
    assert ok_lock is True
    cfg_path = zalo_data / "config.json"
    assert cfg_path.is_file()
    assert is_guard_proxy_config_file(cfg_path) is True
    cfg_data = json.loads(cfg_path.read_text(encoding="utf-8"))
    assert cfg_data[GUARD_CONFIG_MARKER] is True
    assert cfg_data["proxy"]["host"] == "127.0.0.1"

    inspected = service.inspect_job_status("job_zalo_default")
    assert inspected.status == JobLockStatus.LOCKED
    assert inspected.file_count == 1  # Vaulted file count preserved; guard config.json ignored

    # 2. Simulate new decoy Zalo login while LOCKED
    decoy_uid_dir = zalo_data / "Database" / "_production" / "999888777"
    decoy_uid_dir.mkdir(parents=True, exist_ok=True)
    decoy_db = decoy_uid_dir / "chat.db"
    decoy_db.write_text("DECOY_ACCOUNT_TEMP_CHAT", encoding="utf-8")

    decoy_ldb_dir = zalo_data / "Local Storage" / "leveldb"
    decoy_ldb_dir.mkdir(parents=True, exist_ok=True)
    decoy_ldb = decoy_ldb_dir / "000099.ldb"
    decoy_ldb.write_bytes(b"DECOY_LEVELDB_SESSION")

    # 3. Chaos Rollback Check: If decrypt_and_unpack fails, decoy files MUST be rolled back intact
    with patch(
        "src.adapters.security.multi_vault_adapter.MultiFolderVaultAdapter.decrypt_and_unpack",
        return_value=(False, 0, "Simulated corrupt vault"),
    ):
        ok_fail, err_msg = service.unlock_job("job_zalo_default", relaunch_app=False)
        assert ok_fail is False
        assert "corrupt" in err_msg.lower()
        assert decoy_db.is_file()
        assert decoy_db.read_text(encoding="utf-8") == "DECOY_ACCOUNT_TEMP_CHAT"
        assert decoy_ldb.is_file()

    # Re-arm guard before happy-path unlock
    arm_zalo_sync_guard(zalo_data_dir=zalo_data, block_all_network=False, start_in_process=False)

    # 4. Happy-Path Unlock: Decoy session is 100% wiped, guard config.json removed, original vault restored
    ok_unlock, _umsg = service.unlock_job("job_zalo_default", relaunch_app=False)
    assert ok_unlock is True
    assert not decoy_db.exists()
    assert not decoy_ldb.exists()
    assert not cfg_path.exists()
    assert (zalo_orig_uid / "orig_chat.db").read_text(encoding="utf-8") == "ORIGINAL_SECRET_CHAT_DATA"

    # Cleanup guard state
    disarm_zalo_sync_guard(zalo_data_dir=zalo_data)
