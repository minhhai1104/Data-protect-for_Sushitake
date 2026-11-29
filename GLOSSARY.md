# Backup-data-to-NAS (Synology NAS Edition) — Domain Glossary

Tài liệu định nghĩa thống nhất ngôn ngữ miền nghiệp vụ (Ubiquitous Language) cho ứng dụng sao lưu dữ liệu từ PC Windows sang thiết bị **NAS Synology**, tích hợp kiểm chứng toàn vẹn hai lớp, tùy chọn dọn dẹp dữ liệu nguồn an toàn, vận hành tự động không chạm và két sắt ẩn dữ liệu Zalo tức thì (`Zalo Privacy Vault`).

---

## 1. Kết Nối & Cấu Hình Tác Vụ (Connection & Job Configuration)

**NAS Profile (`NasProfile`)**:
Hồ sơ định danh và thông số kết nối đến một thiết bị NAS Synology cụ thể (bao gồm địa chỉ Host/IP hoặc Tailscale IP, giao thức `SMB`, `FTP/FTPS` hoặc `SFTP`, cổng, tài khoản, địa chỉ MAC phục vụ Wake-on-LAN và khóa tham chiếu mật khẩu trong Windows Credential Manager).
_Avoid_: Server Config, Account, Host Info

**Storage Adapter (`StorageAdapter`)**:
Cổng giao tiếp trừu tượng chuẩn hóa các thao tác đọc, ghi luồng, kiểm tra thuộc tính và đổi tên nguyên tử trên đích lưu trữ, cho phép lõi sao lưu vận hành đồng nhất bất kể giao thức bên dưới là SMB, FTP/FTPS hay SFTP.
_Avoid_: Network Client, Connector, Driver

**Backup Job (`BackupJob`)**:
Một đơn vị tác vụ sao lưu hoàn chỉnh do người dùng định nghĩa, kết hợp một `NAS Profile`, danh sách một hoặc nhiều `Folder Mapping`, bộ quy tắc lọc `Filter Rule`, chính sách kiểm chứng & xóa nguồn `Verify-Before-Delete`, lịch chạy `Zero-Touch Schedule` và hành động hậu kiểm `Post-Backup Action`.
_Avoid_: Task, Sync Profile, Routine

**Folder Mapping (`FolderMapping`)**:
Một cặp ánh xạ một-một từ một thư mục nguồn trên PC Windows sang một thư mục đích tương ứng trên NAS Synology thuộc phạm vi một `Backup Job`.
_Avoid_: Path Pair, Directory Link, Mount Point

**Incremental Smart Copy (`INCREMENTAL_TREE`)**:
Chế độ tổ chức đích giữ nguyên cấu trúc cây thư mục gốc và chỉ truyền các tệp mới hoặc có thay đổi so với bản đã lưu trên NAS Synology, bỏ qua các tệp trùng khớp hoàn toàn.
_Avoid_: Mirror Sync, Overwrite Copy

**Date-Stamped Archive (`DATE_STAMPED`)**:
Chế độ tổ chức đích tự động gom toàn bộ dữ liệu của phiên sao lưu vào một thư mục con đóng dấu ngày tháng (`YYYY-MM-DD` hoặc `YYYY-MM-DD_HHMMSS`) trên NAS Synology.
_Avoid_: Snapshot Folder, Daily Bucket

**Smart Filter Rule (`FilterRule`)**:
Tập hợp tiêu chí sàng lọc tệp trước khi sao lưu, bao gồm danh sách mẫu loại trừ (`*.tmp`, `~$*`, `Thumbs.db`, `node_modules`), giới hạn phần mở rộng tệp được phép và điều kiện độ tuổi tệp tối thiểu (`older_than_days`).
_Avoid_: Ignore List, File Mask

---

## 2. Toàn Vẹn Dữ Liệu & Dọn Nguồn Có Điều Kiện (Data Integrity & Conditional Source Cleanup)

**Source File Snapshot (`SourceFileSnapshot`)**:
Bản chụp trạng thái bất biến của tệp nguồn trên PC (`size_bytes`, `mtime_ns`, và đường dẫn tuyệt đối) ngay tại thời điểm bắt đầu đọc luồng truyền tải, dùng làm mốc đối chiếu để phát hiện tệp bị phần mềm khác sửa đổi giữa chừng.
_Avoid_: File Metadata, Initial Stat

**Staging File (`.part.<run_id>`)**:
Tệp tạm trên NAS Synology nhận dữ liệu luồng đang truyền tải trước khi hoàn tất kiểm tra và đổi tên nguyên tử sang tên tệp chính thức, đảm bảo không bao giờ để lại tệp đích bị cắt cụt nếu đứt mạng.
_Avoid_: Temp File, Incomplete File

**Two-Layer Integrity Gate (`Integrity Gate`)**:
Cổng kiểm định hai lớp bắt buộc sau khi truyền tệp lên NAS Synology: Lớp 1 xác minh tệp đích tồn tại và khớp 100% kích thước byte (`remote_size == source_size`); Lớp 2 xác minh mã băm `SHA-256` của dữ liệu trên NAS khớp tuyệt đối với mã băm tính từ luồng nguồn.
_Avoid_: Hash Check, Simple Verify

**Verify-Before-Delete**:
Giao thức an toàn dữ liệu quy định hệ thống chỉ được phép xóa tệp gốc trên PC khi và chỉ khi tệp đó đã vượt qua `Two-Layer Integrity Gate` 100% trên NAS Synology VÀ trạng thái tệp trên PC vẫn khớp tuyệt đối với `Source File Snapshot` ban đầu.
_Avoid_: Move File, Cut-and-Paste, Auto-Delete

**Skeleton Retention (`keep_folder_structure`)**:
Chế độ dọn dẹp nguồn chỉ xóa các tệp dữ liệu đã kiểm chứng thành công nhưng giữ nguyên toàn bộ khung cây thư mục rỗng trên PC để các phần mềm nghiệp vụ khác vẫn tiếp tục xuất dữ liệu mới vào đúng đường dẫn.
_Avoid_: Keep Empty Dirs, Folder Preserve

---

## 3. Chế Độ Vận Hành, Lập Lịch & Hậu Xử Lý (Execution, Scheduling & Post-Actions)

**Job Run (`JobRun`)**:
Một phiên thực thi cụ thể của một `Backup Job` tại một thời điểm (kích hoạt bằng tay, theo lịch hoặc chạy bù), ghi nhận đầy đủ thống kê tốc độ, dung lượng, trạng thái kiểm chứng và nhật ký từng tệp.
_Avoid_: Execution, Session, Backup Instance

**Dry-Run Preview (`Dry-Run`)**:
Chế độ chạy mô phỏng chỉ quét thư mục nguồn, áp dụng `Smart Filter Rule` và đối chiếu với NAS Synology để xuất bảng dự kiến danh sách tệp sẽ sao chép, bỏ qua hoặc xóa trên PC mà không thực hiện bất kỳ thao tác ghi hay xóa thực tế nào.
_Avoid_: Test Run, Simulation

**One-Click Restore (`Restore`)**:
Quy trình khôi phục dữ liệu chiều ngược lại từ NAS Synology về thư mục chỉ định trên PC Windows kèm kiểm tra chống trượt đường dẫn (Path Traversal Protection) và xác minh toàn vẹn SHA-256.
_Avoid_: Download, Reverse Sync

**Zero-Touch Schedule (`ScheduleConfig`)**:
Cơ chế lập lịch tự động kép kết hợp trình chạy ngầm trên khay hệ thống (System Tray) và Windows Task Scheduler để tự động thực thi `Backup Job` hoàn toàn không cần tương tác của người dùng.
_Avoid_: Cron Job, Timer

**Missed-Run Catch-up**:
Cơ chế tự động phát hiện phiên sao lưu bị bỏ lỡ do PC tắt máy vào đúng giờ hẹn và kích hoạt chạy bù ngay khi PC khởi động lại và có kết nối mạng tới NAS Synology.
_Avoid_: Delayed Run, Overdue Retry

**Wake-on-LAN (`WoL`)**:
Gói tin Magic Packet phát qua mạng nội bộ để đánh thức thiết bị NAS Synology đang ở chế độ ngủ trước khi bắt đầu phiên sao lưu tự động.
_Avoid_: Remote Power On, Ping Wake

**Post-Backup Shutdown (`PostActionConfig`)**:
Hành động nguồn hệ thống tự động thực thi trên PC sau khi `Job Run` hoàn tất (Tắt máy `SHUTDOWN`, Ngủ đông `HIBERNATE`, hoặc Ngủ `SLEEP`), luôn đi kèm thông báo Telegram trước khi ngắt và hộp thoại đếm ngược 60 giây.
_Avoid_: Auto Power-Off, Force Shutdown

**60-Second Countdown Guard**:
Hộp thoại cảnh báo hiển thị đếm ngược 60 giây trên màn hình trước khi thực thi `Post-Backup Shutdown`, cho phép người dùng bấm hủy tức thì nếu đang ngồi làm việc trên máy.
_Avoid_: Shutdown Prompt, Timer Alert

---

## 4. Két Sắt Bảo Mật Không Gian Zalo (`Zalo Privacy Vault` — v1.1.0)

**Zalo Privacy Vault (`ZaloVaultConfig` / `ZaloVaultService`)**:
Phân hệ chuyên trách quản lý chu trình đồng bộ toàn bộ dữ liệu Zalo PC (cơ sở dữ liệu tin nhắn, phiên đăng nhập, bộ nhớ đệm ảnh và thư mục tệp nhận về) lên NAS Synology qua mạng Tailscale/LAN, làm trắng dấu vết trên PC và khôi phục nguyên trạng bằng một cú nhấp chuột.
_Avoid_: Zalo Folder Linker, iSCSI Symlink Hack

**Vault Manifest (`VaultManifest` / `VaultManifestEntry`)**:
Tệp chỉ mục nguyên tử (`vault_manifest.json`) lưu trữ trên NAS Synology ghi nhận danh sách đầy đủ các tệp thuộc 3 phân vùng Zalo (`appdata_roaming`, `appdata_local`, `received_files`) kèm kích thước byte, mốc thời gian `mtime_ns` và mã băm `SHA-256` để đảm bảo khôi phục chính xác 100%.
_Avoid_: File Index, Backup List

**Sync-and-Wipe**:
Quy trình khóa an toàn gồm 6 bước: đóng tiến trình `Zalo.exe`, đồng bộ biến thiên toàn bộ dữ liệu Zalo lên NAS Synology, kiểm chứng `Two-Layer Integrity Gate` (`Size + SHA-256`) đạt 100% cho mọi tệp, ghi `Vault Manifest`, và xóa vĩnh viễn toàn bộ dữ liệu Zalo trên PC.
_Avoid_: Move Zalo, Cut Zalo Data

**Clean Wipe State (`WIPED_CLEAN`)**:
Trạng thái máy tính sau khi hoàn tất `Sync-and-Wipe` hoặc `Emergency Offline Wipe`: toàn bộ cơ sở dữ liệu chat, phiên đăng nhập, cache và tệp đính kèm Zalo đã bị xóa sạch khỏi ổ cứng PC nhưng các thư mục gốc rỗng vẫn tồn tại hợp lệ để khi mở Zalo lên chỉ hiển thị màn hình Quét mã QR trống trơn như vừa cài mới.
_Avoid_: Broken Symlink State, Unmounted Drive

**Emergency Offline Wipe**:
Chế độ xóa trắng khẩn cấp toàn bộ dữ liệu Zalo trên PC ngay lập tức khi không có kết nối mạng tới NAS Synology (chấp nhận chỉ giữ bản sao lưu gần nhất đã có trên NAS), yêu cầu người dùng xác nhận rõ ràng trước khi thực thi.
_Avoid_: Force Delete, Unsafe Wipe

**Tailscale Stealth Watchdog**:
Bộ giám sát nền kiểm tra định kỳ trạng thái kết nối mạng Tailscale và khả năng kết nối tới NAS Synology để hiển thị cảnh báo hoặc tự động kích hoạt chế độ bảo vệ không gian Zalo theo cấu hình người dùng.
_Avoid_: VPN Poller, Ping Checker

---

## 5. Két Mã Hóa Đa Thư Mục, Phục Hồi Khẩn Cấp & Cloud Relay Động (`DATA PROTECT v3.0`)

**Streaming Chunked AEAD (`DPV2`)**:
Định dạng tệp két mã hóa thế hệ mới chia luồng dữ liệu thành từng khối cố định 4 MB để nén thông minh và mã hóa AES-256-GCM trực tiếp ra đĩa, giữ mức sử dụng RAM luôn dưới 64 MB bất kể kích thước thư mục gốc (10 GB – 100+ GB).
_Avoid_: In-Memory Zip Blob

**Dual-Slot Envelope Encryption & Master Recovery Key**:
Cơ chế bọc khóa giải mã `DEK` bằng hai khe khóa độc lập: Slot 1 gắn với phần cứng DPAPI (`MachineGuid`) để mở nhanh 1 chạm hàng ngày, và Slot 2 gắn với **Mã Khôi Phục Khẩn Cấp (`Master Recovery Key`)** giúp chủ nhân giải mã toàn bộ két từ ổ D hoặc NAS Synology khi hỏng ổ C hay cài lại Windows.
_Avoid_: Hardware-Only Trap

**Zero-Failure Barrier**:
Rào chắn an toàn bắt buộc trước bước làm sạch PC: nếu có bất kỳ 1 tệp nguồn nào bị lỗi đọc (`PermissionError`/`OSError`) hoặc thay đổi thuộc tính (`size`/`mtime_ns`) trong lúc đóng gói két, toàn bộ lệnh xóa tệp trên PC bị hủy bỏ tức thì.
_Avoid_: Best-Effort Wipe

**Zero-Touch Cloud Config Sync**:
Cơ chế ứng dụng Desktop tự động đẩy `Bot Token` và `Chat ID` mới lên `DATA_PROTECT_KV` của Cloudflare Worker qua API xác thực `X-Relay-Secret`, đồng thời Worker tự động gọi `setWebhook` với Telegram mà không cần thao tác trên Cloudflare Dashboard.
_Avoid_: Manual Env Editing

**Dynamic Fleet Registry (`devices:registry`)**:
Sổ bộ thiết bị lưu trên Cloudflare KV tự động ghi danh không giới hạn số lượng máy tính (`PC Việt Trì`, `PC Vĩnh Phúc`, `PC Bắc Ninh`...) ngay khi kết nối, phục vụ hiển thị bàn phím động cho lệnh `/khoa`, `/status` và quản lý thiết bị `/may` trên Telegram.
_Avoid_: Hardcoded Device List

