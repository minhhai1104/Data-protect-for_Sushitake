---
version: 3.0.0
name: data-protect-v3-design-spec
description: "Đặc tả hệ thống thiết kế giao diện DATA PROTECT v3.0 theo chuẩn 'One Glance, One Action' (Carbon Obsidian & Clean Daylight): không hộp lồng hộp, icon vector đơn sắc, nút hành động ngữ cảnh duy nhất theo trạng thái, thanh đáy 36px thu gọn nhật ký, và hợp nhất Kết Nối & Từ Xa."

theme:
  mode_default: "dark"
  modes_supported: ["dark", "light"]

colors:
  # Dark Mode (Carbon Slate - Bảng màu mặc định tối ưu theo dõi ban đêm)
  dark:
    canvas: "#0B0F17"             # Nền tổng thể cửa sổ chính (Deep Carbon Slate)
    surface-base: "#111827"       # Bề mặt container chính / Sidebar / Card cấp 1
    surface-card: "#161F30"       # Thẻ Backup Job Card / Panel phụ
    surface-elevated: "#1E293B"   # Modal popup / Dialog / Tooltip / Context menu
    surface-inset: "#080C14"      # Vùng nhập liệu, Log viewer, Progress track lõm
    border-subtle: "#1F293D"      # Đường viền ngăn cách tinh tế 1px
    border-strong: "#334155"      # Viền thẻ card khi hover hoặc active
    border-focus: "#3B82F6"       # Viền sáng chỉ báo bàn phím (Keyboard focus ring)
    
    # Typography Colors (Dark Mode - WCAG 2.1 AA/AAA compliant)
    ink-primary: "#F8FAFC"        # Văn bản tiêu đề, số liệu chính (Tương phản 15.2:1)
    ink-secondary: "#CBD5E1"      # Nhãn mục, nội dung diễn giải (Tương phản 10.4:1)
    ink-muted: "#94A3B8"          # Chú thích phụ, metadata, timestamp (Tương phản 5.8:1)
    ink-tertiary: "#64748B"       # Placeholder, đường dẫn ẩn, trạng thái vô hiệu

  # Light Mode (Clean Paper / Alabaster - Sắc nét cho môi trường văn phòng sáng)
  light:
    canvas: "#F8FAFC"             # Nền trắng xám sạch sẽ
    surface-base: "#FFFFFF"       # Bề mặt thẻ card / Container
    surface-card: "#F1F5F9"       # Bề mặt thẻ con / Khu vực thông số
    surface-elevated: "#FFFFFF"   # Hộp thoại nổi / Dropdown menu
    surface-inset: "#E2E8F0"      # Vùng log, ô input lõm
    border-subtle: "#E2E8F0"      # Viền mờ ngăn cách
    border-strong: "#CBD5E1"      # Viền thẻ card
    border-focus: "#2563EB"       # Viền tiêu điểm bàn phím
    
    # Typography Colors (Light Mode)
    ink-primary: "#0F172A"        # Văn bản than chì đậm (Tương phản 14.8:1)
    ink-secondary: "#334155"      # Nội dung chính
    ink-muted: "#64748B"          # Chú thích phụ
    ink-tertiary: "#94A3B8"       # Chữ mờ / Placeholder

  # Semantic Status Colors (Màu sắc trạng thái nghiệp vụ bất biến)
  semantic:
    # Emerald (An toàn / Hoàn tất / Trực tuyến / Checksum Khớp 100%)
    success: "#10B981"
    success-hover: "#059669"
    success-subtle: "rgba(16, 185, 129, 0.12)"
    success-border: "#059669"

    # Cobalt (Đang truyền tải / Quét tệp / Đang đồng bộ / Chạy ngầm)
    info: "#3B82F6"
    info-hover: "#2563EB"
    info-subtle: "rgba(59, 130, 246, 0.12)"
    info-border: "#2563EB"

    # Amber Gold (Cảnh báo / Thử lại mạng / Ổ NAS > 80% / Tệp đang mở)
    warning: "#F59E0B"
    warning-hover: "#D97706"
    warning-subtle: "rgba(245, 158, 11, 0.12)"
    warning-border: "#D97706"

    # Crimson Red (Mất kết nối NAS / Checksum Mismatch / Lỗi thẩm tra xóa)
    danger: "#EF4444"
    danger-hover: "#DC2626"
    danger-subtle: "rgba(239, 68, 68, 0.12)"
    danger-border: "#DC2626"

    # Neutral Slate (Chờ / Vô hiệu / Bỏ qua do không đổi)
    neutral: "#64748B"
    neutral-subtle: "rgba(100, 116, 139, 0.12)"

typography:
  font-family-sans: "Segoe UI Variable, Inter, -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif"
  font-family-mono: "JetBrains Mono, Cascadia Code, Consolas, 'SF Mono', monospace"
  
  # Type Hierarchy
  display-xl:
    fontSize: "36px"
    fontWeight: "700"
    lineHeight: "1.2"
    letterSpacing: "-0.02em"
  display-lg:
    fontSize: "24px"
    fontWeight: "700"
    lineHeight: "1.25"
    letterSpacing: "-0.015em"
  title-md:
    fontSize: "18px"
    fontWeight: "600"
    lineHeight: "1.3"
    letterSpacing: "-0.01em"
  body-md:
    fontSize: "14px"
    fontWeight: "400"
    lineHeight: "1.5"
    letterSpacing: "0"
  body-sm:
    fontSize: "12px"
    fontWeight: "400"
    lineHeight: "1.4"
    letterSpacing: "0"
  caption:
    fontSize: "11px"
    fontWeight: "500"
    lineHeight: "1.3"
    letterSpacing: "0.02em"
  telemetry-metric:
    fontFamily: "mono"
    fontSize: "16px"
    fontWeight: "600"
    lineHeight: "1.2"
    features: "tabular-nums"
  telemetry-log:
    fontFamily: "mono"
    fontSize: "12px"
    fontWeight: "400"
    lineHeight: "1.5"
    features: "tabular-nums"

radii:
  none: "0px"
  xs: "4px"     # Tag trạng thái, Checkbox, Icon container nhỏ
  sm: "6px"     # Nút bấm phụ, ô nhập liệu
  md: "8px"     # Nút bấm chính, Progress bar, Card nhỏ
  lg: "12px"    # Card Job lớn, Dialog Modal, Banner
  xl: "16px"    # Container phân vùng chính
  pill: "9999px"# Huy hiệu trạng thái tròn (Status pill)

spacing:
  xxs: "4px"
  xs: "8px"
  sm: "12px"
  md: "16px"
  lg: "24px"
  xl: "32px"
  xxl: "48px"

components:
  job-card:
    bg-dark: "#161F30"
    bg-light: "#FFFFFF"
    border-dark: "#1F293D"
    border-light: "#E2E8F0"
    radius: "12px"
    padding: "20px"
  button-primary:
    bg: "#3B82F6"
    hover: "#2563EB"
    text: "#FFFFFF"
    radius: "8px"
    padding: "8px 16px"
  button-danger:
    bg: "#EF4444"
    hover: "#DC2626"
    text: "#FFFFFF"
    radius: "8px"
    padding: "8px 16px"
  progress-bar-dual:
    track-bg: "#080C14"
    fill-primary: "#3B82F6"
    fill-verify: "#10B981"
    height: "8px"
    radius: "4px"
---

# TÀI LIỆU ĐẶC TẢ THIẾT KẾ GIAO DIỆN & TRẢI NGHIỆM NGƯỜI DÙNG (`DESIGN.md`)
**Dự án**: Ứng dụng Sao lưu Dữ liệu sang NAS Synology bằng Python (`Backup-data-to-NAS`)  
**Ngôn ngữ Thiết kế**: *Industrial Precision & Trustworthy Utility*  
**Phiên bản Đặc tả**: `1.0.0` (LOCKED & MANDATORY)  
**Đối tượng Bàn giao**: `fe-agent` (Senior Python GUI Engineer), `qa-agent`, `tester-agent`

---

## 1. Triết Lý Thiết Kế: "Industrial Precision & Trustworthy Utility"

Một ứng dụng sao lưu dữ liệu sang thiết bị lưu trữ NAS không thể vận hành như một món đồ chơi trang trí. Khi người dùng giao phó hàng trăm gigabyte ảnh kỷ niệm gia đình, mã nguồn dự án quan trọng hay tài liệu kế toán doanh nghiệp cho một quy trình tự động—đặc biệt khi có tùy chọn giải phóng bộ nhớ PC (**Verify-Before-Delete**)—họ đòi hỏi:
1. **Sự An Tâm Tuyệt Đối (Zero Anxiety)**: Mọi thao tác phải minh bạch, có kiểm chứng 2 lớp trước khi hành động, báo trước rủi ro và không bao giờ có hành động ngầm mờ ám.
2. **Độ Chuẩn Xác Công Nghiệp (Industrial Precision)**: Lấy cảm hứng từ các phần mềm quản trị lưu trữ danh tiếng thế giới như **Synology DSM / Active Backup for Business**, **Veeam Backup & Replication**, và **Linear Desktop**. Mọi chỉ số (`MB/s`, `ETA`, `%`, số tệp, mã SHA-256) phải hiển thị sắc bén, ổn định, không giật lag hay rung lắc giao diện.
3. **Triệt Tiêu 100% "AI Slop"**:
   - **Cấm hoàn toàn**: Gradient tím hồng neon sáo rỗng (`from-purple to-pink`), hiệu ứng phát sáng mờ ảo gây nhức mắt, các nút bấm tròn ủng hình viên thuốc vô nghĩa làm mất không gian làm việc.
   - **Tôn vinh**: Bề mặt Carbon Slate có chiều sâu vật lý, đường viền hairline 1px tinh tế, typography có độ tương phản cao đạt chuẩn **WCAG 2.1 AA/AAA**, và chuyển động vật lý lò xo có chủ đích.

```
┌────────────────────────────────────────────────────────────────────────┐
│                        TRIẾT LÝ THIẾT KẾ CỐT LÕI                       │
│                                                                        │
│   ┌───────────────────────┐             ┌──────────────────────────┐   │
│   │ INDUSTRIAL PRECISION  │  ─────────> │ TRUSTWORTHY UTILITY      │   │
│   │ Số liệu hiển thị tĩnh │             │ Minh bạch 5 bước kiểm thử│   │
│   │ Font Monospace Tabular│             │ Cảnh báo trước khi xóa   │   │
│   │ Đèn tín hiệu trực quan│             │ 60s Hủy tắt máy an toàn  │   │
│   └───────────────────────┘             └──────────────────────────┘   │
└────────────────────────────────────────────────────────────────────────┘
```

---

## 2. Hệ Thống Design Tokens Chuẩn Doanh Nghiệp

### 2.1. Phân Tầng Bề Mặt & Màu Sắc (Surfaces & Elevation Ladder)

Hệ thống hỗ trợ 2 chế độ màu với tỷ lệ tương phản văn bản luôn vượt mức **4.5:1** (tiêu chuẩn WCAG 2.1 AA) và đạt **7:1+** (WCAG AAA) cho các thông số quan trọng.

| Token | Dark Mode (Carbon Slate) | Light Mode (Clean Paper) | Mục Đích Sử Dụng & Quy Tắc Áp Dụng |
| :--- | :--- | :--- | :--- |
| `canvas` | `#0B0F17` | `#F8FAFC` | Nền tổng thể cửa sổ ứng dụng (Root Container). |
| `surface-base` | `#111827` | `#FFFFFF` | Nền thanh Sidebar điều hướng, bảng trạng thái tổng. |
| `surface-card` | `#161F30` | `#F1F5F9` | Thẻ Backup Job Card, khung cấu hình nhóm tùy chọn. |
| `surface-elevated`| `#1E293B`| `#FFFFFF` | Hộp thoại Modal, Dialog kiểm tra kết nối, Popover. |
| `surface-inset` | `#080C14` | `#E2E8F0` | Vùng hiển thị Log cuộn, ô nhập liệu, đường ray Progress lõm. |
| `border-subtle` | `#1F293D` | `#E2E8F0` | Đường kẻ 1px phân tách các khu vực, viền thẻ card mặc định. |
| `border-strong` | `#334155` | `#CBD5E1` | Viền thẻ khi hover, viền ô nhập liệu khi có trỏ chuột. |
| `border-focus`  | `#3B82F6` | `#2563EB` | Vòng sáng tiêu điểm bàn phím (Tab navigation focus ring). |

---

### 2.2. Bảng Màu Ngữ Nghĩa Trạng Thái Nghiệp Vụ (Semantic Status Colors)

Mọi màu sắc trong ứng dụng đều mang ý nghĩa dữ liệu rõ ràng, không sử dụng màu tùy tiện:

```
[ EMERALD #10B981 ] ──> NAS Online | Sao lưu Thành công | SHA-256 Verified 100%
[ COBALT  #3B82F6 ] ──> Đang Quét (Scanning) | Đang Truyền (Uploading) | Đồng bộ
[ AMBER   #F59E0B ] ──> Thử lại mạng NAS | File đang mở | Dung lượng NAS > 80%
[ CRIMSON #EF4444 ] ──> Mất kết nối NAS | Lệch mã băm Checksum | Lỗi thẩm định
```

1. **Emerald Green (`#10B981`)**:
   - Biểu thị sự an toàn tuyệt đối. Đèn NAS trực tuyến, thanh tiến độ kiểm chứng SHA-256 hoàn tất, tệp tin đã sao lưu an toàn sang Synology.
2. **Cobalt Blue (`#3B82F6`)**:
   - Biểu thị hoạt động tích cực của hệ thống. Nút bấm chính, trạng thái đang quét đĩa, thanh tiến trình sao chép chunk dữ liệu.
3. **Amber Gold (`#F59E0B`)**:
   - Cảnh báo người dùng cần chú ý: NAS phản hồi chậm, tự động thử lại lần thứ 2/3 với cơ chế Exponential Backoff, dung lượng ổ đĩa Synology vượt ngưỡng 80%.
4. **Crimson Red (`#EF4444`)**:
   - Báo động đỏ: Mất kết nối mạng tới NAS, phân quyền ghi bị từ chối (`Permission Denied`), sai lệch mã băm kiểm chứng (**hệ thống kích hoạt khóa an toàn, lập tức hủy xóa tệp trên PC**).

---

### 2.3. Hệ Thống Kiểu Chữ (Typography) & Bí Quyết "Zero-Jitter" Tabular Numbers

Trong một phần mềm sao lưu, tốc độ `42.5 MB/s` nhảy thành `108.2 MB/s`, thời gian còn lại `02:15` thành `01:59`, và tỷ lệ `%` cập nhật liên tục 10 lần mỗi giây. Nếu dùng font chữ tỷ lệ thông thường (proportional numbers), các con số có độ rộng khác nhau (số `1` hẹp hơn số `8`) sẽ làm toàn bộ dòng chữ và thanh tiến trình bị rung bần bật (layout jitter).

```
❌ FONT THƯỜNG (JITTER):       11.1 MB/s  ->  88.8 MB/s (Chữ bị giật sang phải)
✅ TABULAR MONOSPACE (TĨNH):   11.1 MB/s  ->  88.8 MB/s (Cố định cột hoàn hảo)
```

**Quy chuẩn áp dụng**:
- **Font Giao diện (UI Sans)**: `Segoe UI Variable` (ưu tiên hàng đầu trên Windows 11), `Inter`, `Segoe UI`, `-apple-system, sans-serif`.
- **Font Số liệu, Đường dẫn & Log (Telemetry Mono)**: Bắt buộc dùng `JetBrains Mono`, `Cascadia Code`, hoặc `Consolas` với tính năng `tabular-nums` (`font-variant-numeric: tabular-nums`).

#### Bảng Tỷ Lệ Cỡ Chữ (Type Scale)

| Phân Loại Token | Kích Thước | Độ Đậm (Weight) | Chiều Cao Dòng | Họ Font & Tính Năng | Ứng Dụng Thực Tế |
| :--- | :--- | :--- | :--- | :--- | :--- |
| `display-xl` | 36px | 700 (Bold) | 1.20 | UI Sans | Đồng hồ đếm ngược 60 giây tắt máy, thông số tổng |
| `display-lg` | 24px | 700 (Bold) | 1.25 | UI Sans | Tiêu đề cửa sổ chính, tên nhóm cấu hình lớn |
| `title-md` | 18px | 600 (SemiBold) | 1.30 | UI Sans | Tên Backup Job Card, Tiêu đề hộp thoại Modal |
| `body-md` | 14px | 400 (Regular) | 1.50 | UI Sans | Nội dung nhãn, văn bản thiết lập, mô tả job |
| `body-sm` | 12px | 400 (Regular) | 1.40 | UI Sans | Chú thích phụ, trạng thái giao thức (SMB/FTP) |
| `caption` | 11px | 500 (Medium) | 1.30 | UI Sans | Tag phân loại, huy hiệu tròn, nhãn phím tắt |
| `telemetry-metric` | 15px | 600 (SemiBold) | 1.20 | **Mono (Tabular)** | Hiển thị `MB/s`, `ETA`, `Tệp 1,420/8,500`, `%` |
| `telemetry-log` | 12px | 400 (Regular) | 1.50 | **Mono (Tabular)** | Bảng nhật ký sao lưu thời gian thực, SHA-256 hex |

---

### 2.4. Thang Đo Khoảng Cách (Spacing Scale) & Bo Góc (Border Radii)

- **Hệ số cơ bản 4px / 8px Grid**:
  - `xxs`: 4px (Khoảng cách giữa icon và chữ số trong badge)
  - `xs`: 8px (Đệm trong ô nhập liệu, khoảng cách giữa các badge)
  - `sm`: 12px (Khoảng cách giữa các nhãn và ô input)
  - `md`: 16px (Đệm chuẩn của button, khoảng cách giữa các hàng form)
  - `lg`: 24px (Đệm trong của Backup Job Card, Dialog Modal)
  - `xl`: 32px (Khoảng cách giữa các phân vùng chức năng lớn)
- **Thang Bo Góc (Border Radius)**:
  - `sm: 6px`: Dành cho ô nhập liệu (Entry), Menu item chuột phải, Badge trạng thái.
  - `md: 8px`: Dành cho tất cả các nút bấm (`Run Now`, `Pause`, `Cancel`, `Save`).
  - `lg: 12px`: Bo góc cho thẻ Card của Backup Job và Hộp thoại Modal nổi.
  - `pill: 9999px`: Dành riêng cho đèn LED tín hiệu kết nối NAS và Tag trạng thái tròn.

---

## 3. Đặc Tả Giao Diện Chi Tiết Cho 6 Màn Hình & Thành Phần

Mọi màn hình được thiết kế hướng tới việc triển khai bằng Python GUI hiện đại (**CustomTkinter** hoặc **PySide6**) với cấu trúc lưới (Grid layout) mạch lạc, đảm bảo không phụ thuộc vào độ phân giải màn hình cố định.

---

### 3.1. Màn Hình 1: Dashboard & Danh Sách Backup Jobs

Đây là trung tâm điều khiển của toàn bộ ứng dụng, nơi người dùng quan sát toàn bộ sức khỏe kết nối NAS, tiến trình sao lưu và danh sách các tác vụ bảo vệ dữ liệu.

```
┌────────────────────────────────────────────────────────────────────────────────────────┐
│ [≡] Synology Backup Pro                                                 [_] [□] [✕]    │
├────────────────────────────────────────────────────────────────────────────────────────┤
│ NAS KẾT NỐI: [●] Synology DS920+ (192.168.1.100 - SMB3) ── 2.4 TB / 4.0 TB [██████░░] │
├────────────────────────────────────────────────────────────────────────────────────────┤
│ TÁC VỤ SAO LƯU (3)                                 [+ Thêm Tác Vụ Mới] [Chạy Tất Cả]   │
│                                                                                        │
│ ┌────────────────────────────────────────────────────────────────────────────────────┐ │
│ │ [● RUNNING] Sao Lưu Ảnh & Video Gia Đình                     [Tạm Dừng] [Hủy Bỏ]   │ │
│ │ ├─ Nguồn (2): D:\FamilyPhotos; E:\GoProFootage -> NAS: /volume1/family_media       │ │
│ │ ├─ Giao thức: SMB3 | Chế độ: Incremental Tree | Xóa nguồn: Chuyển vào Thùng rác    │ │
│ │ ├─ Tiến độ tổng: [████████████████████████░░░░░░░░░░░░] 68% (12.4 GB / 18.2 GB)   │ │
│ │ ├─ Tệp hiện tại: IMG_20261108_1420.CR3 (42.5 MB) [██████████░░] 78%               │ │
│ │ └─ Đo lường: 64.2 MB/s | ETA: 01m 24s | 1,420/2,050 tệp | SHA-256: [Đang kiểm thử]│ │
│ └────────────────────────────────────────────────────────────────────────────────────┘ │
│                                                                                        │
│ ┌────────────────────────────────────────────────────────────────────────────────────┐ │
│ │ [● IDLE] Sao Lưu Mã Nguồn Lập Trình                           [Chạy Thử] [Chạy Ngay]│ │
│ │ ├─ Nguồn (1): G:\DEV -> NAS: /volume1/code_backup                                  │ │
│ │ ├─ Lần chạy gần nhất: Hôm qua lúc 22:00:14 (Thành công - 2,410 tệp - 4.2 GB)       │ │
│ │ ├─ Lịch hẹn: Hàng ngày lúc 22:00 (Tự động chạy bù nếu lỡ hẹn) | Tắt máy PC: Có     │ │
│ │ └─ Thao tác: [Sửa Cấu Hình] [Xem Nhật Ký] [Khôi Phục Dữ Liệu]                       │ │
│ └────────────────────────────────────────────────────────────────────────────────────┘ │
└────────────────────────────────────────────────────────────────────────────────────────┘
```

#### Các Khối Thành Phần Của Dashboard:

1. **Header Trạng Thái NAS Toàn Cục (Global NAS Status Bar)**:
   - Đèn LED tín hiệu sống: Chấm tròn `8px` đổi màu thời gian thực (Xanh Emerald = Trực tuyến; Vàng Amber = Trễ cao/Đang kết nối lại; Đỏ Crimson = Mất kết nối).
   - Tên NAS và IP giao thức: Ví dụ `Synology DS920+ (192.168.1.100 - SMB3)`.
   - Dung lượng NAS: Thanh mini-gauge hiển thị tỷ lệ đã dùng kèm số liệu `2.4 TB / 4.0 TB (60%)`. Nếu vượt quá 85%, thanh chuyển sang màu Vàng Amber; vượt quá 95% chuyển màu Đỏ Crimson.
   - Nút hành động nhanh: Nút "Kiểm tra kết nối" và nút "Thêm tác vụ sao lưu mới (`+ New Job`)".
2. **Thẻ Tác Vụ Sao Lưu (Backup Job Card)**:
   - Mỗi tác vụ là một thẻ `surface-card` với viền `border-subtle` bo góc `12px`.
   - **Thanh tiêu đề thẻ**: Tên tác vụ (VD: `Sao Lưu Ảnh & Video Gia Đình`), huy hiệu giao thức (`SMB`, `SFTP`, hoặc `FTP`), và nhóm nút bấm hành động theo ngữ cảnh:
     - Khi rảnh (IDLE): Nút `Chạy ngay` (màu Cobalt), nút `Chạy thử (Dry-Run)` (màu xám neutral), nút menu ba chấm `...` (Sửa cấu hình, Nhân bản, Xóa).
     - Khi đang chạy (RUNNING): Nút `Tạm dừng` (Pause - Amber) và nút `Hủy bỏ an toàn` (Cancel - Danger).
3. **Thanh Tiến Độ Kép Thời Gian Thực (Dual-Tier Real-Time Progress Bar)**:
   - **Tầng 1 (Tổng thể)**: Chiều cao `8px`, hiển thị tổng khối lượng công việc của cả job (`%`, tổng GB đã truyền trên tổng GB dự kiến).
   - **Tầng 2 (Tệp hiện tại)**: Chiều cao `4px`, hiển thị tiến độ truyền của chính tệp tin đang mở (đặc biệt hữu ích với các tệp video lớn hàng chục GB).
4. **Bảng Đo Lường Telemetry (Telemetry Metrics Strip)**:
   - Bố cục lưới ngang 4 cột sử dụng font `JetBrains Mono` cố định khoảng cách:
     - Cột 1: Tốc độ hiện tại (`64.2 MB/s`).
     - Cột 2: Thời gian dự kiến còn lại (`ETA: 01m 24s`).
     - Cột 3: Bộ đếm tệp (`1,420 / 2,050 tệp`).
     - Cột 4: Trạng thái kiểm chứng mã băm (`SHA-256: Khớp 100%`).

---

### 3.2. Màn Hình 2: Cấu Hình Job Editor / Wizard Toàn Diện

Màn hình cấu hình tác vụ được thiết kế theo dạng khối cuộn (Scrollable Form) với các phân vùng logic chặt chẽ, giúp người dùng thiết lập nhanh chóng mà không bị choáng ngợp.

```
┌────────────────────────────────────────────────────────────────────────┐
│ CẤU HÌNH TÁC VỤ SAO LƯU: "Sao Lưu Ảnh & Video Gia Đình"       [✕ Đóng] │
├────────────────────────────────────────────────────────────────────────┤
│ 1. THÔNG TIN CHUNG & HỒ SƠ NAS                                         │
│    Tên tác vụ: [ Sao Lưu Ảnh & Video Gia Đình                        ] │
│    Hồ sơ NAS:  [ Synology DS920+ (192.168.1.100 - SMB3)        [▼] ] │
│                [+ Tạo Hồ Sơ Mới]  [🔍 Kiểm Tra Kết Nối]                │
├────────────────────────────────────────────────────────────────────────┤
│ 2. ÁNH XẠ THƯ MỤC NGUỒN VÀ ĐÍCH (FOLDER MAPPINGS)                      │
│    ┌─────────────────────────────────────────────────────────────────┐ │
│    │ [✓] D:\FamilyPhotos       -> /family_media/Photos       [Xóa]   │ │
│    │ [✓] E:\GoProFootage       -> /family_media/GoPro_Raw    [Xóa]   │ │
│    └─────────────────────────────────────────────────────────────────┘ │
│    [+ Thêm Thư Mục Nguồn]                                              │
├────────────────────────────────────────────────────────────────────────┤
│ 3. CHẾ ĐỘ SAO LƯU & AN TOÀN XÓA NGUỒN (VERIFY-BEFORE-DELETE)           │
│    Chế độ đích:  (●) Cây thư mục gia tăng (Incremental Tree)           │
│                  ( ) Đóng dấu ngày tháng (Date-Stamped YYYY-MM-DD)     │
│                                                                        │
│    Chính sách dọn dẹp nguồn PC:                                        │
│    (●) GIỮ NGUYÊN 100% (Chế độ chỉ đọc, an toàn nhất)                 │
│    ( ) Chuyển vào Thùng rác Windows (Recycle Bin) sau khi Verify đạt   │
│    ( ) Xóa vĩnh viễn trên PC sau khi Verify đạt                        │
│                                                                        │
│    [✓] Bắt buộc cổng kiểm chứng 2 lớp (Size + SHA-256 Checksum)        │
│    [✓] Giữ nguyên khung thư mục rỗng trên PC (Skeleton Retention)      │
├────────────────────────────────────────────────────────────────────────┤
│ 4. BỘ LỌC THÔNG MINH (SMART FILTERS)                                   │
│    Loại trừ mẫu tệp: [ *.tmp, ~$*, Thumbs.db, node_modules, .git     ] │
│    Chỉ lấy đuôi tệp: [ * (Tất cả)                                    ] │
│    Chỉ xử lý tệp cũ hơn: [ 30 ] ngày (0 = Xử lý toàn bộ)              │
├────────────────────────────────────────────────────────────────────────┤
│ 5. LỊCH HẸN GIỜ & TỰ ĐỘNG HÓA                                          │
│    Loại lịch: ( ) Thủ công  (●) Hàng ngày  ( ) Hàng tuần  ( ) Định kỳ │
│    Thời gian chạy: [ 22 : 00 ] (Giờ máy tính)                          │
│    [✓] Tự động chạy bù nếu máy tính tắt vào giờ hẹn (Missed Run Catch) │
│    [✓] Đánh thức NAS qua mạng (Wake-on-LAN) trước khi chạy             │
│    Hành động sau khi chạy xong: [ Tự động Tắt máy PC (Shutdown) [▼] ]  │
│    [✓] Đếm ngược 60 giây cho phép Hủy tắt máy nếu người dùng còn dùng  │
├────────────────────────────────────────────────────────────────────────┤
│ [Hủy Bỏ]                            [Chạy Thử (Dry-Run)]  [LƯU CẤU HÌNH]│
└────────────────────────────────────────────────────────────────────────┘
```

#### Chi Tiết Các Trường Cấu Hình:
- **Ánh xạ nhiều thư mục nguồn sang thư mục đích con**: Cho phép người dùng gộp nhiều ổ đĩa PC vào đúng cấu trúc phân loại trên NAS mà không phải tạo nhiều Job rườm rà.
- **Cảnh báo Trực quan Về Xóa Nguồn**:
  - Khi người dùng chọn *"Chuyển vào Thùng rác"* hoặc *"Xóa vĩnh viễn"*, giao diện hiển thị ngay một dải cảnh báo màu Vàng/Đỏ:
    > ⚠️ **Quy trình An Toàn Tuyệt Đối**: Tệp chỉ bị xóa sau khi tệp đích trên NAS đã qua kiểm tra toàn vẹn mã băm SHA-256 và tệp gốc trên PC không bị sửa đổi trong lúc tải lên.
- **Nút "Chạy Thử (Dry-Run)" Ngay Trong Form**: Cho phép người dùng kiểm tra danh sách tệp sẽ bị tác động trước khi quyết định lưu cấu hình.

---

### 3.3. Màn Hình 3: Hộp Thoại Kiểm Tra Kết Nối NAS (Test Connection Dialog)

Hộp thoại độc lập dạng Modal (`surface-elevated`) giúp người dùng chẩn đoán tức thì mọi vấn đề kết nối tới Synology trước khi kích hoạt sao lưu thật.

```
┌──────────────────────────────────────────────────────────────┐
│ KIỂM TRA KẾT NỐI TỚI NAS SYNOLOGY                   [✕ Đóng] │
├──────────────────────────────────────────────────────────────┤
│ Mục tiêu: Synology DS920+ | Host: 192.168.1.100:445          │
│ Giao thức: SMB3 (smbprotocol) | Thư mục chia sẻ: /backup     │
├──────────────────────────────────────────────────────────────┤
│ TIẾN TRÌNH CHẨN ĐOÁN HỆ THỐNG:                               │
│                                                              │
│ [✓] 1. Kiểm tra thông tuyến IP (ICMP Ping / Socket Connect)  │
│        -> Phản hồi: 1.4 ms (Rất tốt - Mạng nội bộ LAN 1Gbps) │
│                                                              │
│ [✓] 2. Xác thực tài khoản người dùng (Credential Auth)       │
│        -> Đăng nhập thành công với tài khoản "backup_admin"  │
│                                                              │
│ [✓] 3. Kiểm tra sự tồn tại của thư mục gốc chia sẻ           │
│        -> Tìm thấy "\\192.168.1.100\backup"                  │
│                                                              │
│ [✓] 4. Thử nghiệm quyền ghi & xóa (Write Permission Probe)   │
│        -> Tạo tệp .nas_probe_a7c8.tmp ... OK                 │
│        -> Xóa tệp probe an toàn ... OK                       │
│                                                              │
│ [✓] 5. Truy vấn dung lượng lưu trữ trên NAS                  │
│        -> Dung lượng trống: 2.45 TB / 4.00 TB (Còn 61%)      │
│        [████████████████████░░░░░░░░░░░░░░░]                 │
├──────────────────────────────────────────────────────────────┤
│ KẾT QUẢ: KẾT NỐI HOÀN TOÀN KHẢ DỤNG & AN TOÀN                │
│ [Thử Lại]                                       [ĐỒNG Ý ĐÓNG] │
└──────────────────────────────────────────────────────────────┘
```

#### Quy Tắc Phản Hồi Chẩn Đoán Lỗi:
- Nếu rớt ở bước nào, icon tương ứng đổi thành `[✕] Màu Đỏ Crimson` và hiển thị giải pháp xử lý bằng tiếng Việt rõ ràng:
  - Lỗi bước 1: *"Không tìm thấy thiết bị NAS. Hãy kiểm tra dây mạng LAN hoặc kích hoạt Wake-on-LAN."*
  - Lỗi bước 2: *"Mật khẩu hoặc tên người dùng không chính xác. Đã mở Windows Credential Manager để cập nhật."*
  - Lỗi bước 4: *"Tài khoản không có quyền Ghi (Write Permission) vào thư mục chia sẻ này trên Synology DSM."*

---

### 3.4. Màn Hình 4: Cửa Sổ Chạy Thử (Dry-Run Preview) & Khôi Phục (Restore Browser)

#### 3.4.A. Cửa Sổ Chạy Thử (Dry-Run Preview Modal)

Chế độ Dry-Run cho phép người dùng nhìn thấy chính xác những gì ứng dụng dự định làm mà không ghi bất kỳ byte nào lên NAS và không xóa bất kỳ tệp nào trên PC.

```
┌────────────────────────────────────────────────────────────────────────────────────────┐
│ BÁO CÁO CHẠY THỬ (DRY-RUN PREVIEW) - Tác vụ: Sao Lưu Ảnh & Video           [✕ Đóng]   │
├────────────────────────────────────────────────────────────────────────────────────────┤
│ TỔNG KẾT DỰ BÁO:                                                                       │
│ Đã quét: 12,450 tệp │ Cần tải lên: 450 tệp (2.8 GB) │ Bỏ qua do không đổi: 11,850 tệp  │
│ Bị lọc loại trừ: 150 tệp │ Sẽ xóa trên PC: 450 tệp │ Dung lượng PC sẽ giải phóng: 2.8 GB│
├────────────────────────────────────────────────────────────────────────────────────────┤
│ DANH SÁCH CHI TIẾT CÁC TỆP SẼ XỬ LÝ (Lọc: [Tất Cả ▼] Tìm kiếm: [                    ]) │
│ ┌────────────────────────────────────────────────────────────────────────────────────┐ │
│ │ HÀNH ĐỘNG    │ ĐƯỜNG DẪN NGUỒN PC       │ DUNG LƯỢNG │ DỰ KIẾN TRÊN NAS  │ XÓA PC? │ │
│ ├──────────────┼──────────────────────────┼────────────┼───────────────────┼─────────┤ │
│ │ [▲ UPLOAD]   │ D:\Family\2026_01.CR3    │ 45.2 MB    │ /family/2026_01   │ [✓] CÓ  │ │
│ │ [▲ UPLOAD]   │ D:\Family\2026_02.CR3    │ 42.1 MB    │ /family/2026_02   │ [✓] CÓ  │ │
│ │ [= SKIP]     │ D:\Family\2025_99.JPG    │ 5.4 MB     │ Đã có & trùng khớp│ [✕] KHÔNG│ │
│ │ [⊘ FILTER]   │ D:\Family\Thumbs.db      │ 128 KB     │ Khớp mẫu loại trừ │ [✕] KHÔNG│ │
│ └────────────────────────────────────────────────────────────────────────────────────┘ │
├────────────────────────────────────────────────────────────────────────────────────────┤
│ [Xuất File Báo Cáo CSV]                       [HỦY BỎ]   [TIẾN HÀNH SAO LƯU CHÍNH THỨC]│
└────────────────────────────────────────────────────────────────────────────────────────┘
```

#### 3.4.B. Cửa Sổ Khôi Phục Dữ Liệu (Restore Browser)

Giao diện phục hồi dữ liệu từ NAS Synology về lại máy tính theo dạng cây thư mục (Tree View), hỗ trợ chọn phiên bản theo mốc thời gian (Snapshots/Timelines).

```
┌────────────────────────────────────────────────────────────────────────┐
│ KHÔI PHỤC DỮ LIỆU TỪ NAS SYNOLOGY                             [✕ Đóng] │
├────────────────────────────────────────────────────────────────────────┤
│ 1. CHỌN MỐC THỜI GIAN SAO LƯU (SNAPSHOT):                              │
│    [ Bản sao lưu ngày 08/11/2026 - 22:00:14 (2,410 tệp - 4.2 GB)  [▼] ] │
├────────────────────────────────────────────────────────────────────────┤
│ 2. CHỌN TỆP / THƯ MỤC CẦN PHỤC HỒI TRÊN NAS:                           │
│    ┌─────────────────────────────────────────────────────────────────┐ │
│    │ [✓] 📁 family_media                                             │ │
│    │     ├─ [✓] 📁 Photos (1,200 tệp - 8.4 GB)                       │ │
│    │     │      ├─ [✓] 📄 IMG_20260101.CR3 (45 MB)                   │ │
│    │     │      └─ [✓] 📄 IMG_20260102.CR3 (42 MB)                   │ │
│    │     └─ [ ] 📁 GoPro_Raw (15 tệp - 12.0 GB)                      │ │
│    └─────────────────────────────────────────────────────────────────┘ │
├────────────────────────────────────────────────────────────────────────┤
│ 3. NƠI LƯU DỮ LIỆU KHÔI PHỤC TRÊN PC:                                  │
│    ( ) Khôi phục về đúng thư mục gốc ban đầu (D:\FamilyPhotos)         │
│    (●) Khôi phục vào thư mục mới: [ C:\Restored_Data\20261110     [Duyệt]│
│    Xử lý khi trùng tệp: (●) Đổi tên tệp mới `_restored`  ( ) Ghi đè    │
├────────────────────────────────────────────────────────────────────────┤
│ [Đóng]                                          [BẮT ĐẦU KHÔI PHỤC 1-CLICK]│
└────────────────────────────────────────────────────────────────────────┘
```

---

### 3.5. Màn Hình 5: Hộp Thoại Đếm Ngược 60 Giây Tự Động Tắt Máy PC (60-Second Post-Backup Shutdown Dialog)

Khi người dùng cấu hình tùy chọn `PostBackupAction.SHUTDOWN` (chạy sao lưu đêm rồi tự tắt PC tiết kiệm điện), hộp thoại này xuất hiện ở vị trí trung tâm màn hình, nổi lên trên mọi cửa sổ khác (Always-on-top).

```
┌──────────────────────────────────────────────────────────────────┐
│ ⚠️ CẢNH BÁO: MÁY TÍNH SẼ TỰ ĐỘNG TẮT                           │
├──────────────────────────────────────────────────────────────────┤
│                                                                  │
│                     SAO LƯU THÀNH CÔNG 100%!                     │
│        Đã bảo vệ an toàn 12,450 tệp (24.8 GB) sang Synology      │
│                                                                  │
│                            ┌────────┐                            │
│                            │   48   │ GIÂY                       │
│                            └────────┘                            │
│           [██████████████████████░░░░░░░░░░░░░░░░░░░]            │
│                                                                  │
│ Máy tính của bạn sẽ tự động Shutdown sau khi hết thời gian trên. │
│ Hãy bấm nút bên dưới nếu bạn vẫn đang làm việc!                  │
│                                                                  │
│ ┌──────────────────────────────────────────────────────────────┐ │
│ │                [🛑 HỦY TẮT MÁY (CANCEL SHUTDOWN)]            │ │
│ └──────────────────────────────────────────────────────────────┘ │
│                                                                  │
│                      [Tắt Máy Ngay Lập Tức]                      │
└──────────────────────────────────────────────────────────────────┘
```

#### Quy Chuẩn Công Thái Học Cực Kỳ Nghiêm Ngặt Cho Hộp Thoại Này:
1. **Nút "HỦY TẮT MÁY" Khổng Lồ**:
   - Chiều cao nút tối thiểu `54px`, chiều rộng chiếm `100%` container.
   - Nền màu Đỏ Crimson (`#EF4444`) hoặc Hổ Phách (`#F59E0B`) có độ tương phản cực cao.
   - **Tự động gán phím tắt**: Bấm bất kỳ phím nào trong 3 phím: `Escape (Esc)`, `Phím Cách (Spacebar)` hoặc `Enter` đều lập tức hủy tắt máy và đóng hộp thoại trong `< 50ms`.
2. **Số Đếm Ngược Rực Rỡ**:
   - Sử dụng font `JetBrains Mono` cỡ `48px` đậm (`display-xl`) với thanh tiến trình giảm dần mượt mà từ 60 về 0 giây.
3. **Âm Thanh Cảnh Báo Hệ Thống**:
   - Phát âm thanh cảnh báo Windows chuẩn (`winsound.MessageBeep`) khi hộp thoại bật lên để nhắc nhở người dùng nếu họ đang không nhìn màn hình.

---

### 3.6. Thành Phần 6: Khay Hệ Thống (System Tray Lifecycle & Context Menu)

Ứng dụng hỗ trợ chạy ngầm trên khay hệ thống Windows (`pystray` hoặc `QSystemTrayIcon`) để âm thầm thực thi các tác vụ sao lưu theo lịch hẹn mà không làm phiền màn hình làm việc của người dùng.

#### A. 4 Trạng Thái Biểu Tượng Khay Hệ Thống (Tray Icon States)

| Trạng Thái Icon | Hình Ảnh Nhận Diện | Màu Chủ Đạo | Nội Dung Tooltip Khi Rê Chuột (Hover Tooltip) |
| :--- | :--- | :--- | :--- |
| **Tray Idle** | Biểu tượng NAS Synology tĩnh | Slate / Emerald | `Synology Backup Pro: Trực tuyến (Sẵn sàng)` |
| **Tray Running** | Biểu tượng NAS có vòng xoay chuyển động | Cobalt Blue (`#3B82F6`) | `Đang sao lưu: 68% - 64.2 MB/s - ETA: 01m 24s` |
| **Tray Warning** | Biểu tượng NAS có dấu chấm than vàng | Amber Gold (`#F59E0B`) | `Cảnh báo: Đang thử kết nối lại NAS (Lần 2/3)` |
| **Tray Error** | Biểu tượng NAS có dấu gạch chéo đỏ | Crimson Red (`#EF4444`) | `Lỗi: Mất kết nối tới 192.168.1.100 - Bấm để xem` |

#### B. Menu Ngữ Cảnh Chuột Phải Khay Hệ Thống (Context Menu)

```
┌──────────────────────────────────────────────┐
│ 🛡️ Synology Backup Pro (v1.0.0)             │
│    Trạng thái: Trực tuyến (192.168.1.100)    │
├──────────────────────────────────────────────┤
│ 🖥️  Mở Bảng Điều Khiển (Open Dashboard)     │  <-- In đậm (Action mặc định khi Double-Click)
│ 🚀  Chạy Tất Cả Tác Vụ Ngay (Run All Now)    │
│ ⏸️  Tạm Dừng Tất Cả (Pause All)              │
├──────────────────────────────────────────────┤
│ 📋  Xem Nhật Ký Phiên Chạy Mới Nhất          │
│ ⚙️  Cài Đặt Hệ Thống & Khởi Động Cùng Windows│
├──────────────────────────────────────────────┤
│ 🚪  Thoát Hoàn Toàn Ứng Dụng (Exit)          │
└──────────────────────────────────────────────┘
```

---

## 4. Chuẩn Mực 4 Trạng Thái Giao Diện Bắt Buộc (4 Mandatory UI States)

Theo quy định kiến trúc tại `.agents/rules/fe-agent.md`, mọi thành phần giao diện quản lý dữ liệu trong hệ thống phải được triển khai đầy đủ 4 trạng thái:

```mermaid
flowchart LR
    IDLE["1. IDLE / EMPTY<br/>Chờ / Danh sách trống"] -->|Bấm Chạy hoặc Đến Giờ Hẹn| SCANNING["2. SCANNING<br/>Quét đĩa & Kiểm tra NAS"]
    SCANNING -->|Đã sẵn sàng truyền tải| RUNNING["3. RUNNING<br/>Truyền tải, Verify & Dọn PC"]
    RUNNING -->|Thành công 100%| COMPLETED["4a. COMPLETED<br/>Huy hiệu Xanh, Báo cáo"]
    RUNNING -->|Gặp lỗi mạng / Checksum| ERROR["4b. ERROR STATE<br/>Báo động Đỏ, Nút Thử lại"]
    COMPLETED -->|Sau 10s hoặc đóng| IDLE
    ERROR -->|Người dùng khắc phục| SCANNING
```

### 4.1. Trạng Thái 1: IDLE / EMPTY STATE (Chờ & Danh Sách Trống)
- **Khi danh sách Job trống (Lần đầu mở ứng dụng)**:
  - Hiển thị khung minh họa đồ họa thanh lịch (không dùng ảnh màu mè, dùng icon vector nét mảnh).
  - Tiêu đề: *"Chưa có tác vụ sao lưu nào được thiết lập"*.
  - Đoạn văn hướng dẫn ngắn gọn: *"Bảo vệ dữ liệu máy tính của bạn an toàn trên thiết bị lưu trữ Synology chỉ với vài bước đơn giản."*
  - Nút kêu gọi hành động nổi bật (`Primary Button`): `[+ Tạo Tác Vụ Sao Lưu Đầu Tiên]`.
- **Khi Job đã có sẵn nhưng đang rảnh rỗi**:
  - Huy hiệu trạng thái: `[● SẴN SÀNG]` màu Slate/Emerald.
  - Hiển thị thời gian lần chạy cuối và đếm ngược tới lần chạy tiếp theo theo lịch.

### 4.2. Trạng Thái 2: SCANNING / CONNECTING STATE (Đang Quét & Kiểm Tra Mạng)
- Bật hiệu ứng thanh tiến trình dạng chạy qua lại (Indeterminate progress bar) hoặc vòng quay tải mềm mại (màu Cobalt `#3B82F6`).
- Hiển thị thông điệp ngữ cảnh rõ ràng:
  - *"Đang kiểm tra kết nối mạng tới NAS Synology tại 192.168.1.100..."*
  - *"Đang quét cấu trúc thư mục nguồn D:\FamilyPhotos (Đã tìm thấy 1,420 tệp - 12.4 GB)..."*
- Vô hiệu hóa nút `Chạy ngay` để tránh nhấn đúp (double-submission), đồng thời giữ nút `Hủy quét (Cancel Scan)` luôn bấm được trong `< 200ms`.

### 4.3. Trạng Thái 3: RUNNING STATE (Đang Truyền Tải, Kiểm Chứng & Dọn Dẹp)
- Kích hoạt hệ thống **Telemetry 10–15 FPS Throttled**:
  - Tốc độ truyền tải mượt mà nhờ thuật toán trung bình trượt hàm mũ (EMA 3 giây).
  - Hiển thị chi tiết 4 phân đoạn công việc: `[Đang Tải Lên] -> [Tính Mã Băm SHA-256 Đích] -> [So Khớp 2 Lớp] -> [Dọn Nguồn PC]`.
- Nút `Tạm dừng` và `Hủy bỏ` luôn sẵn sàng để người dùng can thiệp tức thì.

### 4.4. Trạng Thái 4: COMPLETED & ERROR STATES (Hoàn Tất & Xử Lý Lỗi)
- **Trạng thái 4A - Hoàn tất thành công (COMPLETED)**:
  - Banner màu xanh Emerald (`#10B981`) với biểu tượng `Checkmark` sắc nét.
  - Tóm tắt kết quả: *"Đã sao lưu thành công 450 tệp (2.8 GB) sang NAS Synology trong 03m 12s. Toàn bộ mã băm SHA-256 đã được kiểm chứng an toàn 100%."*
  - Nếu có chọn dọn nguồn: *"Đã chuyển 450 tệp nguồn vào Thùng rác PC an toàn (Đã giải phóng 2.8 GB ổ đĩa C:)."*
- **Trạng thái 4B - Gặp sự cố (ERROR)**:
  - Banner màu đỏ Crimson (`#EF4444`) hoặc vàng Amber (`#F59E0B`).
  - Phân tích nguyên nhân bằng tiếng Việt chuẩn xác (VD: *"Không thể ghi tệp vào thư mục đích trên NAS do đầy ổ đĩa (Disk Full)"* hoặc *"Phát hiện sai lệch mã băm SHA-256 trên tệp video_01.mp4. Tệp gốc trên PC đã được giữ nguyên tuyệt đối để bảo vệ an toàn dữ liệu"*).
  - Cung cấp ngay 2 nút hành động: `[Thử Lại (Retry)]` và `[Mở Nhật Ký Chi Tiết (View Log)]`.

---

## 5. Tiêu Chuẩn Kỹ Thuật Cho Python GUI (CustomTkinter / PySide6)

Để hiện thực hóa bản thiết kế này lên mã nguồn Python chạy thực tế, `fe-agent` cần tuân thủ các quy chuẩn kỹ thuật sau:

### 5.1. Định Nghĩa Bảng Màu Trong CustomTkinter

```python
# src/ui/theme/tokens.py
"""
Hệ thống Design Tokens chuẩn Industrial Precision cho CustomTkinter.
Tự động đổi màu tương ứng khi chuyển giữa Dark Mode và Light Mode.
"""

THEME_TOKENS = {
    "canvas": ("#F8FAFC", "#0B0F17"),            # (Light, Dark)
    "surface_base": ("#FFFFFF", "#111827"),
    "surface_card": ("#F1F5F9", "#161F30"),
    "surface_elevated": ("#FFFFFF", "#1E293B"),
    "surface_inset": ("#E2E8F0", "#080C14"),
    
    # Borders
    "border_subtle": ("#E2E8F0", "#1F293D"),
    "border_strong": ("#CBD5E1", "#334155"),
    "border_focus": ("#2563EB", "#3B82F6"),
    
    # Typography
    "ink_primary": ("#0F172A", "#F8FAFC"),
    "ink_secondary": ("#334155", "#CBD5E1"),
    "ink_muted": ("#64748B", "#94A3B8"),
    "ink_tertiary": ("#94A3B8", "#64748B"),
    
    # Semantics
    "emerald": ("#059669", "#10B981"),
    "cobalt": ("#2563EB", "#3B82F6"),
    "amber": ("#D97706", "#F59E0B"),
    "crimson": ("#DC2626", "#EF4444"),
}

FONT_SANS = ("Segoe UI Variable", "Inter", "Segoe UI")
FONT_MONO = ("JetBrains Mono", "Cascadia Code", "Consolas")
```

### 5.2. Công Thức Tính Tốc Độ Truyền Mượt Mà (EMA Speed Smoothing)

Để số `MB/s` không nhảy loạn xạ làm người dùng chóng mặt:
$$Speed_{smoothed} = \alpha \times Speed_{instant} + (1 - \alpha) \times Speed_{previous}$$
Với hệ số mượt hóa $\alpha = 0.25$ cập nhật mỗi $80\text{ms}$ (tương đương 12 FPS).

### 5.3. Định Dạng Chuẩn Cho Các Con Số Đo Lường

- **Dung lượng**: Tự động chuyển đổi đơn vị thông minh: `B` $\rightarrow$ `KB` $\rightarrow$ `MB` $\rightarrow$ `GB` $\rightarrow$ `TB` với đúng 1 chữ số thập phân (`14.2 GB`, `512.0 MB`).
- **Thời gian ETA**: Hiển thị rõ ràng định dạng `hh:mm:ss` hoặc `mm:ss` (`01m 24s`, `45s`, `02h 15m`).
- **Mã SHA-256**: Trên bảng danh sách rút gọn lấy `8 ký tự đầu` (ví dụ `a7c8b912...`), khi rê chuột hiển thị trọn vẹn 64 ký tự trong Tooltip.

---

## 6. Hướng Dẫn Bàn Giao Kỹ Thuật Cho `fe-agent` (Frontend Hand-off Checklist)

Trước khi nghiệm thu mã nguồn giao diện, `fe-agent` và `qa-agent` phải đối chiếu checklist dưới đây:

- [ ] **1. Non-Blocking Main Thread**: Cửa sổ giao diện có thể kéo rê chuột di chuyển mượt mà trên màn hình ngay cả khi đang truyền tải tệp nặng 20 GB hoặc đang quét 50,000 tệp.
- [ ] **2. Throttled UI Updates**: Tần suất cập nhật thanh tiến trình và nhãn tốc độ được giới hạn ở mức 10–15 lần/giây, không gây nghẽn hàng đợi sự kiện.
- [ ] **3. Phản Hồi Dừng Tức Thì**: Nút `Tạm dừng` hoặc `Hủy bỏ` phản hồi trong vòng `< 200ms`, dọn sạch tệp tạm `.part` trên NAS.
- [ ] **4. Zero AI Slop**: Không có màu tím hồng neon, không có viền phát sáng mờ mắt, không có nút tròn viên thuốc bừa bãi.
- [ ] **5. Tabular Monospace**: Toàn bộ nhãn `MB/s`, `ETA`, `Tệp X/Y` và mã `SHA-256` sử dụng font Monospace tĩnh, không giật lắc khung hình.
- [ ] **6. 60-Second Countdown Escape**: Hộp thoại đếm ngược tắt máy PC cho phép bấm phím `Esc` hoặc nút đỏ để hủy lệnh ngay lập tức.
- [ ] **7. Tích Hợp System Tray**: Ứng dụng thu nhỏ xuống khay hệ thống sạch sẽ, menu chuột phải có đầy đủ các lệnh điều khiển nhanh.
- [ ] **8. Độ Tương Phản Đạt Chuẩn**: Cả Dark Mode và Light Mode đều vượt qua bài kiểm tra tương phản văn bản WCAG 2.1 AA (>= 4.5:1).

---

## Section 3.7: Màn Hình 6 — Bảo Mật Zalo / Zalo Privacy Vault (`v1.1.0`)

Màn hình **Bảo Mật Zalo (`Zalo Privacy Vault`)** là tab điều hướng thứ 6 trên Sidebar (`[🔒 Bảo Mật Zalo]`), kế thừa trọn vẹn ngôn ngữ thiết kế **Industrial Precision & Trustworthy Utility**: nền Carbon Slate (`#0B0F17`) / Clean Paper (`#F8FAFC`), phân cấp thẻ `surface-card` với viền hairline `1px` sắc nét, không dùng gradient tím/hồng neon hay bo góc viên thuốc lố (Zero AI Slop). Toàn bộ thông số động (`X tệp`, `Y MB`, `<IP>`, độ trễ `ms`, `timestamp`, chu kỳ phút, `MB/s`, `ETA`) bắt buộc sử dụng font **Monospace (`JetBrains Mono` / `Cascadia Code` / `Consolas`) với `tabular-nums`** để số liệu đứng vững tuyệt đối khi làm mới theo thời gian thực.

---

### 3.7.1. Bố Cục Tổng Thể Màn Hình (Wireframe Chuẩn Desktop)

```
┌────────────────────────────────────────────────────────────────────────────────────────┐
│ 🔒 BẢO MẬT ZALO (ZALO PRIVACY VAULT)             [Trạng thái: ĐÃ BẢO VỆ / ĐANG MỞ]     │
│ Đồng bộ biến thiên có kiểm chứng SHA-256 lên NAS & Làm trắng PC về màn hình QR         │
├────────────────────────────────────────────────────────────────────────────────────────┤
│ 1. STATUS HERO CARD (CHỈ BÁO THỜI GIAN THỰC)                                           │
│ ┌────────────────────┬──────────────────────┬────────────────────┬───────────────────┐ │
│ │ TIẾN TRÌNH ZALO PC │ DỮ LIỆU ZALO TRÊN PC │ MẠNG TAILSCALE VPN │ SAO LƯU NAS SHA256│ │
│ │ ● ĐANG CHẠY        │ ▲ CÓ DỮ LIỆU:        │ ● ĐÃ KẾT NỐI       │ ✓ 2026-11-11      │ │
│ │   (Zalo.exe)       │   1,248 tệp / 412.5MB│   (100.84.12.9)    │   13:15:42        │ │
│ │   (hoặc ĐÃ ĐÓNG    │   (hoặc TRẮNG SẠCH   │   14.2 ms · NAS OK │   (hoặc Chưa có)  │ │
│ │    AN TOÀN)        │    100% — Màn hình QR│   (hoặc ĐÃ NGẮT)   │   SHA-256 OK      │ │
│ └────────────────────┴──────────────────────┴────────────────────┴───────────────────┘ │
│ [Tiến trình trực tiếp (chỉ hiện khi Sync/Restore): Đang kiểm chứng SHA-256 64% - 48MB/s]│
├────────────────────────────────────────────────────────────────────────────────────────┤
│ 2. ACTION STRIP (NHÓM HÀNH ĐỘNG CHÍNH)                                                 │
│ ┌────────────────────────────────────┐ ┌─────────────────────────────────────────────┐ │
│ │ 🔒 Sao Lưu Lên NAS &               │ │ ☁️ Đồng Bộ Nhanh Lên NAS (Giữ PC)           │ │
│ │    Làm Trắng Zalo Ngay             │ │    (Backup biến thiên, giữ Zalo hoạt động)  │ │
│ └────────────────────────────────────┘ └─────────────────────────────────────────────┘ │
│ ┌───────────────────────────────────────────────────────┐                              │
│ │ 🔓 Khôi Phục Zalo Từ NAS Về PC                        │  [✓] Tự mở Zalo sau khi      │
│ │    (1-Click Restore & Verify SHA-256)                 │      khôi phục               │
│ └───────────────────────────────────────────────────────┘                              │
│                                                                                        │
│ ┌─ VÙNG NGUY HIỂM CÓ BẢO VỆ (GUARDED DANGER ZONE) ───────────────────────────────────┐ │
│ │ ⚠️ Chỉ dùng khi PC mất mạng không thể kết nối NAS. Dữ liệu phát sinh sau lần sao   │ │
│ │    lưu gần nhất sẽ bị xóa vĩnh viễn trên PC (yêu cầu xác nhận 2 bước).             │ │
│ │                                  [⚡ Xóa Trắng Khẩn Cấp (Offline - Không Sync)]     │ │
│ └────────────────────────────────────────────────────────────────────────────────────┘ │
├────────────────────────────────────────────────────────────────────────────────────────┤
│ 3. CONFIGURATION CARD (CẤU HÌNH ZALO PRIVACY VAULT)                                    │
│ Hồ sơ NAS Synology:  [ Synology DS920+ (100.84.12.9 - SMB3)  [▼] ]                     │
│ Thư mục Vault NAS:   [ ZaloPrivacyVault                          ]                     │
│                                                        [🔄 Tự Nhận Diện Lại Đường Dẫn] │
│ Vùng 1 (ZaloData):   [ C:\Users\minhh\AppData\Roaming\ZaloData             ] [Duyệt..] │
│ Vùng 2 (ZaloPC):     [ C:\Users\minhh\AppData\Local\ZaloPC                 ] [Duyệt..] │
│ Vùng 3 (File Nhận):  [ C:\Users\minhh\Documents\Zalo Received Files        ] [Duyệt..] │
│                                                                                        │
│ [✓] Bỏ qua Chromium Cache (giảm dung lượng & tăng tốc đồng bộ)                         │
│ [✓] Dọn dấu vết Windows (xóa phím tắt Recent & tệp tạm Zalo trong Temp)                │
│ Đồng bộ định kỳ: [ 15 ] phút (0 = Chỉ thủ công)                                        │
│ [●═] Tailscale Stealth Watchdog: Tự động xóa trắng khi mất kết nối Tailscale tới NAS   │
│                                                                [💾 Lưu Cấu Hình Vault] │
└────────────────────────────────────────────────────────────────────────────────────────┘
```

---

### 3.7.2. Đặc Tả Chi Tiết Thành Phần 1 — Status Hero Card (4 Chỉ Báo Thời Gian Thực)

Khối `Status Hero Card` đặt ở trên cùng màn hình (`surface-card`, viền `1px` `border-subtle`, `RADII.LG = 12px`, padding `20px`), chia thành **4 ô KPI đồng đều theo chiều ngang** (ngăn cách bởi đường kẻ dọc `1px` `border-subtle` hoặc `gap: 12px` trên `surface-inset`). Mọi ô đều tuân thủ cặp màu Dual-Mode đạt chuẩn WCAG 2.1 AA:

| Chỉ Báo (KPI Slot) | Trạng Thái Có Thể Có | Văn Bản Hiển Thị Chuẩn | Token Màu Sắc (Light / Dark) | Quy Chuẩn Typography & Tabular |
| :--- | :--- | :--- | :--- | :--- |
| **1. Tiến trình Zalo PC** | Đang mở (`is_zalo_running == True`) | `● ĐANG CHẠY` (`Zalo.exe` đang mở) | **Amber** (`#D97706` / `#F59E0B`) + nền `rgba(245,158,11,0.12)` | `FONT_BODY_SM` đậm cho nhãn, `FONT_CAPTION` cho chú thích PID/trạng thái |
| | Đã đóng (`is_zalo_running == False`) | `● ĐÃ ĐÓNG AN TOÀN` | **Emerald** (`#059669` / `#10B981`) + nền `rgba(16,185,129,0.12)` | Không khóa SQLite/LevelDB, sẵn sàng Sync/Wipe |
| **2. Dữ liệu Zalo trên PC** | Có dữ liệu cục bộ (`total_files > 0`) | `▲ CÓ DỮ LIỆU: 1,248 tệp / 412.5 MB` | **Amber** (`#D97706` / `#F59E0B`) | Nhãn `FONT_CAPTION`; bộ đếm `X tệp / Y MB` bắt buộc dùng `FONT_METRIC_SM` (`Consolas`/`JetBrains Mono`, `tabular-nums`) |
| | Đã làm trắng (`WIPED_CLEAN`) | `✓ TRẮNG SẠCH 100% — Màn hình QR trống` | **Emerald** (`#059669` / `#10B981`) | Kèm phụ chú `0 tệp dữ liệu · Khung thư mục hợp lệ` |
| **3. Mạng Tailscale VPN** | Đã kết nối (`connected == True`) | `● ĐÃ KẾT NỐI (100.84.12.9)` | **Emerald** (`#059669` / `#10B981`) | Địa chỉ `<IP>` và độ trễ `14.2 ms` dùng `FONT_METRIC_SM` (`tabular-nums`) |
| | Mất kết nối (`connected == False`) | `✕ ĐÃ NGẮT` | **Crimson** (`#DC2626` / `#EF4444`) | Chú thích `Không tiếp cận được NAS — Chặn Sync/Restore` |
| **4. Bản sao lưu NAS SHA-256** | Đã có Manifest trên NAS | `✓ 2026-11-11 13:15:42` | **Emerald** (`#059669` / `#10B981`) | Timestamp `YYYY-MM-DD HH:MM:SS` dùng `FONT_METRIC_SM` (`tabular-nums`) + huy hiệu `SHA-256 Verified` |
| | Chưa có bản sao lưu | `— Chưa có` | **Neutral Muted** (`#64748B` / `#94A3B8`) | Khóa nút Khôi phục nếu chưa có `vault_manifest.json` |

- **Thanh Telemetry Tích Hợp (Ẩn khi Idle, Hiện khi Sync/Restore)**:
  - Khi `current_status` chuyển sang `SYNCING_TO_NAS` hoặc `RESTORING_FROM_NAS`, phần đáy của Hero Card mở rộng mượt mà hiển thị thanh tiến trình Cobalt (`#3B82F6`) / Emerald (`#10B981`), tỷ lệ `%`, tốc độ `MB/s`, `ETA`, số tệp `X / Y` và pha xử lý hiện tại (`Đóng Zalo -> Quét 3 vùng -> Truyền tải & Kiểm chứng SHA-256 -> Làm trắng PC`), cập nhật tiết chế **10–15 FPS (66–100ms)**.

---

### 3.7.3. Đặc Tả Chi Tiết Thành Phần 2 — Nhóm Nút Hành Động Chính (Action Strip)

Khu vực hành động tuân thủ quy tắc phân cấp thị giác an toàn (Safe Action Hierarchy), bo góc thống nhất `RADII.MD (8px)`, chiều cao nút bấm tối thiểu `42px`–`44px`, tuyệt đối không dùng bo tròn viên thuốc (`9999px`):

1. **Nút Primary Emerald/Danger — `🔒 Sao Lưu Lên NAS & Làm Trắng Zalo Ngay`**:
   - **Vai trò**: Tác vụ chủ lực (`sync_and_wipe`) đảm bảo toàn bộ dữ liệu được đồng bộ và qua cổng kiểm chứng 2 lớp (`Size + SHA-256`) rồi mới làm trắng PC về màn hình QR.
   - **Màu sắc**:
     - Trạng thái bình thường (khi đã cấu hình NAS & Tailscale Online): Nền **Emerald Primary (`#10B981`, hover `#059669`)**, viền nhấn trên `1px` sáng nhẹ, chữ trắng `#FFFFFF` (`FONT_TITLE_SM` đậm) — truyền tải thông điệp *"An toàn 100% mới xóa"*.
     - Khi dữ liệu PC đang ở trạng thái nhạy cảm cần thu hồi gấp hoặc nhấn mạnh tính chất xóa cục bộ: Hỗ trợ biến thể **Danger Accent Border** (`border: 1.5px solid #EF4444`) hoặc sử dụng trạng thái cảnh báo rõ trên tooltip xác nhận.
   - **Điều kiện vô hiệu hóa (Disabled)**: Khi mạng Tailscale/NAS `ĐÃ NGẮT` hoặc dữ liệu PC đã `TRẮNG SẠCH 100%` (hiển thị tooltip giải thích lý do bằng tiếng Việt).

2. **Nút Secondary Cobalt — `☁️ Đồng Bộ Nhanh Lên NAS (Giữ PC)`**:
   - **Vai trò**: Sao lưu gia tăng dữ liệu Zalo lên NAS (tạo/cập nhật `vault_manifest.json` với `Two-Layer Integrity Gate`) nhưng **giữ nguyên dữ liệu và không đóng/xóa Zalo trên PC**.
   - **Màu sắc**: Nền **Cobalt (`#3B82F6`, hover `#2563EB`)** chữ `#FFFFFF`, hoặc dạng Secondary Cobalt (`rgba(59, 130, 246, 0.14)` với viền `1px solid #3B82F6` và chữ Cobalt sắc nét trong cả Dark/Light mode).

3. **Nút Secondary Info + Checkbox — `🔓 Khôi Phục Zalo Từ NAS Về PC`**:
   - **Vai trò**: Kích hoạt `restore_from_nas`, tải dữ liệu từ NAS theo `vault_manifest.json`, xác minh `SHA-256` từng tệp và khôi phục nguyên trạng 3 vùng Zalo.
   - **Màu sắc**: Nút **Secondary Info** (Dark: nền `#1E293B`, viền `1px solid #3B82F6`, chữ `#F8FAFC`; Light: nền `#FFFFFF`, viền `1px solid #2563EB`, chữ `#0F172A`; hover phủ nền `rgba(59, 130, 246, 0.16)`).
   - **Checkbox liền kề**: `☑ Tự mở Zalo sau khi khôi phục` (`launch_zalo_after_restore`, `FONT_BODY_MD`, kích thước ô tick `18x18px`, bo góc `4px`).

4. **Nút Guarded Danger Tách Biệt (Kèm Cảnh Báo & Xác Nhận 2 Bước) — `⚡ Xóa Trắng Khẩn Cấp (Offline - Không Sync)`**:
   - **Tách biệt không gian**: Đặt trong một khung cảnh báo riêng phía dưới Action Strip (`margin-top: 16px`), viền `1px dashed #EF4444`, nền cảnh báo nhẹ (`rgba(239, 68, 68, 0.06)`).
   - **Màu sắc**: Nền `transparent` (hoặc `surface-inset`), viền `1px solid #EF4444`, chữ **Crimson (`#EF4444`)**; khi hover chuyển nền `#EF4444` chữ `#FFFFFF`.
   - **Cơ chế Xác Nhận 2 Bước Bắt Buộc (Two-Step Guard Modal)**:
     - *Bước 1*: Khi bấm nút, mở Hộp thoại Cảnh báo Đỏ (`surface-elevated`, viền `#EF4444`) liệt kê rõ: *"Bạn sắp xóa vĩnh viễn X tệp (Y MB) dữ liệu Zalo trên PC MÀ KHÔNG ĐỒNG BỘ LÊN NAS. Bản sao lưu NAS gần nhất là: [timestamp / Chưa có]."*
     - *Bước 2*: Nút thực thi `[XÁC NHẬN XÓA TRẮNG VĨNH VIỄN]` bên trong modal mặc định bị **khóa (Disabled)**; chỉ mở khóa sau khi người dùng tích chọn checkbox `[✓] Tôi hiểu dữ liệu chưa đồng bộ sẽ bị mất vĩnh viễn và vẫn muốn làm trắng PC ngay` (hoặc gõ xác nhận nếu chưa có bản sao lưu nào trên NAS). Bấm `Esc` hoặc `[Hủy bỏ]` lập tức thoát an toàn.

---

### 3.7.4. Đặc Tả Chi Tiết Thành Phần 3 — Configuration Card (Thẻ Cấu Hình Vault)

Thẻ cấu hình sử dụng bố cục Form dọc chuẩn xác (`surface-card`, `RADII.LG = 12px`, `padding: 24px`, khoảng cách giữa các hàng `12px`), gồm 4 nhóm thiết lập:

1. **Nhóm Kết Nối & Đích Lưu Trữ NAS**:
   - **Hồ sơ NAS (`NAS Profile`)**: Dropdown chọn profile từ danh sách đã cấu hình (hiển thị kèm tag giao thức `[SMB]`, `[FTP]`, `[FTPS]`, hoặc `[SFTP]` và địa chỉ Host/Tailscale IP).
   - **Thư mục Vault trên NAS (`remote_vault_subpath`)**: Ô nhập liệu `surface-inset` dùng `FONT_LOG_CONSOLE` (mặc định `ZaloPrivacyVault`).

2. **Nhóm 3 Đường Dẫn Zalo Tự Nhận Diện Trên Windows**:
   - Ở góc phải nhóm tiêu đề có nút phụ **`🔄 Tự nhận diện lại`** (gọi `detect_default_zalo_paths()`).
   - 3 hàng nhập liệu chuẩn xác (`Entry` chỉ đọc/cho phép sửa dùng font **Monospace** + nút **`Duyệt...`** mở hộp thoại chọn thư mục Windows bên phải):
     - **Vùng 1 (`ZaloData`)**: Nhãn `Dữ liệu & Lịch sử Chat (%APPDATA%\ZaloData)` + ô đường dẫn + `[Duyệt...]`.
     - **Vùng 2 (`ZaloPC`)**: Nhãn `Bộ nhớ đệm & Phiên đăng nhập (%LOCALAPPDATA%\ZaloPC)` + ô đường dẫn + `[Duyệt...]`.
     - **Vùng 3 (`Zalo Received Files`)**: Nhãn `Thư mục Tệp & Ảnh Nhận Về (Documents\Zalo Received Files)` + ô đường dẫn + `[Duyệt...]`.
   - Kèm badge nhỏ bên cạnh mỗi đường dẫn báo trạng thái tồn tại thực tế (`[✓ Tồn tại]` màu Emerald hoặc `[! Trống / Chưa tạo]` màu Muted).

3. **Nhóm Bộ Lọc & Dọn Dẹp Dấu Vết**:
   - Checkbox 1: **`☑ Bỏ qua Chromium Cache`** — Loại trừ thư mục cache tạm (`Cache`, `Code Cache`, `GPUCache`, `Crashpad`) bên trong `ZaloPC` để tăng tốc đồng bộ qua Tailscale mà vẫn bảo toàn 100% phiên đăng nhập và lịch sử chat.
   - Checkbox 2: **`☑ Dọn dấu vết Windows (Recent / Temp)`** — Khi làm trắng, xóa thêm các shortcut tệp Zalo gần đây trong Windows `Recent` và các tệp tạm Zalo trong `%TEMP%`.

4. **Nhóm Tự Động Hóa & Tailscale Stealth Watchdog**:
   - **Đồng bộ định kỳ (phút)**: Ô nhập số dạng gọn (`width: 84px`, font `FONT_METRIC_SM` `tabular-nums`, căn giữa/phải, giá trị mẫu `15`), kèm chú thích `phút (nhập 0 để tắt đồng bộ tự động)`.
   - **Công tắc `Tailscale Stealth Watchdog`**: Dùng `CTkSwitch` (màu thanh trượt active: **Amber `#F59E0B`** hoặc **Cobalt `#3B82F6`**) với nhãn đậm: **`Tailscale Stealth Watchdog — Tự động làm trắng Zalo khi mất kết nối Tailscale`**. Khi bật công tắc, hiển thị chú thích nhỏ màu Amber bên dưới nhắc người dùng rằng tính năng sẽ tự động kích hoạt quy trình xóa trắng cục bộ nếu thiết bị rời khỏi mạng Tailscale an toàn.
   - Chân thẻ: Nút **`Lưu Cấu Hình Vault`** (`Primary Cobalt`, `RADII.MD = 8px`).

---

### 3.7.5. Thành Phần Mở Rộng — Menu Ngữ Cảnh System Tray (`v1.1.0`)

Kế thừa và mở rộng trực tiếp từ **Mục 3.6 (System Tray)** để người dùng có thể khóa khẩn cấp hoặc mở lại không gian Zalo chỉ bằng 2 cú nhấp chuột từ khay hệ thống Windows mà không cần bật cửa sổ chính:

```
┌──────────────────────────────────────────────────────────┐
│ 🛡️ Synology Backup Pro (v1.1.0)                         │
│    NAS: Trực tuyến · Tailscale: 100.84.12.9              │
├──────────────────────────────────────────────────────────┤
│ 🖥️  Mở Bảng Điều Khiển (Open Dashboard)                 │  <-- In đậm (Double-Click)
│ 🚀  Chạy Tất Cả Tác Vụ Ngay (Run All Now)                │
│ ⏸️  Tạm Dừng Tất Cả (Pause All)                          │
├──────────────────────────────────────────────────────────┤
│ 🔒  Đóng & Làm Trắng Zalo Ngay                          │  <-- MỚI (Sync-and-Wipe nhanh)
│ 🔓  Khôi Phục Zalo Từ NAS                               │  <-- MỚI (1-Click Restore)
├──────────────────────────────────────────────────────────┤
│ 📋  Xem Nhật Ký Phiên Chạy Mới Nhất                      │
│ ✕   Thoát Ứng Dụng (Exit)                                │
└──────────────────────────────────────────────────────────┘
```

- **Quy tắc tương tác System Tray cho Zalo Privacy Vault**:
  - Mục **`🔒 Đóng & Làm Trắng Zalo Ngay`**: Khả dụng khi trạng thái Vault là `UNLOCKED_ACTIVE` và mạng NAS/Tailscale sẵn sàng. Khi bấm, icon khay hệ thống chuyển sang **Cobalt** (đang chạy), thực thi `sync_and_wipe()` trên Background Worker, sau đó bắn Windows Toast xác nhận *"Zalo đã được đồng bộ SHA-256 & làm trắng an toàn (Màn hình QR)"* và đổi tooltip khay hệ thống.
  - Mục **`🔓 Khôi Phục Zalo Từ NAS`**: Khả dụng khi trạng thái Vault là `WIPED_CLEAN` (hoặc cần khôi phục đè từ NAS) và kết nối NAS trực tuyến. Thực thi `restore_from_nas()` trên Background Worker và tự mở `Zalo.exe` nếu tùy chọn `launch_zalo_after_restore` đang bật.
  - Cả hai lệnh System Tray tuyệt đối không thực thi I/O trên Main/Tray Thread; mọi lỗi (như rớt Tailscale giữa chừng hoặc sai lệch SHA-256) đều giữ nguyên 100% dữ liệu PC và bật thông báo lỗi rõ ràng qua Windows Toast.

---

### 3.7.6. Ma Trận 4 Trạng Thái Giao Diện Trên Màn Hình Bảo Mật Zalo

| Trạng Thái UI | Trạng Thái Vault Tương Ứng | Hành Vi Hiển Thị Trên Giao Diện Zalo Privacy Vault |
| :--- | :--- | :--- |
| **1. IDLE** | `UNLOCKED_ACTIVE` / `WIPED_CLEAN` | 4 ô chỉ báo hiển thị trạng thái tĩnh (`CÓ DỮ LIỆU` màu Amber hoặc `TRẮNG SẠCH 100%` màu Emerald). Toàn bộ nút khả dụng theo ngữ cảnh kết nối. |
| **2. SCANNING** | Khởi đầu Sync / Restore | Khóa các nút hành động tránh bấm đúp; hiển thị thanh tiến trình không xác định màu Cobalt với thông điệp *"Đang đóng tiến trình Zalo.exe & quét 3 vùng dữ liệu..."*. |
| **3. RUNNING** | `SYNCING_TO_NAS` / `RESTORING_FROM_NAS` | Hiển thị thanh tiến trình % thực tế, tốc độ `MB/s`, `ETA`, tệp hiện tại và pha kiểm chứng `SHA-256` bằng font Monospace `tabular-nums` (cập nhật 10–15 FPS). |
| **4. COMPLETED / ERROR** | `WIPED_CLEAN` / `UNLOCKED_ACTIVE` / `ERROR` | • **Completed**: Banner Emerald xác nhận số tệp đã kiểm chứng SHA-256 100% và trạng thái PC hiện tại.<br/>• **Error**: Banner Crimson thông báo chi tiết lỗi tiếng Việt (VD: *"Lỗi mạng Tailscale hoặc sai lệch SHA-256 — Toàn bộ dữ liệu Zalo trên PC đã được giữ nguyên an toàn"*), kèm nút `[Thử Lại]`. |

---

## 4. Đặc Tả Nâng Cấp Toàn Diện Giao Diện `DATA PROTECT v3.0` ("One Glance, One Action")

### 4.1. Nguyên Tắc Cốt Lõi v3.0 (Chống Rối Mắt Tuyệt Đối)
1. **Zero-Scroll Shell (`1040 x 680`, tối thiểu `940 x 620`)**:
   - Không lồng 3–4 tầng khung viền chữ nhật (cấm Box Soup); chỉ sử dụng **1 lớp thẻ phẳng** (`#131B2E` viền `1px #1E293B` trong Dark Mode; `#FFFFFF` viền `1px #E2E8F0` trong Light Mode).
   - Loại bỏ hoàn toàn các hộp Nhật ký (`135px`) và thanh Progress `0%` chiếm chỗ cố định ở từng tab. Thay bằng **1 Thanh Trạng Thái & Nhật Ký Đáy (`36px`)** duy nhất dài ngang đáy vùng nội dung:
     - Trạng thái nghỉ: Chấm trạng thái + tóm tắt ngắn + dung lượng trống ổ lưu két (`Ổ D: trống 142.5 GB`) bên trái; nút **`Nhật ký (N) ▲`** bên phải.
     - Khi tác vụ đang chạy: Hiển thị thanh tiến độ mượt (`15 FPS`) + `% | Tốc độ MB/s | Pha` (`Consolas`) + nút **`Hủy`**.
     - Khi bấm **`Nhật ký ▲`**: Ngăn kéo nhật ký chỉ đọc (`state="disabled"`) trượt mở cao `170px`, bấm **`Thu gọn ▼`** đóng lại ngay.
2. **Quy Tắc 1 Nút Hành Động Ngữ Cảnh Duy Nhất (`One Contextual Action`)**:
   - Trên từng dòng thẻ Két Dữ Liệu:
     - Nếu đang **Mở trên PC** (thanh chỉ báo trái Amber `#F59E0B`): Chỉ hiện nút **`Khóa ngay`** (`#3B82F6`) + nút menu **`⋯`** (Sửa, Mở thư mục, Xóa).
     - Nếu đã **Khóa an toàn** (thanh chỉ báo trái Emerald `#10B981`): Chỉ hiện nút **`Khôi phục`** (viền `#10B981`) + nút menu **`⋯`**.
     - Nếu ở trạng thái **Cần kiểm tra (`PARTIAL`)** (thanh trái Crimson `#EF4444`): Chỉ hiện **`Khôi phục từ két`** để chống ghi đè mất dữ liệu.
3. **Nhất Quán Ngữ Nghĩa Màu Sắc (100% Toàn App)**:
   - **Emerald (`#10B981`)**: Đã khóa an toàn trong két / PC trắng sạch 100% / Đã kết nối Online.
   - **Amber (`#F59E0B`)**: Đang mở dữ liệu rõ trên PC / Đang chờ kết nối.
   - **Cobalt (`#3B82F6`)**: Nút hành động chính (`Khóa ngay`, `Khóa Tất Cả`, `Lưu Cấu Hình`, `Mở Khóa PIN`).
   - **Crimson (`#EF4444`)**: Độc quyền cho `Protect Khẩn Cấp` (tĩnh: nền `#2A1215` viền `#EF4444`, chỉ đỏ rực khi hover) và cảnh báo lỗi nghiêm trọng.
4. **Iconography Vector Đơn Sắc (`src/ui/theme/icons.py`)**:
   - Loại bỏ **100% Emoji màu Windows** (`🛡️💬🌐⚙️🚨🔒🔓📁...`); thay bằng icon vector đơn sắc dựng bằng `Pillow` (`CTkImage`) tự động thích ứng Light/Dark Mode.
   - Không lạm dụng chữ IN HOA toàn bộ; dùng Title Case tự nhiên (`Két Dữ Liệu`, `Không Gian Zalo`, `Kết Nối & Từ Xa`, `Cài Đặt`).

### 4.2. Kiến Trúc 4 Màn Hình Chính & Màn Hình Khóa
1. **Màn hình 1 — `Két Dữ Liệu` (`DataProtectView`)**: Quản lý các Job bảo vệ tùy chọn (trừ `job_zalo_default`), dropdown chọn nhanh nơi lưu (`Chỉ Két Ổ D` vs `Két Ổ D + NAS`), nút `+ Thêm mục`, nút hành động chính thông minh (`Khóa Tất Cả` / `Khôi Phục Tất Cả`).
2. **Màn hình 2 — `Không Gian Zalo` (`ZaloVaultView`)**: Thẻ **Khiên Trung Tâm (`Centered Security Shield`)** cỡ lớn + 1 nút chính (`Khóa & Làm Trắng Zalo` hoặc `Khôi Phục & Mở Zalo`) + dải 3 thông số phẳng không viền kép + thanh xổ thu gọn `▸ Xem chi tiết 3 phân vùng dữ liệu Zalo`.
3. **Màn hình 3 — `Kết Nối & Từ Xa` (`ConnectionsView`)**: Hợp nhất `NAS Synology` (chọn profile dropdown gọn + form 2 cột + Test Connection) và `Telegram & Đa Thiết Bị` (bộ 2 cột có **Live Fleet List** đa máy từ Cloud Relay, nút `Sao chép/Dán Mã Ghép Nối`, Progressive Disclosure ẩn URL/Secret khi chọn `1 Máy tính`, và tự động đồng bộ Bot Token & Chat ID lên Cloudflare KV khi lưu).
4. **Màn hình 4 — `Cài Đặt` (`SettingsView`)**: Bố cục **2 cột phẳng Auto-Save** không cuộn: Cột trái (Dynamic Time PIN, Decoy PIN có nút Hiện/Ẩn, **Mã Khôi Phục Khẩn Cấp & Công cụ Giải mã Két Khẩn Cấp**); Cột phải (5 công tắc Switch tự lưu tức thì + chọn Theme Sáng/Tối/Hệ thống); liên kết đáy mở Modal cấu hình nâng cao & bảo trì SQLite. **Loại bỏ hoàn toàn tính năng Tự động Tắt máy tính 60s.**
5. **Màn hình Khóa (`AppLockView`) & Ngụy Trang (`DecoyAntivirusView`)**:
   - `AppLockView`: Góc trên phải hiển thị ngày giờ hệ thống nhỏ gọn (`Thứ Tư, 18/11 · 08:42`), ô nhập PIN có nút mắt xem/ẩn, đếm ngược khóa tạm nếu nhập sai nhiều lần.
   - `DecoyAntivirusView` & `SystemTrayManager`: Xóa sạch dấu vết đường dẫn két thật; System Tray tự động chuyển sang menu Antivirus trung tính khi app đang ở trạng thái `LOCKED` hoặc `DECOY_ANTIVIRUS`.

---
*Tài liệu này là chuẩn mực thiết kế bất biến cho DATA PROTECT v3.0 (cập nhật 2026-11-18).*

---

## 5. Đặc Tả Nâng Cấp DATA PROTECT v3.1.0 ("1-Touch Onboarding & OTA Auto-Updater")

### 5.1. Triết Lý Thiết Kế: "Zero-Friction Fleet Onboarding & Silent Verified OTA"
Nhằm giải quyết triệt để sự phức tạp khi ghép nối nhiều máy tính qua Telegram và nhu cầu cập nhật từ xa không gián đoạn, phiên bản `v3.1.0` nâng cấp trải nghiệm người dùng với 2 trụ cột:
1. **Ghép Nối 1-Chạm (1-Touch Onboarding)**: Rút gọn từ 6 thao tác kỹ thuật rườm rà xuống đúng **1 cú nhấp chuột**.
2. **Cập Nhật Ngầm Có Kiểm Chứng (Silent Verified OTA)**: Cập nhật tự động từ GitHub Releases qua luồng kiểm chứng mã băm SHA-256 kép và cài đặt silent không làm phiền người dùng.

```
┌────────────────────────────────────────────────────────────────────────┐
│             KIẾN TRÚC ONBOARDING & OTA UPDATE DATA PROTECT v3.1.0      │
│                                                                        │
│   TELEGRAM BOT                  DESKTOP APP (Tab Kết Nối)             │
│   Lệnh /them             ───>   Nút [📋 Ghép Nối Nhanh 1-Chạm]         │
│   (Xuất DP-PAIR:...)            (Tự đọc Clipboard & COMPUTERNAME)     │
│                                           │                            │
│                                           ▼                            │
│                                 [🚀 Kích Hoạt Cloud Relay]             │
│                                                                        │
│   GITHUB RELEASES               DESKTOP APP (Tab Cài Đặt)             │
│   Tag v3.1.x             ───>   [🔄 Kiểm Tra OTA] -> [⬇️ Cập Nhật]     │
│   (Setup.exe + SHA256)          (Tải .part -> Checksum 100% -> Inno)   │
└────────────────────────────────────────────────────────────────────────┘
```

---

### 5.2. Màn Hình Kết Nối & Từ Xa (`ConnectionsView`): Ghép Nối Nhanh 1-Chạm

#### 5.2.1. Phân Vùng Onboarding Trọng Tâm (Primary 1-Touch Card)
Đặt tại vị trí trên cùng của Cột Phải (`right_card`), nổi bật với độ cao `44px` và màu Cobalt (`#3B82F6`):
- **Tên Thiết Bị**: Ô nhập liệu `Tên Thiết Bị (máy này)` — tự động điền sẵn `%COMPUTERNAME%` của hệ thống (ví dụ `PC-VANPHONG`, `LAPTOP-MINH`), cho phép người dùng sửa đổi trực tiếp.
- **Nút Hành Động Trọng Tâm (Hero Action Button)**:
  - Nhãn: **`📋 Ghép Nối Nhanh 1-Chạm (Dán mã từ Telegram)`**
  - Icon: Vector đơn sắc `paste` (`size=16`, màu trắng `#FFFFFF`).
  - Màu sắc: `COLOR_INFO` (`#3B82F6`), hover: `COLOR_INFO_HOVER` (`#2563EB`).
  - Chiều cao: `44px`, bo góc `RADII.MD` (8px).
- **Hộp Thoại Xác Nhận 1-Chạm (`_QuickPairConfirmDialog`)**:
  - Tự động đọc Clipboard Windows. Nếu phát hiện tiền tố `DP-PAIR:...`:
    * Giải mã Base64URL để lấy máy chủ Cloud Relay (ví dụ `https://data-protect-relay.workers.dev`).
    * Hiển thị bảng tóm tắt an toàn: Máy chủ Relay, Tên thiết bị, và nút bấm duy nhất: **`[ 🚀 Ghép Nối & Kích Hoạt Ngay ]`**.
  - Nếu Clipboard chưa có mã: Hiển thị 1 ô dán duy nhất để người dùng paste mã vào và kích hoạt ngay.
- **Nút Phụ Sao Chép**: `📤 Sao chép Mã Ghép Nối` (`height: 32px`, viền `1px #334155`) phục vụ trường hợp máy tính này là máy chủ gốc và muốn chia sẻ mã ghép nối cho máy trạm khác.

#### 5.2.2. Vùng Thu Gọn Kỹ Thuật (Progressive Disclosure Drawer)
- Gom **100% các trường kỹ thuật nâng cao** vào ngăn kéo thu gọn:
  `▸ ⚙️ Cấu hình nâng cao / Máy chủ gốc (Tùy chọn)` (mặc định đóng):
  - Radio chọn chế độ: `1 Máy tính (Trực tiếp)` vs `Đa thiết bị (Cloud Relay)`.
  - Các trường chi tiết: `Cloud Relay URL`, `Relay Secret` (kèm nút mắt ẩn/hiện), `Bot Token`, `Chat ID`.
  - Nút `Lưu Cấu Hình Nâng Cao`.
- **Hiệu quả UX**: Màn hình chính cực kỳ thoáng đãng, bảo đảm chuẩn **Zero-Scroll** trong khung `1040x680`.

---

### 5.3. Màn Hình Cài Đặt (`SettingsView`): Phân Vùng Cập Nhật Tự Động (OTA Auto-Updater)

#### 5.3.1. Bố Cục Không Gian Zero-Scroll
Phân vùng OTA được tích hợp vào Cột Phải của `SettingsView`, ngay bên dưới bộ chọn Giao diện (Theme Selector), tận dụng khoảng trống khả dụng >140px, phân tách bằng đường viền hairline `1px #1E293B`:

```
┌─────────────────────────────────────────────────────────────────┐
│ GIAO DIỆN & CẬP NHẬT HỆ THỐNG                                   │
│ Chế độ màu sắc: [  Tối  |  Sáng  |  Hệ thống  ]                 │
├─────────────────────────────────────────────────────────────────┤
│ CẬP NHẬT HỆ THỐNG (OTA)                                         │
│ Phiên bản hiện tại: [ v3.1.0 ]       [ 🔄 Kiểm Tra Cập Nhật ]   │
│                                                                 │
│ 🌟 Có bản cập nhật mới: v3.1.1 (Phát hành hôm nay)              │
│ • Sửa lỗi Zalo QR bootstrap & bảo toàn toàn vẹn Electron ASAR   │
│ • Ghép nối nhanh Telegram 1-chạm & hỗ trợ lệnh /update từ xa   │
│                                                                 │
│ [ ⬇️ Cập Nhật Ngay 1-Click ]    [ Xem Chi Tiết Trên GitHub ]    │
│ [████████████████████░░░░░░░░░] 68% · 4.2 MB/s · SHA-256: OK    │
└─────────────────────────────────────────────────────────────────┘
```

#### 5.3.2. Dải Trạng Thái Viễn Trắc OTA Thời Gian Thực
1. **Trạng thái Mặc định**:
   - Hiển thị nhãn phiên bản `v3.1.0` (font Monospace `Consolas` bold) + nút **`🔄 Kiểm Tra Cập Nhật OTA`** (`get_icon("refresh")`).
   - Dòng chú thích: *"Tự động kiểm tra bản phát hành mới từ GitHub Releases qua kết nối mã hóa an toàn"*.
2. **Trạng thái Đang Kiểm Tra**:
   - Nút kiểm tra chuyển sang trạng thái Disabled kèm nhãn *"Đang kiểm tra từ GitHub..."*.
3. **Trạng thái Đã Mới Nhất**:
   - Badge Emerald `#10B981` tinh tế: *"✓ Bạn đang sử dụng phiên bản mới nhất"*.
4. **Trạng thái Có Bản Cập Nhật Mới**:
   - Khung thẻ con nổi bật nền `THEME_SURFACE_INSET`, viền `1px solid #10B981`, bo góc `RADII.MD`:
     * Tiêu đề: `🌟 Có bản cập nhật mới: vX.Y.Z` màu Emerald.
     * Tóm tắt Release Notes ngắn gọn.
     * Nút **`⬇️ Cập Nhật Ngay 1-Click`** (`get_icon("download", size=15, accent="white")`, nền `COLOR_SUCCESS` Emerald `#10B981`, chữ trắng, bo góc `RADII.MD`).
5. **Trạng thái Đang Tải & Xác Thực Toàn Vẹn**:
   - Thanh tiến trình mini `height: 6px`, màu Cobalt `#3B82F6` (hoặc Emerald khi xác thực hash).
   - Chỉ số viễn trắc Monospace `Consolas` `tabular-nums`: Tốc độ tải (`MB/s`), dung lượng đã tải / tổng dung lượng, và trạng thái `SHA-256: Khớp 100%`.
   - Khi kiểm chứng hoàn tất: Ứng dụng kích hoạt Inno Setup silent upgrade (`/VERYSILENT /SUPPRESSMSGBOXES /NORESTART`) và tự động khởi động lại sau giây lát.

---

### 5.4. Hệ Thống Icon Vector Đơn Sắc Bổ Sung (`src/ui/theme/icons.py`)
- **Icon `download`**: Vẽ bằng Pillow với tọa độ chuẩn hóa 24x24 (mũi tên hướng xuống khay chứa tài nguyên), áp dụng supersampling 2x và bộ lọc downsampling LANCZOS, tự thích ứng màu sắc với cả Dark/Light mode hoặc accent ngữ nghĩa (`success`/`white`).
- **Triệt tiêu 100% AI Slop**: Toàn bộ nút bấm OTA và Onboarding sử dụng icon vector monochrome kết hợp chữ thường Title Case tự nhiên, cấm tuyệt đối emoji màu và gradient lòe loẹt.

---
*Tài liệu này là chuẩn mực thiết kế bổ sung cho DATA PROTECT v3.1.0 (cập nhật 2026-11-29).*

---

## 6. Đặc Tả Thiết Kế DATA PROTECT v3.1.1 ("Zalo Privacy Lock & Network Isolation")

### 6.1. Triết Lý Thiết Kế: "Zero Leakage & Non-Intrusive Privacy Isolation"
Sau khi Protect Zalo trên PC, dữ liệu chat và tài liệu nhạy cảm phải được bảo vệ tuyệt đối:
1. **Cô Lập Mạng Tùy Chọn Khi Khóa (Optional Network Isolation)**: Ngăn chặn Zalo tự động kéo dữ liệu từ máy chủ (Cloud của tôi / My Documents) hoặc quét mã QR đăng nhập khi thiết bị đang ở trạng thái bảo vệ.
2. **Không Can Thiệp Nhị Phân (Zero Binary Tampering)**: Không vá sửa tệp `app.asar` hay nhị phân Zalo để tôn trọng cơ chế `EmbeddedAsarIntegrityValidation` của Electron, giúp Zalo khởi động mượt mà, không crash.
3. **Bảo Tồn Tuyệt Đối Chuẩn Zero-Scroll `1040x680`**: Tinh chỉnh nhịp điệu khoảng cách (spacing rhythm) trong thẻ `Tự Động Hóa` để bổ sung công tắc thứ 6 mà không làm phát sinh thanh cuộn ngoài ý muốn.

---

### 6.2. Thiết Kế Công Tắc "Chặn Mạng Zalo Khi Đang Khóa" (`SettingsView`)

#### 6.2.1. Vị Trí & Phân Cấp Thị Giác (Visual Hierarchy)
Đặt trong thẻ `Tự Động Hóa` (Card 1, Cột Phải của `SettingsView`), tiếp nối sau công tắc `Tailscale VPN`:
- **Nhãn Công Tắc**: **`Chặn mạng Zalo khi đang Khóa`** (Font `FONT_BODY_MD`, 13px Regular).
- **Màu Thanh Trượt Active**: `COLOR_WARNING` (Amber `#F59E0B`) — biểu thị lớp khiên bảo vệ mạng chuyên biệt.
- **Dòng Chú Thích Phụ (Micro-copy)**:
  * Nội dung: *`Ngăn quét QR & chặn tự tải My Documents từ Cloud khi đã khóa`*
  * Kiểu chữ: `FONT_CAPTION` (10px Medium), màu `THEME_INK_MUTED` (`#94A3B8`).
  * Căn lề: `padx=46` (thẳng hàng chính xác với nhãn công tắc sau nút gạt 36px).

#### 6.2.2. Tinh Chỉnh Spacing Công Thái Học (Ergonomics Spacing Grid)
Để đảm bảo chiều cao của thẻ `Tự Động Hóa` không đội lên làm chèn ép phân vùng Theme và OTA bên dưới:
- Điều chỉnh khoảng cách dọc giữa các switch từ `pady=7` thành `pady=5` (hoặc `pady=(5, 6)`).
- Tổng chiều cao tăng thêm của switch thứ 6 kèm chú thích phụ được bù trừ hoàn hảo bởi việc tối ưu margin, giữ nguyên chiều cao tổng thể của cửa sổ `1040x680` với **Zero Vertical Scroll**.

#### 6.2.3. Quy Tắc Đồng Bộ Trạng Thái & Tự Lưu (Auto-Save Semantics)
- Khóa cấu hình trong SQLite `app_settings`: `"zalo_offline_block_when_locked"` (mặc định: `"0"` = Tắt).
- Khi người dùng gạt bật: Tự động lưu tức thì không cần nút Save.
  * Nếu Zalo hiện ĐANG ở trạng thái `LOCKED`: Kích hoạt chặn mạng ngay lập tức.
  * Nếu Zalo ở trạng thái `UNLOCKED`: Sẵn sàng kích hoạt vào lần khóa kế tiếp.
- Khi người dùng gạt tắt (hoặc khi Mở khóa Zalo / Gỡ cài đặt app): Tự động giải phóng lớp chặn mạng 100%, trả lại kết nối thông suốt cho Zalo.

---
*Tài liệu này là chuẩn mực thiết kế bổ sung cho DATA PROTECT v3.1.1 (cập nhật 2026-11-30).*



