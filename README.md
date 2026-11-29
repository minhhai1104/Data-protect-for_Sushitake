# DATA PROTECT v3.0.0 (`Backup-data-to-NAS`)

**Multi-Folder Encrypted Vault, Selective Synology NAS Sync & Unlimited Dynamic Cloud Relay for Windows.**

`DATA PROTECT` là ứng dụng Desktop Windows viết bằng Python (`CustomTkinter` + `PyInstaller`) giúp mã hóa an toàn dữ liệu nhạy cảm và không gian Zalo Desktop vào két mã hóa `DPV2` (Streaming Chunked AES-256-GCM), hỗ trợ đồng bộ tùy chọn lên Synology NAS (`SMB / FTP / FTPS / SFTP`), ngụy trang Antivirus (`Decoy Mode`), và điều khiển khóa khẩn cấp từ xa không giới hạn thiết bị qua Telegram + Cloudflare Worker Cloud Relay.

---

## Tính Năng Cốt Lõi (v3.0.0)

- **Định Dạng Két Streaming `DPV2` & Dual Key-Slot**:
  - Mã hóa luồng 4 MB (`AES-256-GCM`) giữ RAM cố định `< 64 MB` cho mọi kích thước thư mục.
  - **Slot 1**: Ràng buộc phần cứng Windows DPAPI + `MachineGuid`.
  - **Slot 2**: Master Recovery Key (`PBKDF2-HMAC-SHA256`) cho phép khôi phục trên máy Windows khác khi hỏng ổ cứng hoặc cài lại hệ điều hành.
- **Verify-Before-Delete & Zero-Failure Barrier**:
  - Chỉ làm trắng dữ liệu nguồn trên PC sau khi xác thực toàn vẹn 100% file két và/hoặc đồng bộ lên NAS (Size + SHA-256).
- **Zalo Privacy Vault & Anti-Sync QR Shield**:
  - Tự động đóng tiến trình Zalo an toàn, mã hóa 3 phân vùng Zalo, dọn sạch SQLite WAL mồ côi khi khôi phục, và chặn đồng bộ ngược lịch sử chat khi phải đăng nhập QR tạm.
- **Cloud Relay Động Đa Thiết Bị v3.0 (`serverless/cloudflare_worker.js`)**:
  - **Zero-Touch Config Sync (`POST /api/config`)**: Cập nhật Bot Token & Chat ID ngay từ giao diện Desktop, tự động cấu hình `setWebhook` (kèm `X-Telegram-Bot-Api-Secret-Token`) và `setMyCommands` trên Cloudflare KV (`cfg:telegram`).
  - **Dynamic Fleet Registry (`devices:registry`)**: Tự động ghi danh không giới hạn thiết bị (`PC Việt Trì`, `PC Vĩnh Phúc`, `PC Bắc Ninh`...) kèm mã ghép nối nhanh `DP-PAIR:...`.
  - **Lệnh Telegram động**: `/khoa` (bàn phím động 2 cột + nút `Khóa Tất Cả`), `/status`, `/may` (quản lý & gỡ máy cũ), `/help`.
- **Stealth OPSEC & Windows Reliability**:
  - Hợp nhất lưu trữ cấu hình và nhật ký tại `%APPDATA%\DataProtect\`.
  - Chế độ Mật khẩu kép (Dynamic Time PIN `DDMMHHmm` & Decoy Antivirus PIN).
  - Single-Instance Mutex + IPC token có xác thực (`hmac.compare_digest`), bảo vệ entry Startup `C:\DataProtect\DataProtect.exe`, và `RotatingFileHandler` lọc tự động chuỗi nhạy cảm.

---

## Yêu Cầu Hệ Thống & Cài Đặt Phát Triển

- **Hệ điều hành**: Windows 10/11 (64-bit)
- **Python**: `>= 3.11` (khuyên dùng `uv` hoặc Python 3.13)

```powershell
# Tạo môi trường và cài đặt thư viện phát triển
uv sync --extra dev
# Hoặc dùng pip:
pip install -r requirements-dev.txt
```

### Chạy Ứng Dụng (Development)

```powershell
uv run python main.py
```

---

## Kiểm Thử & Kiểm Định Chất Lượng

```powershell
# Lint
uv run ruff check src tests build_package.py

# Static type checking
uv run mypy src

# Unit & Chaos Tests
uv run pytest

# Kiểm tra cú pháp Cloudflare Worker
node --check serverless/cloudflare_worker.js
```

---

## Đóng Gói & Triển Khai `.exe` (Windows)

```powershell
# Đóng gói bằng root DataProtect.spec ra dist/DataProtect/
uv run python build_package.py

# Đóng gói và triển khai đồng bộ sạch sang C:\DataProtect\
uv run python build_package.py --deploy

# Tái tạo icon đa phân giải assets/icon.ico (tùy chọn)
uv run python build_package.py --regen-icon --skip-build
```

> [!IMPORTANT]
> Luôn chạy bản sản phẩm từ ổ cứng cục bộ `C:\DataProtect\DataProtect.exe` thay vì chạy trực tiếp `.exe` trên thư mục Google Drive ảo (`G:\`) để tránh độ trễ TLS từ phần mềm diệt virus.

---

## Cấu Trúc Dự Án

- [`main.py`](main.py) — Điểm khởi chạy ứng dụng Desktop.
- [`DataProtect.spec`](DataProtect.spec) — Cấu hình PyInstaller chuẩn v3.0.0.
- [`build_package.py`](build_package.py) — Script đóng gói và triển khai sạch (`robocopy /MIR`).
- [`serverless/cloudflare_worker.js`](serverless/cloudflare_worker.js) — Cloudflare Worker Relay v3.0.0.
- [`docs/ARCHITECTURE_CONTRACT.md`](docs/ARCHITECTURE_CONTRACT.md) — Hợp đồng kiến trúc v3.0.0.
- [`docs/TELEGRAM_CLOUD_RELAY_GUIDE.md`](docs/TELEGRAM_CLOUD_RELAY_GUIDE.md) — Hướng dẫn thiết lập Cloud Relay v3.0.0.
