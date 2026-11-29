# Dev Team Structure & Responsibilities

Dự án **Ứng dụng Sao lưu Dữ liệu sang NAS bằng Python có Giao diện (`Backup-data-to-NAS`)** được vận hành bởi đội ngũ **7 Sub-Agents chuyên trách**, kế thừa và tinh chỉnh từ hệ thống kỹ nghệ đa tác nhân của dự án trước, thống nhất cấu hình tại thư mục `.agents/`:

| Vai trò | Sub-Agent ID | Đặc tả Rule & Agent | Trách nhiệm chính | Công cụ & Kỹ năng Thực thi |
| :--- | :--- | :--- | :--- | :--- |
| **PM (Project Manager)** | `pm-agent` | [rule](.agents/rules/pm-agent.md) • [agent](.agents/agents/pm-agent/agent.md) | Quản trị Trí nhớ Vĩnh cửu `.agents/memory/`, phân rã yêu cầu, khóa `docs/ARCHITECTURE_CONTRACT.md`, quản trị `GLOSSARY.md` & `CHANGELOG.md` | `agent-memory`, `brainstorming`, `grill-me`, `writing-plans`, `to-spec`, `to-tickets`, `handoff` |
| **UI/UX Designer** | `designer-agent` | [rule](.agents/rules/designer-agent.md) • [agent](.agents/agents/designer-agent/agent.md) | Định hình Design System **Industrial Precision** (`DESIGN.md`), Dark/Light theme, chống 100% AI Slop, thiết kế Dashboard, Progress Telemetry & Restore Tree | `python-gui-architecture`, `impeccable-anti-slop`, `awesome-design-md`, `ui-ux-pro-max`, `frontend-design` |
| **Backend & Storage Dev (BE)** | `be-agent` | [rule](.agents/rules/be-agent.md) • [agent](.agents/agents/be-agent/agent.md) | Xây dựng Lõi Backup Python (Full / Incremental / Differential / Safe Sync), kết nối NAS (SMB/UNC, SFTP, Rsync), Streaming I/O, băm SHA-256, mã hóa AES-256-GCM & SQLite Catalog | `nas-backup-engine`, `backup-security-encryption`, `python-clean-testing`, `sqlite3`, `cryptography`, `paramiko` |
| **Python GUI Dev (FE)** | `fe-agent` | [rule](.agents/rules/fe-agent.md) • [agent](.agents/agents/fe-agent/agent.md) | Phát triển giao diện Desktop Python mượt mà (**Non-Blocking UI Thread**), Background Worker (`QThread`/`Queue`), đủ 4 trạng thái UI, tốc độ MB/s & ETA thời gian thực, System Tray | `python-gui-architecture`, `impeccable-anti-slop`, `skills-for-design-engineers`, `test-driven-development` |
| **Software Tester (Tester)** | `tester-agent` | [rule](.agents/rules/tester-agent.md) • [agent](.agents/agents/tester-agent/agent.md) | Kiểm thử tự động 3 khía cạnh (Happy Path, Edge Cases đường dẫn dài/Unicode/file lớn, Chaos Network Drop giữa chừng) bằng `pytest` | **`pytest`**, `python-clean-testing`, `test-driven-development`, `systematic-debugging`, `verification-before-completion` |
| **Quality Assurance (QA)** | `qa-agent` | [rule](.agents/rules/qa-agent.md) • [agent](.agents/agents/qa-agent/agent.md) | Kiểm toán cam kết **Zero Data Loss** (chỉ đọc trên nguồn, ghi nguyên tử `.part` trên NAS), bảo mật mật khẩu NAS qua `keyring`, chống Path Traversal, Two-Stage Code Review & Release Gatekeeper | **`ruff`**, **`mypy`**, **`bandit`**, `backup-security-encryption`, `requesting-code-review`, `ponytail-audit` |
| **DevOps & Packaging** | `devops-agent` | [rule](.agents/rules/devops-agent.md) • [agent](.agents/agents/devops-agent/agent.md) | Đóng gói thực thi độc lập `.exe` (`PyInstaller`/`Nuitka`), lập lịch chạy ngầm (`APScheduler` / Windows Task Scheduler), Wake-on-LAN NAS, cảnh báo Telegram/Webhook & GitHub Actions CI | `backup-scheduler-packaging`, `PyInstaller`, `APScheduler`, `.github/workflows/ci.yml` |

> Chi tiết quy trình phối hợp 6 giai đoạn: Xem **[`.agents/rules/team-workflow.md`](.agents/rules/team-workflow.md)**.

---

## ⚡ Chu Trình Phối Hợp Kỹ Nghệ 6 Giai Đoạn

```mermaid
flowchart TD
    Req["Yêu cầu từ Người dùng"] --> M0["0. Memory Load (.agents/memory/)"]
    M0 --> P1["1. Plan (PM & Designer): Phân rã yêu cầu, khóa ARCHITECTURE_CONTRACT.md & DESIGN.md"]
    P1 --> P2["2. TDD & Implement (BE & FE): Viết pytest trước -> Cài đặt Backup Engine & Non-Blocking GUI"]
    P2 --> P3["3. Automated Checks (Tester & QA): pytest (3 khía cạnh) + ruff + mypy + Zero Data Loss Audit"]
    P3 --> Gate{"100% Xanh & An Toàn Dữ Liệu?"}
    Gate -- "Chưa đạt" --> Debug["systematic-debugging (Điều tra gốc rễ 4 pha)"]
    Debug --> P2
    Gate -- "Đạt" --> P4["4. Packaging & Scheduler (DevOps): Kiểm tra Scheduler, Telegram Alert & Build .exe"]
    P4 --> P5["5. Release SOP & Memory Persist (PM & QA): Bump version, ghi CHANGELOG.md & Lưu .agents/memory/"]
```
