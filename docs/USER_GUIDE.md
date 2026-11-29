# Hướng Dẫn Sử Dụng & Vận Hành Synology Backup Pro (v1.1.0)
## Tài Liệu Toàn Diện Cho Người Dùng & Quản Trị Viên Hệ Thống

---

## Mục Lục
1. [Tổng Quan Ứng Dụng & Yêu Cầu Hệ Thống](#1-tổng-quan-ứng-dụng--yêu-cầu-hệ-thống)
2. [Đóng Gói & Khởi Chạy Ứng Dụng Độc Lập (.exe)](#2-đóng-gói--khởi-chạy-ứng-dụng-độc-lập-exe)
3. [Hướng Dẫn Cấu Hình Kết Nối NAS Synology](#3-hướng-dẫn-cấu-hình-kết-nối-nas-synology)
   - [3.1. Kết nối giao thức SMB (Server Message Block - Khuyên dùng)](#31-kết-nối-giao-thức-smb-server-message-block---khuyên-dùng)
   - [3.2. Kết nối giao thức SFTP (SSH File Transfer Protocol - Bảo mật cao)](#32-kết-nối-giao-thức-sftp-ssh-file-transfer-protocol---bảo-mật-cao)
   - [3.3. Kết nối giao thức FTP / FTPS](#33-kết-nối-giao-thức-ftp--ftps)
   - [3.4. Kiểm tra chẩn đoán 5 bước (5-Step Pre-flight Connection Probe)](#34-kiểm-tra-chẩn-đoán-5-bước-5-step-pre-flight-connection-probe)
4. [Cấu Hình An Toàn Dữ Liệu: Verify-Before-Delete](#4-cấu-hình-an-toàn-dữ-liệu-verify-before-delete)
   - [4.1. Cơ chế kiểm chứng 2 lớp (Two-Layer Integrity Gate)](#41-cơ-chế-kiểm-chứng-2-lớp-two-layer-integrity-gate)
   - [4.2. Lựa chọn chính sách xóa dọn dẹp nguồn PC](#42-lựa-chọn-chính-sách-xóa-dọn-dẹp-nguồn-pc)
   - [4.3. Bảo tồn khung thư mục rỗng (Skeleton Folder Retention)](#43-bảo-tồn-khung-thư-mục-rỗng-skeleton-folder-retention)
5. [Tự Động Hóa Lịch Chạy & Quản Lý Nguồn Điện PC](#5-tự-động-hóa-lịch-chạy--quản-lý-nguồn-điện-pc)
   - [5.1. Cấu hình lịch sao lưu (Zero-Touch Schedule)](#51-cấu-hình-lịch-sao-lưu-zero-touch-schedule)
   - [5.2. Chạy bù thông minh khi tắt máy (Missed-Run Catch-up)](#52-chạy-bù-thông-minh-khi-tắt-máy-missed-run-catch-up)
   - [5.3. Đánh thức NAS từ xa (Wake-on-LAN - WoL)](#53-đánh-thức-nas-từ-xa-wake-on-lan---wol)
   - [5.4. Tự động tắt máy tính & Hộp thoại đếm ngược 60 giây](#54-tự-động-tắt-máy-tính--hộp-thoại-đếm-ngược-60-giây)
6. [Cài Đặt Cảnh Báo Điện Thoại Qua Telegram Bot](#6-cài-đặt-cảnh-báo-điện-thoại-qua-telegram-bot)
   - [6.1. Tạo Bot Telegram & Lấy API Token qua @BotFather](#61-tạo-bot-telegram--lấy-api-token-qua-botfather)
   - [6.2. Lấy Chat ID của người nhận](#62-lấy-chat-id-của-người-nhận)
   - [6.3. Tích hợp và thử nghiệm trong Synology Backup Pro](#63-tích-hợp-và-thử-nghiệm-trong-synology-backup-pro)
7. [Khôi Phục Dữ Liệu (1-Click Restore) & Chạy Thử (Dry-Run)](#7-khôi-phục-dữ-liệu-1-click-restore--chạy-thử-dry-run)
8. [Bảo Mật Zalo (Zalo Privacy Vault & Tailscale Stealth Watchdog)](#8-bảo-mật-zalo-zalo-privacy-vault--tailscale-stealth-watchdog)
   - [8.1. Nguyên lý Zero-Failure Barrier & 4 chỉ báo thời gian thực](#81-nguyên-lý-zero-failure-barrier--4-chỉ-báo-thời-gian-thực)
   - [8.2. Cấu hình 3 phân vùng Zalo Desktop & Tối ưu hiệu năng](#82-cấu-hình-3-phân-vùng-zalo-desktop--tối-ưu-hiệu-năng)
   - [8.3. Sao lưu & Làm trắng Zalo sang màn hình Quét mã QR](#83-sao-lưu--làm-trắng-zalo-sang-màn-hình-quét-mã-qr)
   - [8.4. Khôi phục 1-Click Zalo từ NAS về PC](#84-khôi-phục-1-click-zalo-từ-nas-về-pc)
   - [8.5. Xóa trắng khẩn cấp Offline (Guarded 2-Step Confirmation)](#85-xóa-trắng-khẩn-cấp-offline-guarded-2-step-confirmation)
   - [8.6. Tailscale Stealth Watchdog (Tự làm trắng khi ngắt VPN)](#86-tailscale-stealth-watchdog-tự-làm-trắng-khi-ngắt-vpn)
9. [Vận Hành Khay Hệ Thống & Bảo Trì Dữ Liệu SQLite](#9-vận-hành-khay-hệ-thống--bảo-trì-dữ-liệu-sqlite)
10. [Xử Lý Sự Cố & Câu Hỏi Thường Gặp (Troubleshooting & FAQs)](#10-xử-lý-sự-cố--câu-hỏi-thường-gặp-troubleshooting--faqs)

---

## 1. Tổng Quan Ứng Dụng & Yêu Cầu Hệ Thống

**Synology Backup Pro** là giải pháp sao lưu công nghiệp dành cho máy tính Windows, phục vụ việc đẩy dữ liệu an toàn sang thiết bị lưu trữ mạng Synology NAS. Ứng dụng sở hữu giao diện đồ họa trực quan (CustomTkinter) theo chuẩn thiết kế tối ưu công thái học (Industrial Precision & Trustworthy Utility), vận hành đa luồng không gây treo đơ giao diện.

### Yêu Cầu Hệ Thống Tối Thiểu
- **Hệ điều hành**: Windows 10 (Build 19041 trở lên) hoặc Windows 11 (64-bit).
- **Phần cứng**: CPU 2 lõi 1.5 GHz trở lên, RAM tối thiểu 2 GB (khuyên dùng 4 GB), ổ cứng trống tối thiểu 200 MB cho ứng dụng và cơ sở dữ liệu SQLite catalog.
- **Mạng**: Kết nối mạng LAN Gigabit (Ethernet) hoặc Wi-Fi băng tần 5GHz ổn định nối tới Synology NAS.
- **Thiết bị NAS đích**: Mọi model Synology DiskStation / RackStation chạy DSM 6.2 trở lên hoặc DSM 7.x.

---

## 2. Đóng Gói & Khởi Chạy Ứng Dụng Độc Lập (.exe)

Ứng dụng được cung cấp kèm công cụ đóng gói tự động chuẩn hóa qua `scripts/build_exe.py`. Bản dựng xuất ra là tệp thực thi `.exe` độc lập, không yêu cầu người dùng cuối cài đặt môi trường Python.

### Các Bước Đóng Gói

1. Mở PowerShell trong thư mục gốc của dự án:
   ```powershell
   python scripts/build_exe.py --mode onedir
   ```

2. Các tùy chọn dòng lệnh hỗ trợ:
   - `--mode onedir` *(Mặc định - Khuyên dùng cho máy để bàn)*: Tạo thư mục chứa `dist/SynologyBackupPro/` bao gồm `SynologyBackupPro.exe` cùng các thư viện liên kết động. Thời gian mở ứng dụng cực nhanh và ổn định.
   - `--mode onefile`: Đóng gói toàn bộ thành 1 tệp `.exe` duy nhất tại `dist/SynologyBackupPro/SynologyBackupPro.exe`.
   - `--clean`: Dọn dẹp bộ nhớ đệm build trước khi biên dịch.
   - `--force-icon`: Tự động tái tạo bộ biểu tượng đa phân giải `assets/icon.ico` (từ 16x16 đến 256x256).
   - `--skip-build`: Kiểm tra cấu hình và sinh icon mà không chạy trình biên dịch PyInstaller.

3. Khởi chạy ứng dụng:
   Sau khi hoàn tất, mở tệp:
   ```text
   dist\SynologyBackupPro\SynologyBackupPro.exe
   ```

> [!NOTE]
> **Vị trí lưu trữ dữ liệu người dùng:**
> Bản `.exe` lưu cấu hình hồ sơ và lịch sử tác vụ vào `%APPDATA%\SynologyBackupApp\backup_catalog.db`. Toàn bộ thông tin đăng nhập mật khẩu được cất giữ an toàn trong **Windows Credential Manager**. Do đó, khi bạn nâng cấp sang phiên bản `.exe` mới hơn, cấu hình và lịch sử sao lưu được giữ nguyên 100%.

---

## 3. Hướng Dẫn Cấu Hình Kết Nối NAS Synology

Để ứng dụng có thể truyền tải dữ liệu, bạn cần tạo ít nhất một **Hồ Sơ NAS** tại thẻ **Hồ Sơ NAS (NAS Profiles)** trên thanh điều hướng bên trái.

### 3.1. Kết nối giao thức SMB (Server Message Block - Khuyên dùng)
Giao thức SMB mang lại tốc độ truyền tải cao nhất trong mạng nội bộ LAN/Wi-Fi gia đình và văn phòng.

1. **Kích hoạt SMB trên Synology DSM**:
   - Đăng nhập vào giao diện quản trị DSM trên trình duyệt.
   - Mở **Control Panel** (Bảng điều khiển) > **File Services** (Dịch vụ tệp) > Thẻ **SMB**.
   - Tích chọn **Enable SMB service** (Bật dịch vụ SMB).
   - Nhấn **Advanced Settings** > Đảm bảo *Maximum SMB protocol* là **SMB3** và *Minimum SMB protocol* là **SMB2**.
2. **Cấu hình trên Synology Backup Pro**:
   - **Tên đại diện NAS**: Ví dụ `Synology DS920+ Home`.
   - **Giao thức mạng**: Chọn `SMB`.
   - **Cổng kết nối (Port)**: Giữ mặc định `445`.
   - **Địa chỉ IP hoặc Hostname**: Nhập địa chỉ IP tĩnh của NAS (ví dụ `192.168.1.100`) hoặc tên miền nội bộ (`diskstation.local`).
   - **Tên thư mục chia sẻ (Share Name / Root Folder)**: Tên Shared Folder trên NAS (ví dụ `Backups` hoặc `DataShare`).
   - **Tài khoản (Username)**: Tài khoản người dùng trên DSM có quyền Đọc/Ghi (Read/Write) vào thư mục chia sẻ này.
   - **Mật khẩu (Password)**: Mật khẩu của tài khoản. Ứng dụng sẽ mã hóa lưu vào Windows Credential Manager.
   - **Địa chỉ MAC (Wake-on-LAN)**: Nhập địa chỉ MAC card mạng của NAS (dạng `00:11:32:XX:YY:ZZ`) nếu bạn muốn sử dụng tính năng đánh thức NAS khi NAS đang ở trạng thái ngủ.

---

### 3.2. Kết nối giao thức SFTP (SSH File Transfer Protocol - Bảo mật cao)
SFTP truyền dữ liệu qua kênh SSH mã hóa an toàn, lý tưởng khi sao lưu từ xa qua Internet hoặc qua mạng VPN.

1. **Kích hoạt SFTP trên Synology DSM**:
   - Mở **Control Panel** > **File Services** > Thẻ **FTP** > Cuộn xuống mục **SFTP**.
   - Tích chọn **Enable SFTP service** (Bật dịch vụ SFTP).
   - Đặt cổng kết nối (Mặc định `22`, có thể đổi sang cổng tùy chỉnh ví dụ `2222` để nâng cao bảo mật).
2. **Cấu hình trên ứng dụng**:
   - **Giao thức mạng**: Chọn `SFTP`.
   - **Cổng kết nối**: `22` (hoặc cổng bạn vừa chỉ định trên DSM).
   - **Thư mục chia sẻ**: Đường dẫn tuyệt đối trên hệ thống tệp Synology, thường bắt đầu bằng `/volume1/<tên_thư_mục>` (ví dụ `/volume1/Backups`).

---

### 3.3. Kết nối giao thức FTP / FTPS
1. **Kích hoạt trên Synology DSM**:
   - Mở **Control Panel** > **File Services** > Thẻ **FTP**.
   - Tích chọn **Enable FTP service (No encryption)** hoặc **Enable FTP SSL/TLS encryption service (FTPS)**.
   - Đảm bảo mục **Passive FTP port range** cho phép dải cổng mặc định (`55536-55543`).
2. **Cấu hình trên ứng dụng**:
   - Chọn `FTP` hoặc `FTPS`.
   - Cổng kết nối: `21`.
   - Kích hoạt chế độ **Passive Mode (Chế độ bị động)** để truyền dữ liệu thuận lợi qua tường lửa/router.

---

### 3.4. Kiểm tra chẩn đoán 5 bước (5-Step Pre-flight Connection Probe)
Trước khi lưu hồ sơ, bạn hãy nhấn nút **"Kiểm Tra Kết Nối (5 Bước)"**. Hộp thoại chẩn đoán sẽ tự động thực hiện 5 bước tuần tự:
1. **Phân giải tên miền (DNS Resolution)**: Kiểm tra máy tính có tìm thấy địa chỉ IP của NAS hay không.
2. **Kiểm tra cổng mạng (TCP Port Ping)**: Xác nhận cổng dịch vụ (445, 22 hoặc 21) đang mở và phản hồi trong thời gian chờ (timeout).
3. **Bắt tay xác thực tài khoản (Auth Handshake)**: Đăng nhập thử với Username & Password đã nhập.
4. **Kiểm tra quyền truy cập thư mục (Read/Write Permissions)**: Tạo và xóa một tệp thử nghiệm tạm thời trên Shared Folder để bảo đảm ứng dụng có quyền ghi tệp.
5. **Đo lường dung lượng NAS (Capacity & Free Space)**: Lấy dung lượng còn trống trên ổ đĩa NAS để cảnh báo sớm nếu dung lượng đĩa sắp hết.

> [!TIP]
> Chỉ khi cả 5 bước hiển thị màu xanh lá cây (**ĐẠT CHUẨN**), bạn hãy nhấn **Lưu Hồ Sơ NAS** để đảm bảo các tác vụ chạy ngầm sau này không bao giờ bị ngắt quãng giữa chừng vì lỗi quyền hạn.

---

## 4. Cấu Hình An Toàn Dữ Liệu: Verify-Before-Delete

Tính năng cốt lõi tạo nên độ tin cậy tuyệt đối của **Synology Backup Pro** là kiến trúc **Verify-Before-Delete (Kiểm chứng toàn vẹn trước khi dọn dẹp)**.

```
       [Tệp Gốc trên PC] ──────────(Tải lên NAS)─────────► [Tệp Đích trên NAS]
               │                                                    │
               ▼                                                    ▼
      [Lớp 1: Kích thước]  ═════════ Khớp 100% ═══════════►  [Lớp 1: Kích thước]
               │                                                    │
               ▼                                                    ▼
      [Lớp 2: SHA-256]    ═════════ Khớp 100% ═══════════►  [Lớp 2: SHA-256]
               │                                                    │
               ▼                                                    │
    [Thời gian sửa đổi gốc] ═══ Không đổi trong lúc tải ════════════╝
               │
      [100% TOÀN VẸN] ────► [KÍCH HOẠT DỌN DẸP AN TOÀN TRÊN PC]
```

### 4.1. Cơ chế kiểm chứng 2 lớp (Two-Layer Integrity Gate)
Mỗi tệp tin khi được sao lưu sang NAS phải vượt qua 2 cánh cổng kiểm định nghiêm ngặt:
- **Cánh cổng 1 (Size Check)**: Kích thước tệp (tính chính xác đến từng byte) giữa PC và NAS phải trùng khớp tuyệt đối.
- **Cánh cổng 2 (Cryptographic SHA-256 Checksum)**: Tính toán mã băm SHA-256 từ luồng truyền dữ liệu gốc và tệp trên NAS. Chỉ một bit dữ liệu sai khác sẽ khiến chuỗi băm thay đổi hoàn toàn, ngăn chặn 100% các sự cố tệp bị hỏng (corrupted) do đường truyền mạng gián đoạn.
- **Lớp bảo vệ phát hiện sửa đổi đồng thời (Modification Guard)**: Nếu trong quá trình tải tệp lên NAS, người dùng mở tệp trên PC và lưu nội dung mới, ứng dụng sẽ ngay lập tức **hủy bỏ lệnh xóa tệp gốc trên PC** để không làm mất phiên bản mới của bạn.

---

### 4.2. Lựa chọn chính sách xóa dọn dẹp nguồn PC
Tại giao diện **Thiết Lập Tác Vụ (Job Editor)** > Mục **3. Chế Độ Sao Lưu & An Toàn Xóa Nguồn**, bạn có thể chọn một trong 3 mức độ:

| Mức độ chính sách | Mô tả hành vi | Đối tượng áp dụng khuyên dùng |
| :--- | :--- | :--- |
| **GIỮ NGUYÊN 100% TRÊN PC** *(Mặc định)* | Ứng dụng sao chép tệp sang NAS nhưng **không bao giờ xóa tệp nguồn**. Chỉ đóng vai trò tạo thêm bản sao lưu phụ trợ. | Người dùng cá nhân, tài liệu công việc quan trọng, môi trường văn phòng thông thường. |
| **Chuyển vào Thùng rác (Recycle Bin)** *(Khuyên dùng)* | Sau khi tệp trên NAS vượt qua kiểm chứng SHA-256 100%, tệp gốc trên PC sẽ được chuyển an toàn vào **Recycle Bin của Windows**. Người dùng có thể xem lại hoặc khôi phục bất cứ lúc nào bằng 1 cú nhấp chuột. | Người dùng muốn giải phóng dung lượng ổ cứng PC nhưng vẫn giữ phương án hoàn tác dễ dàng. |
| **Xóa vĩnh viễn trên PC (Permanent Delete)** | Sau khi tệp trên NAS vượt qua kiểm chứng SHA-256 100%, tệp gốc trên PC sẽ bị xóa trực tiếp khỏi hệ thống tệp. | Các hệ thống ghi hình camera an ninh (CCTV), dữ liệu log máy chủ hoặc máy tính có ổ SSD dung lượng hạn chế cần giải phóng ngay lập tức. |

> [!WARNING]
> Nếu một tệp gặp lỗi truyền tải hoặc không đạt kết quả kiểm tra mã băm SHA-256, ứng dụng **luôn luôn giữ nguyên tệp gốc trên PC**, ghi nhận lỗi vào bảng nhật ký và không bao giờ xóa tệp chưa hoàn tất kiểm tra.

---

### 4.3. Bảo tồn khung thư mục rỗng (Skeleton Folder Retention)
Tùy chọn **"Giữ lại khung thư mục rỗng trên PC (Skeleton Folder Retention)"** được kích hoạt mặc định:
- Khi các tệp bên trong thư mục nguồn được dọn dẹp sạch sẽ sau khi chuyển sang NAS, cấu trúc cây thư mục gốc vẫn được giữ lại trên máy tính.
- Điều này giúp bạn không bị mất các lối tắt (shortcuts), quy ước sắp xếp thư mục quen thuộc hoặc các phần mềm của bên thứ ba đang theo dõi các đường dẫn cố định.

---

## 5. Tự Động Hóa Lịch Chạy & Quản Lý Nguồn Điện PC

### 5.1. Cấu hình lịch sao lưu (Zero-Touch Schedule)
Tại mục **5. Lịch Hẹn Giờ & Tự Động Hóa** trong Trình tạo tác vụ, bạn có thể thiết lập:
- **Thủ công (Manual)**: Chỉ chạy khi bạn bấm nút "Bắt Đầu" trên giao diện hoặc menu khay hệ thống.
- **Hàng ngày (Daily)**: Đặt giờ chạy tự động cố định mỗi ngày (ví dụ `22:00` hoặc `23:30` khi bạn rời bàn làm việc).
- **Hàng tuần (Weekly)**: Tự động chạy vào các ngày được chọn trong tuần (ví dụ tối Thứ Sáu hoặc Chủ Nhật).
- **Định kỳ (Interval)**: Tự động quét và sao lưu lặp lại sau mỗi `N` giờ (từ 1 đến 24 giờ).

---

### 5.2. Chạy bù thông minh khi tắt máy (Missed-Run Catch-up)
Nếu máy tính của bạn tắt nguồn hoặc chuyển sang chế độ Sleep vào đúng khung giờ hẹn (ví dụ bạn hẹn 22:00 nhưng 21:30 đã tắt máy ra về):
- Ngay khi bạn bật máy tính lên vào ngày hôm sau, hệ thống sẽ phát hiện phiên sao lưu trước đó bị bỏ lỡ.
- Tác vụ sẽ tự động kích hoạt chạy bù trong chế độ nền ngầm dưới khay hệ thống mà không làm phiền công việc hiện tại của bạn.

---

### 5.3. Đánh thức NAS từ xa (Wake-on-LAN - WoL)
Nhiều người dùng thiết lập lịch bật/tắt hoặc cho ổ đĩa Synology NAS ngủ đông (HDD Hibernation) để tiết kiệm điện:
- Khi bạn tích chọn **"Đánh thức NAS qua mạng (Wake-on-LAN) trước khi chạy"** và đã điền địa chỉ MAC của NAS trong Hồ Sơ:
- Ứng dụng sẽ tự động gửi gói tin **Magic Packet (UDP Port 9)** qua địa chỉ mạng broadcast (`255.255.255.255`) để đánh thức NAS.
- Ứng dụng kiên nhẫn chờ từ 30 đến 90 giây cho đến khi hệ điều hành DSM khởi động xong và các cổng SMB/SFTP phản hồi trước khi tiến hành truyền dữ liệu.

---

### 5.4. Tự động tắt máy tính & Hộp thoại đếm ngược 60 giây
Bạn muốn sao lưu dữ liệu dung lượng lớn vào ban đêm và để máy tự tắt sau khi hoàn thành:
1. Tại mục **"Hành động sau khi chạy xong phiên"**, chọn **Tắt máy PC (Shutdown)** hoặc **Ngủ đông (Hibernate)**.
2. Tích chọn **"Hiển thị hộp thoại đếm ngược 60 giây cho phép Hủy tắt máy"**.

#### Hành Vi Khi Hoàn Tất:
Khi tác vụ sao lưu hoàn thành 100%:
- Ứng dụng sẽ phát âm thanh cảnh báo của hệ thống Windows (`MessageBeep`).
- Một hộp thoại cảnh báo kích thước lớn xuất hiện chính giữa màn hình với cờ **Always-on-Top (Luôn nổi trên cùng)** và đồng hồ đếm ngược từ 60 giây lùi về 0.
- Nếu bạn vẫn đang ngồi trước máy tính và muốn tiếp tục sử dụng, bạn có thể:
  * Nhấn vào nút đỏ lớn: **🛑 HỦY TẮT MÁY (Tôi đang làm việc)**.
  * Hoặc nhấn phím **Escape (Esc)**, **Phím cách (Space)**, hoặc **Enter**.
- Lệnh tắt máy sẽ được hủy bỏ ngay lập tức trong thời gian chưa đầy 50 mili-giây!
- Nếu sau 60 giây bạn không có thao tác nào, ứng dụng sẽ thực hiện lệnh tắt máy an toàn (`shutdown.exe /s /t 0`).

---

## 6. Cài Đặt Cảnh Báo Điện Thoại Qua Telegram Bot

Để theo dõi tiến độ và nhận thông báo kết quả sao lưu ngay trên điện thoại thông minh dù bạn đang ở bất kỳ đâu, hãy kích hoạt kênh thông báo Telegram.

### 6.1. Tạo Bot Telegram & Lấy API Token qua @BotFather
1. Mở ứng dụng Telegram trên máy tính hoặc điện thoại.
2. Tìm kiếm người dùng có tên `@BotFather` (có dấu tích xanh chính chủ của Telegram).
3. Gửi lệnh:
   ```text
   /newbot
   ```
4. Đặt tên hiển thị cho bot của bạn (ví dụ: `My Backup Notifier`).
5. Đặt username cho bot (phải kết thúc bằng chữ `bot`, ví dụ: `syno_backup_pro_bot`).
6. BotFather sẽ gửi lại một tin nhắn chứa mã **HTTP API Token** có định dạng như sau:
   ```text
   1234567890:ABCdefGHIjklMNopqRSTuvwXYZ-1234567
   ```
   *Hãy sao chép mã Token này.*

---

### 6.2. Lấy Chat ID của người nhận
1. Trên Telegram, tìm kiếm bot `@userinfobot` hoặc `@RawDataBot`.
2. Bấm **Start** hoặc gửi tin nhắn bất kỳ. Bot sẽ trả về thông tin tài khoản của bạn, trong đó có trường `Id` (gồm 9 đến 10 chữ số, ví dụ `987654321`).
3. **Quan trọng**: Mở bot bạn vừa tạo ở Bước 6.1 và bấm nút **Start** một lần để cho phép bot gửi tin nhắn cho bạn.
*(Nếu muốn gửi vào Nhóm / Channel chung, hãy thêm bot vào nhóm với quyền Admin và lấy Chat ID của nhóm thường bắt đầu bằng dấu trừ, ví dụ `-100123456789`).*

---

### 6.3. Tích hợp và thử nghiệm trong Synology Backup Pro
1. Trong Synology Backup Pro, chuyển tới thẻ **Cài Đặt (Settings)** trên thanh điều hướng.
2. Tại mục **3. Kênh Thông Báo Tiến Trình & Báo Động**:
   - Tích chọn **"Gửi báo cáo sao lưu qua Telegram Bot"**.
   - Dán mã **Telegram Bot Token** vào ô nhập liệu.
   - Dán mã **Telegram Chat ID** vào ô Chat ID.
3. Nhấn nút **"📱 Gửi Tin Nhắn Kiểm Tra Thử Nghiệm"**.
4. Kiểm tra điện thoại: Bạn sẽ nhận ngay thông báo thử nghiệm với nội dung:
   ```text
   🛡️ [Synology Backup Pro] Kiểm Tra Kết Nối Thành Công!
   Hệ thống cảnh báo đã sẵn sàng nhận báo cáo sao lưu.
   ```
5. Khi một tác vụ sao lưu hoàn thành, bạn sẽ nhận được báo cáo chi tiết bao gồm:
   - Tên tác vụ sao lưu & Trạng thái (`THÀNH CÔNG` / `CẢNH BÁO LỖI`).
   - Tổng dung lượng truyền tải & Số lượng tệp đã xử lý.
   - Tốc độ truyền tải trung bình & Thời gian thực hiện.
   - Dung lượng đĩa còn trống trên NAS Synology.

---

## 7. Khôi Phục Dữ Liệu (1-Click Restore) & Chạy Thử (Dry-Run)

### 7.1. Chạy Thử Nghiệm (Dry-Run Simulation)
Trước khi khởi chạy một tác vụ sao lưu lớn hoặc tác vụ có chính sách xóa nguồn, bạn nên sử dụng tính năng **Chạy Thử (Dry-Run)**:
- Nhấn nút **"🔍 Chạy Thử (Dry-Run)"** trong Trình chỉnh sửa tác vụ hoặc từ Bảng điều khiển.
- Hệ thống sẽ quét toàn bộ thư mục nguồn và thư mục đích trên NAS, thực hiện tính toán so sánh nhưng **hoàn toàn không ghi đè hay xóa bất kỳ tệp nào**.
- Bảng báo cáo Dry-Run sẽ hiển thị chi tiết:
  * Số lượng tệp mới cần tải lên.
  * Số lượng tệp giữ nguyên (không đổi).
  * Số lượng tệp sẽ được chuyển vào Recycle Bin hoặc xóa sau khi kiểm chứng.
  * Tổng dung lượng dự kiến sẽ truyền qua mạng.

---

### 7.2. Khôi Phục Dữ Liệu 1 Cú Nhấp Chuột (1-Click Restore)
Khi máy tính của bạn gặp sự cố hỏng ổ cứng hoặc bạn muốn tải lại dữ liệu từ NAS về máy tính mới:
1. Chuyển tới thẻ **Khôi Phục (Restore)**.
2. Chọn phiên sao lưu (Backup Run) trong danh sách lịch sử.
3. Chọn thư mục đích trên máy tính bạn muốn bung dữ liệu về.
4. Bấm **Bắt Đầu Khôi Phục**.
5. Ứng dụng tích hợp bộ lọc chống tấn công tràn đường dẫn (**Path Traversal Protection**) đảm bảo tệp chỉ được giải nén đúng vào thư mục đích an toàn được chỉ định.

---

## 8. Bảo Mật Zalo (Zalo Privacy Vault & Tailscale Stealth Watchdog)

Từ phiên bản **v1.1.0**, **Synology Backup Pro** tích hợp phân hệ chuyên biệt **🔒 Bảo Mật Zalo (`Zalo Privacy Vault`)** giúp người dùng làm việc trên máy tính chung, laptop doanh nghiệp hoặc môi trường cần bảo mật cao có thể đồng bộ toàn bộ lịch sử chat/ảnh/tệp tin Zalo lên Synology NAS cá nhân và **làm trắng dữ liệu trên PC về màn hình Quét mã QR trống**, sau đó khôi phục lại nguyên vẹn chỉ với 1 cú nhấp chuột.

### 8.1. Nguyên lý Zero-Failure Barrier & 4 chỉ báo thời gian thực

Mọi thao tác trên **Zalo Privacy Vault** đều tuân thủ nghiêm ngặt quy tắc **Zero-Failure Barrier (Rào chắn Không-Lỗi)**:
1. Kiểm tra kết nối NAS & quyền ghi trước khi thực hiện (*Fail Fast*).
2. Đóng sạch các tiến trình Zalo đang chạy (`Zalo.exe`, `ZaloCall.exe`, `ZaloCap.exe`) để xả tệp nhật ký **SQLite WAL** và giải phóng khóa tệp.
3. Đối chiếu gia tăng với tệp `vault_manifest.json` trên NAS, tải lên các tệp mới/thay đổi và kiểm chứng 2 lớp (**Size + SHA-256**).
4. Tải lên và xác thực toàn vẹn tệp `vault_manifest.json` trên NAS.
5. **Chỉ khi 100% các bước trên thành công**, hệ thống mới tiến hành xóa dữ liệu Zalo cục bộ trên PC. Nếu xảy ra bất kỳ lỗi mạng hay sai khác SHA-256 nào, quy trình dừng ngay lập tức và **giữ nguyên 100% dữ liệu trên PC**.

Tại thẻ **🔒 Bảo Mật Zalo**, khối **1. Chỉ Báo An Toàn Thời Gian Thực** hiển thị trực quan 4 thẻ trạng thái:
- **TIẾN TRÌNH ZALO PC**: Theo dõi trực tiếp `Zalo.exe` đang chạy hay đã đóng.
- **DỮ LIỆU ZALO TRÊN PC**: Tổng số tệp và dung lượng thực tế đang lưu trên 3 phân vùng PC (hiển thị trạng thái sạch `QR Trống` khi 0 tệp).
- **MẠNG TAILSCALE VPN**: Tự động truy vấn `tailscale status --json` để hiển thị trạng thái kết nối và địa chỉ IP Mesh VPN của máy tính.
- **SAO LƯU NAS SHA-256**: Thời điểm gần nhất `vault_manifest.json` được kiểm chứng thành công trên NAS.

---

### 8.2. Cấu hình 3 phân vùng Zalo Desktop & Tối ưu hiệu năng

Tại khối **3. Cấu Hình Zalo Privacy Vault**:
1. Chọn **Hồ sơ NAS Synology đích** (hỗ trợ SMB, SFTP, FTP, FTPS) và đặt **Thư mục Vault trên NAS** (mặc định `ZaloPrivacyVault/Default`).
2. Nhấn **🔄 Tự nhận diện mặc định** để ứng dụng tự động dò 3 vùng dữ liệu chuẩn của Zalo Desktop trên Windows:
   - **Vùng 1 (`ZaloData`)**: `%APPDATA%\ZaloData` (hoặc `%APPDATA%\ZaloPC`) — Chứa cơ sở dữ liệu lịch sử tin nhắn & cấu hình.
   - **Vùng 2 (`ZaloPC`)**: `%LOCALAPPDATA%\ZaloPC` — Chứa thông tin phiên đăng nhập & dữ liệu ứng dụng.
   - **Vùng 3 (`Zalo Received Files`)**: `%USERPROFILE%\Documents\Zalo Received Files` — Chứa toàn bộ tài liệu, hình ảnh, video đã tải về.
3. Tùy chọn tối ưu và làm sạch:
   - **Bỏ qua Browser Cache** *(Mặc định bật)*: Bỏ qua các thư mục bộ nhớ đệm trình duyệt nhúng (`Cache`, `Code Cache`, `GPUCache`, `DawnCache`, `Crashpad`, `logs`) giúp đồng bộ **nhanh hơn 5x–10x** mà vẫn giữ 100% lịch sử chat và phiên đăng nhập.
   - **Dọn dấu vết Windows (Recent/Temp)** *(Mặc định bật)*: Tự động dọn các lối tắt/tệp tạm chứa từ khóa `zalo` trong `%TEMP%` và `%APPDATA%\Microsoft\Windows\Recent` khi làm trắng PC.
   - **Chu kỳ đồng bộ tự động (giữ PC)**: Nhập số phút (ví dụ `15`, `30`; nhập `0` để chỉ chạy thủ công) để tự động chạy đồng bộ nhanh lên NAS mà không đóng Zalo.
4. Nhấn **💾 Lưu Cấu Hình Vault** để lưu vào SQLite Catalog.

---

### 8.3. Sao lưu & Làm trắng Zalo sang màn hình Quét mã QR

Tại khối **2. Bảng Điều Khiển Hành Động Nhanh**:
- **🔒 Sao Lưu Lên NAS & Làm Trắng Zalo Ngay** *(Thao tác chính)*:
  1. Kiểm tra kết nối NAS & đóng tiến trình Zalo an toàn.
  2. Tải lên và kiểm chứng SHA-256 toàn bộ tệp thay đổi sang NAS.
  3. Cập nhật `vault_manifest.json` trên NAS.
  4. Xóa sạch dữ liệu trong 3 phân vùng trên PC (nhưng vẫn **giữ khung thư mục gốc rỗng** để không lỗi cấu trúc Windows). Khi mở lại Zalo Desktop, ứng dụng sẽ ở trạng thái màn hình **Quét mã QR trống** hoàn toàn sạch dấu vết.
- **☁️ Đồng Bộ Nhanh (Giữ Dữ Liệu PC)**:
  - Đẩy dữ liệu mới/thay đổi lên NAS và kiểm chứng SHA-256 mà **không đóng Zalo** và **không xóa dữ liệu trên PC**. Phù hợp để sao lưu định kỳ trong lúc đang làm việc.

> [!TIP]
> Bạn có thể kích hoạt nhanh **"🔒 Đóng & Làm Trắng Zalo Ngay"** trực tiếp từ menu chuột phải trên **Khay Hệ Thống (System Tray)** khi cần rời khỏi bàn làm việc khẩn cấp.

---

### 8.4. Khôi phục 1-Click Zalo từ NAS về PC

Khi bạn quay lại máy tính (hoặc chuyển sang một máy tính Windows khác đã kết nối cùng Synology NAS qua mạng LAN hoặc Tailscale):
1. Tích chọn **"Tự mở Zalo sau khi khôi phục"** nếu muốn tự động khởi chạy `Zalo.exe` ngay sau khi tải xong.
2. Nhấn nút **🔓 Khôi Phục Zalo Từ NAS Về PC** (hoặc chọn **🔓 Khôi Phục Zalo Từ NAS** trên System Tray).
3. Hệ thống đọc `vault_manifest.json`, tải từng tệp về đúng 3 phân vùng Windows với cơ chế **Path Traversal Defense** và kiểm chứng lại kích thước + mã băm SHA-256 của từng tệp sau khi tải xuống.
4. Khi hoàn tất, Zalo Desktop tự động mở lên đúng phiên đăng nhập và toàn bộ lịch sử tin nhắn/tệp đính kèm trước đó.

---

### 8.5. Xóa trắng khẩn cấp Offline (Guarded 2-Step Confirmation)

Trong tình huống đặc biệt khi máy tính bị mất mạng (không thể kết nối tới NAS) nhưng bạn bắt buộc phải làm sạch toàn bộ dữ liệu Zalo trên PC ngay lập tức:
- Sử dụng nút **⚡ Xóa Trắng Khẩn Cấp (Offline)** trong **⚠️ Vùng Khẩn Cấp (Offline)**.
- Để tránh bấm nhầm, ứng dụng áp dụng cơ chế xác nhận **2 bước bắt buộc (`Bước 1/2` và `Bước 2/2`)**, hiển thị rõ số lượng tệp sắp xóa và thời điểm của bản sao lưu SHA-256 gần nhất trên NAS trước khi đóng `Zalo.exe` và làm trắng PC.

> [!CAUTION]
> Các tin nhắn hoặc tệp tin phát sinh **sau lần sao lưu đã kiểm chứng gần nhất trên NAS** sẽ không thể khôi phục nếu bạn thực hiện Xóa Trắng Khẩn Cấp Offline.

---

### 8.6. Tailscale Stealth Watchdog (Tự làm trắng khi ngắt VPN)

Tính năng bảo mật chủ động dành cho người dùng kết nối NAS qua mạng VPN Mesh **Tailscale**:
1. Trong mục **3. Cấu Hình Zalo Privacy Vault**, bật công tắc **Tailscale Stealth Watchdog**.
2. Hệ thống giám sát trạng thái Tailscale ngầm định kỳ.
3. Ngay khi phát hiện Tailscale chuyển từ trạng thái **Running (Đang kết nối)** sang **Ngắt kết nối (`Stopped`, `Disconnected`, `NeedsLogin`, `NoState`)** trong lúc trên PC vẫn còn dữ liệu Zalo:
   - Hệ thống tự động đóng `Zalo.exe` và kích hoạt **làm trắng toàn bộ dữ liệu Zalo cục bộ trên PC** về màn hình Quét mã QR.
   - Tự động gửi thông báo nổi Windows Toast Notification xác nhận PC đã được làm sạch an toàn.

---

## 9. Vận Hành Khay Hệ Thống & Bảo Trì Dữ Liệu SQLite

### 9.1. Khay Hệ Thống (System Tray) & Đèn LED Trạng Thái
Biểu tượng khay hệ thống hiển thị hình ảnh máy chủ NAS công nghiệp thu nhỏ với 4 trạng thái màu đèn LED trực quan:
- **Xanh lục (Emerald)**: Hệ thống sẵn sàng (Idle / Online), lịch trình hoạt động bình thường.
- **Xanh dương (Cobalt)**: Đang truyền tải dữ liệu hoặc đang kiểm tra SHA-256 (Running).
- **Vàng hổ phách (Amber)**: Cảnh báo mạng chập chờn, đang thử lại kết nối (Retry Backoff) hoặc dung lượng đĩa NAS > 90%.
- **Đỏ thẫm (Crimson)**: Mất kết nối NAS hoặc tác vụ thất bại (Error).

#### Menu Chuột Phải:
- **🖥️ Mở Bảng Điều Khiển**: Hiện lại cửa sổ ứng dụng chính.
- **🚀 Chạy Tất Cả Tác Vụ Ngay**: Ép chạy ngay lập tức toàn bộ các tác vụ sao lưu đang bật.
- **⏸️ Tạm Dừng Tất Cả**: Tạm ngưng phiên truyền tải hiện tại để ưu tiên băng thông mạng cho việc khác.
- **🔒 Đóng & Làm Trắng Zalo Ngay**: Đóng Zalo Desktop, đồng bộ kiểm chứng SHA-256 lên NAS và làm trắng PC về màn hình QR trống.
- **🔓 Khôi Phục Zalo Từ NAS**: Tải toàn bộ dữ liệu Zalo từ NAS về PC và kiểm chứng toàn vẹn.
- **✕ Thoát Ứng Dụng**: Dừng các tác vụ chạy ngầm và đóng hẳn ứng dụng.

---

### 9.2. Bảo Trì Cơ Sở Dữ Liệu Catalog (SQLite VACUUM)
Dữ liệu lưu trữ lịch sử truyền tải được ghi vào SQLite chạy ở chế độ **WAL (Write-Ahead Logging)** cho tốc độ cao và khả năng phục hồi dữ liệu vượt trội khi mất điện đột ngột.
- Để thu gọn kích thước tệp cơ sở dữ liệu và dọn dẹp các bản ghi cũ, vào thẻ **Cài Đặt** > Mục **4. Bảo Trì Cơ Sở Dữ Liệu Catalog**.
- Nhấn **"🧹 Tối Ưu Hóa & Dọn Dẹp Catalog (VACUUM)"**. Hệ thống sẽ tối ưu hóa chỉ mục và giải phóng dung lượng ổ cứng trong chưa đầy 1 giây.

---

## 10. Xử Lý Sự Cố & Câu Hỏi Thường Gặp (Troubleshooting & FAQs)

### Q1: Tại sao kiểm tra kết nối SMB báo lỗi "Connection Timed Out" hoặc "Access Denied"?
- **Nguyên nhân 1**: Cổng `445` bị chặn bởi Windows Defender Firewall hoặc phần mềm diệt virus bên thứ 3. Hãy mở cổng 445 cho mạng Private Network.
- **Nguyên nhân 2**: Bạn chưa gán quyền truy cập cho tài khoản. Trên DSM, vào **Control Panel** > **Shared Folder** > Chọn thư mục chia sẻ > **Edit** > Thẻ **Permissions** > Đảm bảo tài khoản người dùng có quyền **Read/Write**.

### Q2: Quá trình tính mã băm SHA-256 có làm chậm máy tính không?
- **Trả lời**: Không. Ứng dụng triển khai cơ chế **Single-Pass Chunk Streaming** (tính toán mã băm cuốn chiếu theo từng khối 1MB trong luồng tải lên). Quá trình này tiêu tốn dưới 2% CPU trung bình và không gây giật lag khi bạn chơi game hay làm việc văn phòng.

### Q3: Tệp bị khóa bởi phần mềm khác (ví dụ file Word/Excel đang mở) thì sao?
- **Trả lời**: Nếu một tệp bị chương trình khác chiếm dụng độc quyền (`Sharing Violation`), ứng dụng sẽ không dừng toàn bộ tiến trình. Tệp đó sẽ được ghi nhận trạng thái bỏ qua tạm thời, ứng dụng sẽ tiếp tục sao lưu các tệp tiếp theo và tự động thử lại tệp bị khóa ở cuối phiên sao lưu.

### Q4: Làm sao để ứng dụng tự khởi động cùng Windows mà không hiện cửa sổ làm phiền?
- **Trả lời**: Vào thẻ **Cài Đặt (Settings)** > Tích chọn **"Tự động khởi động cùng Windows (chạy ngầm dưới System Tray)"** và **"Thu nhỏ xuống Khay Hệ Thống khi bấm nút Đóng [✕]"**. Khi bật máy tính, ứng dụng sẽ lặng lẽ thu gọn vào khay hệ thống cạnh đồng hồ Windows.

### Q5: Khi dùng "Sao Lưu & Làm Trắng Zalo", nếu giữa chừng bị mất mạng thì dữ liệu Zalo trên PC có bị mất không?
- **Trả lời**: Tuyệt đối không. Nhờ nguyên lý **Zero-Failure Barrier**, hệ thống chỉ xóa dữ liệu trên PC sau khi 100% tệp tin và `vault_manifest.json` đã tải lên và khớp mã băm SHA-256 trên NAS. Nếu mạng bị rớt hoặc NAS gặp sự cố, tiến trình dừng lại ngay và dữ liệu PC vẫn còn nguyên vẹn.

### Q6: Tailscale trên máy tính chưa cài đặt thì Zalo Privacy Vault có hoạt động không?
- **Trả lời**: Có. Nếu bạn sử dụng mạng LAN nội bộ hoặc VPN khác, **Zalo Privacy Vault** vẫn hoạt động hoàn toàn bình thường với NAS Synology. Chỉ cần tắt công tắc **Tailscale Stealth Watchdog** nếu bạn không dùng Tailscale VPN.

---

*Tài liệu được biên soạn và bảo trì bởi Đội ngũ Kỹ thuật & DevOps của dự án Synology Backup Pro (v1.1.0).*
