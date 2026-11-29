"""Unit tests for AppAuthGuard (Dynamic Time PIN, OPSEC & Persistent Brute-Force Lockout)."""

from datetime import UTC, datetime, timedelta
from pathlib import Path

from src.adapters.security.app_auth_guard import (
    AppAuthGuard,
    generate_time_based_pin,
    get_valid_time_pins,
)
from src.domain.enums import AppAuthMode


def test_generate_time_based_pin_example():
    # Example from user: 09:42 on 16/11 -> 16110942
    dt = datetime(2026, 11, 16, 9, 42, 15)
    pin = generate_time_based_pin(dt)
    assert pin == "16110942"


def test_get_valid_time_pins_with_skew():
    dt = datetime(2026, 11, 16, 9, 42, 0)
    pins = get_valid_time_pins(dt, skew_minutes=1)
    # 09:41, 09:42, 09:43 on 16/11
    assert "16110941" in pins
    assert "16110942" in pins
    assert "16110943" in pins
    assert len(pins) == 3


def test_app_auth_guard_real_time_authentication(tmp_path: Path):
    cfg_file = tmp_path / "sys_state.dat"
    guard = AppAuthGuard(config_path=cfg_file)

    ref_time = datetime(2026, 11, 16, 9, 42, 0)
    mode = guard.verify_candidate("16110942", reference_time=ref_time)
    assert mode == AppAuthMode.AUTHENTICATED_REAL
    assert guard.current_mode == AppAuthMode.AUTHENTICATED_REAL


def test_app_auth_guard_skew_tolerance(tmp_path: Path):
    cfg_file = tmp_path / "sys_state.dat"
    guard = AppAuthGuard(config_path=cfg_file)

    ref_time = datetime(2026, 11, 16, 9, 42, 2)
    mode = guard.verify_candidate("16110941", reference_time=ref_time)
    assert mode == AppAuthMode.AUTHENTICATED_REAL


def test_app_auth_guard_decoy_authentication(tmp_path: Path):
    cfg_file = tmp_path / "sys_state.dat"
    guard = AppAuthGuard(config_path=cfg_file)

    ref_time = datetime(2026, 11, 16, 9, 42, 0)
    mode = guard.verify_candidate("123456", reference_time=ref_time)
    assert mode == AppAuthMode.DECOY_ANTIVIRUS
    assert guard.current_mode == AppAuthMode.DECOY_ANTIVIRUS


def test_app_auth_guard_invalid_pin_rejected(tmp_path: Path):
    cfg_file = tmp_path / "sys_state.dat"
    guard = AppAuthGuard(config_path=cfg_file)

    ref_time = datetime(2026, 11, 16, 9, 42, 0)
    mode = guard.verify_candidate("99999999", reference_time=ref_time)
    assert mode == AppAuthMode.LOCKED


def test_app_auth_guard_set_decoy_pin(tmp_path: Path):
    cfg_file = tmp_path / "sys_state.dat"
    guard = AppAuthGuard(config_path=cfg_file)

    assert guard.set_decoy_pin("888888") is True

    # Reload guard from file
    guard2 = AppAuthGuard(config_path=cfg_file)
    ref_time = datetime(2026, 11, 16, 9, 42, 0)

    assert guard2.verify_candidate("123456", reference_time=ref_time) == AppAuthMode.LOCKED
    assert guard2.verify_candidate("888888", reference_time=ref_time) == AppAuthMode.DECOY_ANTIVIRUS


def test_app_auth_guard_opsec_no_plaintext_decoy_keywords_on_disk(tmp_path: Path):
    cfg_file = tmp_path / "sys_state.dat"
    guard = AppAuthGuard(config_path=cfg_file)
    guard.set_decoy_pin("777777")

    raw_bytes = cfg_file.read_bytes()
    assert b"decoy_pin_hash" not in raw_bytes
    assert b"decoy_salt_hex" not in raw_bytes
    assert b"failed_attempts" not in raw_bytes


def test_app_auth_guard_reads_legacy_plaintext_json(tmp_path: Path):
    legacy_json = tmp_path / "legacy_auth.json"
    legacy_json.write_text(
        """{
            "require_auth_on_startup": true,
            "auto_lock_on_minimize": true,
            "decoy_pin_hash": "",
            "decoy_salt_hex": "",
            "time_skew_minutes": 1
        }""",
        encoding="utf-8",
    )
    guard = AppAuthGuard(config_path=legacy_json)
    assert guard.config.require_auth_on_startup is True
    ref_time = datetime(2026, 11, 16, 9, 42, 0)
    assert guard.verify_candidate("16110942", reference_time=ref_time) == AppAuthMode.AUTHENTICATED_REAL


def test_app_auth_guard_persistent_brute_force_lockout(tmp_path: Path):
    cfg_file = tmp_path / "sys_state.dat"
    guard = AppAuthGuard(config_path=cfg_file)

    ref_time = datetime(2026, 11, 16, 9, 42, 0)
    t0 = datetime(2026, 11, 18, 10, 0, 0, tzinfo=UTC)

    # First 4 failures -> no lockout
    for i in range(4):
        assert (
            guard.verify_candidate(
                "00000000",
                reference_time=ref_time,
                lockout_now=t0 + timedelta(seconds=i),
            )
            == AppAuthMode.LOCKED
        )
        assert guard.get_lockout_remaining_seconds(now=t0 + timedelta(seconds=i)) == 0

    # 5th failure -> 30s lockout
    assert (
        guard.verify_candidate(
            "00000000",
            reference_time=ref_time,
            lockout_now=t0 + timedelta(seconds=4),
        )
        == AppAuthMode.LOCKED
    )
    assert guard.failed_attempts == 5
    assert guard.get_lockout_remaining_seconds(now=t0 + timedelta(seconds=4)) == 30

    # Persisted across restart! Even real PIN is blocked during cooldown
    reloaded = AppAuthGuard(config_path=cfg_file)
    assert reloaded.failed_attempts == 5
    assert reloaded.get_lockout_remaining_seconds(now=t0 + timedelta(seconds=14)) == 20
    assert (
        reloaded.verify_candidate(
            "16110942",
            reference_time=ref_time,
            lockout_now=t0 + timedelta(seconds=14),
        )
        == AppAuthMode.LOCKED
    )

    # After 30s expires -> escalate at 8 fails (120s) and 10 fails (300s)
    t_after_30 = t0 + timedelta(seconds=35)
    for step in range(3):  # failures 6, 7, 8 (with simulated elapsed time)
        cur_t = t_after_30 + timedelta(seconds=step * 40)
        reloaded.verify_candidate("bad_pin", reference_time=ref_time, lockout_now=cur_t)

    assert reloaded.failed_attempts == 8
    last_t8 = t_after_30 + timedelta(seconds=80)
    assert reloaded.get_lockout_remaining_seconds(now=last_t8) == 120

    # Failures 9 and 10
    reloaded.verify_candidate("bad_pin", reference_time=ref_time, lockout_now=last_t8 + timedelta(seconds=125))
    t10 = last_t8 + timedelta(seconds=250)
    reloaded.verify_candidate("bad_pin", reference_time=ref_time, lockout_now=t10)
    assert reloaded.failed_attempts == 10
    assert reloaded.get_lockout_remaining_seconds(now=t10) == 300

    # Once cooldown passes, valid PIN succeeds and resets counter persistently
    t_ok = t10 + timedelta(seconds=301)
    assert (
        reloaded.verify_candidate("16110942", reference_time=ref_time, lockout_now=t_ok)
        == AppAuthMode.AUTHENTICATED_REAL
    )
    assert reloaded.failed_attempts == 0
    assert reloaded.get_lockout_remaining_seconds(now=t_ok) == 0

    reloaded_again = AppAuthGuard(config_path=cfg_file)
    assert reloaded_again.failed_attempts == 0
    assert reloaded_again.get_lockout_remaining_seconds(now=t_ok) == 0
