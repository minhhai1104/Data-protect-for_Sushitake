"""Cloud Relay Inbound Command Listener & Dynamic Fleet Client (v3.0).

Allows unlimited multi-device remote control via a Cloudflare Worker serverless relay:
- Zero-Touch Config Sync (`POST /api/config`)
- Dynamic Fleet Registry (`GET /api/devices`, `POST /api/devices/remove`)
- 1-Click Pairing Codes (`DP-PAIR:<base64url>`)
- Header-authenticated polling & heartbeat (`X-Relay-Secret`, zero secrets in query/logs)
- Relay-forwarded completion reports (`POST /api/report`) with direct Telegram fallback.
"""

from __future__ import annotations

import base64
import contextlib
import hashlib
import json
import logging
import os
import platform
import re
import ssl
import sys
import threading
import time
import unicodedata
import uuid
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from logging.handlers import RotatingFileHandler
from typing import Any
from urllib.parse import urlparse

import requests
from requests.adapters import HTTPAdapter

from src import __version__
from src.adapters.system.app_logging import SecretSanitizerFilter, get_default_app_data_dir
from src.adapters.system.notifier import SystemNotifier

logger = logging.getLogger(__name__)

_PAIRING_PREFIX = "DP-PAIR:"
_NON_ALNUM_RE = re.compile(r"[^a-z0-9]+")


@dataclass(frozen=True)
class FleetDeviceInfo:
    """Device summary returned from Cloud Relay `/api/devices`."""

    device_id: str
    device_name: str
    online: bool = False
    last_seen: int = 0
    registered_at: int = 0


@dataclass(frozen=True)
class RelayConfigSyncResult:
    """Outcome of syncing Bot Token & Chat ID to Cloudflare Worker (`POST /api/config`)."""

    ok: bool
    bot_username: str = ""
    webhook_set: bool = False
    commands_set: bool = False
    message: str = ""


@dataclass(frozen=True)
class RelayHealthResult:
    """Diagnostic outcome of probing Cloud Relay `/health` and `/api/devices`."""

    ok: bool
    version: str = ""
    legacy_worker: bool = False
    auth_ok: bool = False
    telegram_configured: bool = False
    devices: tuple[FleetDeviceInfo, ...] = ()
    message: str = ""


@dataclass(frozen=True)
class FleetRemoveResult:
    """Detailed outcome of removing a device from Cloud Relay (`POST /api/devices/remove`)."""

    ok: bool
    status_code: int = 0
    kv_quota_exceeded: bool = False
    message: str = ""


def get_default_device_name() -> str:
    """Return neutral OS computer hostname as initial default name (never hardcoded locations)."""
    for env_key in ("COMPUTERNAME", "HOSTNAME"):
        val = (os.environ.get(env_key) or "").strip()
        if val:
            return val
    with contextlib.suppress(Exception):
        node = platform.node().strip()
        if node:
            return node
    return "My-PC"


def generate_stable_device_id(seed_hint: str | None = None) -> str:
    """Generate a stable per-machine `device_id` (`pc_<10hex>`) independent of display name.

    Keeping `device_id` bound to the machine installation guarantees renaming a PC
    updates its button label in-place on Telegram & Cloud Relay without creating
    duplicate/ghost entries or splitting NAS vault folders.
    """
    if seed_hint:
        digest = hashlib.sha256(f"dp-dev-v3:{seed_hint}".encode()).hexdigest()[:10]
        return f"pc_{digest}"

    if os.environ.get("PYTEST_CURRENT_TEST"):
        return f"pc_{uuid.uuid4().hex[:10]}"

    machine_guid = ""
    if sys.platform == "win32":
        with contextlib.suppress(Exception):
            import winreg

            with winreg.OpenKey(
                winreg.HKEY_LOCAL_MACHINE,
                r"SOFTWARE\Microsoft\Cryptography",
                0,
                winreg.KEY_READ | getattr(winreg, "KEY_WOW64_64KEY", 0),
            ) as key:
                val, _ = winreg.QueryValueEx(key, "MachineGuid")
                machine_guid = str(val or "").strip()

    raw_seed = machine_guid or f"{get_default_device_name()}:{uuid.getnode()}"
    digest = hashlib.sha256(f"dp-dev-v3:{raw_seed}".encode()).hexdigest()[:10]
    return f"pc_{digest}"


def format_friendly_relay_error(err: Exception | int | str, relay_url: str = "") -> str:
    """Translate HTTP status codes or verbose `requests` exceptions into concise Vietnamese."""
    host = ""
    with contextlib.suppress(Exception):
        parsed = urlparse((relay_url or "").strip())
        host = parsed.hostname or ""
    host_label = host or (relay_url or "Cloud Relay").strip()

    if isinstance(err, int):
        if err in (401, 403):
            return "Sai mã Relay Secret (HTTP 403). Hãy kiểm tra lại RELAY_SECRET trên Cloudflare."
        if err == 404:
            return (
                "Worker trên Cloudflare đang ở bản cũ (v2.8.3). "
                "Hãy dán tệp serverless/cloudflare_worker.js (v3.0) lên Cloudflare."
            )
        if err == 503:
            return "Worker trên Cloudflare chưa cấu hình biến RELAY_SECRET hoặc KV DATA_PROTECT_KV."
        return f"Máy chủ Cloud Relay trả về mã lỗi HTTP {err}."

    raw = str(err or "").strip()
    low = raw.lower()
    if (
        "nameresolutionerror" in low
        or "getaddrinfo failed" in low
        or "failed to resolve" in low
        or "name or service not known" in low
    ):
        return f"Không tìm thấy tên miền Relay ({host_label}). Kiểm tra lại Cloud Relay URL."
    if "ssl" in low or "certificate" in low:
        return f"Lỗi kết nối bảo mật SSL tới {host_label}."
    if "timed out" in low or "timeout" in low:
        return f"Quá thời gian phản hồi từ {host_label}. Kiểm tra kết nối mạng."
    if "connectionerror" in low or "max retries exceeded" in low or "actively refused" in low:
        return f"Không thể kết nối tới {host_label}. Kiểm tra mạng hoặc địa chỉ URL."
    if "http 403" in low or "unauthorized" in low:
        return "Sai mã Relay Secret (HTTP 403). Hãy kiểm tra lại RELAY_SECRET trên Cloudflare."
    if len(raw) > 130:
        return f"Lỗi giao tiếp Cloud Relay ({host_label}). Xem chi tiết ở Nhật ký."
    return raw or "Không thể giao tiếp với Cloud Relay."


class CloudflareSSLAdapter(HTTPAdapter):
    """Custom HTTPAdapter configuring SSL context with OpenSSL 3 truncation tolerance."""

    def init_poolmanager(self, *args: Any, **kwargs: Any) -> Any:
        ctx = ssl.create_default_context()
        if hasattr(ssl, "OP_IGNORE_UNEXPECTED_EOF"):
            ctx.options |= ssl.OP_IGNORE_UNEXPECTED_EOF
        ctx.minimum_version = ssl.TLSVersion.TLSv1_2
        kwargs["ssl_context"] = ctx
        return super().init_poolmanager(*args, **kwargs)


def slugify_device_id(name: str) -> str:
    """Normalize a Vietnamese or Unicode device name into a safe device ID slug.

    Examples:
        "Máy Văn Phòng" -> "may_van_phong"
        "Laptop Cá Nhân" -> "laptop_ca_nhan"
    """
    cleaned = (name or "").strip().replace("đ", "d").replace("Đ", "D")
    decomposed = unicodedata.normalize("NFD", cleaned)
    ascii_only = "".join(
        ch for ch in decomposed if unicodedata.category(ch) != "Mn"
    ).lower()
    slug = _NON_ALNUM_RE.sub("_", ascii_only).strip("_")
    if len(slug) > 48:
        slug = slug[:48].rstrip("_")
    return slug or "pc_device"


def encode_pairing_code(relay_url: str, relay_secret: str) -> str:
    """Encode Cloud Relay URL and secret into a compact `DP-PAIR:...` string."""
    clean_url = (relay_url or "").strip().rstrip("/")
    clean_secret = (relay_secret or "").strip()
    if not clean_url or not (
        clean_url.startswith("https://") or clean_url.startswith("http://")
    ):
        raise ValueError("Cloud Relay URL phải bắt đầu bằng https:// hoặc http://")

    raw = json.dumps(
        {"u": clean_url, "s": clean_secret},
        separators=(",", ":"),
        ensure_ascii=False,
    ).encode("utf-8")
    encoded = base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")
    return f"{_PAIRING_PREFIX}{encoded}"


def decode_pairing_code(code: str) -> tuple[str, str]:
    """Decode a `DP-PAIR:...` pairing string into `(relay_url, relay_secret)`."""
    raw_code = (code or "").strip()
    if not raw_code.startswith(_PAIRING_PREFIX):
        raise ValueError("Mã ghép nối không hợp lệ (phải bắt đầu bằng DP-PAIR:)")

    token = raw_code[len(_PAIRING_PREFIX):].strip()
    if not token:
        raise ValueError("Mã ghép nối trống.")

    padded = token + "=" * (-len(token) % 4)
    try:
        decoded_bytes = base64.urlsafe_b64decode(padded.encode("ascii"))
        payload = json.loads(decoded_bytes.decode("utf-8"))
    except Exception as exc:
        raise ValueError("Không thể giải mã chuỗi ghép nối DP-PAIR.") from exc

    if not isinstance(payload, dict):
        raise ValueError("Cấu trúc mã ghép nối không hợp lệ.")

    url_val = str(payload.get("u") or payload.get("url") or payload.get("relay_url") or "").strip().rstrip("/")
    secret_val = str(payload.get("s") or payload.get("secret") or payload.get("relay_secret") or "").strip()
    if not url_val or not (url_val.startswith("https://") or url_val.startswith("http://")):
        raise ValueError("Mã ghép nối thiếu Cloud Relay URL hợp lệ.")

    return url_val, secret_val


def create_relay_session(relay_secret: str = "") -> requests.Session:
    """Create a hardened `requests.Session` for Cloudflare Worker communication."""
    session = requests.Session()
    adapter = CloudflareSSLAdapter(pool_connections=2, pool_maxsize=4, max_retries=2)
    session.mount("https://", adapter)
    headers: dict[str, str] = {
        "User-Agent": (
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
            "(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"
        ),
        "Accept": "application/json",
    }
    if relay_secret.strip():
        headers["X-Relay-Secret"] = relay_secret.strip()
    session.headers.update(headers)
    return session


def _build_auth_headers(relay_secret: str) -> dict[str, str]:
    return {"X-Relay-Secret": relay_secret.strip()}


def sync_config_to_worker(
    relay_url: str,
    relay_secret: str,
    bot_token: str,
    chat_id: str,
    device_name: str = "Desktop App",
    timeout: float = 12.0,
    session: requests.Session | None = None,
) -> RelayConfigSyncResult:
    """Push Telegram Bot Token & Chat ID to Cloudflare Worker (`POST /api/config`)."""
    base_url = (relay_url or "").strip().rstrip("/")
    secret = (relay_secret or "").strip()
    token = (bot_token or "").strip()
    target_chat = str(chat_id or "").strip()
    dev_name = (device_name or "").strip() or "Desktop App"

    if not base_url or not secret:
        return RelayConfigSyncResult(ok=False, message="Thiếu Cloud Relay URL hoặc Relay Secret.")
    if not token or not target_chat:
        return RelayConfigSyncResult(ok=False, message="Thiếu Telegram Bot Token hoặc Chat ID.")

    own_session = session is None
    http = session or create_relay_session(secret)
    try:
        resp = http.post(
            f"{base_url}/api/config",
            headers=_build_auth_headers(secret),
            json={
                "bot_token": token,
                "allowed_chat_id": target_chat,
                "device_name": dev_name,
            },
            timeout=timeout,
        )
        try:
            data: dict[str, Any] = resp.json()
        except Exception:
            data = {}

        if resp.status_code == 200 and data.get("ok"):
            bot_user = str(data.get("bot_username") or "")
            return RelayConfigSyncResult(
                ok=True,
                bot_username=bot_user,
                webhook_set=bool(data.get("webhook_set", False)),
                commands_set=bool(data.get("commands_set", False)),
                message=f"Đã đồng bộ Bot @{bot_user or 'Telegram'} lên Cloud Relay thành công.",
            )

        raw_err = str(data.get("error") or "").strip()
        logger.warning(
            "Cloud Relay /api/config failed (HTTP %d): %s",
            resp.status_code,
            raw_err or resp.text[:160],
        )
        if resp.status_code in (401, 403, 404, 503):
            friendly = format_friendly_relay_error(resp.status_code, base_url)
        elif resp.status_code == 200 and not data:
            friendly = (
                "Worker trên Cloudflare đang ở bản cũ (v2.8.3). "
                "Hãy dán tệp serverless/cloudflare_worker.js (v3.0) lên Cloudflare."
            )
        else:
            friendly = raw_err or f"Máy chủ Relay trả về HTTP {resp.status_code}."
        return RelayConfigSyncResult(ok=False, message=friendly)
    except requests.RequestException as exc:
        logger.warning("Network error during /api/config sync: %s", exc)
        return RelayConfigSyncResult(
            ok=False,
            message=format_friendly_relay_error(exc, base_url),
        )
    finally:
        if own_session:
            with contextlib.suppress(Exception):
                http.close()


def probe_relay_health(
    relay_url: str,
    relay_secret: str,
    register_device_id: str = "",
    register_device_name: str = "",
    cleanup_device_ids: Sequence[str] = (),
    timeout: float = 8.0,
    session: requests.Session | None = None,
    rejoin: bool = False,
) -> RelayHealthResult:
    """Check Worker `/health` version, optionally register heartbeat & return live fleet list."""
    base_url = (relay_url or "").strip().rstrip("/")
    secret = (relay_secret or "").strip()
    if not base_url:
        return RelayHealthResult(ok=False, message="Vui lòng nhập Cloud Relay URL.")
    if not secret:
        return RelayHealthResult(ok=False, message="Vui lòng nhập mã Relay Secret.")

    own_session = session is None
    http = session or create_relay_session(secret)
    try:
        # 1. Public /health probe to verify domain reachability & Worker version
        health_resp = http.get(f"{base_url}/health", timeout=timeout)
        health_data: dict[str, Any] = {}
        with contextlib.suppress(Exception):
            parsed = health_resp.json()
            if isinstance(parsed, dict):
                health_data = parsed

        version = str(health_data.get("version") or "").strip()
        tele_configured = bool(health_data.get("configured", False))

        if version.startswith("2.") or (health_resp.status_code == 200 and not version):
            ver_label = version or "2.x"
            return RelayHealthResult(
                ok=False,
                version=ver_label,
                legacy_worker=True,
                auth_ok=False,
                telegram_configured=tele_configured,
                message=(
                    f"Worker trên Cloudflare đang chạy bản cũ (v{ver_label}). "
                    "Hãy dán tệp serverless/cloudflare_worker.js (v3.0) lên Cloudflare."
                ),
            )

        if health_resp.status_code >= 500 and not version:
            return RelayHealthResult(
                ok=False,
                message=format_friendly_relay_error(health_resp.status_code, base_url),
            )

        # 2. Clean up any legacy slug IDs from pre-stable-ID versions
        for old_id in cleanup_device_ids:
            cleaned_old = (old_id or "").strip()
            if cleaned_old and cleaned_old != register_device_id:
                remove_fleet_device(base_url, secret, cleaned_old, timeout=timeout, session=http)

        # 3. Optional immediate heartbeat registration so this PC appears in /api/devices right away
        hb_quota_exceeded = False
        if register_device_id and register_device_name:
            hb_resp = http.post(
                f"{base_url}/api/heartbeat",
                headers=_build_auth_headers(secret),
                json={
                    "device_id": register_device_id.strip(),
                    "device_name": register_device_name.strip(),
                    "app_version": __version__,
                    "rejoin": bool(rejoin),
                },
                timeout=timeout,
            )
            if hb_resp.status_code in (401, 403, 404, 503):
                return RelayHealthResult(
                    ok=False,
                    version=version,
                    legacy_worker=(hb_resp.status_code == 404),
                    auth_ok=False,
                    telegram_configured=tele_configured,
                    message=format_friendly_relay_error(hb_resp.status_code, base_url),
                )
            if hb_resp.status_code in (429, 500):
                hb_quota_exceeded = True

        # 4. Authenticated /api/devices check
        dev_resp = http.get(
            f"{base_url}/api/devices",
            headers=_build_auth_headers(secret),
            timeout=timeout,
        )
        if dev_resp.status_code != 200:
            return RelayHealthResult(
                ok=False,
                version=version,
                legacy_worker=(dev_resp.status_code == 404),
                auth_ok=False,
                telegram_configured=tele_configured,
                message=format_friendly_relay_error(dev_resp.status_code, base_url),
            )

        dev_payload: dict[str, Any] = dev_resp.json()
        raw_devices = dev_payload.get("devices") or []
        fleet: list[FleetDeviceInfo] = []
        for item in raw_devices:
            if not isinstance(item, dict):
                continue
            d_id = str(item.get("device_id") or "").strip()
            if not d_id:
                continue
            fleet.append(
                FleetDeviceInfo(
                    device_id=d_id,
                    device_name=str(item.get("device_name") or d_id),
                    online=bool(item.get("online", False)),
                    last_seen=int(item.get("last_seen") or 0),
                    registered_at=int(item.get("registered_at") or 0),
                )
            )

        if hb_quota_exceeded:
            return RelayHealthResult(
                ok=False,
                version=version or "3.0.0",
                legacy_worker=False,
                auth_ok=True,
                telegram_configured=tele_configured,
                devices=tuple(fleet),
                message=(
                    f"⚠️ Đọc danh sách OK nhưng Worker (v{version or '3.0.0'}) đã chạm trần "
                    "1.000 lượt ghi KV/ngày (HTTP 500). Hãy cập nhật cloudflare_worker.js v3.1.3 lên Cloudflare!"
                ),
            )

        ver_txt = f"v{version}" if version else f"v{__version__}"
        if tele_configured:
            msg = f"✓ Đã kết nối Cloud Relay {ver_txt} ({len(fleet)} thiết bị)."
        else:
            msg = (
                f"✓ Đã kết nối Relay {ver_txt} ({len(fleet)} thiết bị). "
                "Bấm 'Đổi Bot / Chat ID' để đồng bộ Bot Telegram lần đầu."
            )
        return RelayHealthResult(
            ok=True,
            version=version or __version__,
            legacy_worker=False,
            auth_ok=True,
            telegram_configured=tele_configured,
            devices=tuple(fleet),
            message=msg,
        )
    except requests.RequestException as exc:
        logger.warning("Network error during probe_relay_health: %s", exc)
        return RelayHealthResult(
            ok=False,
            message=format_friendly_relay_error(exc, base_url),
        )
    finally:
        if own_session:
            with contextlib.suppress(Exception):
                http.close()


def send_relay_report_once(
    relay_url: str,
    relay_secret: str,
    device_id: str,
    device_name: str,
    message: str,
    timeout: float = 8.0,
    session: requests.Session | None = None,
) -> tuple[bool, str]:
    """Send a one-shot Telegram message through Worker `/api/report` (used on secondary PCs)."""
    base_url = (relay_url or "").strip().rstrip("/")
    secret = (relay_secret or "").strip()
    if not base_url or not secret:
        return False, "Thiếu Cloud Relay URL hoặc Relay Secret."

    own_session = session is None
    http = session or create_relay_session(secret)
    try:
        resp = http.post(
            f"{base_url}/api/report",
            headers=_build_auth_headers(secret),
            json={
                "device_id": (device_id or "pc_device").strip(),
                "device_name": (device_name or get_default_device_name()).strip(),
                "message": message,
            },
            timeout=timeout,
        )
        data: dict[str, Any] = {}
        with contextlib.suppress(Exception):
            parsed = resp.json()
            if isinstance(parsed, dict):
                data = parsed

        if resp.status_code == 200 and data.get("ok"):
            return True, "✓ Đã gửi tin nhắn thử nghiệm qua Cloud Relay thành công."
        if resp.status_code in (401, 403, 404, 503):
            return False, format_friendly_relay_error(resp.status_code, base_url)
        if resp.status_code == 200 and not data:
            return (
                False,
                "Worker đang ở bản cũ (v2.8.3). Hãy dán cloudflare_worker.js (v3.0) lên Cloudflare.",
            )
        err_detail = str(data.get("error") or f"HTTP {resp.status_code}")
        if "not configured" in err_detail.lower():
            return (
                False,
                "Worker chưa có Bot Token/Chat ID. Bấm 'Đổi Bot / Chat ID' để đồng bộ lần đầu.",
            )
        return False, f"✕ Gửi thử qua Relay thất bại: {err_detail}"
    except requests.RequestException as exc:
        return False, format_friendly_relay_error(exc, base_url)
    finally:
        if own_session:
            with contextlib.suppress(Exception):
                http.close()


def fetch_fleet_devices(
    relay_url: str,
    relay_secret: str,
    timeout: float = 8.0,
    session: requests.Session | None = None,
) -> list[FleetDeviceInfo]:
    """Fetch all registered devices and live status from `GET /api/devices`."""
    base_url = (relay_url or "").strip().rstrip("/")
    secret = (relay_secret or "").strip()
    if not base_url or not secret:
        return []

    own_session = session is None
    http = session or create_relay_session(secret)
    try:
        resp = http.get(
            f"{base_url}/api/devices",
            headers=_build_auth_headers(secret),
            timeout=timeout,
        )
        if resp.status_code != 200:
            logger.warning("Failed fetching fleet devices: HTTP %d", resp.status_code)
            return []

        payload: dict[str, Any] = resp.json()
        raw_devices = payload.get("devices") or []
        result: list[FleetDeviceInfo] = []
        for item in raw_devices:
            if not isinstance(item, dict):
                continue
            dev_id = str(item.get("device_id") or "").strip()
            if not dev_id:
                continue
            result.append(
                FleetDeviceInfo(
                    device_id=dev_id,
                    device_name=str(item.get("device_name") or dev_id),
                    online=bool(item.get("online", False)),
                    last_seen=int(item.get("last_seen") or 0),
                    registered_at=int(item.get("registered_at") or 0),
                )
            )
        return result
    except Exception as exc:
        logger.warning("Error fetching fleet devices: %s", exc)
        return []
    finally:
        if own_session:
            with contextlib.suppress(Exception):
                http.close()


def remove_fleet_device_detailed(
    relay_url: str,
    relay_secret: str,
    device_id: str,
    timeout: float = 8.0,
    session: requests.Session | None = None,
) -> FleetRemoveResult:
    """Remove a decommissioned device from Worker registry with detailed status (`POST /api/devices/remove`)."""
    base_url = (relay_url or "").strip().rstrip("/")
    secret = (relay_secret or "").strip()
    dev_id = (device_id or "").strip()
    if not base_url or not secret or not dev_id:
        return FleetRemoveResult(
            ok=False,
            status_code=0,
            kv_quota_exceeded=False,
            message="Thiếu Cloud Relay URL, Relay Secret hoặc mã thiết bị.",
        )

    own_session = session is None
    http = session or create_relay_session(secret)
    try:
        resp = http.post(
            f"{base_url}/api/devices/remove",
            headers=_build_auth_headers(secret),
            json={"device_id": dev_id},
            timeout=timeout,
        )
        data: dict[str, Any] = {}
        with contextlib.suppress(Exception):
            parsed = resp.json()
            if isinstance(parsed, dict):
                data = parsed

        if resp.status_code == 200 and data.get("ok"):
            degraded = bool(data.get("kv_quota_degraded", False))
            msg = f"Đã xóa thiết bị '{dev_id}' khỏi Cloud Relay."
            if degraded:
                msg += " (Đã gỡ trên bộ nhớ đệm; KV Free sẽ đồng bộ vĩnh viễn sau 07:00 sáng)."
            return FleetRemoveResult(
                ok=True,
                status_code=200,
                kv_quota_exceeded=degraded,
                message=msg,
            )

        logger.warning("Failed removing device '%s': HTTP %d", dev_id, resp.status_code)
        if resp.status_code in (429, 500):
            return FleetRemoveResult(
                ok=False,
                status_code=resp.status_code,
                kv_quota_exceeded=True,
                message=(
                    "Cloudflare Worker đang chạm giới hạn 1.000 lượt ghi KV/ngày (HTTP 500). "
                    "Hãy cập nhật serverless/cloudflare_worker.js (v3.1.3) lên Cloudflare hoặc thử lại sau 07:00 sáng."
                ),
            )
        if resp.status_code in (401, 403, 404, 503):
            return FleetRemoveResult(
                ok=False,
                status_code=resp.status_code,
                kv_quota_exceeded=False,
                message=format_friendly_relay_error(resp.status_code, base_url),
            )
        raw_err = str(data.get("error") or "").strip()
        return FleetRemoveResult(
            ok=False,
            status_code=resp.status_code,
            kv_quota_exceeded=False,
            message=raw_err or f"Không thể xóa thiết bị '{dev_id}' (HTTP {resp.status_code}).",
        )
    except Exception as exc:
        logger.warning("Error removing fleet device '%s': %s", dev_id, exc)
        return FleetRemoveResult(
            ok=False,
            status_code=0,
            kv_quota_exceeded=False,
            message=format_friendly_relay_error(exc, base_url),
        )
    finally:
        if own_session:
            with contextlib.suppress(Exception):
                http.close()


def remove_fleet_device(
    relay_url: str,
    relay_secret: str,
    device_id: str,
    timeout: float = 8.0,
    session: requests.Session | None = None,
) -> bool:
    """Remove a decommissioned device from Worker registry (`POST /api/devices/remove`)."""
    return remove_fleet_device_detailed(
        relay_url=relay_url,
        relay_secret=relay_secret,
        device_id=device_id,
        timeout=timeout,
        session=session,
    ).ok


def _setup_cloud_relay_file_logger() -> None:
    """Attach rotating file logger under `%APPDATA%\\DataProtect\\cloud_relay.log` with redaction."""
    with contextlib.suppress(Exception):
        log_dir = get_default_app_data_dir()
        log_path = log_dir / "cloud_relay.log"
        has_file_handler = any(
            isinstance(h, (RotatingFileHandler, logging.FileHandler))
            for h in logger.handlers
        )
        if not has_file_handler:
            fh = RotatingFileHandler(
                str(log_path),
                maxBytes=2 * 1024 * 1024,
                backupCount=2,
                encoding="utf-8",
            )
            fh.setFormatter(logging.Formatter("%(asctime)s [%(levelname)s] %(message)s"))
            fh.setLevel(logging.INFO)
            fh.addFilter(SecretSanitizerFilter())
            logger.addHandler(fh)
            if logger.level == logging.NOTSET or logger.level > logging.INFO:
                logger.setLevel(logging.INFO)


_setup_cloud_relay_file_logger()


class CloudRelayListener(threading.Thread):
    """Background daemon thread polling a Cloudflare Worker relay for commands."""

    def __init__(
        self,
        relay_url: str,
        device_id: str,
        device_name: str,
        relay_secret: str = "",
        bot_token: str = "",
        allowed_chat_id: str = "",
        on_panic_lock: Callable[[], None] | None = None,
        on_ota_update: Callable[[], None] | None = None,
        on_device_revoked: Callable[[], None] | None = None,
        notifier: SystemNotifier | None = None,
        poll_interval: float = 3.0,
        heartbeat_interval: float = 60.0,
        silent_remote_notify: bool = False,
        rejoin_on_start: bool = False,
    ) -> None:
        super().__init__(name="CloudRelayListener", daemon=True)
        self.relay_url = relay_url.strip().rstrip("/")
        self.device_name = device_name.strip() or get_default_device_name()
        self.device_id = device_id.strip() or slugify_device_id(self.device_name)
        self.relay_secret = relay_secret.strip()
        self.bot_token = bot_token.strip()
        self.allowed_chat_id = str(allowed_chat_id).strip()
        self.on_panic_lock = on_panic_lock
        self.on_ota_update = on_ota_update
        self.on_device_revoked = on_device_revoked
        self.notifier = notifier or SystemNotifier()
        self.poll_interval = poll_interval
        self.heartbeat_interval = heartbeat_interval
        self.silent_remote_notify = silent_remote_notify
        self.rejoin_on_start = rejoin_on_start
        self._stop_event = threading.Event()
        self._revoked_notified = False
        self._session = self._create_session()
        self.last_heartbeat_time = 0.0

    def _create_session(self) -> requests.Session:
        """Create a fresh HTTP session equipped with CloudflareSSLAdapter and auth headers."""
        return create_relay_session(self.relay_secret)

    def _auth_headers(self) -> dict[str, str]:
        return _build_auth_headers(self.relay_secret)

    def _trigger_revoked_shutdown(self) -> None:
        """Stop listener and notify callback when Worker reports this device was removed (`REVOKED`)."""
        logger.warning(
            "[CloudRelay] Device '%s' (%s) was revoked from fleet; stopping CloudRelayListener.",
            self.device_name,
            self.device_id,
        )
        self._stop_event.set()
        if not self._revoked_notified:
            self._revoked_notified = True
            if self.on_device_revoked is not None:
                try:
                    self.on_device_revoked()
                except Exception as exc:
                    logger.exception("Error executing on_device_revoked: %s", exc)

    def stop(self) -> None:
        """Signal the polling loop to stop."""
        self._stop_event.set()
        with contextlib.suppress(Exception):
            self._session.close()

    def send_heartbeat(self, rejoin: bool = False) -> None:
        """Report online status to Cloudflare Worker relay (with 5-min backoff on HTTP 5xx/429)."""
        if not self.relay_url:
            return
        # Always advance last_heartbeat_time first to prevent 3-second retry storms on failure
        self.last_heartbeat_time = time.time()
        url = f"{self.relay_url}/api/heartbeat"
        payload: dict[str, Any] = {
            "device_id": self.device_id,
            "device_name": self.device_name,
            "app_version": __version__,
        }
        if rejoin:
            payload["rejoin"] = True
        try:
            resp = self._session.post(
                url,
                headers=self._auth_headers(),
                json=payload,
                timeout=5,
            )
            if resp.status_code == 200:
                self.last_heartbeat_time = time.time()
                data: dict[str, Any] = {}
                with contextlib.suppress(Exception):
                    parsed = resp.json()
                    if isinstance(parsed, dict):
                        data = parsed
                if data.get("revoked") is True or data.get("command") == "REVOKED":
                    self._trigger_revoked_shutdown()
                    return
                logger.info(
                    "Heartbeat OK for '%s' (%s) -> status 200",
                    self.device_name,
                    self.device_id,
                )
            elif resp.status_code in (429, 500, 502, 503, 504):
                # Back off for 5 minutes (240s + 60s heartbeat_interval) so we never hammer KV quota
                self.last_heartbeat_time = time.time() + 240.0
                logger.warning(
                    "Heartbeat for '%s' returned HTTP %d (backing off 5 minutes)",
                    self.device_name,
                    resp.status_code,
                )
            else:
                logger.warning(
                    "Heartbeat for '%s' returned HTTP %d",
                    self.device_name,
                    resp.status_code,
                )
        except Exception as exc:
            logger.debug("Failed sending heartbeat to relay: %s", exc)

    def send_report_via_relay(self, message: str) -> bool:
        """Send completion/status report via Worker `/api/report`, falling back to direct Telegram.

        Routing through the Worker ensures every PC automatically uses the latest
        synced Bot Token & Chat ID stored in Cloudflare KV (`cfg:telegram`).
        """
        text = (message or "").strip()
        if not text:
            return False

        if self.relay_url and self.relay_secret:
            try:
                resp = self._session.post(
                    f"{self.relay_url}/api/report",
                    headers=self._auth_headers(),
                    json={
                        "device_id": self.device_id,
                        "device_name": self.device_name,
                        "message": text,
                    },
                    timeout=8,
                )
                if resp.status_code == 200:
                    data: dict[str, Any] = resp.json()
                    if data.get("ok"):
                        return True
                logger.warning(
                    "Relay /api/report returned HTTP %d; attempting direct Telegram fallback.",
                    resp.status_code,
                )
            except Exception as exc:
                logger.debug("Relay /api/report failed (%s); falling back to direct Telegram.", exc)

        if self.bot_token and self.allowed_chat_id:
            return self.notifier.send_telegram(
                bot_token=self.bot_token,
                chat_id=self.allowed_chat_id,
                message=text,
            )
        return False

    def run(self) -> None:
        """Main polling loop."""
        if not self.relay_url:
            logger.warning("CloudRelayListener not starting: missing relay_url.")
            return

        logger.info(
            "CloudRelayListener started for device '%s' (ID: %s) -> Relay: %s (interval=%.1fs)",
            self.device_name,
            self.device_id,
            self.relay_url,
            self.poll_interval,
        )

        # Initial heartbeat on launch
        initial_rejoin = self.rejoin_on_start
        self.rejoin_on_start = False
        self.send_heartbeat(rejoin=initial_rejoin)

        while not self._stop_event.is_set():
            try:
                # 1. Periodic heartbeat
                now = time.time()
                if now - self.last_heartbeat_time >= self.heartbeat_interval:
                    self.send_heartbeat()
                    if self._stop_event.is_set():
                        break

                # 2. Poll for pending command (never pass secret in query params)
                poll_url = f"{self.relay_url}/api/poll"
                params = {"device_id": self.device_id}
                resp = self._session.get(
                    poll_url,
                    params=params,
                    headers=self._auth_headers(),
                    timeout=6,
                )
                if resp.status_code == 200:
                    data: dict[str, Any] = resp.json()
                    cmd = data.get("command")
                    if data.get("revoked") is True or cmd == "REVOKED":
                        self._trigger_revoked_shutdown()
                        break
                    if cmd == "LOCK":
                        logger.warning(
                            "[CloudRelay] Received LOCK command for device '%s' (%s)",
                            self.device_name,
                            self.device_id,
                        )
                        if not self.silent_remote_notify:
                            self.send_report_via_relay(
                                f"🚨 <b>DATA PROTECT - ĐÃ NHẬN LỆNH KHÓA TỪ XA</b>\n\n"
                                f"⚡ Thiết bị: <b>[{self.device_name}]</b>\n"
                                f"Đang tiến hành cưỡng chế đóng Zalo, mã hóa toàn bộ dữ liệu an toàn "
                                f"vào Két và làm trắng máy tính..."
                            )
                        if self.on_panic_lock:
                            try:
                                self.on_panic_lock()
                            except Exception as exc:
                                logger.exception("Error executing on_panic_lock: %s", exc)
                        break  # Stop loop after triggering panic lock
                    elif cmd == "UPDATE":
                        logger.warning(
                            "[CloudRelay] Received UPDATE command for device '%s' (%s)",
                            self.device_name,
                            self.device_id,
                        )
                        if not self.silent_remote_notify:
                            self.send_report_via_relay(
                                f"🔄 <b>DATA PROTECT - ĐÃ NHẬN LỆNH CẬP NHẬT TỪ XA</b>\n\n"
                                f"⚡ Thiết bị: <b>[{self.device_name}]</b>\n"
                                f"Đang tiến hành kiểm tra bản phát hành mới trên GitHub Releases, "
                                f"tải và nâng cấp im lặng..."
                            )
                        if self.on_ota_update:
                            try:
                                self.on_ota_update()
                            except Exception as exc:
                                logger.exception("Error executing on_ota_update: %s", exc)
                elif resp.status_code in (403, 503):
                    logger.error(
                        "CloudRelay poll authentication/config error (HTTP %d).",
                        resp.status_code,
                    )
                else:
                    logger.debug("CloudRelay poll returned HTTP %d", resp.status_code)

            except requests.RequestException as req_err:
                logger.debug("Network error in CloudRelay poll: %s - recreating session", req_err)
                with contextlib.suppress(Exception):
                    self._session.close()
                self._session = self._create_session()
            except Exception as err:
                logger.debug("Error in CloudRelay polling loop: %s", err)

            self._stop_event.wait(self.poll_interval)

        logger.info("CloudRelayListener stopped for '%s'.", self.device_name)
