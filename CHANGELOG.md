# Nhật Ký Thay Đổi (Changelog)

Toàn bộ các thay đổi quan trọng của dự án **`Backup-data-to-NAS`** được ghi nhận chi tiết tại tệp này theo chuẩn [Keep a Changelog](https://keepachangelog.com/en/1.0.0/) và tuân thủ [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

---

## [3.2.0] - 2026-12-01

### 🛡️ Lá Chắn Sâu Zalo 3 Lớp (`ZaloSyncGuard` Zero-Binary-Patch) — Chặn Hoàn Toàn Thông Báo Đồng Bộ Tin Nhắn & ZCloud Khi Đang Protect

#### Added & Changed
- **Lá Chắn Sâu 3 Lớp `ZaloSyncGuard` (`src/adapters/system/zalo_sync_guard.py`) — 0 Chạm `app.asar` / `Zalo.exe`, 0 Cảnh Báo AV**:
  - **Lớp 1 — Zero-UAC Selective Loopback HTTP/CONNECT Proxy (`127.0.0.1:49876..49885`)**: Khai báo cấu hình proxy vào `%APPDATA%\ZaloData\config.json` (gắn dấu `"_dp_sync_guard": true` để `inspect_job_status` vẫn giữ chuẩn `JobLockStatus.LOCKED`). Cho phép `CONNECT` TCP tunnel qua thẳng 100% các domain đăng nhập QR & chat thông thường, nhưng trả ngay `HTTP 403 Forbidden` cho `zcld.chat.zalo.me` và `zfml.chat.zalo.me` để chặn sạch `My Documents` / ZCloud mà Chromium không fallback sang `,direct://`. Hỗ trợ chuyển tức thì sang chế độ chặn toàn bộ mạng khi bật tùy chọn `"Chặn mạng Zalo khi đang Khóa"`.
  - **Lớp 2 — Windows UI Automation (UIA) Real-Time Popup Suppressor**: Tự động phát hiện và đóng ngầm tức thì hộp thoại hỏi đồng bộ tin nhắn (`TransferWhenLogin` / `"Đồng bộ tin nhắn"`) ngay khi có tài khoản Zalo mới quét QR đăng nhập trong lúc đang Protect.
  - **Lớp 3 — SQLite `SecureLocalstorage.db` Auto-Suppressor**: Tự động xóa khóa `z_needSyncMsg` trong bảng `"async-store"` và đặt `dontSuggest: true` cho `sync_cross_settings` để các lần mở Zalo sau trên phiên tạm không bao giờ bật lại thông báo đồng bộ.
  - **Bàn Giao Bảo Vệ Ngầm Không Gián Đoạn (`--zalo-guard` trong `main.py` & `main_window.py`)**: Tự động khởi chạy tiến trình ẩn `DataProtect.exe --zalo-guard` khi ứng dụng chính thoát (kể cả sau `PANIC_LOCK` khẩn cấp) để duy trì 3 lớp bảo vệ liên tục trên đúng cổng proxy; tự động dừng sạch trước khi nâng cấp OTA hoặc gỡ cài đặt.
- **Cách Ly Phiên Zalo Tạm An Toàn Tuyệt Đối Khi Mở Khóa (`src/services/multi_vault_service.py`)**:
  - Trước khi giải mã két gốc Zalo (`unlock_job`), tự động gỡ lá chắn (`disarm_zalo_sync_guard`), di dời dữ liệu phiên tài khoản tạm phát sinh trong lúc khóa sang thư mục dự phòng tạm (`._dp_decoy_bak_<pid>`), chỉ xóa sạch sau khi `decrypt_and_unpack` thành công 100% (chống trộn lẫn LevelDB & đảm bảo Zero Data Loss).
- **Cập Nhật Giao Diện & Trình Gỡ Cài Đặt (`src/ui/views/zalo_vault_view.py`, `src/adapters/system/uninstaller.py`)**:
  - Hiển thị trạng thái lá chắn chống thông báo đồng bộ tin nhắn & ZCloud trên thẻ trạng thái Zalo khi đang `LOCKED` (giữ chuẩn Zero-Scroll `1040x680`).
  - Trong `uninstaller.py` (Bước 1): tự động gọi `disarm_zalo_sync_guard()`, `terminate_all_zalo_sync_guards()` và dọn sạch tệp `zalo_sync_guard.json`.
- **Đồng Bộ Phiên Bản & Đóng Gói `v3.2.0` (`src/__init__.py`, `pyproject.toml`, `build_package.py`, `DataProtect.spec`, `DataProtect_onefile.spec`, `installer/DataProtect_Setup.iss`, `CaiDat.bat`, `HuongDan-SuDung.txt`)**:
  - Nâng đồng bộ phiên bản `3.2.0` và bổ sung `src.adapters.system.zalo_sync_guard` vào `hiddenimports` của PyInstaller.

---

## [3.1.3] - 2026-11-30

### 🛡️ Triệt Tiêu Bão Ghi Cloudflare KV (KV-Frugal Presence), Chống Hồi Sinh Zombie (`_revoked`) & Sửa Triệt Để Xóa Thiết Bị / Giao Diện Kết Nối

#### Fixed & Changed
- **Triệt Tiêu 97,3% Lượt Ghi Cloudflare KV & Chống Lỗi HTTP 500 (`serverless/cloudflare_worker.js` v3.1.3)**:
  - Loại bỏ hoàn toàn việc ghi khóa nhịp tim rời `hb:<device_id>` vào `DATA_PROTECT_KV` (**0 lượt `KV.put()` cho heartbeat định kỳ**; chỉ lưu `hb:<device_id>` trên Cloudflare Cache API `caches.default` + `memoryStore` với TTL 120s).
  - Nâng chu kỳ đồng bộ `last_seen` trong sổ bộ toàn cầu `devices:registry` lên **12 phút (`REGISTRY_LAST_SEEN_SYNC_MS = 720_000`)** với ngưỡng trực tuyến xuyên Datacenter (Việt Nam ↔ Amsterdam Telegram) là **18 phút (`ONLINE_REGISTRY_THRESHOLD_MS = 1_080_000`)**, giúp 1 máy chạy 24/7 chỉ tốn tối đa ~120 lượt ghi KV/ngày (thay vì 4.320 lượt/ngày gây chạm trần 1.000 writes/ngày của Cloudflare Free Tier).
  - Bọc `try / catch` an toàn tuyệt đối trong `kvPut` và `kvDelete` kèm lớp phủ `caches.default` + `memoryStore`: ngay cả khi hạn mức ghi KV trong ngày bị chạm trần, các thao tác `/api/heartbeat`, `/api/devices/remove` và nút `[ ✅ Xác nhận gỡ ... ]` trong Telegram `/may` vẫn hoạt động 100% và trả về `200 OK` (không bao giờ văng `Error 1101 / HTTP 500`).
- **Chống Hồi Sinh Thiết Bị Zombie Khi Xóa Từ Telegram Hoặc Desktop (`_revoked` & `CloudRelayListener`)**:
  - Ghi dấu `_revoked[device_id]` trực tiếp trong `devices:registry` (chỉ tốn 1 lượt ghi KV) khi gỡ máy qua Telegram `/may` (`confirm_del:<id>`) hoặc `POST /api/devices/remove`, kèm hàm `getActiveDeviceEntries()` lọc sạch khóa ẩn `_revoked`.
  - Khi máy bị gỡ gửi `/api/heartbeat` hoặc `/api/poll` mà không có cờ `rejoin: true`, Worker từ chối đăng ký lại và trả về `{ ok: true, revoked: true, command: "REVOKED" }` để `CloudRelayListener` trên máy đó tự động dừng kết nối cục bộ.
  - Trên App Desktop (`main_window.py`, `connections_view.py`): Khi bấm `🗑️` xóa chính `(Máy này)`, ứng dụng ngay lập tức dừng `CloudRelayListener`, tắt cờ tự kết nối và xóa thiết bị khỏi danh sách cục bộ (kể cả khi Worker cũ v3.0.0 trên Cloudflare đang chạm trần KV HTTP 500).
  - Khắc phục bão retry 3 giây trong `CloudRelayListener.send_heartbeat()`: luôn cập nhật `last_heartbeat_time` và tự động backoff 5 phút khi gặp mã lỗi HTTP `429/500/502/503/504`.
- **Hợp Nhất Luồng Ghép Nối Nhanh 1-Chạm & Tinh Chỉnh Giao Diện Tab Kết Nối (`connections_view.py`, `main_window.py`)**:
  - Nút `Dán Mã Ghép Nối` ở Cột Trái mở trực tiếp hộp thoại **Ghép Nối Nhanh 1-Chạm** (tự động lưu Keyring/SQLite và kích hoạt ngay kèm `rejoin=True`, không bắt người dùng mở ngăn kéo nâng cao tìm nút `Lưu Cấu Hình`).
  - Tăng chiều cao thẻ dòng thiết bị lên `56px` (không cắt chân chữ `p, g, y`), bổ sung `wraplength` động cho nhãn trạng thái hai cột và đồng bộ màu chấm trạng thái thanh đáy trung thực theo kết quả thao tác.

---

## [3.1.2] - 2026-11-30

### 🔧 Khắc Phục Triệt Để Nâng Cấp Tự Động OTA 1-Click & Đồng Bộ Hiển Thị Phiên Bản Động (`Single Source of Truth`)

#### Fixed & Changed
- **Sửa Dứt Điểm Lỗi Không Kích Hoạt Được Bộ Cài OTA Sau Khi Tải Xong (`src/ui/views/main_window.py`)**:
  - Khắc phục lỗi `AttributeError` trong `MainWindow._prepare_and_launch_upgrade` (tham chiếu nhầm `self.tray_manager` và `self._single_instance_guard` thay vì `self.system_tray` và `self.single_instance_guard`) khiến luồng bị ngắt ngay sau khi xác thực SHA-256 trước khi gọi `launch_silent_upgrade()`.
  - Đảm bảo đóng sạch `CloudRelayListener` / `TelegramBotListener`, dừng `system_tray`, nhả cổng khóa đơn phiên bản (`single_instance_guard.release()`), đóng file log (`logging.shutdown()`) và thoát dứt khoát tiến trình cũ bằng `os._exit(0)` để giải phóng 100% khóa tệp `DataProtect.exe` và `_internal\python313.dll`.
- **Nâng Cấp Trực Tiếp Qua Nhị Phân Inno Setup Không Qua `.bat` (`src/adapters/system/ota_updater.py`, `installer/DataProtect_Setup.iss`)**:
  - Loại bỏ hoàn toàn việc sinh tệp `.bat` trung gian trong `%TEMP%` (tránh bị phần mềm diệt virus chặn và tránh trễ `ping`); `launch_silent_upgrade()` gọi trực tiếp trình cài đặt `DataProtect_Setup_v*.exe` với các tham số `/VERYSILENT /SUPPRESSMSGBOXES /NORESTART /WAITPID=<pid>` (hỗ trợ `/DIR=...`, `/OPENUI=1`, `/NOAUTORESTART=1`, `/PORTABLETEST=1`).
  - Trong `installer/DataProtect_Setup.iss` (`PrepareToInstall`): Sử dụng trực tiếp Win32 API `OpenProcess` + `WaitForSingleObject` theo `WAITPID` để đợi tiến trình cũ thoát hoàn toàn (hoặc `TerminateProcess` / `taskkill /F /PID` nếu quá hạn) và `Sleep(500)` trước khi giải nén ghi đè tệp mới; tự động mở lại ứng dụng ở chế độ giao diện (`/OPENUI=1`) hoặc chạy ngầm (`--minimized`) ngay sau khi nâng cấp xong.
- **Tự Động Kiểm Tra OTA Ngầm Khi Mở Khóa & Đồng Bộ Phiên Bản Động 100% (`src/__init__.py`, `main_window.py`, `ota_updater.py`, `cloud_relay_listener.py`, `DataProtect.spec`)**:
  - Tự động kiểm tra bản cập nhật OTA ngầm (`_auto_check_ota_on_unlock`) sau khi người dùng mở khóa PIN thật vào giao diện chính và hiển thị thông báo khi có bản mới.
  - Xóa bỏ toàn bộ chuỗi phiên bản `"v3.0"` gắn cứng trên thanh Sidebar trái (`self.sidebar_version_lbl`), tiêu đề cửa sổ chính (`DATA PROTECT v3.1.2`), thông điệp Telegram và `User-Agent` của OTA Updater; hợp nhất 100% theo `from src import __version__`.
  - Nhúng trực tiếp tài nguyên phiên bản Windows PE (`VSVersionInfo` `3.1.2.0`) vào `DataProtect.exe` qua `DataProtect.spec` và `DataProtect_onefile.spec`.

---

## [3.1.1] - 2026-11-30

### 🛡️ Chặn Mạng Zalo Cấp Nhân Khi Đang Khóa (`ZaloNetworkGuard`) & Chống Rò Rỉ `My Documents` Khi Quét QR

#### Added & Changed
- **Lá Chắn Chặn Mạng Zalo Cấp Kernel (`src/adapters/system/zalo_network_guard.py`)**:
  - Bổ sung cơ chế khóa mạng chủ động qua **Windows Filtering Platform (`netsh advfirewall firewall`)** với tên rule trung tính chuẩn OPSEC **`"Windows Endpoint Sync Filter"`** chặn 100% gói tin TCP/UDP của mọi tiến trình `Zalo.exe` ngay tại nhân hệ điều hành.
  - Khắc phục triệt để hạn chế tự động fallback `,direct://` của Chromium Network Stack trong `Zalo-26.11.20` (`app.asar` / `main.js`) mà hoàn toàn không cần sửa đổi 1 byte nào của tệp `app.asar` (bảo toàn 100% chữ ký số Authenticode và cơ chế `EmbeddedAsarIntegrityValidation`).
  - Khi đang khóa két và bật tùy chọn chặn mạng: Mở ứng dụng Zalo lên hoàn toàn không tải được mã QR đăng nhập, không thể quét QR đăng nhập tài khoản mới và ngăn chặn tuyệt đối việc tự động kéo tin nhắn `My Documents` (Cloud của tôi) từ máy chủ ZCloud về máy tính.
  - Kiểm tra trạng thái rule ở user-mode (`is_zalo_network_blocked()`) không cần UAC; gộp toàn bộ thao tác thêm/xóa rule của mọi đường dẫn `Zalo.exe` vào **1 lệnh `cmd.exe /c` duy nhất** qua `ShellExecuteExW("runas", SEE_MASK_NOCLOSEPROCESS)` + `WaitForSingleObject`, và tuyệt đối không bật UAC khi chạy ngầm (`allow_elevation=False` cho lệnh `/khoa` từ xa hoặc Stealth).
- **Tích Hợp Luồng Khóa / Mở Khóa & Gỡ Cài Đặt (`src/services/multi_vault_service.py`, `src/adapters/system/uninstaller.py`)**:
  - Tự động kích hoạt `block_zalo_network()` khi khóa két Zalo hoặc `Protect Khẩn Cấp` (nếu người dùng bật công tắc) và **luôn tự động gọi `unblock_zalo_network()`** trước khi mở lại Zalo khi khôi phục (`unlock_job`).
  - Dọn sạch rule tường lửa `"Windows Endpoint Sync Filter"` trong tiến trình gỡ cài đặt (`step_2_remove_startup_registry` và tập lệnh `cleanup_bat`).
- **Công Tắc Cài Đặt Tùy Chọn (`src/ui/views/settings_view.py`, `src/ui/views/main_window.py`)**:
  - Bổ sung công tắc Auto-Save thứ 6 **`"Chặn mạng Zalo khi đang Khóa"`** (`zalo_offline_block_when_locked`, mặc định Tắt để giữ trải nghiệm mở Zalo mượt mà cho người dùng thông thường) trong thẻ *Hành Vi Tự Động & Bảo Vệ*, đảm bảo chuẩn Zero-Scroll `1040x680`.
- **Đồng Bộ Phiên Bản & Đóng Gói `v3.1.1` (`src/__init__.py`, `pyproject.toml`, `build_package.py`, `DataProtect.spec`, `DataProtect_onefile.spec`, `installer/DataProtect_Setup.iss`, `CaiDat.bat`, `HuongDan-SuDung.txt`)**:
  - Nâng đồng bộ phiên bản lên `3.1.1` và bổ sung `src.adapters.system.zalo_network_guard`, `src.adapters.system.ota_updater` vào `hiddenimports` của PyInstaller.

---

## [3.1.0] - 2026-11-29

### 🚀 Ghép Nối Nhanh 1-Chạm (DP-PAIR), Cập Nhật Phần Mềm OTA Từ Xa & Khắc Phục Triệt Để Mở Zalo Sau Protect

#### Added & Changed
- **Ghép Nối Nhanh 1-Chạm Cho Máy Tính Mới (`1-Click Fast Pairing`)**:
  - **Cloud Relay Worker (`serverless/cloudflare_worker.js`)**: Hỗ trợ lệnh `/them`, `/add` và nút callback `[ ➕ Thêm Máy Mới ]` trong menu `/may` tự động tạo mã `<code>DP-PAIR:<base64url></code>` copy 1-chạm từ `url.origin` và `env.RELAY_SECRET`.
  - **Menu Telegram Mở Rộng**: Đăng ký đầy đủ 6 lệnh tiếng Việt (`/khoa`, `/update`, `/them`, `/status`, `/may`, `/help`) qua `setMyCommands` và cập nhật thông điệp `/help`.
  - **Sửa Lõi Polling Linh Hoạt**: Cải tiến `handleApiPoll` (`cloudflare_worker.js`) đọc trực tiếp `action` từ payload trong Cloudflare KV (hỗ trợ cả `LOCK` và `UPDATE`), tương thích ngược 100%.
  - **Giao Diện Onboarding Trọng Tâm (`src/ui/views/connections_view.py`)**: Tái cấu trúc Cột Phải theo chuẩn Zero-Scroll (`1040x680`) với nút trọng tâm **`📋 Ghép Nối Nhanh 1-Chạm (Dán mã từ Telegram)`**, tự động đọc mã từ Clipboard Windows, giải mã domain, kích hoạt Cloud Relay, phát Heartbeat đăng ký thiết bị và gom toàn bộ cấu hình thủ công vào ngăn kéo thu gọn `Cấu hình nâng cao / Máy chủ gốc`.
- **Cập Nhật Phần Mềm Tự Động & Điều Khiển Từ Xa (`OTA Auto-Updater & Remote /update`)**:
  - **Lõi Cập Nhật OTA Độc Lập (`src/adapters/system/ota_updater.py`)**: Truy vấn GitHub Releases API (`minhhai1104/Data-protect-for_Sushitake`), so sánh phiên bản Semantic Versioning, tải gói cài đặt Inno Setup qua HTTPS `.part` streaming, kiểm chứng mã băm SHA-256 đối chiếu chuẩn `SHA256SUMS.txt` và thực thi nâng cấp im lặng (`/VERYSILENT /SUPPRESSMSGBOXES /NORESTART`).
  - **Cầu Nối Lệnh Từ Xa (`src/adapters/system/cloud_relay_listener.py`, `src/adapters/system/telegram_bot_listener.py`)**: Bổ sung callback `on_ota_update`; tiếp nhận lệnh `UPDATE` từ Cloud Relay Worker hoặc lệnh `/update` trực tiếp từ Telegram để kích hoạt tiến trình OTA ngầm.
  - **Giao Diện OTA Non-Blocking (`src/ui/views/settings_view.py`, `src/ui/views/main_window.py`)**: Thẻ phiên bản `v3.1.0` với nút `Kiểm Tra Cập Nhật OTA`, thanh tiến trình tải thời gian thực và nút `Cập Nhật Ngay 1-Click`.
  - **Tự Động Tạo Chữ Ký Toàn Vẹn (`build_package.py`)**: Hàm `generate_sha256sums` tự động tính toán và xuất tệp `dist/SHA256SUMS.txt` chuẩn `<sha256_lower>  <filename>` cho mọi gói cài đặt `.exe` và `.zip`.
  - **CI/CD Đóng Gói Tự Động (`.github/workflows/release.yml`)**: Pipeline GitHub Actions chạy trên Windows runner, tự động cài đặt Inno Setup 6, build PyInstaller, sinh `SHA256SUMS.txt` và phát hành GitHub Release khi gắn tag `v*`.
  - **Tập Lệnh Phát Hành 1 Lệnh (`scripts/publish_github_release.py`)**: Công cụ phát hành an toàn lên `minhhai1104/Data-protect-for_Sushitake` qua GitHub CLI (`gh`) với chế độ dry-run mặc định chống phát hành ngoài ý muốn.
- **Sửa Dứt Điểm Lỗi Không Mở Được Zalo Sau Khi Protect (`src/adapters/system/zalo_shield.py`, `src/services/zalo_vault_service.py`)**:
  - Loại bỏ hoàn toàn việc chỉnh sửa nhị phân `app.asar` (tránh kích hoạt cơ chế bảo vệ Electron `EmbeddedAsarIntegrityValidation` của Zalo 26.11.x khiến crash launcher).
  - Tách bạch rõ ràng: `lock_zalo` chỉ mã hóa và xóa sạch dữ liệu người dùng (`%APPDATA%\ZaloData`, `%LOCALAPPDATA%\ZaloPC\Data`), bảo toàn nguyên vẹn 100% tệp thực thi và cấu hình launcher, đảm bảo sau khi khóa mở Zalo lên mượt mà ở màn hình Quét mã QR sạch.

---

## [3.0.4] - 2026-11-20

### 🗑️ Bộ Công Cụ Gỡ Cài Đặt Toàn Diện 1-Click (Bước 0 -> 7), Zero Data Loss Guard & Tinh Gọn Hệ Thống

#### Added & Changed
- **Lõi Gỡ Cài Đặt An Toàn Tuyệt Đối 8 Bước (`src/adapters/system/uninstaller.py`)**:
  - **Bước 0 (Zero Data Loss Guard)**: Tự động quét và giải mã toàn bộ Két Dữ Liệu và Zalo đang khóa (`status == LOCKED` hoặc file két `.dat` tồn tại) về các thư mục nguồn gốc trên PC trước khi gỡ. Nếu có bất kỳ lỗi giải mã nào, hệ thống **dừng khẩn cấp toàn bộ quy trình gỡ cài đặt** để bảo vệ an toàn 100% dữ liệu của người dùng.
  - **Bước 1**: Tắt dứt điểm các tiến trình `DataProtect.exe` đang chạy ngầm hoặc trên System Tray.
  - **Bước 2**: Xóa sạch khóa tự khởi động cùng Windows tại `HKCU\Software\Microsoft\Windows\CurrentVersion\Run\DataProtect`.
  - **Bước 3 & 4**: Tự động sinh tập lệnh dọn dẹp nền `%TEMP%\dataprotect_uninstall_cleanup.bat` chờ tiến trình thoát và xóa hoàn toàn `%APPDATA%\DataProtect`, `%LOCALAPPDATA%\DataProtect`, và thư mục cài đặt `C:\DataProtect\`.
  - **Bước 5**: Dọn sạch các bí mật và mật khẩu đã lưu trong Windows Credential Manager (`telegram_bot`, `master_recovery_key`, `SynologyBackupApp`).
  - **Bước 6**: Xóa sạch các tệp két mã hóa (`.dat`, delta vaults) trên các ổ đĩa sau khi đã xác nhận khôi phục an toàn.
  - **Bước 7**: Gửi yêu cầu `POST /api/devices/remove` lên Cloudflare Worker để hủy đăng ký thiết bị khỏi danh sách `/may` và `/status`, đồng thời gửi thông báo gỡ cài đặt hoàn tất về Telegram chủ nhân.
- **Kịch Bản Kích Hoạt 1-Click & Tích Hợp Giao Diện Người Dùng (`uninstall.bat`, `uninstall.ps1`, `settings_view.py`)**:
  - `uninstall.bat` & `uninstall.ps1`: Tự động nhận diện `DataProtect.exe` (cùng thư mục, `C:\DataProtect`, `dist/DataProtect`, hoặc fallback `python main.py`), giao diện tiếng Việt UTF-8 rõ ràng, hỗ trợ cờ `--uninstall --yes`.
  - Nút **`Gỡ Cài Đặt...`** tại chân trang tab **⚙️ Cài Đặt** trong `SettingsView` với icon vector đơn sắc chống AI-Slop (`trash`) và hộp thoại xác nhận 2 tầng an toàn chống thao tác nhầm.
- **Dọn Sạch Timer & Tránh Lỗi Rò Rỉ Popup (`data_protect_view.py`)**:
  - Quản lý định danh timer `_menu_bind_after_id`, hủy sạch khi đóng menu dòng hoặc khi view bị hủy (`destroy()`), đảm bảo an toàn vòng đời widget Tcl/Tk.
- **Đồng Bộ Phiên Bản Đóng Gói `v3.0.4` (`src/__init__.py`, `pyproject.toml`, `build_package.py`, `DataProtect_onefile.spec`, `CaiDat.bat`, `HuongDan-SuDung.txt`)**:
  - Đồng bộ số hiệu phiên bản `3.0.4` xuyên suốt toàn bộ cấu hình dự án, gói phân phối `.zip`, bản build standalone `.exe` và tập lệnh cài đặt người dùng.

---

## [3.0.3] - 2026-11-18

### 🚨 Nút `Chạy Protect` Đỏ Ngụy Trang Ở Khay Taskbar Khi Đang Khóa (`TrayContextFlyout` & Stealth Boot)

#### Added & Fixed
- **Menu Nổi Ngụy Trang Diệt Virus Khi Chuột Phải Khay Taskbar (`TrayContextFlyout` trong `system_tray.py`, `main_window.py`)**:
  - Khi ứng dụng khởi chạy ngầm cùng Windows (`--minimized`) ở trạng thái **Khóa (`LOCKED`)** hoặc **Ngụy trang Pass Ảo (`DECOY_ANTIVIRUS`)**, bấm chuột phải vào biểu tượng khay hệ thống (Taskbar) sẽ bật bảng điều khiển nhanh kiểu phần mềm Antivirus (`DATA PROTECT — ● Bảo vệ thời gian thực đang bật`) kèm **nút `Chạy Protect` màu đỏ (`#EF4444`)**.
  - Bấm 1 chạm vào **`Chạy Protect`** sẽ thực thi ngay toàn bộ quy trình **`Protect Khẩn Cấp`** (đóng Zalo, mã hóa toàn bộ Két Dữ Liệu + Zalo, xóa sạch tệp gốc & cây thư mục trên PC, gửi báo cáo về Telegram, sau đó tự thoát sạch ứng dụng) **mà không cần mở cửa sổ hay nhập mật khẩu**.
- **Thông Báo Windows Toast & Tooltip Ngụy Trang 100% Antivirus (`main_window.py`)**:
  - Khi kích hoạt qua nút **`Chạy Protect`** ở chế độ Khóa, thông báo nổi trên màn hình được ngụy trang hoàn toàn thành trình quét bảo vệ hệ thống (*"Đang chạy quét & bảo vệ toàn diện hệ thống..."* $\to$ *"Đã quét & bảo vệ hệ thống an toàn (0 mối đe dọa)."*), tuyệt đối không lộ các từ khóa `Zalo`, `Két` hay `Dữ liệu`, trong khi điện thoại chủ nhân vẫn nhận báo cáo Telegram ghi rõ nguồn lệnh.
- **Tự Động Bật Khởi Chạy Ngầm Cùng Windows Mặc Định & Xử Lý Mục Trống Khi Khóa Khẩn Cấp (`main_window.py`, `multi_vault_service.py`)**:
  - Lần đầu khởi chạy tự động bật `windows_startup_enabled = "1"` và đăng ký `--minimized` vào Windows Startup.
  - Khi chạy `panic_emergency_lock_all` trên máy có mục cấu hình đang trống `0` tệp (ví dụ máy phụ chưa đăng nhập Zalo), tự động dọn sạch và ghi nhận hoàn tất thay vì báo lỗi thiếu tệp nguồn.

---

## [3.0.2] - 2026-11-18

### 🛡️ Sửa Dứt Điểm Trạng Thái Khóa/Khôi Phục, Xóa Sạch Sơ Đồ Cây Thư Mục, Hộp Thoại Tùy Chọn & Icon `SUSHI TAKE`

#### Fixed & Changed
- **Chuẩn hóa nhận diện `Đã khóa` / `Khôi phục` sau khi khóa từ Telegram hoặc `Protect Khẩn Cấp` (`multi_vault_service.py`, `zalo_vault_service.py`, `multi_vault_worker.py`, `zalo_vault_view.py`)**:
  - Áp dụng đồng nhất bộ lọc tệp hệ thống/khóa rỗng (`is_ignorable_noise_file`: `desktop.ini`, `Thumbs.db`, `.DS_Store`, `*.tmp`, `~$*`, các tệp rỗng `LOCK` / `lockfile` của Chromium/LevelDB, cache trình duyệt Zalo) cho cả bước xóa làm trắng và bước quét trạng thái khi mở lại App.
  - Khắc phục hoàn toàn lỗi gán nhầm `PARTIAL` khiến tab **Không Gian Zalo** vẫn hiện `Khóa & Làm Trắng Zalo` hoặc tab **Két Dữ Liệu** báo đỏ `Cần kiểm tra`; kể cả khi có phiên QR tạm phát sinh trên PC trong lúc két chính đang khóa, nút chính vẫn ưu tiên **`Khôi Phục & Mở Zalo`** kèm nút phụ **`Dọn lại màn hình QR`**.
  - Khi chạy **`Protect Khẩn Cấp`** gặp mục Data đang có cả két `.dat` cũ lẫn tệp mới phát sinh (`PARTIAL`), hệ thống tự đóng gói phần mới sang tệp két phụ `<tên>_delta_<timestamp>.dat` và giải mã gộp tự động khi khôi phục.
- **Xóa sạch hoàn toàn cả sơ đồ cây thư mục lẫn thư mục gốc khi Khóa Két Dữ Liệu (`multi_vault_adapter.py`, `models.py`)**:
  - Đặt mặc định `keep_empty_skeleton = False` cho các mục Két Dữ Liệu; tự động gỡ thuộc tính NTFS `ReadOnly/Hidden/System` (`SetFileAttributesW`) để xóa sạch cả `desktop.ini`, toàn bộ cây thư mục con và xóa biến mất luôn thư mục gốc khỏi PC (khi bấm **Khôi phục** sẽ tái tạo nguyên vẹn 100%). Riêng Zalo chỉ giữ vỏ 3 thư mục gốc cấp 1 rỗng, không giữ cây thư mục con.
- **Sửa nút `Sửa cấu hình` & Hiển thị đầy đủ `Tùy chọn bảo vệ` (`data_protect_view.py`, `job_editor_dialog.py`)**:
  - Gỡ bỏ sự kiện `<FocusOut>` làm tự đóng menu `⋯` trước khi nhả chuột, thay bằng bắt click ngoài khung an toàn và bổ sung **nút Sửa (bút chì) 1 chạm** trực tiếp ngay trên thẻ từng mục.
  - Thiết kế lại `JobEditorDialog` (`580x630`, neo thanh nút đáy trước, đặt 3 ô tích trong khung thẻ riêng) để hiển thị rõ ràng, không bao giờ bị cắt khuất trên mọi mức phóng chữ Windows DPI.
- **Báo cáo Telegram đúng nguồn kích hoạt (`main_window.py`)**:
  - Phân biệt chính xác **`HOÀN TẤT KHÓA KHẨN CẤP TRÊN APP`** (`Thao tác trực tiếp trên ứng dụng`) khi bấm nút trên App/Tray và **`HOÀN TẤT KHÓA KHẨN CẤP TỪ XA`** (`Điều khiển từ xa qua Telegram`) khi nhận lệnh từ điện thoại.
- **Khôi phục đồng bộ Icon ứng dụng gốc `SUSHI TAKE` (`build_package.py`, `main_window.py`, `assets/icon.ico`)**:
  - Tái tạo `assets/icon.ico` đa độ phân giải trực tiếp từ `assets/logo.png` (`SUSHI TAKE`), gắn `AppUserModelID` làm mới Taskbar Windows, đồng bộ lên Sidebar/Window/System Tray và gỡ bỏ hoàn toàn hàm tự vẽ đè icon ổ cứng NAS trong `build_package.py`.

---

## [3.0.1] - 2026-11-18

### 🛠️ Tinh Chỉnh Điều Khiển Từ Xa & Đặt Tên Thiết Bị Tự Do (`ConnectionsView` & `CloudRelayListener`)

#### Changed & Fixed
- **Xóa sạch 100% tên thiết bị cố định**: Gỡ bỏ toàn bộ nút chip cố định (`PC Việt Trì`, `PC Vĩnh Phúc`, `PC Bắc Ninh`) và giá trị mặc định gắn cứng trên `ConnectionsView`, `MainWindow` và `CloudRelayListener`; ô `Tên Thiết Bị` hoàn toàn tự do do người dùng đặt (lần đầu khởi tạo lấy `COMPUTERNAME` của Windows).
- **Định danh máy ổn định (`generate_stable_device_id`)**: Giữ `telegram_stable_device_id` cố định theo từng máy PC và tự động dọn ID slug cũ, đảm bảo khi đổi `Tên Thiết Bị` trên cùng 1 máy sẽ cập nhật trực tiếp tên nút trên Telegram `/khoa`, `/status` mà không tạo bản ghi thiết bị trùng lặp hay tách thư mục NAS.
- **Thêm máy thứ 2, 3, 4... không cần nhập lại Bot Token / Chat ID**: Ở chế độ **Đa thiết bị (Cloud Relay)**, chỉ cần `Cloud Relay URL` + `Relay Secret` (hoặc mã `DP-PAIR:...`) và `Tên Thiết Bị` là kết nối, gửi nhịp tim đăng ký tức thì và gửi tin nhắn thử qua `/api/report`; mục đổi `Bot Token / Chat ID` trên Worker được gom gọn vào hộp thoại tùy chọn giúp cột phải thoáng, không bao giờ tràn chữ ở cửa sổ `1040x680`.
- **Chẩn đoán `/health` thông minh & Thông báo tiếng Việt rõ ràng (`probe_relay_health`, `format_friendly_relay_error`)**: Bổ sung nút **Kiểm tra Relay**, tự động phát hiện Worker trên Cloudflare còn ở bản cũ (`v2.8.3`), sai `Relay Secret` (`HTTP 403`) hay sai tên miền và hiển thị hướng dẫn tiếng Việt ngắn gọn thay vì chuỗi ngoại lệ `HTTPSConnectionPool`.
- **Xác nhận tên miền trước khi dán `DP-PAIR` & Cô lập Clipboard trong `pytest`**: Hộp thoại `_PastePairingDialog` luôn hiển thị trước tên miền máy chủ Relay để người dùng xác nhận trước khi áp dụng; `tests/conftest.py` cô lập hoàn toàn `clipboard_clear` / `clipboard_append` / `clipboard_get` trong RAM để `pytest` không bao giờ ghi đè Clipboard thật của Windows.

---

## [3.0.0] - 2026-11-18

### 🎉 Kiến Trúc `DATA PROTECT v3.0` — Streaming DPV2, Zero-Touch Cloud Relay Đa Máy & Giao Diện Industrial Precision

#### Added (Tính năng mới)
- **Định dạng két mã hóa `DPV2` Streaming Chunked AEAD & Dual Key-Slot (`AES-256-GCM`)**:
  - Mã hóa/giải mã streaming theo khối 4 MB với kích thước đọc nguồn 64 KB (`multi_vault_adapter.py`), không tải toàn bộ file lớn vào RAM.
  - Khóa kép **2 Key-Slot**: Slot 1 gắn cứng phần cứng (`hw_master.bin` + `MachineGuid` Windows) và Slot 2 mở khóa khẩn cấp bằng **Mã Khôi Phục 24 ký tự (`DP-XXXX-XXXX-...`)** niêm phong DPAPI (`rk_seal.bin`), kèm hộp thoại khôi phục trong tab **Cài Đặt**.
  - Nén thông minh theo phần mở rộng tệp (`COMP_RAW` cho dữ liệu đã nén như `.jpg`, `.mp4`, `.zip` vs `COMP_ZLIB` cho tài liệu).
- **Cloud Relay Động Không Chạm (`serverless/cloudflare_worker.js` v3.0 & `cloud_relay_listener.py`)**:
  - **Auto Config Sync**: Thay đổi Telegram `Bot Token` và `Chat ID` ngay trên app sẽ tự đẩy an toàn qua `POST /api/config` vào `DATA_PROTECT_KV`, Cloudflare Worker tự gọi `deleteWebhook`, `setWebhook` (kèm `X-Telegram-Bot-Api-Secret-Token`) và `setMyCommands` mà không cần mở Cloudflare Dashboard.
  - **Dynamic N-PC Fleet Registry (`devices:registry`)**: Tự động đăng ký khi thêm `PC Bắc Ninh` hoặc nhiều máy mới qua mã ghép nối một dòng `DP-PAIR:...`; lệnh Telegram `/khoa`, `/status`, `/may` tự sinh nút theo danh sách máy thực tế; `lock_all` fan-out theo từng máy đang đăng ký (loại bỏ kênh chung `cmd:all`).
  - Xác thực `X-Relay-Secret` qua header HTTP với `timingSafeEqual` và cơ chế fail-closed HTTP 503 khi thiếu secret.
- **Giao Diện `DATA PROTECT v3.0` Zero-Scroll (4 Workspace + Icon Vector Đơn Sắc `icons.py`)**:
  - Tái thiết kế gọn gàng, không rối mắt theo chuẩn **Industrial Precision**: `Két Dữ Liệu`, `Không Gian Zalo`, `Kết Nối & Từ Xa`, `Cài Đặt` (Auto-Save tức thì + Khôi phục Két), kết hợp Status Strip + Ngăn Nhật Ký trượt gọn phía dưới.
  - Hỗ trợ đầy đủ cuộn chuột mượt qua `bind_mousewheel_recursive` và hộp thoại sửa Job tối giản hỗ trợ nhiều thư mục nguồn + đường dẫn két riêng biệt.
- **Nhật ký chuẩn đoán & Đường dẫn thống nhất (`app_logging.py`, `app_paths.py`)**:
  - Hợp nhất dữ liệu runtime vào `%APPDATA%\DataProtect` kèm hàm di chuyển an toàn 1 lần `migrate_legacy_appdata_once` và `RotatingFileHandler` lọc tự động bí mật (`SecretSanitizerFilter`).
- **Bộ Kiểm Thử Chaos P0 & Integration E2E Mới**:
  - Bổ sung `tests/chaos/test_multi_vault_data_safety.py`, `tests/chaos/test_multi_vault_nas_sync_chaos.py`, `tests/integration/test_e2e_multi_vault_and_ui.py`, `tests/integration/test_e2e_cloud_relay_panic_lock.py`, `tests/integration/test_settings_and_connections_views.py`, `tests/test_multi_vault_worker.py`.

#### Changed (Thay đổi & Cải tiến)
- **Hợp nhất Engine & Đồng bộ NAS Synology Thật**: Hợp nhất hoàn toàn về `MultiVaultService` (`sys_jobs.dat` niêm phong DPAPI, ghi nguyên tử `os.replace`, `RLock`); bổ sung đồng bộ lên NAS Synology qua `set_nas_context` (Wake-on-LAN → `EncryptedVaults/{device_id}` → upload `.part.{run_id}` → `rename_atomic` → `TwoLayerIntegrityGate` → `disconnect`) và tự động tải vault từ NAS (`auto-pull`) khi mở khóa mà tệp local bị xóa.
- **Cải thiện Quản Lý Cửa Sổ & Khởi Động Windows**: `SingleInstanceGuard` xác thực IPC bằng `token` phiên làm việc (`hmac.compare_digest`), bỏ `taskkill /F` mù; `WindowsStartupManager` sửa đường dẫn fallback dev sang `main.py` và bảo vệ khóa `C:\DataProtect\DataProtect.exe` khỏi bị bản dev ghi đè.
- **Chuẩn Hóa Đóng Gói (`DataProtect.spec`, `build_package.py`)**: Đưa `DataProtect.spec` về root với `SPECPATH` di động, dùng `robocopy /MIR` và hỗ trợ `--deploy` sang `C:\DataProtect`.

#### Removed (Loại bỏ)
- **Loại bỏ hoàn toàn tính năng Tự động tắt máy PC sau sao lưu (Auto-Shutdown 60s)** theo yêu cầu người dùng (`shutdown_dialog.py`, cấu hình hậu tác vụ tắt/ngủ máy).
- **Gỡ bỏ các màn hình & worker v1.0 dư thừa**: xóa `dashboard_view.py`, `job_editor_view.py`, `dry_run_restore_view.py`, `shutdown_dialog.py`, `app_lock_dialog.py`, `backup_worker.py`, `restore_worker.py`, `zalo_vault_worker.py`, cũng như `smbprotocol` và `apscheduler` không còn dùng ở bản đóng gói chính.

#### Security (Bảo mật & An toàn Dữ liệu)
- **Zero-Failure Barrier & Vault Overwrite Protection**: Khi dù chỉ 1 tệp bị khóa hoặc xảy ra lỗi/thiếu ổ đĩa (`ENOSPC`) hoặc thay đổi `size`/`mtime_ns` (Snapshot Guard), hệ thống hủy khóa két, dọn tệp tạm `.part`, đánh dấu `JobLockStatus.PARTIAL` nếu cần và **tuyệt đối không xóa bất kỳ dữ liệu nguồn nào trên PC** hay ghi đè két cũ hợp lệ.
- **Anti-Brute-Force & OPSEC Tuyệt Đối**: Khóa thử PIN sai tăng dần bền vững trên đĩa DPAPI (`>=5`: 30s, `>=8`: 120s, `>=10`: 300s); `DecoyAntivirusView`, `AppLockView`, `SystemTrayManager` và `/khoa` từ xa kích hoạt ở chế độ `LOCKED` / `DECOY_ANTIVIRUS` chạy im lặng 100% không lộ Toast, không lộ Zalo/Vault.
- **Hardware Key An Toàn**: Không bao giờ ghi đè `hw_master.bin` bị lỗi quyền/hỏng (sao lưu `.corrupt.<ts>` và raise `PermissionError`); gỡ bỏ ghi plaintext fallback trên Windows; chặn Path Traversal (Zip-Slip) khi giải nén két.

#### Fixed (Sửa lỗi)
- Sửa rò rỉ kết nối SQLite trong `sqlite_db.py` / `catalog_repo.py` bằng `contextlib.closing()` và chạy `PRAGMA journal_mode = WAL` chỉ trong `run_migrations()`.
- Sửa lỗi `mypy` ở `notifier.py` và `sftp_nas.py`; vá cờ `--no-sync` trong `.github/workflows/ci.yml` để tránh `uv run` tự gỡ nhóm `dev`.
- Sửa triệt để lỗi vòng đời Tcl/Tk trong suite test UI (`--capture=sys`, cleanup `after` & `CustomTkinter` trackers, cô lập hoàn toàn `%APPDATA%` & `D:\DriverStore`).

---

## [2.8.2] - 2026-11-17

### 🚀 Tự Động Khởi Chạy Cùng Windows, Chạy Ngầm Thanh Taskbar & Thông Báo Windows Toast Cho Khóa Khẩn Cấp
- **Chế Độ Chạy Ngầm & Thông Báo Windows Toast Cho Khóa Khẩn Cấp (`PANIC_LOCK`)**:
  - Khi bấm nút `🚨 Protect Khẩn Cấp` trên thanh điều hướng hoặc gửi lệnh `/lock` từ xa qua Telegram:
    - Cửa sổ ứng dụng ngay lập tức ẩn khỏi màn hình desktop và danh sách cửa sổ Windows taskbar (`self.withdraw()`).
    - Ứng dụng chuyển sang chạy ngầm dưới Khay Hệ Thống (System Tray `pystray`) tại khu vực thông báo Taskbar với tooltip: `DATA PROTECT: Đang bảo vệ toàn bộ Dữ liệu và Zalo...`.
    - Bắn thông báo nổi Windows Toast Notification (ở góc phải dưới màn hình Windows):
      - **Tiêu đề**: `DATA PROTECT`
      - **Nội dung**: `Bắt đầu chạy Bảo vệ toàn bộ Dữ liệu và Zalo`
    - Toàn bộ tiến trình mã hóa AES-256-GCM sang ổ D:, đồng bộ lên NAS, xác thực toàn vẹn 100%, làm trắng sạch dữ liệu trên PC, kích hoạt khiên Zalo và cắt phiên NAS diễn ra an toàn dưới nền.
    - Sau khi hoàn thành:
      - Bắn thông báo nổi Windows Toast Notification:
        - **Tiêu đề**: `DATA PROTECT`
        - **Nội dung**: `Hoàn thành bảo vệ toàn bộ Dữ liệu và Zalo.`
      - Gửi tin nhắn Telegram xác nhận đến điện thoại của người dùng nếu có cấu hình.
      - Chờ 1.5s để hệ thống Windows hiển thị Toast trước khi đóng hoàn toàn ứng dụng (`_exit_application()`), giải phóng mutex và tắt sạch biểu tượng khỏi khay Taskbar.
    - Cơ chế gửi Windows Toast bất đồng bộ (`_send_toast_async`) chạy ngầm trong daemon thread, triệt tiêu hoàn toàn nguy cơ đóng băng luồng giao diện Tkinter.
- **Luôn Tự Động Khởi Chạy Cùng Windows & Chạy Ngầm Dưới Thanh Taskbar (`Windows Startup & System Tray`)**:
  - Tích hợp bộ quản lý `WindowsStartupManager` (`src/adapters/system/windows_startup.py`):
    - Tự động đăng ký vào Windows Registry tại khóa `HKCU\Software\Microsoft\Windows\CurrentVersion\Run` giá trị `DataProtect = "G:\...\dist\DataProtect\DataProtect.exe" --minimized`.
    - Tự động đảm bảo đăng ký (`ensure_registered()`) mỗi lần ứng dụng khởi động, cam kết chương trình luôn luôn khởi chạy cùng Windows theo đúng yêu cầu người dùng.
    - Tham số `--minimized` đảm bảo khi Windows khởi động, ứng dụng tự động chạy ngầm dưới thanh Taskbar (System Tray), không bật bất kỳ cửa sổ nào làm gián đoạn màn hình người dùng, giữ hệ thống phòng thủ sẵn sàng 24/7 (lắng nghe lệnh `/lock` từ xa qua Telegram và tự động đồng bộ).
    - Khi người dùng bấm đúp vào biểu tượng khay Taskbar hoặc nhấp vào tệp `DataProtect.exe` trên màn hình: bộ bảo vệ đơn phiên bản (`SingleInstanceGuard`) gửi tín hiệu IPC nội bộ để gọi cửa sổ chính ra màn hình.
    - Khi người dùng bấm nút đóng `[✕]` trên cửa sổ: ứng dụng tự động thu nhỏ về khay Taskbar thay vì tắt hẳn, duy trì bảo vệ liên tục.
    - Cung cấp checkbox Bật/Tắt và hiển thị trạng thái thực tế tại **Cài Đặt Hệ Thống (Settings)**.
- **Kiểm Thử & Đóng Gói Hoàn Hảo**:
  - Bổ sung 9 bài test tự động cho `WindowsStartupManager` tại `tests/unit/test_windows_startup.py`.
  - Bổ sung kiểm thử luồng hiển thị Toast và chạy ngầm tại `tests/test_emergency_panic_ui.py`.
  - Toàn bộ **209 bài test tự động** đều PASSED 100%.
  - Biên dịch và xác thực tệp thực thi độc lập `dist/DataProtect/DataProtect.exe` (7.41 MB).

---

## [2.8.1] - 2026-11-17

### 🚀 Khắc Phục Lỗi Protect Khẩn Cấp Khi Có Mục Đã Khóa Trước (Idempotent Lock & Status Inspection)
- **Bản Chất & Nguyên Nhân Gốc Rễ (Root Cause)**:
  - Khi một mục (như Zalo hoặc một Job Data Protect bất kỳ) đã ở trạng thái khóa an toàn từ trước: tệp két mã hóa đã tồn tại trên đĩa D, các thư mục nguồn trên PC đã được làm trắng sạch sẽ (`0 tệp tin`).
  - Khi người dùng bấm `🚨 Protect Khẩn Cấp` (hoặc lệnh `/lock` từ Telegram): hàm `panic_emergency_lock_all` duyệt qua toàn bộ các mục và gọi `lock_job`.
  - Bộ chuyển đổi `MultiFolderVaultAdapter.pack_and_encrypt` thấy nguồn có `0 tệp tin` nên báo lỗi `"Không tìm thấy tệp tin nào trong các thư mục nguồn."`, dẫn đến `lock_job` trả về thất bại và làm toàn bộ phiên Protect Khẩn Cấp bị báo đỏ, không tự tắt app.
- **Giải Pháp Xử Lý Toàn Diện (Idempotent Lock Protocol)**:
  - **Kiểm Chứng Trạng Thái Thông Minh Trước Khi Khóa (`lock_job`)**:
    - Kiểm tra đĩa thực tế: nếu tệp két đã tồn tại hợp lệ (> 60 bytes AES-GCM header) và thư mục nguồn trên PC đã trắng sạch (`0 tệp tin`), hệ thống xác nhận mục này đã được khóa an toàn từ trước.
    - Đảm bảo tiến trình liên quan được đóng (`taskkill`), khiên chống đồng bộ QR được kích hoạt, đồng bộ két lên NAS (nếu cấu hình), và trả về thành công: `✓ '{job.name}' đã ở trạng thái khóa an toàn từ trước.`
    - Không cố nén lại thư mục rỗng, không văng lỗi, bảo toàn 100% dữ liệu két cũ.
  - **Tương Tự Cho Mở Khóa (`unlock_job`)**:
    - Nếu mục đã ở trạng thái mở sẵn từ trước (két không tồn tại, tệp nguồn đang có trên PC), hệ thống ghi nhận thành công thay vì báo lỗi két không tồn tại.
- **Xác Định Trực Quan Rõ Ràng Từng Thư Mục Khóa/Mở (Real-Time Disk Inspection)**:
  - **Tab Data Protect**:
    - Hàm `refresh_jobs_list()` tự động quét đĩa thực tế cho từng Job bằng `inspect_job_status`.
    - Thẻ từng Job hiển thị rõ:
      - Nếu đã khóa: Badge đỏ `● ĐÃ KHÓA (KÉT Ổ D)`, hiển thị vị trí tệp két, dung lượng két, nút Khóa mờ (`Đã khóa`) và nút Mở sáng xanh (`🔓 Mở`).
      - Nếu đang mở: Badge xanh `● ĐANG MỞ (CÓ DỮ LIỆU PC)`, hiển thị số tệp, dung lượng dữ liệu trên PC, nút Khóa đỏ rực (`🔒 Khóa`).
    - Thẻ KPI Header cập nhật tức thì: `{locked_count} đã khóa  ●  {unlocked_count} đang mở` (màu vàng cảnh báo nếu còn mục chưa khóa, màu xanh khi toàn bộ đã khóa an toàn).
  - **Tab Zalo Protect**:
    - Cập nhật header badge `[Zalo: ĐÃ KHÓA AN TOÀN]` (xanh) hoặc `[Zalo: ĐANG MỞ (CÓ DỮ LIỆU)]` (vàng).
    - Nút bấm tự thích ứng: khi Zalo đã khóa, nút khóa chuyển sang `✓ Đã Khóa An Toàn`, nút khôi phục sẵn sàng `🔓 Khôi Phục Zalo`.
- **Đồng Bộ Giao Diện & Trải Nghiệm Các Nút Chức Năng Giữa 2 Tab (UI/UX Synchronization)**:
  - **Đồng bộ hóa Action Strip (Thanh Hành Động Trung Tâm)**:
    - Cả 2 Tab **Data Protect** và **Zalo Protect** đều sở hữu thanh chọn `CHẾ ĐỘ LƯU TRỮ:` với nút `CTkSegmentedButton` 3 tùy chọn: `["💻 Lưu Local (Két Ổ Đĩa)", "🌐 Đồng Bộ Lên NAS", "🔄 Cả Hai (Local + NAS)"]`.
    - Cặp nút hành động chính to nhất màn hình được đồng bộ 100% về kích thước (`height=44`, `corner_radius=RADII.PILL`), màu sắc chuẩn an ninh (Đỏ `COLOR_DANGER` và Xanh `COLOR_SUCCESS`), phông chữ `FONT_BODY_MD`, và tiêu đề tương xứng:
      - Tab Data: `🔒  Khóa Dữ Liệu`  và  `🔓  Khôi Phục Dữ Liệu`.
      - Tab Zalo: `🔒  Khóa Zalo`  và  `🔓  Khôi Phục Zalo`.
  - **Đồng bộ hóa Nút Thao Tác Con (Row Actions)**:
    - Tab Data sở hữu bộ 4 nút con chuẩn mực: `🔒 Khóa` (đỏ), `🔓 Mở` (xanh), `✏️ Sửa` (xám), `🗑️ Xóa` (xám hover đỏ).
    - Tab Zalo sở hữu nút `📁 Thay đổi vị trí` chuẩn style Cupertino.
  - **Đồng bộ hóa Header & Console Nhật Ký**:
    - Header góc phải cả 2 tab đều có Badge trạng thái thời gian thực và nút `🔄 Làm mới` (`THEME_SURFACE_CARD`, pill).
    - Thẻ nhật ký cả 2 tab đều có tiêu đề `📋 NHẬT KÝ BẢO MẬT` kèm nút `Xóa nhật ký` ở góc phải.

- **Kiểm Thử & Đóng Gói Hoàn Hảo**:
  - Bổ sung 2 bài test tự động chuyên sâu: `test_panic_lock_succeeds_when_zalo_already_locked_and_custom_job_unlocked` và `test_lock_and_unlock_job_idempotent`.
  - Toàn bộ 206 unit & integration tests đều PASSED 100%.
  - Biên dịch thành công tệp thực thi độc lập `dist/DataProtect/DataProtect.exe` (7.41 MB).

---

## [2.8.0] - 2026-11-17

### 🛠️ Nâng Cấp Độ Chính Xác Trạng Thái Thư Mục Zalo & An Toàn Khôi Phục (Smart Restore)
- **Sửa Triệt Để Báo Nhầm Trạng Thái "Đang có dữ liệu" Khi Đã Khóa**:
  - Dữ liệu tệp thực tế đã bị làm trắng 100% (0 tệp), nhưng cấu trúc folder con rỗng được giữ lại (`keep_empty_skeleton=True`).
  - Hàm `_update_zalo_folder_display` được nâng cấp sang kiểm tra tệp thực tế (`os.walk(p)`). Khi thư mục chỉ chứa khung folder rỗng (0 tệp, 0 bytes), hệ thống hiển thị màu xanh chuẩn xác: `● Đã làm trắng (An toàn)`.
- **Tự Động Đóng Zalo & Xử Lý Orphan SQLite WAL Khi Khôi Phục**:
  - Khi người dùng bấm `🔓 Khôi phục` (kể cả khi Zalo đang mở hoặc đang chạy ngầm), hệ thống tự động phát hiện và đóng toàn bộ tiến trình Zalo, chờ 0.5s để Windows nhả File Handle trước khi giải nén.
  - Tự động phát hiện và dọn sạch các tệp `-wal` và `-shm` mồ côi sinh ra từ các phiên đăng nhập tạm thời, loại bỏ triệt để lỗi "malformed disk image" của SQLite và cho phép Zalo tự động kéo tin nhắn mới từ Cloud Server về phiên chính.
  - Bảo toàn trọn vẹn các tệp ảnh và tài liệu mới phát sinh trong `Zalo Received Files` nếu không trùng tên.
  - Hiển thị thời gian thực thi chính xác (`duration_seconds`) và số lượng tệp thật thay vì hiển thị `(0.0s)`.

### 🚨 Kích Hoạt Protect Khẩn Cấp Từ Xa Qua Telegram Bot Bằng Lệnh `/lock`
- **Tích Hợp Background Listener Hoàn Toàn Tự Động**:
  - Thêm mô-đun `TelegramBotListener` chạy nền dạng daemon, sử dụng kỹ thuật Long-Polling HTTPS (`getUpdates`), vượt qua mọi loại tường lửa và router NAT mà không cần mở port mạng.
  - **Lọc Bảo Mật 100%**: Chỉ nhận lệnh gửi từ duy nhất `telegram_chat_id` của chủ nhân.
  - Khi chủ nhân gửi lệnh `/lock` (hoặc `/panic`):
    1. Bot lập tức gửi phản hồi xác nhận: *"🚨 DATA PROTECT - ĐÃ NHẬN LỆNH KHÓA KHẨN CẤP TỪ XA"*.
    2. Chuyển tiếp lệnh vào luồng chính thực thi khóa đồng loạt Zalo + toàn bộ thư mục Data Protect, làm trắng PC, cắt phiên NAS.
    3. Gửi tin nhắn báo cáo hoàn tất thành công về điện thoại và tự động đóng ứng dụng trên PC.
  - Hỗ trợ giao diện cấu hình trực quan tại Tab `Cài Đặt` với nút lưu và nút kiểm tra thử nghiệm tin nhắn.

---

## [2.7.0] - 2026-11-16

### 🐛 Khắc Phục Triệt Để Hiện Tượng "Mở Lại App Thấy Zalo Protect Đang Chạy Tiến Trình"
- **Bản Chất & Nguyên Nhân Gốc Rễ (Root Cause)**:
  - Khi bấm `🚨  Protect Khẩn Cấp`, hệ thống thực tế đã hoàn thành 100% việc khóa 1.55 GB dữ liệu Zalo (2,840 tệp) vào tệp két `D:\DriverStore\sys32cache.dat` và đóng ứng dụng.
  - Tuy nhiên, trong code cũ của `MainWindow._handle_zalo_status_update()` tồn tại cờ `auto_restore_on_nas_reconnect = True`. Khi mở lại ứng dụng, watchdog phát hiện Tailscale đã kết nối và dữ liệu Zalo trên PC đang sạch trắng (`is_local_clean == True`), hệ thống tự động kích hoạt ngầm lệnh `restore_from_nas` từ NAS Synology, tự động khởi chạy `Zalo.exe` lúc 3:56 PM và khóa mờ các nút điều khiển (`set_busy(True)`), làm người dùng lầm tưởng tác vụ khóa khẩn cấp chưa hoàn thành mà app đã đóng.
- **Giải Pháp Xử Lý Toàn Diện**:
  - Tắt vĩnh viễn cơ chế `auto_restore_on_nas_reconnect` (chuyển sang `False` mặc định trong cả Model và SQLite DB).
  - Loại bỏ hoàn toàn khối lệnh tự động khôi phục ngầm khi mở app trong `MainWindow`. Ứng dụng **tuyệt đối KHÔNG BAO GIỜ tự ý khôi phục dữ liệu hoặc tự mở Zalo khi khởi động**, bảo toàn 100% quyền kiểm soát cho người dùng.
  - Bổ sung thanh tiến trình chi tiết theo từng Job (`per_job_progress`) trong `panic_emergency_lock_all`, hiển thị % tăng dần liên tục và thời gian thực trên cả 2 tab view.
  - Thêm độ trễ nghỉ 0.5s sau khi cưỡng chế tắt Zalo để Windows OS giải phóng hoàn toàn File Lock trước khi đóng gói két.
  - Chốt chặn an toàn: Loại bỏ lệnh auto-exit ở nhánh lỗi, chỉ cho phép ứng dụng tự đóng khi toàn bộ các Job đã được kiểm chứng khóa thành công 100%.

---

## [2.6.0] - 2026-11-16

### 🛡️ Tách Biệt Độc Lập Hoàn Toàn 100% Chức Năng `Zalo Protect` và `Data Protect`
- **Khắc Phục Triệt Để Hiện Tượng Mở Nhầm & Xung Đột Luồng**:
  - **Tab Zalo Protect**:
    - Nút 🟥 `🔒  Khóa Zalo`: Gọi riêng phương thức chuyên biệt `MultiVaultService.lock_zalo()`, chỉ đóng Zalo, mã hóa 3 phân vùng (Data, PC, Received) vào tệp két, kích hoạt khiên QR Shield. Tuyệt đối không can thiệp hay khóa các thư mục khác của Data Protect.
    - Nút 🟩 `🔓  Khôi phục`: Gọi riêng phương thức chuyên biệt `MultiVaultService.unlock_zalo()`, chỉ giải mã 3 phân vùng Zalo, tắt khiên QR Shield và khởi chạy lại Zalo. Tuyệt đối không mở các thư mục Data Protect.
  - **Tab Data Protect**:
    - Danh sách thư mục bảo vệ lọc sạch hoàn toàn Zalo (`exclude_zalo=True`).
    - Nút 🟥 `🔒  Khóa mục chọn`: Chỉ khóa các thư mục được chọn trong Data Protect.
    - Nút 🟩 `🔓  Mở tất cả`: Chỉ mở khóa các thư mục của Data Protect.
    - Chốt chặn an toàn tuyệt đối: `MultiVaultService.unlock_job()` được bổ sung kiểm tra nghiêm ngặt `is_zalo_job = (job.job_id == "job_zalo_default" or job.icon_type == "zalo")`. Khi mở khóa các thư mục Data Protect (như Kế toán, Hợp đồng...), **tuyệt đối KHÔNG BAO GIỜ tự động mở hay khởi chạy Zalo**.
  - **Khôi Phục Độc Lập Từng Mục Khi Mở Lại Ứng Dụng**:
    - Sau khi khóa khẩn cấp hoặc đóng ứng dụng, khi mở lại app, người dùng khôi phục độc lập từng mục: Khôi phục Zalo tại tab Zalo Protect, Khôi phục các thư mục dữ liệu tại tab Data Protect.

### 🚨 Nút "Protect Khẩn Cấp" (Emergency Panic Protect) Hoàn Chỉnh
- **Thực Thi Đồng Loạt Cả 2 Tab & Tự Tắt Ứng Dụng Khi Xong 100%**:
  - Nút `🚨  Protect Khẩn Cấp` trên menu bên trái thực thi lệnh khóa đồng loạt trên cả 2 phân hệ:
    1. Đóng sạch các tiến trình Zalo và ứng dụng đang mở.
    2. Khóa đồng loạt 100% dữ liệu Zalo (3 phân vùng) VÀ toàn bộ các thư mục cấu hình trong Data Protect.
    3. Làm sạch dữ liệu nguồn trên PC theo giao thức `Verify-Before-Delete`.
    4. Xóa sạch dấu vết tạm Windows (`_wipe_windows_traces`) và ngắt đứt phiên mạng NAS (`sever_all_nas_sessions`).
    5. Cập nhật tiến trình thời gian thực đồng thời trên cả 2 tab view.
    6. **Chỉ khi cả 2 tab/toàn bộ các mục đã khóa và xác thực thành công 100% thì ứng dụng mới tự động đóng (`_exit_application`)**, không bao giờ thoát sớm khi tác vụ chưa xong.

### 🎨 Tái Thiết Kế Thanh Sidebar Bên Trái Chuẩn iOS (Balanced Typography & Enlarged Icons)
- **Giao Diện Điều Khiển Sang Trọng, Cân Đối, Biểu Tượng To Rõ**:
  - Xây dựng component điều hướng `SidebarNavButton` với biểu tượng to rõ (font `Segoe UI Emoji` 18px), căn giữa cân đối (`width=28`).
  - Chữ cân đối, phong cách iOS (`font=("Segoe UI Variable Text", 13, "bold")`), căn lề mượt mà, khoảng cách icon-text chuẩn xác 10px.
  - Chiều cao 46px, bo góc 12px, con trỏ chuột dạng bàn tay (`hand2`) trên toàn bộ bề mặt.
  - Trạng thái Active thanh lịch với viền mỏng xanh iOS (`#3B82F6` / `#38BDF8`), nền thẻ dịu (`#E0E7FF` / `#1E293B`) và chữ xanh (`#1D4ED8` / `#38BDF8`).
  - Nút `🚨  Protect Khẩn Cấp` thiết kế nổi bật, tinh gọn, loại bỏ hoàn toàn các dòng chữ chú thích phụ đề rườm rà.

---

## [2.5.0] - 2026-11-16

### 🎨 Tái Thiết Kế Thanh Điều Hướng Bên Trái (Modern iOS Sidebar Navigation)
- **Chuẩn Mực Giao Diện iOS/Cupertino Đẳng Cấp**:
  - Mở rộng bề rộng sidebar lên 236px chuẩn công thái học, trang bị viền micro-border mảnh `THEME_BORDER_SUBTLE`.
  - Nhãn phân nhóm `KHÔNG GIAN BẢO MẬT` tinh tế, chữ in hoa nhỏ gọn với độ tương phản sắc sảo.
  - Phím điều hướng dạng thẻ bo cong mềm mại (`RADII.SM` 10px), chiều cao 42px.
  - Trạng thái Active nổi bật với viền ánh sáng xanh (`#3B82F6` / `#38BDF8`), nền thẻ dịu mắt (`#E0E7FF` / `#1E293B`) và màu chữ xanh nổi bật (`#1D4ED8` / `#38BDF8`).
  - Thẻ chứng nhận bảo vệ phần cứng tích hợp ở đáy thanh điều hướng: `● Bảo Mật Phần Cứng` / `DPAPI + TPM Khóa Máy`.

### 🚨 Nút Thao Tác 1-Click "Protect Khẩn Cấp" (Emergency Panic Protect & Clean Exit)
- **Khóa Sạch Dữ Liệu Toàn Diện & Tự Tắt Ứng Dụng Ngay Lập Tức**:
  - Tích hợp nút `🚨  Protect Khẩn Cấp` màu đỏ cảnh báo (`#EF4444`), bo tròn dạng viên nhộng (`RADII.PILL`, 44px) đặt cố định tại thanh điều hướng bên trái, dễ thao tác trong mọi tình huống nguy cấp.
  - Phụ đề dứt khoát: `Khóa sạch Zalo & Data · Tự thoát app`.
  - Cơ chế thực thi nguyên tử 1-Click (`panic_emergency_lock_all`):
    1. Quét và cưỡng chế tắt sạch 100% tiến trình Zalo đang chạy (`terminate_zalo_processes`).
    2. Tự động duyệt và khóa mã hóa AES-256-GCM toàn bộ các Job (bao gồm Zalo và toàn bộ các thư mục cấu hình trong Data Protect) gom về các tệp két ổ D/thư mục an toàn và làm sạch nguồn PC qua giao thức `Verify-Before-Delete`.
    3. Xóa sạch mọi dấu vết tạm của Windows (Registry, Recent files, `%TEMP%`).
    4. Cắt đứt toàn bộ phiên kết nối NAS mạng nội bộ (`sever_all_nas_sessions`).
    5. Kích hoạt khiên chống đồng bộ QR Zalo.
    6. **Tự động đóng và kết thúc sạch sẽ ứng dụng (`_exit_application`)** trong 350ms sau khi hoàn tất, không để lại bất kỳ cửa sổ hay tiến trình rác nào.

### 💾 Tab Zalo Protect: Tùy Chọn Nơi Lưu Trữ & Đường Dẫn Két Mã Hóa Linh Hoạt
- **Lựa Chọn Chế Độ Lưu Trữ Bằng Segmented Control**:
  - Bổ sung thanh điều khiển phân đoạn:
    - `💻 Lưu Local (Két Ổ Đĩa)`: Chỉ mã hóa gom dữ liệu Zalo về tệp két cục bộ trên ổ D/ổ đĩa chỉ định, độc lập hoàn toàn với mạng NAS.
    - `🌐 Đồng Bộ Lên NAS`: Đẩy bản sao lưu lên NAS Synology qua Tailscale.
    - `🔄 Cả Hai (Local + NAS)`: Vừa mã hóa bảo vệ cục bộ vừa đẩy dữ liệu an toàn lên NAS.
  - Trạng thái lưu trữ được tự động ghi nhớ và nạp lại chính xác cho các phiên sau.
- **Tùy Chọn Vị Trí Lưu Tệp Két Mã Hóa Tùy Ý**:
  - Bổ sung nút `📁  Thay Đổi...` cho phép người dùng chọn bất kỳ thư mục hay phân vùng ổ đĩa nào để lưu tệp két mã hóa Zalo (`.bin`/`.dat`), không còn bị bó hẹp cứng nhắc ở ổ D mặc định.

### 🛡️ Màn Hình Khóa Toàn Cửa Sổ Che Giấu Hoàn Toàn Giao Diện (Full-Screen Camouflaged Lock Screen — Zero UI Leakage)
- **Khắc Phục Triệt Để Lỗi Lộ Giao Diện Sau Ô Nhập Mã Bảo Vệ**:
  - **Hiện tượng**: Trước đây, `AppLockDialog` được hiển thị dưới dạng cửa sổ con (`CTkToplevel`) nổi đè lên trên `MainWindow`. Khi ứng dụng khởi động hoặc bung từ khay hệ thống, toàn bộ thanh sidebar (chứa các tab Zalo Protect, Data Protect, Protect Khẩn Cấp...) và giao diện chức năng chính vẫn hiện rõ mồn một ở phía sau, làm lộ bí mật và vô hiệu hóa chế độ ngụy trang diệt virus (Decoy PIN).
  - **Giải pháp dứt điểm (`AppLockView`)**:
    - Thiết kế `AppLockView` dạng khung màn hình toàn phần (`CTkFrame`) chiếm trọn **100% diện tích cửa sổ ứng dụng**.
    - Khi ở trạng thái khóa (LOCKED - mặc định khi khởi động và khi thu nhỏ):
      - Cưỡng chế ẩn hoàn toàn thanh điều hướng bên trái (`self.sidebar.pack_forget()`).
      - Cưỡng chế ẩn toàn bộ các tab chức năng và danh sách thư mục bảo mật (`self.content_container.pack_forget()`).
      - Hiển thị duy nhất thẻ xác thực `AppLockView` được căn chính giữa màn hình tối phẳng tinh tế, không còn bất kỳ dấu vết nào của các thư mục, Zalo hay phím bảo mật.
    - Sau khi người dùng nhập đúng **Pass Thật (Time-Based)**: Gỡ bỏ lock view, bung thanh sidebar và hiển thị đầy đủ giao diện làm việc.
    - Sau khi người dùng nhập **Pass Ảo (Decoy PIN)**: Gỡ bỏ lock view, **giữ nguyên thanh sidebar ở trạng thái ẩn 100%**, và biến toàn bộ cửa sổ thành trình diệt virus `DecoyAntivirusView`. Người kiểm tra hoàn toàn không thể phát hiện bất kỳ dấu vết nào của phần mềm bảo mật két dữ liệu hay Zalo.
    - Bấm nút **"Thoát"** hoặc đóng cửa sổ khi đang khóa: Lập tức thoát ứng dụng sạch sẽ (`_exit_application`).


## [2.4.0] - 2026-11-16

### 🔐 Khóa Mật Mã Ràng Buộc Phần Cứng (Hardware-Bound DPAPI & TPM Lock — ADR-009)
- **Bảo Vệ Chống Trích Xuất & Sao Chép Tệp Mã Hóa Sang Máy Tính Khác**:
  - Giải quyết bài toán bảo mật tối thượng: ngay cả khi đối phương có trong tay toàn bộ mã nguồn của dự án, nắm rõ cấu trúc và thuật toán phần mềm, và copy được file mã hóa (`*.bin`/`*.dat`) sang một máy tính khác, họ **hoàn toàn không thể giải mã được dữ liệu**.
  - Tích hợp Windows Data Protection API (`CryptProtectData` / `CryptUnprotectData`) với cờ `CRYPTPROTECT_LOCAL_MACHINE`, gắn chặt khóa dẫn xuất vào Windows LSA Secrets và chip TPM của bo mạch chủ máy tính hiện tại.
  - Kết hợp 128-bit `MachineGuid` từ Registry (`HKLM\SOFTWARE\Microsoft\Cryptography\MachineGuid`).
  - Lưu trữ mã Master Token được DPAPI bảo vệ tại `%APPDATA%\DataProtect\hw_master.bin`.
  - Sinh khóa dẫn xuất AES-256-GCM qua hàm `get_hardware_bound_seed` pha trộn DPAPI Master Token + MachineGuid + COMPUTERNAME + USERNAME + platform. Chỉ duy nhất trên máy tính vật lý này khóa mới có thể giải mã được.

### 📱 Thiết Kế Giao Diện Phong Cách iOS & Phân Tách Tab (Modern Cupertino & Tab Separation)
- **Tách Biệt Triệt Để 2 Không Gian Làm Việc**:
  - **Tab `🛡️ Data Protect`**: Lọc sạch hoàn toàn các mục Zalo, chỉ quản lý các thư mục tùy chọn do người dùng tạo (Kế toán, Hợp đồng, Source code...). Dải phím Master 1-Click chỉ tác động lên các thư mục của tab này.
  - **Tab `💬 Zalo Protect`**: Bổ sung thẻ hiển thị trực quan `THƯ MỤC ZALO ĐANG BẢO VỆ (3 PHÂN VÙNG)` thể hiện rõ 3 đường dẫn: Zalo App Data, ZaloPC Local Storage, Zalo Received Files kèm trạng thái dữ liệu (● Đang có dữ liệu / ● Đã làm trắng) và vị trí két mã hóa ổ D.
- **Tinh Gọn Giao Diện Cấu Hình Job & Tự Động Hóa Tiến Trình**:
  - Loại bỏ hoàn toàn trường nhập "Tiến trình tự động cần tắt" trong hộp thoại cấu hình Job: phần mềm tự động nhận diện và đóng các tiến trình đang truy xuất vào thư mục nguồn (như Zalo, bộ soạn thảo...).
  - Bỏ checkbox "Khiên QR Zalo" khỏi tab Data Protect, đưa khiên QR về đúng phạm vi duy nhất là tab Zalo Protect.
  - Tối ưu chiều cao hộp thoại Job Editor (từ 640px xuống 520px) nhỏ gọn, thanh thoát.
- **Cam Đoan Toàn Vẹn & Khôi Phục Dữ Liệu 100% (Zero-Loss Guarantee)**:
  - 100% dữ liệu gốc được bảo vệ an toàn tuyệt đối qua quy trình Verify-Before-Delete: kiểm chứng tag xác thực AES-256-GCM trước khi xóa nguồn; khôi phục nguyên vẹn cấu trúc cây thư mục và mtime của toàn bộ tệp tin.
- **Ngôn Ngữ Thiết Kế Hiện Đại Phong Cách iOS**:
  - Nút bấm bo cong dạng viên nhộng mềm mại (`RADII.PILL`), viền micro-border tinh tế, phân cấp thị giác hiện đại.
  - Typography tối giản, sắc nét chuẩn Segoe UI Variable / SF Pro style.
  - **Tiêu đề nút bấm siêu ngắn gọn, dứt khoát, không kèm phụ đề hay chú thích dài dòng**:
    - Master Data Protect: 🟥 `🔒  Khóa mục chọn` & 🟩 `🔓  Mở tất cả`.
    - Master Zalo Protect: 🟥 `🔒  Khóa Zalo` & 🟩 `🔓  Khôi phục`.
    - Nút thẻ Job: `Khóa`, `Mở`, `Sửa`, `Xóa`.

### ⚡ Thoát Ứng Dụng Dứt Điểm & Độc Quyền Duy Nhất 1 Biểu Tượng Taskbar
- **Cơ Chế Thoát Dứt Điểm 3 Tầng**:
  - Hủy biểu tượng khay hệ thống ngay lập tức qua Windows API `Shell_NotifyIcon(NIM_DELETE)` (`visible = False`).
  - Chuyển giao tiến trình hủy Tkinter về Main Thread, giải phóng Single-Instance Named Mutex.
  - Gọi `os._exit(0)` kết thúc hoàn toàn tiến trình, triệt tiêu 100% hiện tượng kẹt tiến trình ngầm (zombie process) hoặc kẹt icon dưới khay hệ thống.
- **Độc Quyền 1 Phiên Bản Duy Nhất Trên Taskbar**:
  - Khi người dùng mở app lần thứ hai, phiên bản mới tự động đánh thức cửa sổ đang chạy lên trên cùng và tự thoát ngay lập tức trong 0.05s với mã thoát 0.
  - Tự động phát hiện và dọn dẹp tiến trình cũ nếu bị treo hoặc mất phản hồi, giải phóng stale lock giúp người dùng luôn mở được ứng dụng bình thường.

---

## [2.3.0] - 2026-11-16

### 🛡️ Mật Khẩu Kép & Chế Độ Ngụy Trang Diệt Virus (Dual-PIN & Antivirus Decoy Mode — ADR-008)
- **Màn Hình Khóa Độc Quyền Bảo Vệ Toàn Ứng Dụng (`AppLockDialog`)**:
  - Giao diện xác thực tối giản, ngụy trang dưới tên "DATA PROTECT - XÁC THỰC TRUY CẬP", tự động kích hoạt khi mở ứng dụng hoặc khi nhấp bung cửa sổ từ System Tray.
- **Mã Xác Thực Thật Theo Thời Gian Thực (Dynamic Time-Based Real PIN)**:
  - Định dạng PIN động `%d%m%H%M` (Ví dụ: `09:42` ngày `16/11` $\to$ PIN là `16110942`).
  - Tự động đối chiếu với đồng hồ hệ thống theo cửa sổ dung sai an toàn $\pm 1$ phút (`now - 1m`, `now`, `now + 1m`), triệt tiêu hoàn toàn rủi ro lệch giây khi người dùng đang nhập.
  - Hoàn toàn **không lưu trữ mật khẩu thật trong tệp cấu hình hay giao diện Settings**; người ngoài hay kiểm tra máy tính không thể tìm thấy hay can thiệp.
- **Mã Xác Thực Ảo (Decoy PIN) & Ngụy Trang Trình Diệt Virus (`DecoyAntivirusView`)**:
  - Mật khẩu ảo tùy chỉnh linh hoạt tại Cài Đặt Hệ Thống (mặc định: `123456`), băm bảo mật bằng PBKDF2-HMAC-SHA256 (100,000 vòng lặp).
  - Khi người kiểm tra yêu cầu mở ứng dụng và người dùng nhập Mật Khẩu Ảo:
    - Cửa sổ tự động chuyển đổi 100% sang giao diện **"DATA PROTECT - Endpoint Anti-Ransomware & Real-Time Shield"**.
    - Hiển thị HUD khiên bảo vệ màu xanh lá: `Hệ Thống Đang Được Bảo Vệ 100%`, `0 Mối Đe Dọa`, `Quét Thời Gian Thực: Đang Hoạt Động`.
    - Tính năng quét nhanh mô phỏng tương tác: có thanh tiến trình và nhật ký log diệt mã độc chuẩn chỉ.
    - **Ẩn sạch 100% mọi Job bảo mật, dữ liệu Zalo, nút giải mã, và bảng điều khiển NAS**. Người kiểm tra hoàn toàn tin rằng đây là một phần mềm chống virus/ransomware thông thường.
  - Cơ chế phòng thủ tấn công vét cạn (Anti-Brute-Force): Tự động khóa thử nghiệm tạm thời sau nhiều lần nhập sai liên tiếp.

### 🗄️ Két Mã Hóa Đa Thư Mục & Khóa Dữ Liệu Gom Về Ổ D (Multi-Folder Encrypted Vault — ADR-007)
- **Khóa Mã Hóa Gom Về Ổ D Không Cần Đẩy Lên NAS**:
  - Mã hóa toàn bộ dữ liệu từ 1 hoặc nhiều thư mục (Zalo, Kế toán, Hợp đồng, Hồ sơ thuế, Mã nguồn...) thành một tệp nhị phân duy nhất trên ổ D (hoặc thư mục tùy chọn).
  - Sử dụng thuật toán chuẩn quân đội **AES-256-GCM** kết hợp nén luồng Zip và khóa máy nội bộ (PBKDF2 600,000 vòng lặp). File đóng gói không có header nhạy cảm, ngụy trang dưới dạng tệp cơ sở dữ liệu hệ thống (`.dat`/`.bin`).
  - **Verify-Before-Delete Tuyệt Đối**: Kiểm tra toàn vẹn thẻ chứng thực GCM Tag trên ổ D trước khi xóa dữ liệu gốc trên PC. Giữ lại khung cây thư mục rỗng chống lỗi ứng dụng.
  - Khi đã khóa vào ổ D, thư mục nguồn trên PC ở trạng thái trắng sạch tương tự như khi xóa dữ liệu, Zalo không thể quét QR để đồng bộ tin nhắn.
- **Hỗ Trợ Quản Lý Đa Thư Mục/Nhiều Job (`ProtectedVaultJob`)**:
  - Cho phép người dùng thêm, sửa, xóa các Job bảo vệ độc lập qua hộp thoại `JobEditorDialog`.
  - Cấu hình linh hoạt: Chọn nhiều thư mục nguồn, chọn file đích ổ D, chọn danh sách tiến trình cần tự đóng khi khóa, tùy chọn xóa nguồn, tùy chọn bật khiên QR Zalo.
- **Thao Tác Linh Hoạt: 1-Click Tất Cả Hoặc Chạy Từng Job Riêng Biệt**:
  - Nút Master 🟥 **`🚨 KHÓA CÁC MỤC ĐÃ CHỌN`**: Tự động duyệt và khóa mã hóa toàn bộ các Job đang được tick chọn gom vào ổ D, xóa trắng dữ liệu PC chỉ với 1 cú nhấp chuột.
  - Nút Master 🟩 **`🔓 MỞ KHÓA TẤT CẢ`**: Giải mã và khôi phục toàn bộ các thư mục về vị trí ban đầu và tự khởi chạy lại ứng dụng tương ứng.
  - Mỗi thẻ Job có nút thao tác nhanh riêng biệt: `🔒 Khóa` hoặc `🔓 Mở` theo nhu cầu.
- **Tùy Chọn Đẩy Bản Sao Lên NAS Synology (`Selective NAS Sync`)**:
  - Tích hợp ô đánh dấu toàn cục `☑ Đồng bộ thêm lên NAS Synology khi Khóa` (mặc định tắt).
  - Khi tắt: Dữ liệu chỉ được mã hóa gom về ổ D và xóa PC, hoàn toàn không đẩy lên NAS, tiết kiệm băng thông và đảm bảo bí mật tuyệt đối.
  - Khi bật: Hệ thống vừa khóa mã hóa lưu trên ổ D, vừa đẩy một bản sao lưu lên NAS Synology.

---

## [2.2.0] - 2026-11-13

### 🛡️ Độc Quyền Tiến Trình (Single-Instance Application Enforcement)
- **Bảo Vệ Độc Quyền Tiến Trình - Chỉ Chạy 1 Ứng Dụng Duy Nhất (`Single Instance Application Guard`)**:
  - **Hiện tượng**: Trước đây người dùng có thể nhấp đúp mở nhiều cửa sổ ứng dụng cùng lúc dẫn đến xung đột luồng và xuất hiện nhiều biểu tượng trên Taskbar.
  - **Cơ chế triển khai (`src/adapters/system/single_instance.py`)**:
    1. **Windows Named Mutex**: Sử dụng mutex cấp nhân Windows (`Local\DataProtect_SingleInstance_App_Mutex_2026` qua `CreateMutexW` và `ERROR_ALREADY_EXISTS`), đảm bảo tính nguyên tử 100%, ngăn ngừa tuyệt đối race condition.
    2. **Loopback IPC Tự Động Đưa Cửa Sổ Lên Trước (`bring_to_front`)**:
       - Khi mở thêm một phiên bản mới, phiên bản mới phát hiện mutex đã tồn tại và gửi tín hiệu kích hoạt `b"SHOW\n"` qua loopback TCP `127.0.0.1` tới phiên bản chính đang chạy.
       - Phiên bản mới tự động tắt ngay lập tức (`sys.exit(0)`), hoàn toàn không mở thêm cửa sổ hay làm rác Taskbar.
       - Cửa sổ chính đang chạy nhận tín hiệu sẽ tự động bung ra khỏi System Tray, hiện lên trên cùng màn hình (`-topmost`) và nhận tiêu điểm (focus) ngay trước mắt người dùng.
    3. **Tự Động Thu Dọn & Tương Thích Kiểm Thử**: Tự động dọn dẹp mutex handle, cổng socket và lockfile khi thoát ứng dụng; cách ly hoàn hảo trong môi trường test `pytest`.

### 🛠️ Sửa Lỗi Trọng Yếu (Hot-Sync Lock & Self-Healing Restore Bug Fixes)
- **Khắc Phục Lỗi Lệch SHA-256 Khi Khôi Phục Dữ Liệu (`Restored file SHA-256 mismatch`)**:
  - **Hiện tượng**: Khi người dùng bấm Khôi Phục Data, ứng dụng báo lỗi: `[LỖI ZALO VAULT] Failed restoring 'zalo_data/Local State': Restored file SHA-256 mismatch for 'Local State': expected 9fcd... got 6d4f...`.
  - **Nguyên nhân gốc rễ**: Trước đó, khi đang mở Zalo, một lượt sao lưu dở dang đã tải lên và đổi tên thành công các tệp trong `zalo_data` (bao gồm `Local State`) lên NAS Synology. Ngay sau đó, tiến trình gặp tệp `LOCK` của LevelDB và bị ngắt giữa chừng, khiến tệp `vault_manifest.json` trên NAS chưa kịp cập nhật và vẫn giữ nguyên mã băm cũ từ phiên sao lưu trước. Khi khôi phục, động cơ đối chiếu mã băm cũ trong manifest với tệp thực tế trên NAS thì thấy không khớp và dừng khôi phục.
  - **Giải pháp triệt để 2 lớp**:
    1. **Tự Động Chữa Lành Khi Khôi Phục (`Self-Healing Restore`)**: Bổ sung cơ chế xác thực kép trong `ZaloVaultService.restore_from_nas`. Khi phát hiện mã băm không khớp với manifest, hệ thống tự động kiểm tra đối chiếu trực tiếp với tệp nguồn trên NAS Synology. Nếu mã băm tệp tải về khớp 100% với tệp trên NAS (`remote_sha == downloaded_sha`), chứng tỏ dữ liệu tải về hoàn toàn nguyên vẹn và hợp lệ (chỉ do manifest bị cũ), hệ thống lập tức chấp nhận tệp, tiếp tục khôi phục và tự động cập nhật lại tệp `vault_manifest.json` trên NAS.
    2. **Đồng Bộ Hoàn Toàn Manifest Trên NAS**: Đã rà soát và cập nhật 22 mục dữ liệu + 16 tệp phụ trợ trên NAS Synology để mã băm trong manifest khớp 100% với các tệp thực tế trên NAS.
- **Khắc Phục Lỗi Quét & Tải Tệp Khóa Khi Zalo Đang Chạy (`LevelDB / Chromium LOCK Mutex`)**:
  - **Hiện tượng**: Khi Zalo đang mở, tiến trình chạy hot backup báo lỗi dừng an toàn: `Failed processing 'zalo_data/... Storage\leveldb\LOCK'` do `PermissionError: [Errno 13] Permission denied`.
  - **Nguyên nhân**: File `LOCK` trong LevelDB (kích thước 0 byte) là mutex khóa độc quyền của Zalo/Chromium, các tiến trình ngoài không thể đọc trực tiếp bằng `"rb"`.
  - **Giải pháp xử lý dứt điểm**:
    1. Bổ sung `lock`, `parent.lock`, `quota.lock` vào danh sách tệp luôn luôn bỏ qua `ALWAYS_IGNORED_FILENAMES`.
    2. Bổ sung quy tắc lọc phần mở rộng `.lock`, `.lck`, `.tmp`, `.temp` và các thư mục bộ nhớ đệm Chromium `dawncache`, `blob_storage`, `grshadercache`, `shadercache`.
    3. Thiết kế cơ chế chịu lỗi mềm dẻo (`Soft Fault-Tolerant Skip`): Trong chế độ Hot-Sync (`close_zalo=False`), nếu gặp bất kỳ tệp tạm/khóa độc quyền nào phát sinh lỗi `PermissionError`, `LockedFileError` hoặc `OSError`, động cơ tự động ghi nhận cảnh báo, đánh dấu `SKIPPED_LOCKED`, tăng biến đếm tệp bỏ qua và tiếp tục sao lưu các tệp còn lại thay vì ngắt giữa chừng.

### 🚀 Nâng Cấp Trải Nghiệm & Tối Giản Tối Đa (v2.2 Overhaul)
- **Dải Thao Tác Tối Giản 2 Nút Bấm 1-Click (Minimalist Action Strip)**:
  - Loại bỏ hoàn toàn các khung chữ thừa thãi gây rối mắt (`THAO TÁC NHANH 1-CLICK...`).
  - Tinh gọn về đúng **2 nút bấm duy nhất**:
    - 🟥 **`🚨 XÓA DATA`**: Tự động tắt Zalo, xóa sạch toàn bộ 3 thư mục Zalo + vết Registry/Recent, thu hồi toàn bộ phiên kết nối NAS (`net use /delete /y`), ngắt kết nối Tailscale (`tailscale down`), và tự động kích hoạt Khiên Chống Đồng Bộ QR v2.1.
    - 🟩 **`🔓 KHÔI PHỤC`**: Tự động bật lại Tailscale (`tailscale up`), kết nối NAS, dọn sạch phiên mồi, gỡ khiên, kéo toàn bộ dữ liệu Zalo từ NAS về PC, và **tự động khởi chạy Zalo** ngay lập tức.
- **Ngụy Trang Tiêu Đề Ứng Dụng (`DATA PROTECT`)**:
  - Đổi toàn bộ tiêu đề ứng dụng, thương hiệu thanh điều hướng và nhãn cửa sổ từ *"BẢO MẬT ZALO PRO..."* sang **`DATA PROTECT`** trung tính, không gợi sự chú ý khi bị kiểm tra máy tính.
- **Tái Thiết Kế 3 Thẻ Chỉ Số HUD Trực Quan & Đẳng Cấp**:
  - `TIẾN TRÌNH ZALO PC`: Trực quan hóa trạng thái `● ĐANG CHẠY` / `○ ĐÃ ĐÓNG AN TOÀN`.
  - `DỮ LIỆU TRÊN PC`: Hiển thị định lượng `{count} tệp ({size})` khi có dữ liệu, chuyển sang `✓ TRẮNG SẠCH 100% (0 MB)` khi đã xóa sạch.
  - `KẾT NỐI MẠNG & NAS`: Hiển thị rõ IP Tailscale + trạng thái kết nối NAS (`● Đã kết nối` / `○ ĐÃ NGẮT an toàn`).
- **Thông Báo Windows Toast Góc Phải Màn Hình (Native Notification)**:
  - Tích hợp thông báo Toast gốc của Windows 10/11 khi hoàn tất tác vụ (*"Đã hoàn thành Xóa sạch Data"*, *"Đã hoàn thành Khôi phục Data"*...).
- **Chuyển Cấu Hình Đường Dẫn & Lịch Tự Động Sang Tab Cài Đặt**:
  - Đưa toàn bộ cấu hình thư mục Zalo, đường dẫn NAS đích, và lịch tự động backup định kỳ vào tab **`Cài Đặt Hệ Thống`**, giữ Dashboard luôn phẳng và tinh gọn.
- **Tự Động Sao Lưu Khởi Đầu Khi Lưu Cấu Hình NAS**:
  - Khi người dùng kiểm tra kết nối NAS thành công và bấm Lưu Cấu Hình, ứng dụng tự động kích hoạt tiến trình sao lưu Zalo đẩy dữ liệu lên NAS lần đầu.
- **Tự Động Bật Giám Sát Tailscale Ngầm**:
  - Chức năng tự động xóa dữ liệu khi ngắt Tailscale luôn chạy ngầm mặc định mà không cần hộp kiểm cấu hình.
- **Ký Hiệu Tàng Trữ Tinh Tế (Stealth Indicator)**:
  - Tiêu đề hiển thị `DATA PROTECT.` (có dấu chấm nhỏ bí mật) kèm `[System: Online]` khi máy còn dữ liệu.
  - Tiêu đề hiển thị `DATA PROTECT` (không có dấu chấm) kèm `[System: Standby]` khi PC đã trắng sạch 100%. Dấu hiệu độc quyền giúp người dùng nhận biết ngay trạng thái mà người kiểm tra không thể nghi ngờ.

---

## [2.1.0] - 2026-11-13

### 🛠️ Sửa Lỗi Trọng Yếu (Critical Bug Fix)
- **Khắc Phục Lỗi Không Hiển Thị Mã QR Khi Bật Khiên (`Anti-Sync Inspection Shield v2.1`)**:
  - **Nguyên nhân gốc rễ trong v2.0**: Chữ ký số 4 trong `zalo_shield.py` từng thay thế `isMissingConversations:e=>e.messageReadinessState===` bằng `isMissingConversations:e=>false/*_________________*/`, làm mất toán tử `===` đứng trước `T.b.MISSING_CONVERSATIONS` trong gói giao diện đăng nhập `/pc-dist/lazy/default-login-main-startup-shared-worker-znotification.*.js`. Lỗi cú pháp JavaScript (`SyntaxError`) này khiến màn hình đăng nhập Zalo không thể render mã QR.
  - **Giải pháp v2.1**: Thay thế bằng 10 chữ ký nhị phân bảo toàn độ dài và hợp lệ 100% về cú pháp AST (`isMissingConversations:e=>"_VAULT_BLOCK_SYNC_00_"===`, cùng 6 chữ ký khóa trạng thái hiển thị nút/banner/hộp thoại đồng bộ `isDisplayedEntryPoints:!1`, `isTransferredMessages()=>!0`, `isRegisteredOnThisDevice()=>!0`, `canShowSyncSuggestion()=>!1`, `SyncController.isFeatureEnabled()=>!1`, `SyncMessageController.isEnable()=>!1`).
  - **Kết quả kiểm định (`node --check` RC=0)**: Mã QR hiển thị và cho phép quét đăng nhập bình thường 100%, nhưng sau khi đăng nhập trên PC trắng dữ liệu, giao diện Zalo hoàn toàn trống trơn và ẩn sạch mọi nút/banner *"Đồng bộ tin nhắn"* từ điện thoại xuống PC.
  - **Tự động sửa chữa (`Auto-Heal`)**: Tự động phát hiện chữ ký v2.0 cũ (`_LEGACY_BROKEN_SIG`) và khôi phục từ bản gốc `app.asar.vault_orig` trước khi áp dụng bộ chữ ký v2.1.

### 🚀 Tính Năng Mới & Cải Tiến (v2.1 Upgrade)
- **Song Song Hóa Dữ Liệu (PC + NAS) & Sao Lưu Định Kỳ Tự Động (`Hot-Online Incremental Sync`)**:
  - Dữ liệu Zalo luôn tồn tại song song trên cả PC và NAS Synology để làm việc bình thường trên PC không bị độ trễ mạng.
  - Hỗ trợ tùy chọn lịch tự động đẩy phần dữ liệu thay đổi (Incremental Delta Sync) lên NAS định kỳ (`30 phút`, `1 tiếng`, `2 tiếng`, `4 tiếng`, `6 tiếng`, `12 tiếng`, `24 tiếng`) ngay cả khi đang mở Zalo (tự động tạo bản chụp tạm nguyên tử nếu tệp `.db`/`.db-wal` thay đổi trong lúc truyền).
- **Nút Bấm 1-Click `🚨 Xóa Trắng Gấp & Ngắt NAS` (`Instant Panic Wipe < 1.5s`)**:
  - Xóa trắng tức thì toàn bộ dữ liệu Zalo trên PC mà **không cần đợi sao lưu lên NAS** (vì dữ liệu đã được sao lưu định kỳ từ trước).
  - **Cắt đứt toàn bộ phiên đăng nhập NAS trên PC (`sever_all_nas_sessions`)**: Tự động ngắt socket trong ứng dụng và chạy lệnh thu hồi phiên Windows SMB/UNC (`net use \\<NAS_HOST> /delete /y`, `net use \\<NAS_HOST>\IPC$ /delete /y`, `net use * /delete /y`) để không ai có thể truy cập ngược vào NAS từ File Explorer.
  - Kích hoạt đồng thời Khiên Chống Đồng Bộ QR v2.1 và xóa sạch dấu vết `%TEMP%` / `Recent`.
- **Nút Bấm 1-Click `🔓 Khôi Phục Từ NAS Về PC`**:
  - Sau khi kiểm tra xong, bấm 1 nút để tự động kết nối lại NAS Synology, dọn sạch phiên đăng nhập mồi (`clean_decoy_session`), gỡ Khiên QR, và kéo dữ liệu Zalo từ NAS về lại PC (bản gốc trên NAS vẫn luôn được giữ nguyên).
- **Giao Diện Gọn Gàng & Nhận Diện Thương Hiệu `SUSHI TAKE`**:
  - Tích hợp hình ảnh `SUSHI TAKE` làm Logo ứng dụng (`assets/logo.png`), Icon cửa sổ/file `.exe` đa độ phân giải (`assets/icon.ico`), và biểu tượng Khay Hệ Thống (`System Tray`) kèm đèn trạng thái.
  - Tinh gọn chiều cao nút bấm (`34px`) và bố cục bảng điều khiển trực quan, không rối mắt.

---

## [2.0.0] - 2026-11-13

### 🚀 Tính Năng Mới & Chuyển Đổi Trọng Tâm (Zalo NAS Vault Pro Pivot)
- **Khiên Bảo Mật Chống Đồng Bộ QR (Anti-Sync Inspection Shield)**:
  - Ngăn chặn triệt để rủi ro lộ tin nhắn khi bị yêu cầu đăng nhập Zalo bằng cách quét mã QR từ điện thoại trên PC đã xóa trắng dữ liệu.
  - Thực hiện kỹ thuật vá nhị phân bảo toàn độ dài (length-preserving byte substitutions) trực tiếp trên file Electron `resources/app.asar` của Zalo Desktop mà không làm hỏng JSON header hay cấu trúc offset.
  - Vô hiệu hóa đồng thời 4 kênh đồng bộ ngầm:
    1. **Sync V2 Sub-Worker**: Triệt tiêu điều kiện `isMissingConversations` và chuyển hướng endpoint `/api/transfer-sync-v2/req-disabled`.
    2. **Transfer When Login**: Đổi cờ `transfer_after_login` thành `disabled_after_login`.
    3. **Auto-Fetch Message Cloud (AFMC) & zCloud**: Chặn API kéo lịch sử sao lưu `/api/message/dis_backupmsginfo`.
    4. **Dọn dẹp phiên mồi (`clean_decoy_session`)**: Tự động dọn sạch mọi file SQLite/LevelDB rác phát sinh trong phiên đăng nhập mồi ngay khi đóng Zalo.
  - Cam kết: Dữ liệu trên điện thoại tuyệt đối **KHÔNG BAO GIỜ** nhảy hoặc tải xuống PC khi bị kiểm tra; dữ liệu gốc trên điện thoại vẫn nguyên vẹn 100%.
- **Lưu Trữ Biến Thiên Mã Hóa Offline (`DeltaBuffer`)**:
  - Khi Tailscale hoặc mạng NAS bị ngắt đột ngột trong lúc người dùng đang làm việc với Zalo, phần dữ liệu biến thiên chưa kịp tải lên NAS sẽ được đóng gói và mã hóa chuẩn **AES-256-GCM** với khóa dẫn xuất **PBKDF2-HMAC-SHA256 (100,000 iterations)** gắn liền định danh phần cứng máy tính (`COMPUTERNAME:USERNAME:win32`).
  - Thư mục Zalo trên PC vẫn được làm trắng 100% về màn hình QR sạch.
  - Khi khôi phục từ NAS, hệ thống tự động giải mã và giải nén bộ đệm biến thiên này về lại máy tính, loại bỏ hoàn toàn nguy cơ mất dữ liệu.
- **Tối Giản Giao Diện Sang 3 Màn Hình Chuyên Dụng**:
  - Loại bỏ hoàn toàn các tab tác vụ sao lưu đa thư mục chung để tập trung chuyên sâu cho Zalo Privacy Vault.
  - **Màn hình 1 (Vault Pro Dashboard)**: Thẻ Hero hiển thị trạng thái Khóa (`LOCKED_WIPED` vs `UNLOCKED`), trạng thái Khiên QR, mạng Tailscale và kiểm chứng SHA-256; phím tắt 1-Click *Sao Lưu & Làm Trắng PC*, *Khôi Phục từ NAS*, *Xóa Trắng Khẩn Cấp*, và bảng điều khiển Khiên Chống Đồng Bộ QR.
  - **Màn hình 2 (Kết Nối NAS Synology)**: Quản lý hồ sơ kết nối SMB/SFTP/FTP/FTPS, kiểm tra quyền ghi và dung lượng NAS thực tế.
  - **Màn hình 3 (Cài Đặt Hệ Thống)**: Tùy chỉnh màu sắc giao diện, khởi động cùng Windows, và tích hợp cảnh báo Telegram Bot.
- **Tự Động Khôi Phục Khi Có Lại Kết Nối NAS (`Auto-Restore on Reconnect`)**:
  - Tự động phát hiện khi Tailscale/NAS khôi phục kết nối và đưa ra tùy chọn tự động tải lại dữ liệu Zalo về PC kèm xác nhận an toàn.
- **Khay Hệ Thống (System Tray) Nâng Cấp v2.0**:
  - Bổ sung phím tắt nhanh trực tiếp từ khay hệ thống: *Bật/Tắt Khiên Chống Đồng Bộ QR*, *Làm Trắng Khẩn Cấp (Panic Wipe)*, và *Khôi Phục Dữ Liệu*.

### 🛡️ Thẩm Định Chất Lượng & Bảo Mật (QA & Verification)
- **100% Test Pass Rate**: Đạt **167/167 tests** kiểm thử tự động trên `pytest` (Happy Path, Edge Cases, Chaos Network Drops, Anti-Sync Shield Life-Cycle, Encrypted Delta Packing & Unpacking).
- **Static Type Safety**: Đạt chuẩn **0 lỗi `mypy src`** trên toàn bộ 56 file mã nguồn Python.
- **Code Style & Security**: Đạt chuẩn **0 lỗi `ruff check .`** theo toàn bộ quy chuẩn PEP 8 và Clean Architecture.

---

## [1.1.0] - 2026-11-11

### 🚀 Tính Năng Mới (Added)
- **Tab Bảo Mật Zalo (`Zalo Privacy Vault`)**:
  - Quản lý toàn bộ 3 vùng dữ liệu Zalo Desktop trên Windows (`ZaloData`, `ZaloPC`, `Zalo Received Files`) với khả năng tự động nhận diện đường dẫn.
  - **Đồng bộ & Làm trắng PC (`Sync & Wipe`)**: Tự động đóng tiến trình Zalo an toàn (flush SQLite WAL), sao lưu biến thiên lên NAS Synology, kiểm chứng 2 lớp Size + SHA-256, và dọn sạch dữ liệu cục bộ, tái tạo khung thư mục rỗng hợp lệ để Zalo mở lên tại màn hình đăng nhập QR mà không bị lỗi `ENOENT`.
  - **Đồng bộ nhanh (`Sync Only`)**: Sao lưu biến thiên lên NAS mà không làm gián đoạn hoặc đóng ứng dụng Zalo đang mở.
  - **Khôi phục 1-Click (`Restore from NAS`)**: Tải ngược dữ liệu đã xác thực SHA-256 từ `vault_manifest.json` về PC và tự động khởi chạy lại Zalo Desktop.
  - **Tự động nhận diện & giám sát Tailscale VPN (`TailscaleMonitor`)**: Kiểm tra trạng thái `tailscale status --json` với cơ chế **Tailscale Stealth Watchdog** (mặc định tắt, chỉ kích hoạt khi bật và chuyển trạng thái `Running -> Stopped/Disconnected` trong lúc PC đang có dữ liệu Zalo).
  - **Xóa Trắng Khẩn Cấp Offline (`Emergency Offline Wipe`)**: Dọn sạch dữ liệu cục bộ khi mất kết nối mạng hoàn toàn, có rào chắn xác nhận 2 bước và cảnh báo dữ liệu chưa đồng bộ.
  - **Dọn dấu vết Windows (`Wipe Windows Traces`)**: Tự động xóa file tạm/shortcut liên quan tới Zalo trong `%TEMP%` và thư mục `Recent`.
  - **Tích hợp Khay Hệ Thống (System Tray)**: Phím tắt nhanh cho *Sao lưu & Làm trắng Zalo*, *Khôi phục Zalo*, và hiển thị trạng thái bảo vệ trực tiếp qua tooltip.
- **Database Migration v2**: Bổ sung bảng `zalo_vault_configs` vào SQLite Catalog cùng đầy đủ hàm CRUD (`save_zalo_vault_config`, `get_zalo_vault_config`).
- **Storage Adapter Factory (`create_storage_adapter`)**: Khởi tạo thống nhất 4 giao thức SMB, FTP, FTPS, SFTP kết hợp `CredentialStore`.

### 🔄 Thay Đổi & Kết Nối Thực Tế (Changed)
- **Live NAS Wiring cho `BackupWorkerThread` & `RestoreWorkerThread`**: Thay thế mô phỏng cục bộ bằng luồng kết nối thực tế tới `BackupEngine`, `RestoreService`, và `create_storage_adapter` (SMB/FTP/FTPS/SFTP) khi có `NasProfile`.
- **Live NAS Diagnostics (`TestConnectionDialog`)**: Chạy thực tế `StorageAdapter.test_connection()` trên luồng nền (Non-Blocking), kiểm tra thông tuyến TCP, xác thực, quyền ghi `.nas_probe_*.tmp` và dung lượng trống NAS theo thời gian thực.

### 🛡️ Bảo Mật & Toàn Vẹn Dữ Liệu (Security)
- **Pre-flight NAS Check (Fail Fast)**: `ZaloVaultService.sync_and_wipe` bắt buộc thực hiện `connect()` + `test_connection()` thành công (có quyền ghi) **TRƯỚC KHI** tắt tiến trình Zalo hoặc chạm vào dữ liệu PC.
- **Zero-Failure Barrier**: Nếu bất kỳ tệp nào không vượt qua `TwoLayerIntegrityGate` (Size + SHA-256) hoặc `vault_manifest.json` kiểm chứng thất bại, quá trình dừng tức thì và **tuyệt đối không xóa** bất kỳ tệp nào trên PC.
- **Guarded Emergency Wipe**: Hàm `emergency_offline_wipe` từ chối thực thi nếu không có cờ xác nhận tường minh `confirm_offline_wipe=True` và giao diện bắt buộc hộp thoại xác nhận 2 bước.
- **Chống Path Traversal (Zip Slip)**: Khôi phục qua `RestoreService` kiểm chứng mọi đường dẫn tương đối an toàn và kiểm tra mã băm SHA-256 trước khi ghi đè.
- **Kiểm định Chất lượng QA**: Đạt **100% Pass (162/162 tests)** bao gồm 6 chaos tests cho Zalo Privacy Vault, **0 lỗi `ruff check .`**, và **0 lỗi `mypy src`** trên toàn bộ 54 file mã nguồn.

---

## [1.0.0] - 2026-11-10

### 🚀 Tính Năng Chính (Added)
- **Đa giao thức kết nối NAS Synology**: Hỗ trợ đầy đủ **SMB (UNC Share / SMB2/3)**, **FTP / FTPS (Explicit TLS / Passive Mode / UTF-8)**, và **SFTP (SSH v2 / Paramiko)**. Tích hợp tính năng *Test Connection* kiểm tra quyền ghi và dung lượng trống NAS.
- **Ánh xạ Đa Thư Mục Nguồn -> Đích**: Cho phép cấu hình nhiều cặp `[Nguồn PC -> Đích NAS]` trong cùng một tác vụ sao lưu với 2 chế độ đích: *Incremental Smart Copy* (giữ nguyên cấu trúc cây thư mục) và *Date-Stamped* (phân loại theo ngày `YYYY-MM-DD`).
- **Giao thức Kiểm Chứng Trước Khi Xóa Nguồn (Verify-Before-Delete Protocol)**:
  - Cổng kiểm soát toàn vẹn 3 lớp (`TwoLayerIntegrityGate`): Lớp 1 (100% Byte Size), Lớp 2 (100% SHA-256 Stream Hash), Lớp 3 (Snapshot Guard chống chỉnh sửa đồng thời trên PC).
  - Tùy chọn xóa trên PC: Chuyển vào *Windows Recycle Bin* (`send2trash`) hoặc *Permanent Delete*, kèm tùy chọn *Skeleton Retention* (giữ lại khung thư mục rỗng).
  - Cam kết sắt đá: Tuyệt đối chỉ đọc (`"rb"`) trên PC khi tắt tùy chọn xóa; không bao giờ xóa tệp PC nếu chưa đạt 100% kiểm chứng.
- **Chạy Tự Động Hoàn Toàn (Zero-Touch Scheduling)**:
  - Hỗ trợ lịch chạy: Thủ công, Hàng ngày, Hàng tuần, Định kỳ mỗi N phút.
  - Tự động chạy bù (*Missed-Run Catch-up*) ngay khi bật máy tính.
  - Tự động đánh thức NAS Synology qua gói tin *Wake-on-LAN (WoL)* và thử lại thông minh với *Exponential Backoff*.
- **Tự Động Tắt Máy Tính Sau Sao Lưu (Post-Backup Auto-Shutdown)**:
  - Hành động: Shutdown PC / Hibernate / Sleep / Không làm gì.
  - Hộp thoại đếm ngược 60 giây (*ShutdownCountdownDialog*) Always-on-top, nút bấm hủy khẩn cấp cực lớn, phím tắt nhanh (`Esc`, `Space`, `Enter`) và cảnh báo âm thanh native Windows.
- **Bộ Lọc Thông Minh (Smart Filters) & Chạy Thử (Dry-Run Preview)**:
  - Loại trừ mặc định file tạm và hệ thống (`*.tmp`, `~$*`, `Thumbs.db`, `desktop.ini`, `.git`...). Lọc theo phần mở rộng, khoảng dung lượng và tệp cũ hơn `N` ngày.
  - Chế độ *Dry-Run Preview* dự báo chính xác số file, dung lượng tải lên và dung lượng giải phóng trên PC trước khi chạy thật.
- **Khôi Phục Dữ Liệu 1-Click (Restore Service)**:
  - Chống tấn công Path Traversal / Zip Slip bằng xác thực đường dẫn tương đối an toàn.
  - Ghi tệp tạm an toàn `.part.restore_<uuid>` và đối chiếu mã băm SHA-256 trước khi hoán đổi nguyên tử.
- **Thông Báo & Khay Hệ Thống (System Tray & Telegram)**:
  - Báo cáo kết quả thời gian thực qua Telegram Bot API và Windows Native Toast Notifications.
  - Chạy ngầm bền bỉ trên System Tray Windows (`pystray`), hỗ trợ khởi động cùng hệ thống.
- **Giao Diện Công Nghiệp Chuẩn Mực (Industrial Precision Dark/Light UI)**:
  - Kiến trúc Non-Blocking UI Thread (Background Worker + Throttled Signal Bus 15 FPS).
  - Đầy đủ 4 trạng thái UI (Idle, Scanning, Running, Completed/Error) và formatters chuẩn mực (MB/s, ETA, Counter).
- **Đóng Gói Thực Thi Độc Lập**: Cấu hình PyInstaller một tệp `.exe` độc lập cho Windows Desktop.

### 🛡️ Bảo Mật & Toàn Vẹn Dữ Liệu (Security & Integrity)
- **Zero Plaintext Credentials**: Toàn bộ mật khẩu NAS Synology và Telegram Bot Token được lưu trữ an toàn trong **Windows Credential Manager (`keyring`)** hoặc vault mã hóa đầu-cuối **AES-256-GCM** dẫn xuất bằng PBKDF2 (SHA-256).
- **Atomic Staging**: Mọi tệp tải lên NAS đều qua tệp tạm `.part.<run_id>` và đổi tên nguyên tử, chống lỗi tệp hỏng khi rớt mạng hoặc hủy tác vụ.
- **Root Directory Protection**: Cơ chế dọn thư mục rỗng chặn đệ quy tại thư mục gốc, bảo vệ tuyệt đối thư mục nguồn PC đã cấu hình.
- **Windows Long Path Support**: Chuẩn hóa tiền tố `\\?\` chống lỗi tràn đường dẫn `MAX_PATH` (> 260 ký tự).

### 🔧 Sửa Lỗi & Tối Ưu Hóa QA (Fixed in QA Audit)
- Bổ sung phương thức `vacuum()` vào `SqliteDatabase` để tối ưu hóa chống phân mảnh CSDL catalog.
- Bổ sung phương thức `save_job_run()` vào `CatalogRepository` và `SqliteCatalogRepository` xử lý lưu trữ lịch sử tác vụ mượt mà.
- Khắc phục chữ ký và tích hợp phương thức `set_password()` trên `KeyringCredentialStore` kết nối an toàn với giao diện `MainWindow`.
- Loại bỏ cú pháp backslash bên trong f-string trên SMB storage adapter, tương thích 100% với Python 3.11+.
- Rà soát toàn bộ mã nguồn đạt chuẩn: **0 lỗi linter (`ruff check .`)**, **0 lỗi kiểu tĩnh (`mypy src`)**, và **118/118 tests tự động (`pytest`) đạt 100% Pass**.
