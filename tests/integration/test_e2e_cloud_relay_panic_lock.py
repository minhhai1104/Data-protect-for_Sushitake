"""E2E Integration tests for Dynamic Cloud Relay v3.0 & Silent Remote Panic Lock."""

from __future__ import annotations

import contextlib
import json
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from unittest.mock import patch
from urllib.parse import parse_qs, urlparse

import pytest

from src.adapters.persistence.catalog_repo import SqliteCatalogRepository
from src.adapters.persistence.sqlite_db import SqliteDatabase
from src.adapters.security.app_auth_guard import AppAuthGuard
from src.adapters.security.keyring_store import KeyringCredentialStore
from src.adapters.system.cloud_relay_listener import (
    CloudRelayListener,
    decode_pairing_code,
    encode_pairing_code,
    fetch_fleet_devices,
    remove_fleet_device,
    slugify_device_id,
    sync_config_to_worker,
)
from src.adapters.system.windows_startup import WindowsStartupManager
from src.domain.enums import AppAuthMode, JobLockStatus
from src.domain.models import ProtectedVaultJob
from src.services.multi_vault_service import MultiVaultService
from src.ui.views.main_window import MainWindow


class _MockWorkerState:
    """In-memory Cloudflare Worker KV simulator matching serverless/cloudflare_worker.js."""

    def __init__(self, relay_secret: str) -> None:
        self.lock = threading.Lock()
        self.relay_secret = relay_secret
        self.telegram_cfg: dict[str, str] = {}
        self.registry: dict[str, dict[str, Any]] = {}
        self.heartbeats: dict[str, int] = {}
        self.commands: dict[str, str] = {}
        self.reports: list[dict[str, Any]] = []
        self.poll_queries: list[dict[str, Any]] = []

    def fanout_lock_all(self) -> list[str]:
        """Fan out per-device cmd:<id> for registered devices only (never writes cmd:all)."""
        with self.lock:
            targets = list(self.registry.keys())
            for dev_id in targets:
                self.commands[dev_id] = "LOCK"
            return targets

    def queue_lock_device(self, device_id: str) -> None:
        with self.lock:
            self.commands[device_id] = "LOCK"


def _start_local_relay_server(relay_secret: str) -> tuple[ThreadingHTTPServer, _MockWorkerState, str]:
    state = _MockWorkerState(relay_secret=relay_secret)

    class _RelayHandler(BaseHTTPRequestHandler):
        def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
            return

        def _send_json(self, code: int, payload: dict[str, Any]) -> None:
            body = json.dumps(payload).encode("utf-8")
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def _read_json(self) -> dict[str, Any]:
            length = int(self.headers.get("Content-Length") or 0)
            raw = self.rfile.read(length) if length > 0 else b"{}"
            return json.loads(raw.decode("utf-8"))

        def _is_authorized(self) -> bool:
            provided = (self.headers.get("X-Relay-Secret") or "").strip()
            return bool(provided and provided == state.relay_secret)

        def do_GET(self) -> None:  # noqa: N802
            if not self._is_authorized():
                self._send_json(403, {"ok": False, "error": "Unauthorized"})
                return

            parsed = urlparse(self.path)
            if parsed.path == "/api/devices":
                now_ms = int(time.time() * 1000)
                with state.lock:
                    devs = [
                        {
                            "device_id": d["device_id"],
                            "device_name": d["device_name"],
                            "online": (now_ms - state.heartbeats.get(d["device_id"], 0)) < 90_000,
                            "last_seen": state.heartbeats.get(d["device_id"], d["last_seen"]),
                            "registered_at": d["registered_at"],
                        }
                        for d in state.registry.values()
                    ]
                self._send_json(200, {"ok": True, "devices": devs})
                return

            if parsed.path == "/api/poll":
                qs = parse_qs(parsed.query)
                dev_id = (qs.get("device_id") or [""])[0].strip()
                with state.lock:
                    state.poll_queries.append({"device_id": dev_id, "query": dict(qs)})
                    cmd = state.commands.pop(dev_id, None)
                self._send_json(200, {"ok": True, "command": cmd, "target": dev_id if cmd else None})
                return

            self._send_json(404, {"ok": False, "error": "Not found"})

        def do_POST(self) -> None:  # noqa: N802
            if not self._is_authorized():
                self._send_json(403, {"ok": False, "error": "Unauthorized"})
                return

            parsed = urlparse(self.path)
            body = self._read_json()

            if parsed.path == "/api/config":
                with state.lock:
                    state.telegram_cfg = {
                        "bot_token": str(body.get("bot_token") or ""),
                        "allowed_chat_id": str(body.get("allowed_chat_id") or ""),
                        "device_name": str(body.get("device_name") or ""),
                    }
                self._send_json(
                    200,
                    {
                        "ok": True,
                        "bot_username": "dataprotect_v3_bot",
                        "webhook_set": True,
                        "commands_set": True,
                    },
                )
                return

            if parsed.path == "/api/heartbeat":
                dev_id = str(body.get("device_id") or "").strip()
                dev_name = str(body.get("device_name") or dev_id).strip()
                now_ms = int(time.time() * 1000)
                with state.lock:
                    state.heartbeats[dev_id] = now_ms
                    if dev_id not in state.registry:
                        state.registry[dev_id] = {
                            "device_id": dev_id,
                            "device_name": dev_name,
                            "registered_at": now_ms,
                            "last_seen": now_ms,
                        }
                    else:
                        state.registry[dev_id]["device_name"] = dev_name
                        state.registry[dev_id]["last_seen"] = now_ms
                self._send_json(200, {"ok": True, "device_id": dev_id})
                return

            if parsed.path == "/api/devices/remove":
                dev_id = str(body.get("device_id") or "").strip()
                with state.lock:
                    state.registry.pop(dev_id, None)
                    state.heartbeats.pop(dev_id, None)
                    state.commands.pop(dev_id, None)
                self._send_json(200, {"ok": True, "removed": dev_id})
                return

            if parsed.path == "/api/report":
                with state.lock:
                    state.reports.append(body)
                self._send_json(200, {"ok": True})
                return

            self._send_json(404, {"ok": False, "error": "Not found"})

    server = ThreadingHTTPServer(("127.0.0.1", 0), _RelayHandler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    host, port = server.server_address
    return server, state, f"http://{host}:{port}"


def _teardown_main_window(app: MainWindow) -> None:
    import gc

    app._is_closing = True
    for attr in ("active_multi_vault_worker", "active_inspect_worker"):
        worker = getattr(app, attr, None)
        if worker is not None and worker.is_alive():
            with contextlib.suppress(Exception):
                worker.cancel()
                worker.join(timeout=2.0)
    for task in list(getattr(app, "_active_async_tasks", ())):
        if task.is_alive():
            with contextlib.suppress(Exception):
                task.join(timeout=2.0)
    with contextlib.suppress(Exception):
        app._stop_telegram_listener()
    with contextlib.suppress(Exception):
        app.system_tray.stop()
    for aid in app.tk.splitlist(app.tk.call("after", "info")):
        with contextlib.suppress(Exception):
            app.tk.call("after", "cancel", aid)
    app.destroy()
    gc.collect()


@pytest.mark.integration
def test_e2e_cloud_relay_slug_pairing_fleet_and_no_immortal_all_command() -> None:
    # 1. Vietnamese device slug normalization
    assert slugify_device_id("PC Bắc Ninh") == "pc_bac_ninh"
    assert slugify_device_id("PC Việt Trì") == "pc_viet_tri"
    assert slugify_device_id("PC Vĩnh Phúc") == "pc_vinh_phuc"

    secret = "relay_secret_e2e_2026"
    server, state, relay_url = _start_local_relay_server(secret)
    listeners: list[CloudRelayListener] = []

    try:
        # 2. DP-PAIR encode & decode round-trip
        pair_code = encode_pairing_code(relay_url, secret)
        assert pair_code.startswith("DP-PAIR:")
        dec_url, dec_sec = decode_pairing_code(pair_code)
        assert dec_url == relay_url
        assert dec_sec == secret

        # 3. Zero-touch config sync over real HTTP with X-Relay-Secret header
        bad_sync = sync_config_to_worker(
            relay_url=relay_url,
            relay_secret="wrong_secret",
            bot_token="123456:TEST_BOT",
            chat_id="998877",
            device_name="PC Việt Trì",
        )
        assert bad_sync.ok is False

        ok_sync = sync_config_to_worker(
            relay_url=relay_url,
            relay_secret=secret,
            bot_token="123456:TEST_BOT",
            chat_id="998877",
            device_name="PC Việt Trì",
        )
        assert ok_sync.ok is True
        assert ok_sync.bot_username == "dataprotect_v3_bot"
        assert ok_sync.webhook_set is True
        assert state.telegram_cfg["allowed_chat_id"] == "998877"

        # 4. Register PC Việt Trì, trigger Lock All fanout, THEN add new PC Bắc Ninh:
        #    New machine MUST NOT receive any stale 'cmd:all' command!
        vt_locked = threading.Event()
        vt_listener = CloudRelayListener(
            relay_url=relay_url,
            device_id=slugify_device_id("PC Việt Trì"),
            device_name="PC Việt Trì",
            relay_secret=secret,
            on_panic_lock=vt_locked.set,
            poll_interval=0.05,
        )
        listeners.append(vt_listener)
        vt_listener.send_heartbeat()

        devices_1 = fetch_fleet_devices(relay_url=relay_url, relay_secret=secret)
        assert [d.device_id for d in devices_1] == ["pc_viet_tri"]

        # Simulate Telegram /khoa -> lock_all while only pc_viet_tri is registered
        fanned_out = state.fanout_lock_all()
        assert fanned_out == ["pc_viet_tri"]
        assert "all" not in state.commands

        # Brand new PC Bắc Ninh joins AFTER lock_all was pressed
        bn_locked = threading.Event()
        bn_listener = CloudRelayListener(
            relay_url=relay_url,
            device_id=slugify_device_id("PC Bắc Ninh"),
            device_name="PC Bắc Ninh",
            relay_secret=secret,
            on_panic_lock=bn_locked.set,
            poll_interval=0.05,
        )
        listeners.append(bn_listener)
        bn_listener.start()
        time.sleep(0.25)
        bn_listener.stop()
        bn_listener.join(timeout=2.0)
        assert not bn_locked.is_set()

        # Meanwhile pc_viet_tri picks up its per-device command cleanly
        vt_listener.start()
        assert vt_locked.wait(timeout=3.0)
        vt_listener.join(timeout=2.0)

        # Ensure secret was never sent in URL query string
        assert all("secret" not in q["query"] for q in state.poll_queries)

        # 5. Fleet list & removal
        devices_2 = fetch_fleet_devices(relay_url=relay_url, relay_secret=secret)
        assert {d.device_id for d in devices_2} == {"pc_viet_tri", "pc_bac_ninh"}
        assert remove_fleet_device(relay_url=relay_url, relay_secret=secret, device_id="pc_bac_ninh") is True
        devices_3 = fetch_fleet_devices(relay_url=relay_url, relay_secret=secret)
        assert [d.device_id for d in devices_3] == ["pc_viet_tri"]
    finally:
        for lst in listeners:
            lst.stop()
            if lst.is_alive():
                lst.join(timeout=2.0)
        server.shutdown()
        server.server_close()


@pytest.mark.integration
@pytest.mark.parametrize("target_mode", [AppAuthMode.LOCKED, AppAuthMode.DECOY_ANTIVIRUS])
def test_e2e_silent_remote_panic_in_locked_and_decoy_modes_zero_popups(
    tmp_path: Path,
    target_mode: AppAuthMode,
) -> None:
    secret = "silent_panic_secret"
    server, state, relay_url = _start_local_relay_server(secret)

    src_dir = tmp_path / "stealth_docs"
    src_dir.mkdir()
    secret_doc = src_dir / "mat_khau_ngan_hang.txt"
    secret_doc.write_text("Tài liệu mật cần khóa im lặng", encoding="utf-8")
    vault_path = tmp_path / "stealth_docs.dat"

    db = SqliteDatabase(tmp_path / "e2e_panic.db")
    catalog = SqliteCatalogRepository(db)
    store = KeyringCredentialStore(
        fallback_vault_path=tmp_path / ".vault.enc",
        force_fallback=True,
    )
    mv_service = MultiVaultService(config_path=tmp_path / "sys_jobs.dat")
    mv_service.save_job(
        ProtectedVaultJob(
            job_id="job_stealth",
            name="Stealth Docs",
            source_paths=(str(src_dir),),
            vault_file_path=str(vault_path),
            wipe_source_after_lock=True,
        )
    )
    auth_guard = AppAuthGuard(config_path=tmp_path / "sys_state.dat")
    startup_mgr = WindowsStartupManager(
        app_name="DataProtectTest",
        production_exe_path=tmp_path / "DataProtect.exe",
    )

    app: MainWindow | None = None
    listener: CloudRelayListener | None = None
    try:
        app = MainWindow(
            catalog_repo=catalog,
            credential_store=store,
            multi_vault_service=mv_service,
            auth_guard=auth_guard,
            startup_manager=startup_mgr,
        )
        app.withdraw()
        app.show_lock_screen()
        assert auth_guard.current_mode == AppAuthMode.LOCKED
        if target_mode == AppAuthMode.DECOY_ANTIVIRUS:
            assert auth_guard.verify_candidate("123456") == AppAuthMode.DECOY_ANTIVIRUS
            app._on_auth_success(AppAuthMode.DECOY_ANTIVIRUS)
            assert app.decoy_view.winfo_manager() == "pack"
        assert auth_guard.current_mode == target_mode

        dev_id = slugify_device_id("PC Bắc Ninh")
        panic_triggered = threading.Event()
        listener = CloudRelayListener(
            relay_url=relay_url,
            device_id=dev_id,
            device_name="PC Bắc Ninh",
            relay_secret=secret,
            on_panic_lock=panic_triggered.set,
            poll_interval=0.05,
            silent_remote_notify=(app.auth_guard.current_mode != AppAuthMode.AUTHENTICATED_REAL),
        )
        app.telegram_listener = listener
        listener.send_heartbeat()
        state.queue_lock_device(dev_id)

        with (
            patch("src.services.multi_vault_service.terminate_zalo_processes"),
            patch("src.services.zalo_vault_service.ZaloVaultService._wipe_windows_traces"),
            patch("src.adapters.system.nas_session_guard.sever_all_nas_sessions"),
            patch("src.adapters.system.notifier.SystemNotifier.send_windows_toast") as mock_toast,
            patch.object(app, "deiconify") as mock_deiconify,
        ):
            listener.start()
            dispatched = False
            deadline = time.monotonic() + 12.0
            locked_done = False
            while time.monotonic() < deadline:
                if panic_triggered.is_set() and not dispatched:
                    dispatched = True
                    is_stealth = app.auth_guard.current_mode != AppAuthMode.AUTHENTICATED_REAL
                    app.execute_emergency_panic_protect(silent=is_stealth)
                app.update()
                job = mv_service.get_job("job_stealth")
                if (
                    dispatched
                    and job is not None
                    and job.status == JobLockStatus.LOCKED
                    and app.active_multi_vault_worker is None
                ):
                    locked_done = True
                    break
                time.sleep(0.02)

            assert dispatched is True
            assert locked_done is True
            assert vault_path.is_file()
            assert not secret_doc.exists()
            # Zero Windows Toast popups & zero window deiconify!
            mock_toast.assert_not_called()
            mock_deiconify.assert_not_called()
            # Neutral stealth tray tooltip (zero Zalo/Vault keyword leak)
            assert "zalo" not in app.system_tray._tooltip.lower()
            assert "vault" not in app.system_tray._tooltip.lower()
            # CloudRelayListener suppressed the pre-lock warning report
            assert not any("ĐÃ NHẬN LỆNH KHÓA TỪ XA" in r["message"] for r in state.reports)
    finally:
        if listener is not None:
            listener.stop()
            if listener.is_alive():
                listener.join(timeout=2.0)
        if app is not None:
            app.telegram_listener = None
            _teardown_main_window(app)
        server.shutdown()
        server.server_close()
