"""Application Authentication Guard with Dual-Password, OPSEC & Brute-Force Protection.

Implements ADR-008 & ADR-011:
- Dynamic Time-Based PIN (Real Password): Computed on the fly as DDMMHHmm with
  ±1 minute time-skew tolerance. Cannot be configured in settings.
- Configurable Decoy PIN (Fake Password): When entered, activates Decoy Antivirus
  Shield mode, camouflaging the app as an anti-ransomware utility and hiding
  all real vault jobs and decryption capabilities.
- Stealth OPSEC Persistence: Stores state in DPAPI-sealed %APPDATA%\\DataProtect\\sys_state.dat
  with neutral field names so no decoy keywords appear in plaintext on disk.
- Persistent Brute-Force Lockout: Persists failed attempt counter and cooldown window
  (>=5 fails: 30s, >=8 fails: 120s, >=10 fails: 300s) across app restarts.
"""

from __future__ import annotations

import contextlib
import json
import logging
import math
import os
import threading
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.kdf.pbkdf2 import PBKDF2HMAC

from src.adapters.security.app_paths import get_app_data_dir, get_legacy_app_data_dir
from src.adapters.security.hardware_key import dpapi_protect, dpapi_unprotect
from src.domain.enums import AppAuthMode
from src.domain.models import AppSecurityConfig

logger = logging.getLogger(__name__)

DEFAULT_DECOY_PIN = "123456"
PBKDF2_ROUNDS = 100_000


def _ensure_utc(dt: datetime) -> datetime:
    if dt.tzinfo is None:
        return dt.replace(tzinfo=UTC)
    return dt.astimezone(UTC)


def _compute_lockout_seconds(failed_attempts: int) -> int:
    if failed_attempts >= 10:
        return 300
    if failed_attempts >= 8:
        return 120
    if failed_attempts >= 5:
        return 30
    return 0


def generate_time_based_pin(dt: datetime | None = None) -> str:
    """Generate dynamic time-based 8-digit PIN for a given datetime (default: now).

    Format: DDMMHHmm (Day, Month, Hour 24h, Minute).
    Example: 09:42 on 16/11 -> '16110942'.
    """
    target = dt or datetime.now()
    return target.strftime("%d%m%H%M")


def get_valid_time_pins(reference_time: datetime | None = None, skew_minutes: int = 1) -> set[str]:
    """Return set of valid dynamic time-based PINs within [now - skew, now + skew].

    Accommodates boundary crossings (e.g. typing at 09:42:58 and pressing enter at 09:43:02).
    """
    now = reference_time or datetime.now()
    valid_pins: set[str] = set()
    for delta in range(-skew_minutes, skew_minutes + 1):
        t = now + timedelta(minutes=delta)
        valid_pins.add(generate_time_based_pin(t))
    return valid_pins


def hash_pin(pin: str, salt: bytes | None = None) -> tuple[str, str]:
    """Hash a PIN using PBKDF2-HMAC-SHA256, returning (hash_hex, salt_hex)."""
    used_salt = salt or os.urandom(16)
    kdf = PBKDF2HMAC(
        algorithm=hashes.SHA256(),
        length=32,
        salt=used_salt,
        iterations=PBKDF2_ROUNDS,
    )
    derived = kdf.derive(pin.encode("utf-8"))
    return derived.hex(), used_salt.hex()


def verify_pin_hash(pin: str, expected_hash_hex: str, salt_hex: str) -> bool:
    """Verify if candidate PIN matches the stored PBKDF2 hash."""
    if not expected_hash_hex or not salt_hex:
        return False
    try:
        salt = bytes.fromhex(salt_hex)
        kdf = PBKDF2HMAC(
            algorithm=hashes.SHA256(),
            length=32,
            salt=salt,
            iterations=PBKDF2_ROUNDS,
        )
        kdf.verify(pin.encode("utf-8"), bytes.fromhex(expected_hash_hex))
        return True
    except Exception:
        return False


class AppAuthGuard:
    """Guard service orchestrating app lock screen, dynamic time PIN, decoy mode & lockout."""

    def __init__(self, config_path: Path | None = None) -> None:
        self._lock = threading.RLock()
        self._using_default_path = config_path is None
        self.config_path = config_path or self._get_default_config_path()
        self._failed_attempts: int = 0
        self._locked_until_iso: str | None = None
        self.config = self._load_or_init_config()
        self._current_mode = AppAuthMode.LOCKED

    @property
    def current_mode(self) -> AppAuthMode:
        return self._current_mode

    @property
    def failed_attempts(self) -> int:
        return self._failed_attempts

    @property
    def locked_until_iso(self) -> str | None:
        return self._locked_until_iso

    @staticmethod
    def _get_default_config_path() -> Path:
        return get_app_data_dir() / "sys_state.dat"

    @staticmethod
    def _decode_state_bytes(raw_bytes: bytes) -> dict[str, Any]:
        """Decode either DPAPI-protected payload or legacy plaintext JSON payload."""
        # Try DPAPI unprotect first if not obviously plaintext JSON
        stripped = raw_bytes.lstrip()
        if not stripped.startswith(b"{"):
            try:
                unprotected = dpapi_unprotect(raw_bytes)
                parsed = json.loads(unprotected.decode("utf-8"))
                if isinstance(parsed, dict):
                    return parsed
            except Exception:
                pass

        # Legacy plaintext JSON fallback (e.g. migrated files or test fixtures)
        parsed = json.loads(raw_bytes.decode("utf-8"))
        if not isinstance(parsed, dict):
            raise ValueError("Invalid auth state payload type")
        return parsed

    def _parse_state_dict(self, data: dict[str, Any]) -> AppSecurityConfig:
        raw_fails = data.get("err_cnt", data.get("failed_attempts", 0))
        try:
            self._failed_attempts = max(0, int(raw_fails))
        except (TypeError, ValueError):
            self._failed_attempts = 0

        raw_cd = data.get("cd_until", data.get("locked_until_iso"))
        self._locked_until_iso = str(raw_cd) if raw_cd else None

        return AppSecurityConfig(
            require_auth_on_startup=bool(
                data.get("boot_guard", data.get("require_auth_on_startup", True))
            ),
            auto_lock_on_minimize=bool(
                data.get("idle_guard", data.get("auto_lock_on_minimize", True))
            ),
            decoy_pin_hash=str(data.get("cache_digest", data.get("decoy_pin_hash", ""))),
            decoy_salt_hex=str(data.get("cache_nonce", data.get("decoy_salt_hex", ""))),
            time_skew_minutes=int(data.get("drift_win", data.get("time_skew_minutes", 1))),
        )

    def _load_or_init_config(self) -> AppSecurityConfig:
        if self.config_path.is_file():
            try:
                raw_bytes = self.config_path.read_bytes()
                data = self._decode_state_bytes(raw_bytes)
                return self._parse_state_dict(data)
            except Exception as err:
                logger.warning("Failed reading auth config: %s. Reinitializing defaults.", err)

        if self._using_default_path:
            migrated_candidates = [
                get_app_data_dir() / "security_auth_config.json",
                get_legacy_app_data_dir() / "security_auth_config.json",
            ]
            for candidate in migrated_candidates:
                if candidate.is_file():
                    try:
                        data = self._decode_state_bytes(candidate.read_bytes())
                        cfg = self._parse_state_dict(data)
                        self._save_config(cfg)
                        # Remove intermediate plaintext copy inside DataProtect/ (keep legacy backup)
                        if candidate.parent == get_app_data_dir():
                            with contextlib.suppress(OSError):
                                candidate.unlink(missing_ok=True)
                        return cfg
                    except Exception as err:
                        logger.warning("Failed migrating auth config %s: %s", candidate, err)

        # Initialize with default decoy PIN
        h_hex, s_hex = hash_pin(DEFAULT_DECOY_PIN)
        self._failed_attempts = 0
        self._locked_until_iso = None
        cfg = AppSecurityConfig(
            require_auth_on_startup=True,
            auto_lock_on_minimize=True,
            decoy_pin_hash=h_hex,
            decoy_salt_hex=s_hex,
            time_skew_minutes=1,
        )
        self._save_config(cfg)
        return cfg

    def _save_config(self, cfg: AppSecurityConfig) -> None:
        with self._lock:
            self.config_path.parent.mkdir(parents=True, exist_ok=True)
            # Use neutral OPSEC field names inside the sealed blob
            payload = {
                "s_ver": 3,
                "boot_guard": cfg.require_auth_on_startup,
                "idle_guard": cfg.auto_lock_on_minimize,
                "cache_digest": cfg.decoy_pin_hash,
                "cache_nonce": cfg.decoy_salt_hex,
                "drift_win": cfg.time_skew_minutes,
                "err_cnt": self._failed_attempts,
                "cd_until": self._locked_until_iso,
            }
            raw_json = json.dumps(payload, separators=(",", ":")).encode("utf-8")
            sealed_bytes = dpapi_protect(raw_json, description="DataProtect_SysState")

            tmp_path = self.config_path.with_name(
                f".{self.config_path.name}.tmp.{os.getpid()}"
            )
            try:
                tmp_path.write_bytes(sealed_bytes)
                os.replace(tmp_path, self.config_path)
            except Exception:
                with contextlib.suppress(OSError):
                    tmp_path.unlink(missing_ok=True)
                raise
            self.config = cfg

    def get_lockout_remaining_seconds(self, now: datetime | None = None) -> int:
        """Return remaining brute-force lockout seconds (0 if not locked out)."""
        if not self._locked_until_iso:
            return 0
        try:
            locked_until = _ensure_utc(datetime.fromisoformat(self._locked_until_iso))
        except (TypeError, ValueError):
            return 0
        ref_now = _ensure_utc(now) if now is not None else datetime.now(UTC)
        remaining = (locked_until - ref_now).total_seconds()
        if remaining <= 0:
            return 0
        return int(math.ceil(remaining))

    def verify_candidate(
        self,
        candidate_pin: str,
        reference_time: datetime | None = None,
        lockout_now: datetime | None = None,
    ) -> AppAuthMode:
        """Verify candidate PIN and set internal authentication mode.

        Enforces persistent brute-force lockout before checking PINs.
        Resets failure counters upon successful authentication.
        """
        with self._lock:
            effective_now = (
                _ensure_utc(lockout_now) if lockout_now is not None else datetime.now(UTC)
            )
            if self.get_lockout_remaining_seconds(now=effective_now) > 0:
                logger.warning("Authentication blocked due to active brute-force lockout.")
                return AppAuthMode.LOCKED

            clean_pin = candidate_pin.strip()
            if not clean_pin:
                return AppAuthMode.LOCKED

            # 1. Check Real Dynamic Time-Based PIN
            valid_time_pins = get_valid_time_pins(reference_time, self.config.time_skew_minutes)
            if clean_pin in valid_time_pins:
                self._failed_attempts = 0
                self._locked_until_iso = None
                self._save_config(self.config)
                self._current_mode = AppAuthMode.AUTHENTICATED_REAL
                logger.info("Real authentication successful (Dynamic Time PIN).")
                return AppAuthMode.AUTHENTICATED_REAL

            # 2. Check Decoy PIN
            if verify_pin_hash(clean_pin, self.config.decoy_pin_hash, self.config.decoy_salt_hex):
                self._failed_attempts = 0
                self._locked_until_iso = None
                self._save_config(self.config)
                self._current_mode = AppAuthMode.DECOY_ANTIVIRUS
                logger.warning("Decoy authentication activated! Switching to Antivirus Camouflage.")
                return AppAuthMode.DECOY_ANTIVIRUS

            # 3. Record failure and apply progressive lockout
            self._failed_attempts += 1
            cooldown_sec = _compute_lockout_seconds(self._failed_attempts)
            if cooldown_sec > 0:
                self._locked_until_iso = (
                    effective_now + timedelta(seconds=cooldown_sec)
                ).isoformat()
                logger.warning(
                    "Invalid PIN attempt #%d; locking out for %ds.",
                    self._failed_attempts,
                    cooldown_sec,
                )
            else:
                self._locked_until_iso = None
                logger.warning("Invalid PIN candidate entered (attempt #%d).", self._failed_attempts)

            self._save_config(self.config)
            return AppAuthMode.LOCKED

    def set_decoy_pin(self, new_pin: str) -> bool:
        """Set a new decoy PIN and persist to configuration."""
        clean = new_pin.strip()
        if len(clean) < 4:
            return False
        h_hex, s_hex = hash_pin(clean)
        new_cfg = AppSecurityConfig(
            require_auth_on_startup=self.config.require_auth_on_startup,
            auto_lock_on_minimize=self.config.auto_lock_on_minimize,
            decoy_pin_hash=h_hex,
            decoy_salt_hex=s_hex,
            time_skew_minutes=self.config.time_skew_minutes,
        )
        self._save_config(new_cfg)
        logger.info("Decoy PIN updated successfully.")
        return True

    def lock(self) -> None:
        """Reset authentication mode to LOCKED."""
        self._current_mode = AppAuthMode.LOCKED
