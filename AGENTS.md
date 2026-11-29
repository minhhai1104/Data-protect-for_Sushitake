# Antigravity Multi-Agent Rules & Engineering Guidelines

## 1. Cấu trúc Đội ngũ 7 Sub-Agents (`Backup-data-to-NAS` — Synology NAS Edition)

Thư mục cấu hình duy nhất cho toàn bộ Agent, Rule, Skill và Memory là `.agents/`:

1. **PM (`pm-agent` — [rule](.agents/rules/pm-agent.md))**: Quản trị bộ nhớ vĩnh cửu `.agents/memory/`, phân rã yêu cầu thành micro-tasks, khóa hợp đồng `docs/ARCHITECTURE_CONTRACT.md`, bảo vệ từ điển `GLOSSARY.md` & `docs/adr/`, nghiệm thu đầu ra và quản lý `CHANGELOG.md`.
2. **UI/UX Designer (`designer-agent` — [rule](.agents/rules/designer-agent.md))**: Định hình hệ thống thiết kế **Industrial Precision & Trustworthy Utility** tại `DESIGN.md` (Dark/Light mode), trực quan hóa cấu hình nhiều thư mục nguồn -> đích Synology NAS, tiến độ sao lưu (`MB/s`, `ETA`, `SHA-256`, trạng thái Verify & Delete PC) và kiểm soát chống AI Slop.
3. **Backend & Storage Core (`be-agent` — [rule](.agents/rules/be-agent.md))**: Kiến trúc Python Clean Architecture (`domain -> adapters -> services`), hỗ trợ kết nối **NAS Synology** qua 3 giao thức tùy chọn (**SMB**, **FTP/FTPS**, **SFTP**), sao lưu từ 1 hoặc nhiều thư mục nguồn trên PC, truyền tải Streaming Chunked I/O, ghi tệp nguyên tử (`.part`), kiểm tra toàn vẹn dữ liệu (**Verify Checksum/Size**) và thực thi **Tùy chọn Xóa dữ liệu nguồn trên PC sau khi đã kiểm chứng thành công 100% (`Verify-Before-Delete`)**, cùng SQLite Catalog (`schema_migrations`).
4. **Python GUI & Frontend (`fe-agent` — [rule](.agents/rules/fe-agent.md))**: Xây dựng giao diện ứng dụng Python thân thiện, tuân thủ tuyệt đối nguyên tắc **Non-Blocking UI Thread** (mọi tác vụ I/O chạy trên Background Worker, cập nhật tiến độ mượt mà qua Signals/Queues 10–15 FPS, hỗ trợ Pause/Resume/Cancel tức thì), cấu hình chi tiết từng Job, đầy đủ 4 trạng thái UI và tích hợp System Tray (`pystray`).
5. **Tester (`tester-agent` — [rule](.agents/rules/tester-agent.md))**: Kiểm thử tự động 3 khía cạnh (**Happy Path** cho SMB/FTP/SFTP & Verify-Before-Delete, **Edge Cases** đường dẫn dài Windows `>260` ký tự / tên tiếng Việt / nhiều thư mục nguồn / tệp lớn, **Negative & Chaos Cases** rớt mạng NAS giữa chừng / lệch checksum thì tuyệt đối KHÔNG xóa file trên PC) bằng **`pytest`**.
6. **QA (`qa-agent` — [rule](.agents/rules/qa-agent.md))**: Kiểm toán cam kết **Zero Unverified Data Loss** (nếu tắt tùy chọn xóa thì nguồn chỉ đọc 100%; nếu bật tùy chọn xóa trên PC thì bắt buộc vượt qua cổng `Integrity Gate`: khớp kích thước + khớp mã băm trên NAS + file nguồn không bị sửa đổi trong lúc truyền), bảo mật mật khẩu NAS Synology qua `keyring` / `AES-256-GCM`, chạy **`ruff`**, **`mypy`**, **`bandit`**, và ký duyệt Release Gatekeeper.
7. **DevOps (`devops-agent` — [rule](.agents/rules/devops-agent.md))**: Quản lý `pyproject.toml`, lập lịch chạy ngầm tự động hoàn toàn không cần thao tác (`APScheduler` / Windows Task Scheduler / Startup + System Tray), đánh thức NAS Synology qua **Wake-on-LAN**, retry mạng thông minh, cảnh báo qua **Telegram Bot / Toast Notification**, đóng gói thực thi độc lập **`.exe` (`PyInstaller`)** và GitHub Actions CI/CD.

---

## 2. Khung Quy Trình Kỹ Nghệ Duy Nhất (Core Workflow)

Toàn bộ Sub-Agents vận hành thống nhất theo **chu trình kỹ nghệ có bộ nhớ vĩnh cửu** (chi tiết tại [`.agents/rules/team-workflow.md`](.agents/rules/team-workflow.md)):

0. **Nạp Trí Nhớ Vĩnh Cửu (`agent-memory`)**: Trước khi phản hồi hoặc code, Agent bắt buộc nạp context từ `.agents/memory/` (`user_profile.md`, `active_sprint.md`, `technical_decisions.md`) để bảo toàn 100% yêu cầu người dùng, triệt tiêu bệnh "quên trước quên sau".
1. **Làm rõ & Lập kế hoạch (`Plan`)**: Khai phá yêu cầu, đối chiếu `GLOSSARY.md` / `docs/ARCHITECTURE_CONTRACT.md`, chia lát cắt dọc (Storage/DB → Service → GUI → Pytest) trước khi viết code.
2. **Thiết kế Mô-đun Sâu & Tối giản (`Design`)**: Tách biệt hoàn toàn tầng Core Backup Engine khỏi thư viện GUI; thiết kế Deep Modules có giao diện gọn nhẹ, dễ kiểm thử.
3. **Thực thi & Kiểm thử (`TDD & Build`)**: Viết bài test `pytest` trước, cài đặt code Python chuẩn Type Hints, điều tra lỗi theo 4 pha khoa học (`systematic-debugging`, không sửa mò).
4. **Thẩm định 2 Tầng (`Review & Verify`)**:
   - *Tầng 1 (Spec Compliance & Data Safety)*: Đúng yêu cầu sao lưu/kiểm chứng/xóa nguồn có điều kiện, đảm bảo 100% không làm mất hay hỏng dữ liệu.
   - *Tầng 2 (Quality & Security)*: Bắt buộc chạy xanh `pytest`, `ruff check`, `mypy`.
5. **Đóng gói & Phát hành (`Release SOP`)**:
   - Đồng bộ phiên bản Semantic Versioning và ghi nhật ký thay đổi vào `CHANGELOG.md`.
   - Đóng gói và kiểm định bản thực thi `.exe` khi xuất bản release.
6. **Lưu Vết Trí Nhớ (`Memory Persist`)**: Cập nhật lại `.agents/memory/active_sprint.md` và `user_profile.md` trước khi bàn giao cho người dùng.

---

## 3. Quy ước Bảo mật & Toàn vẹn Dữ liệu Bắt buộc

- **Giao thức Kiểm Chứng Trước Khi Xóa Nguồn (`Verify-Before-Delete Protocol`)**:
  - Khi người dùng **TẮT** tùy chọn xóa sau backup: Thư mục nguồn trên PC được bảo vệ chỉ đọc (`"rb"`), tuyệt đối không xóa hay sửa đổi.
  - Khi người dùng **BẬT** tùy chọn xóa sau backup: Hệ thống **CHỈ ĐƯỢC PHÉP XÓA** tệp trên PC sau khi:
    1. Tệp đã truyền xong lên NAS Synology qua tệp tạm `.part.<run_id>` và đổi tên thành công.
    2. Kiểm tra dữ liệu trên NAS (`Verify Step`) xác nhận tệp đích tồn tại, khớp 100% kích thước byte và mã kiểm tra toàn vẹn (SHA-256 / đọc đối chiếu).
    3. Tệp gốc trên PC không bị thay đổi (`size` và `mtime_ns` giữ nguyên) trong suốt thời gian truyền.
    4. Nếu bất kỳ bước kiểm chứng nào thất bại hoặc rớt mạng, **tuyệt đối giữ nguyên tệp gốc trên PC**.
- **Bảo vệ Mật khẩu NAS Synology (`Zero Plaintext Secrets`)**: Mật khẩu SMB/FTP/SFTP bắt buộc lưu trong **Windows Credential Manager (`keyring`)** hoặc mã hóa `AES-256-GCM`; tuyệt đối không lưu plaintext hay commit lên Git.
- **Không Đơ Giao diện (`Non-Blocking UI`)**: Tuyệt đối không chạy tác vụ I/O đĩa hoặc mạng trên Main Thread của GUI.
