"""Zero-Binary-Patch 3-Layer Zalo Sync Guard for DATA PROTECT (v3.2.0).

Provides deep, non-invasive protection when Zalo PC is in LOCKED state without
modifying a single byte of Electron `app.asar` or `Zalo.exe` (preserving VNG
Authenticode signatures and Electron EmbeddedAsarIntegrityValidation):

1. Layer 1 — Zero-UAC Selective Loopback HTTP/CONNECT Proxy (127.0.0.1:49876..49885):
   - Default (block_all_network=False): Allows QR login and normal chats while
     returning HTTP 403 Forbidden for ZCloud / My Documents endpoints
     (`zcld.chat.zalo.me`, `zfml.chat.zalo.me`) so Chromium never falls back to `direct://`.
   - Full Offline (block_all_network=True): Returns HTTP 403 for all hosts (Zero-UAC).

2. Layer 2 — Real-Time Native Win32 UIA Popup & Banner Suppressor (UIAutomationCore):
   - Uses pure `ctypes` COM calls to `IUIAutomation` (zero external packages).
   - Wakes Electron AXTree via `WM_GETOBJECT` on `Chrome_RenderWidgetHostHWND`.
   - Enforces a strict Zero False-Positive Context Gate: only invokes dismiss/reject
     buttons when sync-dialog context strings are simultaneously present in the
     Zalo window UI tree. Never moves mouse or injects synthetic keystrokes.

3. Layer 3 — SQLite `SecureLocalstorage.db` Auto-Suppressor:
   - Removes `z_needSyncMsg` and seeds `sync_cross_settings.dontSuggest = true`
     for newly detected temporary UIDs in `Database/_production/<uid>`.
"""

from __future__ import annotations

import contextlib
import ctypes
import json
import logging
import os
import select
import socket
import sqlite3
import subprocess
import sys
import threading
import time
from ctypes import wintypes
from pathlib import Path
from typing import Any

from src.adapters.security.app_paths import get_app_data_dir

logger = logging.getLogger(__name__)

# Constants
GUARD_CONFIG_MARKER = "_dp_sync_guard"
GUARD_STATE_FILENAME = "zalo_sync_guard.json"
GUARD_PORT_RANGE = range(49876, 49886)

ZCLOUD_BLOCKED_HOSTS: frozenset[str] = frozenset(
    {
        "zcld.chat.zalo.me",
        "zfml.chat.zalo.me",
    }
)

# Zero False-Positive Context Gate phrases (Vietnamese + English from Zalo app.asar i18n)
SYNC_CONTEXT_PHRASES: tuple[str, ...] = (
    "đồng bộ tin nhắn",
    "đồng bộ tin nhắn gần đây",
    "zalo sẽ đồng bộ toàn bộ các hội thoại",
    "sync chat history",
    "sync recent messages",
    "zalo will sync your entire mobile chat history",
)

# Exact reject/dismiss button labels (lowercased)
SYNC_DISMISS_BUTTON_LABELS: frozenset[str] = frozenset(
    {
        "không đồng bộ tin nhắn",
        "tôi không muốn đồng bộ",
        "dừng đồng bộ tin nhắn",
        "để sau",
        "bỏ qua",
        "do not sync",
        "i do not want to sync",
        "skip",
    }
)


def _get_guard_state_path() -> Path:
    return get_app_data_dir() / GUARD_STATE_FILENAME


def _resolve_default_zalo_data_dir() -> Path:
    appdata = os.environ.get("APPDATA") or str(Path.home() / "AppData" / "Roaming")
    return Path(appdata) / "ZaloData"


def _load_guard_state() -> dict[str, Any]:
    state_path = _get_guard_state_path()
    if not state_path.is_file():
        return {}
    try:
        data = json.loads(state_path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def _save_guard_state(state: dict[str, Any]) -> None:
    state_path = _get_guard_state_path()
    try:
        state_path.parent.mkdir(parents=True, exist_ok=True)
        tmp = state_path.with_suffix(".tmp")
        tmp.write_text(json.dumps(state, indent=2, ensure_ascii=False), encoding="utf-8")
        os.replace(tmp, state_path)
    except OSError as err:
        logger.warning("Failed saving zalo_sync_guard state: %s", err)


def is_guard_proxy_config_file(path: str | Path) -> bool:
    """Return True if path is a small Zalo `config.json` seeded by ZaloSyncGuard."""
    try:
        p = Path(path)
        if p.name.lower() != "config.json":
            return False
        if not p.is_file() or p.stat().st_size > 2048:
            return False
        data = json.loads(p.read_text(encoding="utf-8"))
        return isinstance(data, dict) and data.get(GUARD_CONFIG_MARKER) is True
    except Exception:
        return False


def _is_port_listening(port: int, host: str = "127.0.0.1") -> bool:
    with contextlib.suppress(OSError), socket.create_connection((host, port), timeout=0.15):
        return True
    return False


def _choose_available_port(preferred_port: int | None = None) -> int:
    candidates: list[int] = []
    if preferred_port is not None and preferred_port in GUARD_PORT_RANGE:
        candidates.append(preferred_port)
    for port in GUARD_PORT_RANGE:
        if port not in candidates:
            candidates.append(port)

    for port in candidates:
        if _is_port_listening(port):
            continue
        test_sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        try:
            test_sock.bind(("127.0.0.1", port))
            return port
        except OSError:
            continue
        finally:
            test_sock.close()

    # Fallback to ephemeral port if all preferred ports are busy
    fallback = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        fallback.bind(("127.0.0.1", 0))
        return int(fallback.getsockname()[1])
    finally:
        fallback.close()


def _write_zalo_proxy_config(zalo_data_dir: Path, port: int) -> bool:
    """Write proxy settings to `%APPDATA%\\ZaloData\\config.json` matching Zalo's `hn()`."""
    try:
        zalo_data_dir.mkdir(parents=True, exist_ok=True)
        cfg_path = zalo_data_dir / "config.json"
        existing: dict[str, Any] = {}
        if cfg_path.is_file():
            with contextlib.suppress(Exception):
                loaded = json.loads(cfg_path.read_text(encoding="utf-8"))
                if isinstance(loaded, dict):
                    existing = loaded

        existing["proxy"] = {
            "protocol": "http",
            "host": "127.0.0.1",
            "port": str(port),
        }
        existing[GUARD_CONFIG_MARKER] = True

        tmp = cfg_path.with_suffix(".tmp")
        tmp.write_text(json.dumps(existing, indent=2, ensure_ascii=False), encoding="utf-8")
        os.replace(tmp, cfg_path)
        return True
    except OSError as err:
        logger.warning("Failed writing Zalo proxy config at %s: %s", zalo_data_dir, err)
        return False


def _remove_zalo_proxy_config(zalo_data_dir: Path) -> None:
    """Cleanly remove proxy config seeded by ZaloSyncGuard."""
    cfg_path = zalo_data_dir / "config.json"
    if not cfg_path.is_file():
        return
    try:
        loaded = json.loads(cfg_path.read_text(encoding="utf-8"))
        if not isinstance(loaded, dict):
            return
        if not loaded.get(GUARD_CONFIG_MARKER):
            return
        loaded.pop("proxy", None)
        loaded.pop(GUARD_CONFIG_MARKER, None)
        if not loaded:
            cfg_path.unlink(missing_ok=True)
        else:
            tmp = cfg_path.with_suffix(".tmp")
            tmp.write_text(json.dumps(loaded, indent=2, ensure_ascii=False), encoding="utf-8")
            os.replace(tmp, cfg_path)
    except Exception as err:
        logger.debug("Error cleaning Zalo proxy config at %s: %s", cfg_path, err)


# ============================================================================
# Layer 1: Zero-UAC Selective Loopback HTTP/CONNECT Proxy
# ============================================================================


def should_block_proxy_host(host: str, block_all_network: bool = False) -> bool:
    """Pure decision helper: return True if proxy must reject the requested host."""
    if block_all_network:
        return True
    clean_host = host.strip().lower().split(":", 1)[0]
    if not clean_host:
        return False
    for blocked in ZCLOUD_BLOCKED_HOSTS:
        if clean_host == blocked or clean_host.endswith(f".{blocked}"):
            return True
    return False


class SelectiveLoopbackProxy:
    """Lightweight stdlib HTTP/CONNECT proxy blocking ZCloud or all Zalo traffic."""

    def __init__(self, port: int, block_all_network: bool = False) -> None:
        self.host = "127.0.0.1"
        self.port = port
        self.block_all_network = block_all_network
        self._stop_event = threading.Event()
        self._server_sock: socket.socket | None = None
        self._thread: threading.Thread | None = None

    def set_block_all_network(self, block_all: bool) -> None:
        self.block_all_network = bool(block_all)

    def start(self) -> bool:
        if self._thread and self._thread.is_alive():
            return True
        self._stop_event.clear()
        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        try:
            if sys.platform == "win32" and hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
                sock.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
            else:
                sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            sock.bind((self.host, self.port))
            sock.listen(64)
            sock.settimeout(0.5)
        except OSError as err:
            sock.close()
            logger.warning("SelectiveLoopbackProxy failed binding %s:%d: %s", self.host, self.port, err)
            return False

        self._server_sock = sock
        self._thread = threading.Thread(
            target=self._accept_loop,
            name=f"ZaloSyncProxy-{self.port}",
            daemon=True,
        )
        self._thread.start()
        logger.info(
            "SelectiveLoopbackProxy started on %s:%d (block_all=%s)",
            self.host,
            self.port,
            self.block_all_network,
        )
        return True

    def stop(self) -> None:
        self._stop_event.set()
        if self._server_sock is not None:
            with contextlib.suppress(OSError):
                self._server_sock.close()
            self._server_sock = None
        if self._thread is not None and self._thread.is_alive():
            self._thread.join(timeout=1.5)
        self._thread = None

    def _accept_loop(self) -> None:
        while not self._stop_event.is_set() and self._server_sock is not None:
            try:
                client_sock, _ = self._server_sock.accept()
            except TimeoutError:
                continue
            except OSError:
                break
            t = threading.Thread(
                target=self._handle_client,
                args=(client_sock,),
                daemon=True,
            )
            t.start()

    def _handle_client(self, client_sock: socket.socket) -> None:
        upstream: socket.socket | None = None
        try:
            client_sock.settimeout(10.0)
            raw_req = self._recv_headers(client_sock)
            if not raw_req:
                return

            first_line = raw_req.split(b"\r\n", 1)[0].decode("latin1", errors="ignore")
            parts = first_line.split()
            if len(parts) < 3:
                return

            method, target, _proto = parts[0].upper(), parts[1], parts[2]
            if method == "CONNECT":
                host, port = self._parse_host_port(target, default_port=443)
                if should_block_proxy_host(host, self.block_all_network):
                    client_sock.sendall(
                        b"HTTP/1.1 403 Forbidden\r\nContent-Length: 0\r\nConnection: close\r\n\r\n"
                    )
                    return

                upstream = socket.create_connection((host, port), timeout=10.0)
                client_sock.sendall(b"HTTP/1.1 200 Connection Established\r\n\r\n")
                self._relay_bidirectional(client_sock, upstream)
            else:
                host, port = self._extract_http_host_port(target, raw_req)
                if should_block_proxy_host(host, self.block_all_network):
                    client_sock.sendall(
                        b"HTTP/1.1 403 Forbidden\r\nContent-Length: 0\r\nConnection: close\r\n\r\n"
                    )
                    return
                upstream = socket.create_connection((host, port), timeout=10.0)
                upstream.sendall(raw_req)
                self._relay_bidirectional(client_sock, upstream)
        except Exception:
            with contextlib.suppress(OSError):
                client_sock.sendall(
                    b"HTTP/1.1 502 Bad Gateway\r\nContent-Length: 0\r\nConnection: close\r\n\r\n"
                )
        finally:
            if upstream is not None:
                with contextlib.suppress(OSError):
                    upstream.close()
            with contextlib.suppress(OSError):
                client_sock.close()

    @staticmethod
    def _recv_headers(sock: socket.socket) -> bytes:
        buf = bytearray()
        while b"\r\n\r\n" not in buf and len(buf) < 65536:
            chunk = sock.recv(4096)
            if not chunk:
                break
            buf.extend(chunk)
        return bytes(buf)

    @staticmethod
    def _parse_host_port(authority: str, default_port: int = 443) -> tuple[str, int]:
        clean = authority.strip()
        if ":" in clean and not clean.endswith("]"):
            host_part, port_part = clean.rsplit(":", 1)
            if port_part.isdigit():
                return host_part.strip("[]"), int(port_part)
        return clean.strip("[]"), default_port

    @classmethod
    def _extract_http_host_port(cls, target: str, raw_req: bytes) -> tuple[str, int]:
        if target.lower().startswith("http://"):
            rest = target[7:].split("/", 1)[0]
            return cls._parse_host_port(rest, default_port=80)
        for line in raw_req.split(b"\r\n")[1:]:
            if line.lower().startswith(b"host:"):
                val = line.split(b":", 1)[1].decode("latin1", errors="ignore").strip()
                return cls._parse_host_port(val, default_port=80)
        return "", 80

    def _relay_bidirectional(self, client: socket.socket, upstream: socket.socket) -> None:
        client.setblocking(False)
        upstream.setblocking(False)
        sockets = [client, upstream]
        while not self._stop_event.is_set():
            try:
                readable, _, exceptional = select.select(sockets, [], sockets, 0.5)
            except (OSError, ValueError):
                break
            if exceptional:
                break
            for s in readable:
                other = upstream if s is client else client
                try:
                    data = s.recv(16384)
                except BlockingIOError:
                    continue
                except OSError:
                    return
                if not data:
                    return
                try:
                    other.setblocking(True)
                    other.sendall(data)
                    other.setblocking(False)
                except OSError:
                    return


# ============================================================================
# Layer 2: Real-Time Native Win32 UIA Popup & Banner Suppressor (Pure ctypes COM)
# ============================================================================


_NEGATED_SYNC_PHRASES: tuple[str, ...] = (
    "không đồng bộ",
    "dừng đồng bộ",
    "không muốn đồng bộ",
    "do not sync",
    "don't sync",
)


def find_matching_sync_dismiss_buttons(
    texts: list[str],
    buttons: list[tuple[str, Any]],
) -> list[Any]:
    """Return all dismiss-button payloads ONLY when sync dialog context is also present."""
    has_sync_context = False
    for t in texts:
        low = t.strip().lower()
        if not low or low in SYNC_DISMISS_BUTTON_LABELS:
            continue
        if any(neg in low for neg in _NEGATED_SYNC_PHRASES):
            continue
        if any(phrase in low for phrase in SYNC_CONTEXT_PHRASES):
            has_sync_context = True
            break

    if not has_sync_context:
        return []

    return [
        btn_ref
        for btn_label, btn_ref in buttons
        if btn_label.strip().lower() in SYNC_DISMISS_BUTTON_LABELS
    ]


def match_sync_dialog_context_and_button(
    texts: list[str],
    buttons: list[tuple[str, Any]],
) -> Any | None:
    """Zero False-Positive Context Gate (pure logic, unit-testable on all OSes).

    Returns the first matching dismiss button payload ONLY when both:
      1. At least one text node matches a Zalo sync dialog context phrase, AND
      2. A button label exactly matches one of SYNC_DISMISS_BUTTON_LABELS.
    """
    matches = find_matching_sync_dismiss_buttons(texts, buttons)
    return matches[0] if matches else None


class _GUID(ctypes.Structure):
    _fields_ = [
        ("Data1", wintypes.DWORD),
        ("Data2", wintypes.WORD),
        ("Data3", wintypes.WORD),
        ("Data4", ctypes.c_ubyte * 8),
    ]


def _make_guid(guid_str: str) -> _GUID:
    clean = guid_str.strip("{}")
    parts = clean.split("-")
    d1 = int(parts[0], 16)
    d2 = int(parts[1], 16)
    d3 = int(parts[2], 16)
    d4_bytes = bytes.fromhex(parts[3] + parts[4])
    return _GUID(d1, d2, d3, (ctypes.c_ubyte * 8)(*d4_bytes))


# Standard Windows UIAutomationCore COM GUIDs
_CLSID_CUIAutomation = _make_guid("{FF48DBA4-60EF-4201-AA87-54103EEF594E}")
_IID_IUIAutomation = _make_guid("{30CBE57D-D9D0-452A-AB13-7AC5AC4825EE}")

# UIA Constants
_UIA_TreeScope_Descendants = 4
_UIA_ButtonControlTypeId = 50000
_UIA_InvokePatternId = 10000
_UIA_LegacyIAccessiblePatternId = 10018
_CLSCTX_INPROC_SERVER = 0x1
_COINIT_MULTITHREADED = 0x0
_WM_GETOBJECT = 0x003D
_OBJID_CLIENT = 0xFFFFFFFC
_SMTO_ABORTIFHUNG = 0x0002


class _NativeWin32UIASuppressor:
    """Pure-ctypes COM UIAutomation client for dismissing Zalo sync popups silently."""

    def __init__(self) -> None:
        self._ole32: Any = None
        self._oleaut32: Any = None
        self._user32: Any = None
        self._kernel32: Any = None
        self._uia_ptr = ctypes.c_void_p(0)
        self._com_initialized = False

    def initialize(self) -> bool:
        if sys.platform != "win32":
            return False
        if self._uia_ptr.value:
            return True
        try:
            self._ole32 = ctypes.windll.ole32
            self._oleaut32 = ctypes.windll.oleaut32
            self._user32 = ctypes.windll.user32
            self._kernel32 = ctypes.windll.kernel32

            # CoInitializeEx(NULL, COINIT_MULTITHREADED)
            hr_init = self._ole32.CoInitializeEx(None, _COINIT_MULTITHREADED)
            if hr_init in (0, 1):  # S_OK or S_FALSE
                self._com_initialized = True

            self._ole32.CoCreateInstance.argtypes = [
                ctypes.POINTER(_GUID),
                ctypes.c_void_p,
                wintypes.DWORD,
                ctypes.POINTER(_GUID),
                ctypes.POINTER(ctypes.c_void_p),
            ]
            self._ole32.CoCreateInstance.restype = ctypes.c_long

            ptr = ctypes.c_void_p(0)
            hr = self._ole32.CoCreateInstance(
                ctypes.byref(_CLSID_CUIAutomation),
                None,
                _CLSCTX_INPROC_SERVER,
                ctypes.byref(_IID_IUIAutomation),
                ctypes.byref(ptr),
            )
            if hr != 0 or not ptr.value:
                return False
            self._uia_ptr = ptr
            return True
        except Exception as err:
            logger.debug("UIAutomation COM init failed: %s", err)
            return False

    def shutdown(self) -> None:
        if self._uia_ptr.value:
            self._com_release(self._uia_ptr)
            self._uia_ptr = ctypes.c_void_p(0)
        if self._com_initialized and self._ole32 is not None:
            with contextlib.suppress(Exception):
                self._ole32.CoUninitialize()
            self._com_initialized = False

    @staticmethod
    def _vtable_func(com_ptr: ctypes.c_void_p, index: int, restype: Any, *argtypes: Any) -> Any:
        vtable_ptr = ctypes.cast(com_ptr, ctypes.POINTER(ctypes.c_void_p)).contents
        vtable = ctypes.cast(vtable_ptr, ctypes.POINTER(ctypes.c_void_p))
        fn_type = ctypes.WINFUNCTYPE(restype, ctypes.c_void_p, *argtypes)
        return fn_type(vtable[index])

    @classmethod
    def _com_release(cls, com_ptr: ctypes.c_void_p) -> None:
        if not com_ptr or not com_ptr.value:
            return
        with contextlib.suppress(Exception):
            release_fn = cls._vtable_func(com_ptr, 2, wintypes.ULONG)
            release_fn(com_ptr)

    def _free_bstr(self, bstr_ptr: ctypes.c_void_p) -> None:
        if bstr_ptr and bstr_ptr.value and self._oleaut32 is not None:
            with contextlib.suppress(Exception):
                self._oleaut32.SysFreeString.argtypes = [ctypes.c_void_p]
                self._oleaut32.SysFreeString(bstr_ptr)

    def _get_element_name(self, elem_ptr: ctypes.c_void_p) -> str:
        # IUIAutomationElement::get_CurrentName -> vtable index 23
        get_name = self._vtable_func(elem_ptr, 23, ctypes.c_long, ctypes.POINTER(ctypes.c_void_p))
        bstr = ctypes.c_void_p(0)
        hr = get_name(elem_ptr, ctypes.byref(bstr))
        if hr != 0 or not bstr.value:
            return ""
        try:
            return ctypes.wstring_at(bstr.value)
        finally:
            self._free_bstr(bstr)

    def _get_element_control_type(self, elem_ptr: ctypes.c_void_p) -> int:
        # IUIAutomationElement::get_CurrentControlType -> vtable index 21
        get_ct = self._vtable_func(elem_ptr, 21, ctypes.c_long, ctypes.POINTER(ctypes.c_int))
        ct = ctypes.c_int(0)
        hr = get_ct(elem_ptr, ctypes.byref(ct))
        return ct.value if hr == 0 else 0

    def _try_invoke_single(self, elem_ptr: ctypes.c_void_p) -> bool:
        # IUIAutomationElement::GetCurrentPattern -> vtable index 16
        get_pattern = self._vtable_func(
            elem_ptr, 16, ctypes.c_long, ctypes.c_int, ctypes.POINTER(ctypes.c_void_p)
        )

        # 1. Try InvokePattern (ID=10000), Invoke() is vtable index 3
        pat_ptr = ctypes.c_void_p(0)
        if get_pattern(elem_ptr, _UIA_InvokePatternId, ctypes.byref(pat_ptr)) == 0 and pat_ptr.value:
            try:
                invoke_fn = self._vtable_func(pat_ptr, 3, ctypes.c_long)
                if invoke_fn(pat_ptr) == 0:
                    return True
            finally:
                self._com_release(pat_ptr)

        # 2. Fallback: LegacyIAccessiblePattern (ID=10018), DoDefaultAction() is vtable index 4
        leg_ptr = ctypes.c_void_p(0)
        if (
            get_pattern(elem_ptr, _UIA_LegacyIAccessiblePatternId, ctypes.byref(leg_ptr)) == 0
            and leg_ptr.value
        ):
            try:
                do_default = self._vtable_func(leg_ptr, 4, ctypes.c_long)
                if do_default(leg_ptr) == 0:
                    return True
            finally:
                self._com_release(leg_ptr)

        return False

    def _invoke_element(self, elem_ptr: ctypes.c_void_p) -> bool:
        """Invoke element directly, or walk up to 2 RawView parents for React <button><span>."""
        if self._try_invoke_single(elem_ptr):
            return True

        if not self._uia_ptr.value:
            return False

        # IUIAutomation::get_RawViewWalker -> vtable index 14
        get_walker = self._vtable_func(
            self._uia_ptr, 14, ctypes.c_long, ctypes.POINTER(ctypes.c_void_p)
        )
        walker_ptr = ctypes.c_void_p(0)
        if get_walker(self._uia_ptr, ctypes.byref(walker_ptr)) != 0 or not walker_ptr.value:
            return False

        parent_ptrs: list[ctypes.c_void_p] = []
        try:
            # IUIAutomationTreeWalker::GetParentElement -> vtable index 3
            get_parent = self._vtable_func(
                walker_ptr, 3, ctypes.c_long, ctypes.c_void_p, ctypes.POINTER(ctypes.c_void_p)
            )
            current = elem_ptr
            for _ in range(2):
                parent = ctypes.c_void_p(0)
                if get_parent(walker_ptr, current, ctypes.byref(parent)) != 0 or not parent.value:
                    break
                parent_ptrs.append(parent)
                if self._try_invoke_single(parent):
                    return True
                current = parent
        finally:
            for p in parent_ptrs:
                self._com_release(p)
            self._com_release(walker_ptr)

        return False

    def wake_electron_ax_tree(self, hwnd: int) -> None:
        """Send WM_GETOBJECT to Chromium render child to wake Electron AXTree."""
        if self._user32 is None:
            return
        res = ctypes.c_size_t(0)
        targets = [hwnd]

        def _enum_child(child_hwnd: int, _lp: int) -> bool:
            cls_buf = ctypes.create_unicode_buffer(128)
            self._user32.GetClassNameW(child_hwnd, cls_buf, 128)
            if "Chrome_RenderWidgetHostHWND" in cls_buf.value:
                targets.append(child_hwnd)
            return True

        cb_type = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
        with contextlib.suppress(Exception):
            self._user32.EnumChildWindows(hwnd, cb_type(_enum_child), 0)

        for target_hwnd in targets:
            with contextlib.suppress(Exception):
                self._user32.SendMessageTimeoutW(
                    target_hwnd,
                    _WM_GETOBJECT,
                    0,
                    ctypes.c_long(_OBJID_CLIENT),
                    _SMTO_ABORTIFHUNG,
                    150,
                    ctypes.byref(res),
                )

    def scan_and_suppress_window(self, hwnd: int) -> bool:
        """Scan a single window via UIA and invoke the dismiss button if sync popup is found."""
        if not self._uia_ptr.value:
            return False

        # IUIAutomation::ElementFromHandle -> vtable index 6
        elem_from_hwnd = self._vtable_func(
            self._uia_ptr, 6, ctypes.c_long, wintypes.HWND, ctypes.POINTER(ctypes.c_void_p)
        )
        root_elem = ctypes.c_void_p(0)
        if elem_from_hwnd(self._uia_ptr, hwnd, ctypes.byref(root_elem)) != 0 or not root_elem.value:
            return False

        true_cond = ctypes.c_void_p(0)
        elem_array = ctypes.c_void_p(0)
        acquired_elements: list[ctypes.c_void_p] = []

        try:
            # IUIAutomation::CreateTrueCondition -> vtable index 21
            create_true = self._vtable_func(
                self._uia_ptr, 21, ctypes.c_long, ctypes.POINTER(ctypes.c_void_p)
            )
            if create_true(self._uia_ptr, ctypes.byref(true_cond)) != 0 or not true_cond.value:
                return False

            # IUIAutomationElement::FindAll -> vtable index 6
            find_all = self._vtable_func(
                root_elem,
                6,
                ctypes.c_long,
                ctypes.c_int,
                ctypes.c_void_p,
                ctypes.POINTER(ctypes.c_void_p),
            )
            if (
                find_all(root_elem, _UIA_TreeScope_Descendants, true_cond, ctypes.byref(elem_array))
                != 0
                or not elem_array.value
            ):
                return False

            # IUIAutomationElementArray::get_Length -> vtable index 3
            get_len = self._vtable_func(elem_array, 3, ctypes.c_long, ctypes.POINTER(ctypes.c_int))
            length = ctypes.c_int(0)
            if get_len(elem_array, ctypes.byref(length)) != 0 or length.value <= 0:
                self.wake_electron_ax_tree(hwnd)
                return False

            if length.value < 8:
                self.wake_electron_ax_tree(hwnd)

            # IUIAutomationElementArray::GetElement -> vtable index 4
            get_elem = self._vtable_func(
                elem_array, 4, ctypes.c_long, ctypes.c_int, ctypes.POINTER(ctypes.c_void_p)
            )

            texts: list[str] = []
            button_candidates: list[tuple[int, str, ctypes.c_void_p]] = []
            start_idx = length.value - 1
            stop_idx = max(-1, length.value - 4001)

            # Traverse in reverse so React modal portals appended to document.body are visited first
            for idx in range(start_idx, stop_idx, -1):
                item_ptr = ctypes.c_void_p(0)
                if get_elem(elem_array, idx, ctypes.byref(item_ptr)) != 0 or not item_ptr.value:
                    continue
                acquired_elements.append(item_ptr)
                name = self._get_element_name(item_ptr)
                if not name:
                    continue
                texts.append(name)
                ct = self._get_element_control_type(item_ptr)
                if ct == _UIA_ButtonControlTypeId or name.strip().lower() in SYNC_DISMISS_BUTTON_LABELS:
                    priority = 0 if ct == _UIA_ButtonControlTypeId else 1
                    button_candidates.append((priority, name, item_ptr))

            button_candidates.sort(key=lambda entry: entry[0])
            ordered_buttons = [(name, ptr) for _, name, ptr in button_candidates]
            matched_ptrs = find_matching_sync_dismiss_buttons(texts, ordered_buttons)
            for target_btn in matched_ptrs:
                if self._invoke_element(target_btn):
                    logger.info("ZaloSyncGuard UIA suppressed sync suggestion dialog silently.")
                    return True
            return False
        except Exception as err:
            logger.debug("UIA scan error on hwnd=%s: %s", hwnd, err)
            return False
        finally:
            for e_ptr in acquired_elements:
                self._com_release(e_ptr)
            self._com_release(elem_array)
            self._com_release(true_cond)
            self._com_release(root_elem)

    def find_zalo_windows(self) -> list[int]:
        """Return visible top-level Chrome_WidgetWin_1 handles owned by Zalo.exe."""
        if sys.platform != "win32" or self._user32 is None or self._kernel32 is None:
            return []

        found: list[int] = []
        process_query_limited = 0x1000

        def _enum_cb(hwnd: int, _lp: int) -> bool:
            if not self._user32.IsWindowVisible(hwnd):
                return True
            cls_buf = ctypes.create_unicode_buffer(128)
            self._user32.GetClassNameW(hwnd, cls_buf, 128)
            if cls_buf.value != "Chrome_WidgetWin_1":
                return True

            pid = wintypes.DWORD(0)
            self._user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
            if not pid.value:
                return True

            h_proc = self._kernel32.OpenProcess(process_query_limited, False, pid.value)
            if not h_proc:
                return True
            try:
                exe_buf = ctypes.create_unicode_buffer(512)
                size = wintypes.DWORD(512)
                if (
                    self._kernel32.QueryFullProcessImageNameW(h_proc, 0, exe_buf, ctypes.byref(size))
                    and Path(exe_buf.value).name.lower() == "zalo.exe"
                ):
                    found.append(hwnd)
            finally:
                self._kernel32.CloseHandle(h_proc)
            return True

        cb_type = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
        with contextlib.suppress(Exception):
            self._user32.EnumWindows(cb_type(_enum_cb), 0)
        return found


# ============================================================================
# Layer 3: SQLite `SecureLocalstorage.db` Auto-Suppressor
# ============================================================================


def suppress_zalo_sqlite_sync_flags(zalo_data_dir: Path) -> bool:
    """Clear `z_needSyncMsg` and set `sync_cross_settings.dontSuggest = true` in SecureLocalstorage.db.

    Safe to call repeatedly while Zalo is running (uses short timeout and WAL-friendly writes).
    """
    candidates = [
        zalo_data_dir / "Database" / "_production" / "SecureLocalstorage.db",
        zalo_data_dir / "Partitions" / "zalo" / "SecureLocalstorage.db",
    ]
    db_path = next((p for p in candidates if p.is_file()), None)
    if db_path is None:
        return False

    # Discover active UIDs under Database/_production/<numeric_uid>
    uids: list[str] = []
    prod_dir = zalo_data_dir / "Database" / "_production"
    if prod_dir.is_dir():
        for child in prod_dir.iterdir():
            if child.is_dir() and child.name.isdigit() and len(child.name) >= 6:
                uids.append(child.name)

    changed = False
    try:
        conn = sqlite3.connect(str(db_path), timeout=0.5)
        try:
            cur = conn.cursor()
            cur.execute("SELECT name FROM sqlite_master WHERE type='table' AND name='async-store'")
            if cur.fetchone() is None:
                return False

            # 1. Remove z_needSyncMsg
            cur.execute('DELETE FROM "async-store" WHERE key = ?', ("z_needSyncMsg",))
            if cur.rowcount and cur.rowcount > 0:
                changed = True

            # 2. Seed dontSuggest=true for each discovered UID
            default_setting = {
                "minSeq": 0,
                "maxSeq": 0,
                "hideProgress": True,
                "dontSuggest": True,
                "dontConfirmCancel": True,
                "lastSync": int(time.time() * 1000),
                "lastCloseSuggest": int(time.time() * 1000),
                "showSharedWorkerWhenSync": False,
            }
            for uid in uids:
                for key_name in (f"{uid}_sync_cross_settings", f"sync_cross_settings_{uid}"):
                    cur.execute('SELECT val FROM "async-store" WHERE key = ?', (key_name,))
                    row = cur.fetchone()
                    if row and row[0]:
                        try:
                            parsed = json.loads(row[0])
                            if isinstance(parsed, dict) and parsed.get("dontSuggest") is True:
                                continue
                            if isinstance(parsed, dict):
                                parsed["dontSuggest"] = True
                                parsed["hideProgress"] = True
                                val_str = json.dumps(parsed, separators=(",", ":"))
                            else:
                                val_str = json.dumps(default_setting, separators=(",", ":"))
                        except Exception:
                            val_str = json.dumps(default_setting, separators=(",", ":"))
                        cur.execute(
                            'UPDATE "async-store" SET val = ? WHERE key = ?',
                            (val_str, key_name),
                        )
                        changed = True
                    elif key_name.startswith(uid):
                        val_str = json.dumps(default_setting, separators=(",", ":"))
                        cur.execute(
                            'INSERT OR REPLACE INTO "async-store" (key, val) VALUES (?, ?)',
                            (key_name, val_str),
                        )
                        changed = True

            if changed:
                conn.commit()
        finally:
            conn.close()
    except sqlite3.Error as err:
        logger.debug("SQLite sync flag suppression skipped (locked/busy): %s", err)
    return changed


# ============================================================================
# Unified Guard Service & Public Contract
# ============================================================================


class ZaloSyncGuardService:
    """Coordinates Layer 1 Proxy, Layer 2 Win32 UIA Suppressor, and Layer 3 SQLite Guard."""

    def __init__(
        self,
        zalo_data_dir: Path,
        port: int,
        block_all_network: bool = False,
    ) -> None:
        self.zalo_data_dir = zalo_data_dir
        self.port = port
        self.block_all_network = block_all_network
        self.proxy = SelectiveLoopbackProxy(port=port, block_all_network=block_all_network)
        self._stop_event = threading.Event()
        self._watchdog_thread: threading.Thread | None = None

    def update_config(self, zalo_data_dir: Path, block_all_network: bool) -> None:
        self.zalo_data_dir = zalo_data_dir
        self.block_all_network = block_all_network
        self.proxy.set_block_all_network(block_all_network)

    def start(self) -> bool:
        proxy_ok = self.proxy.start()
        if not self._watchdog_thread or not self._watchdog_thread.is_alive():
            self._stop_event.clear()
            self._watchdog_thread = threading.Thread(
                target=self._watchdog_loop,
                name="ZaloSyncGuardWatchdog",
                daemon=True,
            )
            self._watchdog_thread.start()
        return proxy_ok

    def stop(self) -> None:
        self._stop_event.set()
        self.proxy.stop()
        if self._watchdog_thread and self._watchdog_thread.is_alive():
            self._watchdog_thread.join(timeout=2.0)
        self._watchdog_thread = None

    def _watchdog_loop(self) -> None:
        suppressor = _NativeWin32UIASuppressor()
        uia_ready = suppressor.initialize()
        seen_hwnds: set[int] = set()
        seen_uids: set[str] = set()
        fast_scan_until = 0.0
        last_sqlite_check = 0.0

        try:
            while not self._stop_event.is_set():
                now = time.monotonic()

                # Detect newly appearing UID directories in Database/_production
                new_uid_detected = False
                prod_dir = self.zalo_data_dir / "Database" / "_production"
                if prod_dir.is_dir():
                    with contextlib.suppress(OSError):
                        current_uids = {
                            c.name for c in prod_dir.iterdir() if c.is_dir() and c.name.isdigit()
                        }
                        if current_uids - seen_uids:
                            seen_uids.update(current_uids)
                            new_uid_detected = True
                            fast_scan_until = max(fast_scan_until, now + 45.0)
                            suppress_zalo_sqlite_sync_flags(self.zalo_data_dir)
                            last_sqlite_check = now

                if now - last_sqlite_check >= 3.0 and prod_dir.is_dir():
                    suppress_zalo_sqlite_sync_flags(self.zalo_data_dir)
                    last_sqlite_check = now

                if not uia_ready:
                    self._stop_event.wait(1.0)
                    continue

                hwnds = suppressor.find_zalo_windows()
                if not hwnds:
                    seen_hwnds.clear()
                    self._stop_event.wait(1.0)
                    continue

                for hwnd in hwnds:
                    if hwnd not in seen_hwnds or new_uid_detected:
                        seen_hwnds.add(hwnd)
                        suppressor.wake_electron_ax_tree(hwnd)
                        fast_scan_until = max(fast_scan_until, now + 45.0)

                    suppressor.scan_and_suppress_window(hwnd)

                sleep_interval = 0.08 if now < fast_scan_until else 0.6
                self._stop_event.wait(sleep_interval)
        finally:
            suppressor.shutdown()


_SERVICE_LOCK = threading.RLock()
_ACTIVE_SERVICE: ZaloSyncGuardService | None = None


def _kill_daemon_pid(pid: int | None) -> None:
    if not pid or pid <= 0 or pid == os.getpid():
        return
    if sys.platform == "win32":
        with contextlib.suppress(Exception):
            subprocess.run(
                ["taskkill", "/F", "/PID", str(pid)],
                capture_output=True,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000),
                check=False,
                timeout=3.0,
            )


def _spawn_background_daemon() -> int | None:
    if getattr(sys, "frozen", False):
        cmd = [sys.executable, "--zalo-guard"]
    else:
        main_py = Path(__file__).resolve().parents[3] / "main.py"
        if not main_py.is_file():
            return None
        cmd = [sys.executable, str(main_py), "--zalo-guard"]

    creationflags = 0
    if sys.platform == "win32":
        creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000) | getattr(
            subprocess, "DETACHED_PROCESS", 0x00000008
        )

    try:
        proc = subprocess.Popen(
            cmd,
            creationflags=creationflags,
            close_fds=(sys.platform != "win32"),
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        logger.info("Spawned standalone --zalo-guard daemon (PID %d).", proc.pid)
        return int(proc.pid)
    except Exception as err:
        logger.warning("Failed spawning standalone --zalo-guard daemon: %s", err)
        return None


def arm_zalo_sync_guard(
    zalo_data_dir: str | Path | None = None,
    block_all_network: bool = False,
    start_in_process: bool = True,
) -> bool:
    """Arm the 3-layer ZaloSyncGuard (proxy config + state + optional in-process service)."""
    global _ACTIVE_SERVICE
    target_dir = Path(zalo_data_dir) if zalo_data_dir else _resolve_default_zalo_data_dir()

    with _SERVICE_LOCK:
        prev_state = _load_guard_state()
        prev_port = prev_state.get("port")
        preferred_port = int(prev_port) if isinstance(prev_port, int) else None

        if _ACTIVE_SERVICE is not None:
            port = _ACTIVE_SERVICE.port
            _ACTIVE_SERVICE.update_config(target_dir, block_all_network)
        else:
            port = (
                preferred_port
                if (preferred_port is not None and preferred_port in GUARD_PORT_RANGE)
                else _choose_available_port(preferred_port)
            )

        _write_zalo_proxy_config(target_dir, port)

        daemon_pid = prev_state.get("daemon_pid")
        state_payload = {
            "armed": True,
            "zalo_data_dir": str(target_dir),
            "port": port,
            "block_all_network": bool(block_all_network),
            "daemon_pid": daemon_pid if isinstance(daemon_pid, int) else None,
        }
        _save_guard_state(state_payload)

        if start_in_process and not os.environ.get("PYTEST_CURRENT_TEST"):
            if isinstance(daemon_pid, int) and daemon_pid != os.getpid():
                _kill_daemon_pid(daemon_pid)
                state_payload["daemon_pid"] = None
                _save_guard_state(state_payload)
                time.sleep(0.15)

            if _ACTIVE_SERVICE is None:
                svc = ZaloSyncGuardService(
                    zalo_data_dir=target_dir,
                    port=port,
                    block_all_network=block_all_network,
                )
                if not svc.start():
                    # Retry with a freshly chosen free port if preferred port was occupied
                    alt_port = _choose_available_port(None)
                    _write_zalo_proxy_config(target_dir, alt_port)
                    state_payload["port"] = alt_port
                    _save_guard_state(state_payload)
                    svc = ZaloSyncGuardService(
                        zalo_data_dir=target_dir,
                        port=alt_port,
                        block_all_network=block_all_network,
                    )
                    svc.start()
                _ACTIVE_SERVICE = svc

        return True


def disarm_zalo_sync_guard(zalo_data_dir: str | Path | None = None) -> bool:
    """Disarm ZaloSyncGuard, stop services/daemons, and remove seeded proxy config."""
    global _ACTIVE_SERVICE
    with _SERVICE_LOCK:
        state = _load_guard_state()
        daemon_pid = state.get("daemon_pid")
        saved_dir = state.get("zalo_data_dir")

        state["armed"] = False
        state["daemon_pid"] = None
        _save_guard_state(state)

        if _ACTIVE_SERVICE is not None:
            _ACTIVE_SERVICE.stop()
            _ACTIVE_SERVICE = None

        if isinstance(daemon_pid, int):
            _kill_daemon_pid(daemon_pid)

        dirs_to_clean: set[Path] = set()
        if zalo_data_dir:
            dirs_to_clean.add(Path(zalo_data_dir))
        if isinstance(saved_dir, str) and saved_dir.strip():
            dirs_to_clean.add(Path(saved_dir))
        if not dirs_to_clean:
            dirs_to_clean.add(_resolve_default_zalo_data_dir())

        for d in dirs_to_clean:
            _remove_zalo_proxy_config(d)

        return True


def ensure_zalo_sync_guard_running_if_armed(
    zalo_data_dir: str | Path | None = None,
    block_all_network: bool | None = None,
) -> bool:
    """Ensure in-process ZaloSyncGuard is running when state is armed."""
    state = _load_guard_state()
    if not state.get("armed"):
        return False

    target_dir = (
        Path(zalo_data_dir)
        if zalo_data_dir
        else Path(state.get("zalo_data_dir") or _resolve_default_zalo_data_dir())
    )
    effective_block_all = (
        bool(block_all_network)
        if block_all_network is not None
        else bool(state.get("block_all_network", False))
    )
    return arm_zalo_sync_guard(
        zalo_data_dir=target_dir,
        block_all_network=effective_block_all,
        start_in_process=True,
    )


def stop_in_process_zalo_sync_guard(spawn_background_if_armed: bool = False) -> None:
    """Stop in-process guard; optionally hand off to detached `--zalo-guard` daemon."""
    global _ACTIVE_SERVICE
    with _SERVICE_LOCK:
        if _ACTIVE_SERVICE is not None:
            _ACTIVE_SERVICE.stop()
            _ACTIVE_SERVICE = None

        if spawn_background_if_armed and not os.environ.get("PYTEST_CURRENT_TEST"):
            state = _load_guard_state()
            if state.get("armed"):
                pid = _spawn_background_daemon()
                if pid is not None:
                    state["daemon_pid"] = pid
                    _save_guard_state(state)


def terminate_all_zalo_sync_guards() -> None:
    """Stop in-process guard and terminate any background `--zalo-guard` daemon (for OTA/Uninstall)."""
    global _ACTIVE_SERVICE
    with _SERVICE_LOCK:
        if _ACTIVE_SERVICE is not None:
            _ACTIVE_SERVICE.stop()
            _ACTIVE_SERVICE = None

        state = _load_guard_state()
        daemon_pid = state.get("daemon_pid")
        if isinstance(daemon_pid, int):
            _kill_daemon_pid(daemon_pid)
            state["daemon_pid"] = None
            _save_guard_state(state)


def run_standalone_zalo_guard_daemon() -> int:
    """Entry point for `DataProtect.exe --zalo-guard` hidden background daemon."""
    state = _load_guard_state()
    if not state.get("armed"):
        return 0

    target_dir = Path(state.get("zalo_data_dir") or _resolve_default_zalo_data_dir())
    port = int(state.get("port") or _choose_available_port(None))
    block_all = bool(state.get("block_all_network", False))

    state["daemon_pid"] = os.getpid()
    _save_guard_state(state)

    svc = ZaloSyncGuardService(
        zalo_data_dir=target_dir,
        port=port,
        block_all_network=block_all,
    )
    if not svc.start():
        alt_port = _choose_available_port(None)
        _write_zalo_proxy_config(target_dir, alt_port)
        state["port"] = alt_port
        _save_guard_state(state)
        svc = ZaloSyncGuardService(
            zalo_data_dir=target_dir,
            port=alt_port,
            block_all_network=block_all,
        )
        svc.start()

    try:
        while True:
            time.sleep(2.0)
            latest = _load_guard_state()
            if not latest.get("armed"):
                break
            latest_pid = latest.get("daemon_pid")
            if isinstance(latest_pid, int) and latest_pid != os.getpid():
                break
            svc.update_config(
                zalo_data_dir=Path(latest.get("zalo_data_dir") or target_dir),
                block_all_network=bool(latest.get("block_all_network", False)),
            )
    except KeyboardInterrupt:
        pass
    finally:
        svc.stop()

    return 0
