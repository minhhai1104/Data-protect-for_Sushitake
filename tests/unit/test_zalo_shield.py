"""Unit tests for Anti-Sync Inspection Shield adapter."""

from __future__ import annotations

from pathlib import Path

from src.adapters.system.zalo_shield import (
    clean_decoy_session,
    disable_anti_sync_shield,
    enable_anti_sync_shield,
    get_shield_status,
)
from src.domain.enums import AntiSyncShieldStatus


def test_shield_lifecycle_on_mock_asar(tmp_path: Path) -> None:
    """Test full cycle of enabling, detecting, and disabling the anti-sync shield."""
    mock_resources = tmp_path / "resources"
    mock_resources.mkdir(parents=True)
    mock_asar = mock_resources / "app.asar"

    # Build dummy asar content with the actual target signatures
    initial_content = (
        b"HEADER_PADDING_DATA"
        b'some_js_code("transfer_after_login");more_code;'
        b'fetch("/api/transfer-sync-v2/request-sync");'
        b'fetch("/api/message/get_backupmsginfo");'
        b"guards:{isMissingConversations:e=>e.messageReadinessState===b.b.MISSING_CONVERSATIONS};"
        b'g={isDisplayedEntryPoints:!0,syncStatus:"init"};'
        b"class X{isTransferredMessages(){return Boolean(this.transferMessagesData&&null!=this.transferMessagesData.lastTransferSuccessTime)}"
        b"isRegisteredOnThisDevice(){return this._isRegisteredOnThisDevice}"
        b"canShowSyncSuggestion(e){return!!this.syncConfigService.isFeatureEnabled()&&!0}"
        b"isFeatureEnabled(){return this.syncConfigService.isFeatureEnabled()}isFeatureEnabledBySyncSource(e){return this.syncConfigService.isFeatureEnabledBySyncSource(e)}"
        b'isEnable(){const e=this.config.get("cross_setting.offFeature"),t=this.config.get("cross_setting.enable");return!e&&t}}'
        b"TRAILING_PADDING_DATA"
    )
    mock_asar.write_bytes(initial_content)

    # Initial state should be DISABLED (no backup exists yet)
    status_0 = get_shield_status(mock_asar)
    assert status_0 == AntiSyncShieldStatus.DISABLED

    # Enable shield
    success = enable_anti_sync_shield(mock_asar, force_kill_zalo=False, check_running=False)
    assert success is True

    # Pristine backup must exist
    backup_path = mock_resources / "app.asar.vault_orig"
    assert backup_path.is_file()
    assert backup_path.read_bytes() == initial_content

    # Shield status should now be ENABLED
    status_1 = get_shield_status(mock_asar)
    assert status_1 == AntiSyncShieldStatus.ENABLED

    # Content must have been patched with valid JS (preserving === before b.b.MISSING_CONVERSATIONS)
    patched_content = mock_asar.read_bytes()
    assert len(patched_content) == len(initial_content)
    assert b'"disabled_after_login"' in patched_content
    assert b"/api/transfer-sync-v2/req-disabled" in patched_content
    assert b"/api/message/dis_backupmsginfo" in patched_content
    assert b'isMissingConversations:e=>"_VAULT_BLOCK_SYNC_00_"===b.b.MISSING_CONVERSATIONS' in patched_content
    assert b"isDisplayedEntryPoints:!1,syncStatus:" in patched_content
    assert b"canShowSyncSuggestion(e){return!1&&this.syncConfigService.isFeatureEnabled&&!0}" in patched_content
    assert b'return!1&&t}}' in patched_content

    # Enabling again should be idempotent
    assert enable_anti_sync_shield(mock_asar, force_kill_zalo=False, check_running=False) is True

    # Simulate legacy broken v2.0 signature and verify auto-repair
    legacy_broken = patched_content.replace(
        b'isMissingConversations:e=>"_VAULT_BLOCK_SYNC_00_"===',
        b"isMissingConversations:e=>false/*_________________*/",
    )
    mock_asar.write_bytes(legacy_broken)
    assert get_shield_status(mock_asar) == AntiSyncShieldStatus.DISABLED
    assert enable_anti_sync_shield(mock_asar, force_kill_zalo=False, check_running=False) is True
    assert get_shield_status(mock_asar) == AntiSyncShieldStatus.ENABLED
    assert b'isMissingConversations:e=>"_VAULT_BLOCK_SYNC_00_"===b.b.MISSING_CONVERSATIONS' in mock_asar.read_bytes()

    # Disable shield
    disable_success = disable_anti_sync_shield(mock_asar, force_kill_zalo=False, check_running=False)
    assert disable_success is True

    # File should be restored to pristine
    restored_content = mock_asar.read_bytes()
    assert restored_content == initial_content

    # Status should be DISABLED
    assert get_shield_status(mock_asar) == AntiSyncShieldStatus.DISABLED


def test_clean_decoy_session(tmp_path: Path) -> None:
    """Test cleaning up temporary decoy session files."""
    data_dir = tmp_path / "ZaloData"
    pc_dir = tmp_path / "ZaloPC"
    rec_dir = tmp_path / "Received"

    for d in (data_dir, pc_dir, rec_dir):
        d.mkdir(parents=True)
        (d / "sample_decoy.db").write_text("dummy")
        sub = d / "subfolder"
        sub.mkdir()
        (sub / "nested.txt").write_text("dummy2")

    cleaned = clean_decoy_session(data_dir, pc_dir, rec_dir)
    assert cleaned >= 6
    assert list(data_dir.iterdir()) == []
    assert list(pc_dir.iterdir()) == []
    assert list(rec_dir.iterdir()) == []


def test_sever_all_nas_sessions_disconnects_adapter_and_runs_net_use(monkeypatch: object) -> None:
    """Verify sever_all_nas_sessions disconnects adapter and invokes net use /delete."""
    from unittest.mock import MagicMock

    from src.adapters.system import nas_session_guard

    executed_cmds: list[list[str]] = []

    def _fake_run(cmd: list[str], **kwargs: object) -> object:
        executed_cmds.append(cmd)
        return MagicMock(returncode=0)

    monkeypatch.setattr(nas_session_guard.subprocess, "run", _fake_run)  # type: ignore[attr-defined]
    mock_adapter = MagicMock()

    actions = nas_session_guard.sever_all_nas_sessions(
        nas_host="100.84.12.9",
        storage_adapter=mock_adapter,
    )
    assert actions == 4
    mock_adapter.disconnect.assert_called_once()
    assert ["net", "use", r"\\100.84.12.9", "/delete", "/y"] in executed_cmds
    assert ["net", "use", "*", "/delete", "/y"] in executed_cmds


def test_find_zalo_asar_path_selects_newest_version(tmp_path: Path, monkeypatch: object) -> None:
    """Verify find_zalo_asar_path sorts candidates and selects the newest Zalo version."""
    from src.adapters.system.zalo_shield import find_zalo_asar_path

    # Point LOCALAPPDATA to tmp_path
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))  # type: ignore[attr-defined]
    monkeypatch.setattr("src.adapters.system.zalo_shield.find_zalo_executable", lambda: None)  # type: ignore[attr-defined]

    zalo_base = tmp_path / "Programs" / "Zalo"
    v_old = zalo_base / "Zalo-26.9.10" / "resources"
    v_mid = zalo_base / "Zalo-26.11.12" / "resources"
    v_new = zalo_base / "Zalo-26.11.20" / "resources"

    for r in (v_old, v_mid, v_new):
        r.mkdir(parents=True)
        (r / "app.asar").write_bytes(b"MOCK_ASAR")

    chosen = find_zalo_asar_path()
    assert chosen is not None
    assert "Zalo-26.11.20" in str(chosen)


