# Hướng Dẫn Thiết Lập Cloud Relay Động Đa Thiết Bị v3.0.0
Dự án: **DATA PROTECT (`Backup-data-to-NAS`) — Cloudflare Worker Serverless Relay v3.0.0**

Tài liệu này hướng dẫn triển khai hệ thống điều khiển từ xa qua Telegram bằng **1 Bot duy nhất** cho **N máy tính không giới hạn** (`PC Việt Trì`, `PC Vĩnh Phúc`, `PC Bắc Ninh`...) với cơ chế **Zero-Touch Config Sync** và **Dynamic Fleet Registry**.

---

## 1. Điểm Mới Trên Kiến Trúc Cloud Relay v3.0.0

```mermaid
flowchart TD
    User["📱 Bạn (Telegram)"] -->|"/khoa, /status, /may"| CF["☁️ Cloudflare Worker v3.0"]
    CF -->|"Đọc cfg:telegram & devices:registry"| KV["📦 Cloudflare KV (DATA_PROTECT_KV)"]
    CF -->|"Menu động N máy + 🟢/🔴"| User
    User -->|"Chạm nút Khóa 1 máy / Khóa Tất Cả"| CF
    CF -->|"Ghi riêng cmd:<device_id> (TTL 24h)"| KV

    PC1["🖥️ PC Việt Trì"] -->|"X-Relay-Secret + Heartbeat/Poll"| CF
    PC2["🖥️ PC Vĩnh Phúc"] -->|"X-Relay-Secret + Heartbeat/Poll"| CF
    PCN["🖥️ PC Bắc Ninh / PC #N"] -->|"DP-PAIR ghép nối 1s"| CF

    PC1 -->|"POST /api/config (Đổi Bot/Chat từ App)"| CF
    PCN -->|"POST /api/report (Dùng Bot mới tự động)"| CF
```

1. **Zero-Touch Config Sync (`POST /api/config`)**:
   - Trên Cloudflare Dashboard, bạn **chỉ cần cấu hình duy nhất biến `RELAY_SECRET`**.
   - Khi thay đổi `Bot Token` hoặc `Chat ID` ngay trong ứng dụng Desktop (`Kết Nối & Từ Xa`), ứng dụng đẩy cấu hình lên `DATA_PROTECT_KV` (`cfg:telegram`), Worker tự động kiểm tra `getMe`, gỡ Webhook bot cũ (nếu đổi), tự cài `setWebhook` kèm chữ ký `X-Telegram-Bot-Api-Secret-Token`, đăng ký menu 4 lệnh (`setMyCommands`) và gửi tin xác nhận về Telegram — **không cần mở trình duyệt chạy URL thủ công hay sửa biến Cloudflare**.
2. **Dynamic Fleet Registry (`devices:registry`)**:
   - Không giới hạn số lượng máy tính và không hardcode tên máy trong code Worker.
   - Bất kỳ máy nào kết nối bằng mã ghép nối `DP-PAIR:...` và gửi nhịp tim `POST /api/heartbeat` đều tự động được thêm vào `devices:registry` (kèm thông báo Telegram báo máy mới kết nối).
3. **Bảo Mật P0 (v3.0.0)**:
   - **Fail-Closed Auth**: Tất cả endpoint `/api/*` yêu cầu header `X-Relay-Secret` (so sánh hằng thời gian `timingSafeEqual`). Tuyệt đối không truyền secret qua URL query string. Nếu Worker thiếu `RELAY_SECRET`, mọi API trả `503`.
   - **Bỏ hoàn toàn `cmd:all`**: Lệnh `Khóa Tất Cả` phát cờ riêng `cmd:<device_id>` cho từng máy trong `devices:registry`, loại bỏ hoàn toàn lỗi tự khóa lặp lại suốt 24 giờ.
   - **Webhook Secret Verification**: Mọi request tới `/webhook` khi cấu hình qua `cfg:telegram` bắt buộc phải khớp header `X-Telegram-Bot-Api-Secret-Token = SHA256("webhook:" + RELAY_SECRET)`.
   - **Clean `/health`**: Chỉ trả trạng thái tổng quát (`status`, `service`, `version: "3.0.0"`, `configured`), không rò rỉ danh sách máy hay timestamp ra public.

---

## 2. Triển Khai Cloudflare Worker (Chỉ 1 Lần Duy Nhất)

### Bước 2.1: Tạo Worker và dán mã nguồn
1. Đăng nhập [Cloudflare Dashboard](https://dash.cloudflare.com/) (gói miễn phí 100,000 requests/ngày).
2. Vào **Compute (Workers & Pages)** $\to$ **Create application** $\to$ **Create Worker** (VD: `dataprotect-relay`) $\to$ **Deploy**.
3. Chọn **Edit code**, xóa code mẫu, dán toàn bộ nội dung tệp [`serverless/cloudflare_worker.js`](../serverless/cloudflare_worker.js) vào và bấm **Deploy**.

### Bước 2.2: Tạo và gắn KV Namespace `DATA_PROTECT_KV`
1. Vào **Storage & Databases** $\to$ **KV** $\to$ **Create namespace** $\to$ đặt tên `DATA_PROTECT_KV`.
2. Mở Worker `dataprotect-relay` $\to$ **Settings** $\to$ **Bindings** $\to$ **Add binding** $\to$ **KV Namespace**:
   - **Variable name**: `DATA_PROTECT_KV` (bắt buộc đúng chính tả).
   - **KV namespace**: chọn `DATA_PROTECT_KV`.

### Bước 2.3: Cài đặt Secret bắt buộc `RELAY_SECRET`
1. Vào **Settings** $\to$ **Variables and Secrets** của Worker $\to$ **Add** (khuyên dùng loại **Secret**):
   - **`RELAY_SECRET`**: Mật khẩu bảo mật chung giữa các máy PC và Worker (VD: chuỗi ngẫu nhiên mạnh 24–32 ký tự).
2. *(Tùy chọn)* Bạn **không cần** điền `TELEGRAM_BOT_TOKEN` hay `ALLOWED_CHAT_ID` trên Cloudflare nữa — ứng dụng Desktop sẽ tự đồng bộ qua `/api/config`!

---

## 3. Kích Hoạt Từ Ứng Dụng Desktop & Ghép Nối Máy Mới

### Trên Máy Tính Đầu Tiên (Cấu hình chính):
1. Mở **DATA PROTECT** $\to$ Tab **Kết Nối & Từ Xa** $\to$ Mục **Telegram & Cloud Relay**.
2. Nhập:
   - **Tên Thiết Bị**: VD `PC Việt Trì` (tự sinh Device ID `pc_viet_tri`).
   - **Cloud Relay URL**: `https://dataprotect-relay.<subdomain>.workers.dev`
   - **Relay Secret**: Nhập `RELAY_SECRET` đã đặt ở Bước 2.3.
   - **Telegram Bot Token** & **Chat ID**.
3. Bấm **Lưu & Đồng Bộ Lên Cloud** (`POST /api/config`).
   - Ứng dụng tự xác minh Bot Token, cài Webhook bảo mật lên Cloudflare Worker và nhắn tin xác nhận về Telegram ngay lập tức!
4. Bấm **Sao chép Mã Ghép Nối (`DP-PAIR:...`)** để dùng cho các máy tiếp theo.

### Trên Máy Tính Thứ 2, 3, 4... (`PC Vĩnh Phúc`, `PC Bắc Ninh`...):
1. Mở **DATA PROTECT** $\to$ Tab **Kết Nối & Từ Xa**.
2. Dán chuỗi **`DP-PAIR:...`** vào ô **Mã Ghép Nối Nhanh** (tự điền Cloud Relay URL và Relay Secret trong 1 giây).
3. Đặt **Tên Thiết Bị** (VD: `PC Bắc Ninh` $\to$ tự sinh ID `pc_bac_ninh`) và bấm **Lưu**.
4. Máy mới tự động gửi nhịp tim lên Worker và báo ngay trên Telegram:
   `🖥️ THIẾT BỊ MỚI ĐÃ KẾT NỐI: [PC Bắc Ninh] — Đã tự động thêm vào danh sách /khoa.`
5. Khi đổi `Bot Token` hoặc `Chat ID` trên bất kỳ máy nào và bấm đồng bộ, tất cả các máy khác báo cáo qua `/api/report` sẽ tự động gửi về Bot/Chat ID mới.

---

## 4. Các Lệnh Điều Khiển Trên Telegram

| Lệnh | Chức năng |
| :--- | :--- |
| `/khoa` *(hoặc `/lock`, `/panic`)* | Hiển thị bàn phím Inline Keyboard động (xếp 2 cột khi > 2 máy) với trạng thái `🟢`/`🔴` từng máy và nút `🚨 Khóa Tất Cả (<N> máy)`. |
| `/status` *(hoặc `/check`)* | Hiển thị trạng thái Online/Offline và thời gian hoạt động gần nhất của toàn bộ N máy trong `devices:registry`. |
| `/may` *(hoặc `/devices`)* | Liệt kê danh sách tất cả máy kèm nút `[ 🗑️ Gỡ <Tên máy> ]` (có bước xác nhận) để xóa máy cũ/thanh lý ngay trên Telegram. |
| `/help` *(hoặc `/start`)* | Hiển thị hướng dẫn nhanh các lệnh điều khiển. |
