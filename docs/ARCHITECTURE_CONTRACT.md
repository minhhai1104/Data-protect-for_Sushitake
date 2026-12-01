# Hợp Đồng Kiến Trúc Hệ Thống (`ARCHITECTURE_CONTRACT.md` — v3.2.0)

Dự án: **DATA PROTECT (`Backup-data-to-NAS` — Multi-Folder Encrypted Vault, Selective NAS Sync, Dynamic Cloud Relay & GitHub OTA)**  
Phiên bản Hợp đồng: `3.2.0`  
Trạng thái: **LOCKED (Chuẩn mực bắt buộc cho `be-agent`, `fe-agent`, `tester-agent`, `qa-agent`, `devops-agent`)**

---

## 1. Kiến Trúc Phân Tầng Sạch (Python Clean Architecture)

Hệ thống tách biệt tuyệt đối tầng lõi nghiệp vụ (`src/domain/`, `src/adapters/`, `src/services/`) khỏi tầng giao diện (`src/ui/`). Tầng lõi **tuyệt đối không import** thư viện GUI (`customtkinter`, `tkinter`, `pystray`, `PIL`) để chạy độc lập và kiểm thử tự động tốc độ cao bằng `pytest`.

```text
src/
├── __init__.py                        # __version__ = "3.2.0" (Single Source of Truth cho toàn hệ thống)
├── domain/
│   ├── enums.py                       # ProtocolType, JobLockStatus (incl. PARTIAL), AppAuthMode, UIState...
│   ├── models.py                      # ProtectedVaultJob, AppSecurityConfig, MultiVaultJobReport, FleetDeviceInfo...
│   ├── exceptions.py                  # NasConnectionError, StorageFullError, VerificationFailedError...
│   └── protocols.py                   # StorageAdapter, CredentialStore, CatalogRepository
├── adapters/
│   ├── storage/
│   │   ├── base.py                    # Chunked I/O (4 MB), single-pass SHA-256, long-path safe
│   │   ├── factory.py                 # create_storage_adapter(profile, credential_store) -> SMB/FTP/FTPS/SFTP
│   │   ├── local_fs.py                # normalize_windows_path (\\?\), validate_safe_relative_path, snapshot guard
│   │   ├── smb_nas.py, ftp_nas.py, sftp_nas.py
│   ├── persistence/
│   │   ├── sqlite_db.py               # SQLite WAL + schema_migrations (v1-v3) + contextlib.closing()
│   │   └── catalog_repo.py            # CRUD Profiles, Settings, ZaloVaultConfig, JobRuns (zero connection leak)
│   ├── security/
│   │   ├── app_paths.py               # Unified %APPDATA%\DataProtect\ path resolver + legacy migration
│   │   ├── hardware_key.py            # DPAPI Master Secret (no silent overwrite!) + MachineGuid + Recovery Key
│   │   ├── multi_vault_adapter.py     # Format DPV2 Streaming Chunked AEAD (Dual-Slot) + v1 Legacy Decrypt
│   │   ├── app_auth_guard.py          # Dynamic Time PIN (DDMMHHmm), Decoy PIN, Persistent Brute-Force Lockout
│   │   ├── keyring_store.py           # Windows Credential Manager + DPAPI/AES fallback
│   │   └── delta_buffer.py            # Encrypted emergency buffer (long-path & Zip-Slip safe)
│   └── system/
│       ├── app_logging.py             # RotatingFileHandler (%APPDATA%\DataProtect\app_diag.log) + Secret Sanitizer
│       ├── windows_startup.py         # Registry HKCU\...\Run (Protects C:\DataProtect\DataProtect.exe, entry=main.py)
│       ├── single_instance.py         # Named Mutex + Authenticated Loopback IPC Token (no blind taskkill)
│       ├── cloud_relay_listener.py    # Multi-PC Cloudflare Worker Poller + /api/config Sync + /api/devices Fleet
│       ├── telegram_bot_listener.py   # Single-PC Direct Polling + HTTP 409 Conflict Detection
│       ├── process_ctl.py             # Detect/stop/launch Zalo.exe & associated processes
│       ├── tailscale_monitor.py       # Tailscale VPN status probe
│       ├── zalo_shield.py             # Electron-Fuse-Aware Shield (preserves pristine app.asar when EmbeddedAsarIntegrityValidation active)
│       ├── zalo_sync_guard.py         # Deep Zero-Binary-Patch Zalo Sync Guard (Selective Loopback Proxy + Real-Time UIA Popup Suppressor + SQLite Guard + --zalo-guard daemon)
│       ├── zalo_network_guard.py      # Optional WFP Firewall Outbound Blocker for Zalo when Locked ("Windows Endpoint Sync Filter")
│       ├── nas_session_guard.py       # Tear down SMB sessions on panic lock
│       ├── wol.py                     # Wake-on-LAN Magic Packet
│       ├── notifier.py                # Telegram Bot API + Windows Toast Notification
│       ├── uninstaller.py             # Safe 1-Click Uninstaller (Steps 0-7, Zero Data Loss Restore Guard)
│       └── ota_updater.py             # GitHub Releases OTA Updater (SemVer + Streaming HTTPS + Mandatory SHA-256 Gate + Silent Inno Upgrade)
├── services/
│   ├── multi_vault_service.py         # Orchestrator DUY NHẤT (Data Protect + Zalo Protect + NAS Sync + Panic)
│   ├── filter_engine.py               # Smart exclusion rules (Browser Cache, *.tmp, node_modules, etc.)
│   ├── verification.py                # Two-Layer Integrity Gate (Size + SHA-256 + Snapshot Guard)
│   ├── cleanup_service.py, backup_engine.py, restore_service.py, zalo_vault_service.py, scheduler.py
└── ui/
    ├── theme/
    │   ├── tokens.py                  # Carbon Obsidian (Dark) & Clean Daylight (Light) v3.0 Tokens
    │   └── icons.py                   # Crisp Monochrome Vector Icons (Pillow CTkImage) — Zero Colorful Emojis
    ├── workers/
    │   └── multi_vault_worker.py      # Lock/Unlock/Panic/StatusInspect Worker + Real cancel_event + NAS Sync
    ├── viewmodels/
    │   └── formatters.py              # Tabular metrics formatters (bytes, MB/s, ETA, free disk space)
    ├── views/
    │   ├── main_window.py             # Zero-Scroll Shell (1040x680), Sleek Sidebar, 36px Collapsible Log Drawer
    │   ├── data_protect_view.py       # "Két Dữ Liệu": Flat 1-layer cards, 1 Contextual Button per row
    │   ├── zalo_vault_view.py         # "Không Gian Zalo": Centered Hero Shield + 3-col Telemetry + Collapsible Zones
    │   ├── connections_view.py        # "Kết Nối & Từ Xa": Segmented NAS Synology + Telegram/Dynamic Fleet
    │   ├── nas_profiles_view.py       # Reused/embedded cleanly for NAS profile management
    │   ├── settings_view.py           # "Cài Đặt": 2-Column Zero-Scroll Auto-Save Switches + Recovery Key Modal
    │   ├── job_editor_dialog.py       # Folder list with per-row remove, unique .dat validation, disk check
    │   ├── test_connection_dialog.py  # 5-step async NAS probe
    │   ├── app_lock_view.py           # Full-screen Lock View with clock, eye toggle, brute-force timer
    │   └── decoy_antivirus_view.py    # Clean Antivirus Camouflage (Zero OPSEC path leaks)
    └── tray/
        └── system_tray.py             # Auth-mode-aware Tray Menu (Stealth in LOCKED/DECOY)
```

---

## 2. Hợp Đồng Định Dạng Két `DPV2` & Dual-Slot Envelope Encryption

1. **Header nhị phân `DPV2` (Streaming Chunked AEAD)**:
   - Magic: `b"DPV2"` (4 bytes) | Version: `1` (1 byte) | Flags: `1` byte | `slot1_nonce` (12B) + `slot1_ct` (48B: 32B DEK + 16B GCM tag) | `slot2_salt` (32B) + `slot2_nonce` (12B) + `slot2_ct` (48B) | `stream_nonce_prefix` (4B).
   - **Slot 1 (Hàng ngày)**: KEK1 = `HKDF-SHA256(hw_secret || MachineGuid, info=b"dp-slot1")`. Không phụ thuộc `COMPUTERNAME` hay `USERNAME`.
   - **Slot 2 (Cứu hộ thảm họa)**: KEK2 = `PBKDF2-HMAC-SHA256(recovery_key, slot2_salt, 600_000)`. Mở khóa được trên **bất kỳ máy Windows nào** khi hỏng ổ C hoặc cài lại Win.
   - **Streaming Data Chunks (4 MB mỗi chunk)**:
     - Luồng nén tùy biến theo tệp (tự động `RAW/STORED` cho `.mp4`, `.mov`, `.jpg`, `.png`, `.zip`, `.7z`, `.pdf`, `.docx`, `.xlsx`; `ZLIB` cho `.db`, `.txt`, `.json`, `.log`, `.csv`, mã nguồn...).
     - Mã hóa từng khối 4 MB bằng `AESGCM(DEK)` với nonce `stream_nonce_prefix + chunk_index.to_bytes(8, "big")` và AAD `b"DPV2" + chunk_index.to_bytes(8, "big") + bytes([is_final])`.
     - **RAM tiêu thụ**: Cố định `< 64 MB` cho mọi kích thước két (10 GB – 100+ GB).
   - **Backward Compatibility**: Nếu tệp két không bắt đầu bằng `b"DPV2"`, tự động dùng trình đọc v1 cũ (vẫn kiểm tra chống Zip-Slip).

2. **Zero-Failure Barrier & Vault Overwrite Protection (`Verify-Before-Delete`)**:
   - Trước khi nén: kiểm tra `shutil.disk_usage(vault_parent).free` >= dung lượng ước tính + 100 MB (thiếu trả lỗi ngay).
   - Nếu **bất kỳ 1 tệp nguồn nào** gặp lỗi đọc (`PermissionError`, `OSError`) hoặc thay đổi `size`/`mtime_ns` trong lúc đóng gói: **HỦY LỆNH XÓA NGUỒN 100%**, giữ nguyên dữ liệu gốc.
   - Chỉ xóa các tệp nằm trong danh sách `packed_and_verified_files` (áp dụng `normalize_windows_path` `\\?\`).
   - Nếu `vault_file_path` đã tồn tại hợp lệ và `total_files > 0`:
     - Trạng thái báo `JobLockStatus.PARTIAL`.
     - Với `job_zalo_default` khi đã khóa trước đó và người dùng mở Zalo ở màn hình QR (chỉ phát sinh file phiên mới): dọn phần phiên tạm QR mà **tuyệt đối không ghi đè mất két chính** (trừ khi đã mở khóa trước đó).
     - Với Job thường ở trạng thái `PARTIAL`: **cấm ghi đè két gốc** — yêu cầu khôi phục hoặc xác nhận xử lý rõ ràng.

---

## 3. Hợp Đồng Cloud Relay Động v3.1.3 (`serverless/cloudflare_worker.js` ↔ Desktop)

1. **Xác thực bắt buộc (Fail-Closed)**:
   - Desktop gửi `X-Relay-Secret` trong HTTP Header trên mọi endpoint (`/api/poll`, `/api/heartbeat`, `/api/report`, `/api/config`, `/api/devices`, `/api/devices/remove`). Tuyệt đối không đưa `secret` lên URL query string.
   - Cloudflare Worker kiểm tra `X-Telegram-Bot-Api-Secret-Token` (`SHA256("webhook:" + RELAY_SECRET)`) trên Webhook POST từ Telegram.
2. **Đồng bộ Bot Token & Chat ID Không Chạm (`POST /api/config`)**:
   - Body: `{ bot_token, allowed_chat_id, device_name }`.
   - Worker lưu vào `DATA_PROTECT_KV` key `cfg:telegram`, tự gọi `deleteWebhook` bot cũ (nếu đổi), gọi `setWebhook` kèm `secret_token` và `setMyCommands`, gửi thông báo xác nhận về Telegram.
3. **Sổ Bộ Thiết Bị Động Siêu Tiết Kiệm KV & Chống Zombie (`devices:registry` + `_revoked`)**:
   - **KV-Frugal Presence**: Không ghi khóa rời `hb:<device_id>` vào `DATA_PROTECT_KV` (chỉ giữ trên `caches.default` + `memoryStore`); đồng bộ `last_seen` vào `devices:registry` tối đa mỗi 12 phút (`ONLINE_REGISTRY_THRESHOLD_MS = 18 phút`), giảm >98% lượt ghi KV để bảo vệ tuyệt đối hạn mức 1.000 writes/ngày của Cloudflare Free Tier, kèm `try/catch` chống văng HTTP 500.
   - **Anti-Zombie Revocation**: Khi gỡ thiết bị qua `/may` (`confirm_del:<id>`) hoặc `POST /api/devices/remove`, Worker ghi dấu `_revoked[device_id]` trong `devices:registry`. Mọi nhịp `/api/heartbeat` hoặc `/api/poll` không kèm `rejoin: true` từ thiết bị đã bị gỡ sẽ nhận `{ ok: true, revoked: true, command: "REVOKED" }` để `CloudRelayListener` tự dừng kết nối cục bộ mà không tự ghi danh sống lại.
   - `GET /api/poll?device_id=<id>`: chỉ lấy & xóa cờ `cmd:<device_id>` — **KHÔNG dùng key `cmd:all`**.
   - Telegram commands: `/khoa`, `/update`, `/them`, `/status`, `/may`, `/help`.

---

## 4. Hợp Đồng Bảo Toàn Ngụy Trang (`Stealth OPSEC`) & Vận Hành Windows

1. **Đường dẫn dữ liệu hợp nhất**: Toàn bộ runtime files nằm tại `%APPDATA%\DataProtect\` (tự di trú an toàn từ `%APPDATA%\SynologyBackupApp` ở lần khởi động đầu).
2. **Trạng thái System Tray & Toast**: Khi `AppAuthGuard.current_mode != AppAuthMode.AUTHENTICATED_REAL` (`LOCKED` hoặc `DECOY_ANTIVIRUS`), menu Tray chỉ hiển thị menu Antivirus trung tính, khóa mọi thao tác vault, và remote `/khoa` chạy ngầm không bắn Toast lộ thông tin.
3. **Bỏ Auto-Shutdown 60s**: Gỡ bỏ hoàn toàn hộp thoại đếm ngược tắt máy và hành động `PostBackupAction` khỏi giao diện và worker theo chỉ thị v3.0.
4. **Windows Startup Guard**: Không bao giờ ghi đè làm hỏng Registry đang trỏ vào `C:\DataProtect\DataProtect.exe` khi chạy bản dev `python main.py` hoặc bản thử nghiệm ở ổ khác; tôn trọng cài đặt `windows_startup_enabled` trong SQLite.
5. **Safe 1-Click Uninstaller (`uninstaller.py` — Bước 0 → 7)**: Trước khi gỡ bỏ cấu hình/ứng dụng, Bước 0 bắt buộc tự động giải mã & khôi phục toàn bộ Két Dữ Liệu/Zalo đang khóa về PC (dừng khẩn cấp toàn bộ quy trình nếu bất kỳ két nào giải mã thất bại để đảm bảo Zero Data Loss), sau đó mới hủy đăng ký Cloud Relay (`POST /api/devices/remove`), dọn Credential Manager, Registry Startup, file `.dat` và tự xóa sạch thư mục cài đặt qua batch nền.


---

## 5. Hợp Đồng Cập Nhật Tự Động Từ Xa Qua GitHub Releases (`ota_updater.py` — v3.1.0)

1. **Kho phát hành mặc định**: `DEFAULT_GITHUB_REPO = "minhhai1104/Data-protect-for_Sushitake"` (cho phép ghi đè qua `app_settings` key `ota_github_repo`).
2. **Cổng Toàn Vẹn SHA-256 Bắt Buộc (`Mandatory SHA-256 Supply-Chain Gate`)**:
   - Mọi bản phát hành trên GitHub Releases bắt buộc đính kèm `DataProtect_Setup_vX.Y.Z.exe` và `SHA256SUMS.txt`.
   - `download_and_verify_update()` chỉ tải qua `https://`, ghi vào tệp tạm `.part`, tính `SHA-256` single-pass và đối chiếu `hmac.compare_digest` với `SHA256SUMS.txt` + kiểm tra chữ ký PE `MZ`. Nếu thiếu `SHA256SUMS.txt` hoặc lệch dù 1 bit mã băm, lập tức xóa `.part` và hủy nâng cấp.
3. **Nâng Cấp Ngầm Không Chạm (`Silent Inno Setup Upgrade`)**:
   - Thực thi bộ cài Inno Setup với cờ `/VERYSILENT /SUPPRESSMSGBOXES /NORESTART` sau khi tiến trình hiện tại thoát sạch, tự động khởi chạy lại `C:\DataProtect\DataProtect.exe --minimized`.
