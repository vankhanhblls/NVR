# NVR PRO — Hệ Thống Đầu Ghi Camera (Dahua Style) + App iOS

Hệ thống đầu ghi hình camera mạng (**Network Video Recorder**) viết bằng **Python (FastAPI + SQLite + FFmpeg + psutil/lsblk)** kèm **App iOS native (SwiftUI)** hỗ trợ giao thức **P2P** và tự động build file `.ipa` cho iPhone qua **GitHub Actions**.

## Tổng hợp toàn bộ tính năng

### 1. Xem trực tiếp (Live View)
- Chia màn hình `1x1`, `2x2`, `3x3`, `4x4`, nhấp đúp phóng to/thu nhỏ đúng kênh, toàn màn hình, đổi tỷ lệ `Vừa khung / Phủ kín`.
- Tự động tạm dừng luồng Live khi chuyển tab để tiết kiệm CPU/băng thông.
- Điều khiển **PTZ 8 hướng**, Zoom +/-, Presets, **Chụp ảnh nhanh (Snapshot)**, nút **Bật/Tắt ghi thủ công (`● / ⏹`)**, nút **Tải lại luồng (`↻`)**.

### 2. Quản lý Camera & Dò tìm thông minh
- Hỗ trợ đa giao thức: **ONVIF**, **RTSP**, **P2P (UID / Serial Number)**, **HTTP MJPEG**, **HTTP Snapshot** (không qua RTSP, hỗ trợ Tài khoản/Mật khẩu Basic Auth).
- **Quy trình 2 bước**: Quét tìm IP Camera ONVIF trong LAN → Nhập Tài khoản/Mật khẩu → Tự động gọi ONVIF SOAP `GetStreamUri` hoặc tự kiểm thử thực tế bằng FFmpeg để lấy đúng link RTSP đang hoạt động.
- Nút **🔄 Khởi động lại Camera** (ONVIF `SystemReboot` + khởi động lại tiến trình ghi hình cô lập, không ảnh hưởng camera khác).

### 3. Ghi hình, Nén video & Xem lại (Playback)
- **Cấu hình ghi hình & nén chi tiết**: `H.265/HEVC`, `H.264/AVC`, hoặc `Copy gốc` (nhẹ CPU), tùy chỉnh CRF, Preset, Bitrate, FPS, Audio AAC, Pre/Post-record, lịch ghi 7x24.
- **Tự động giải mã H.265 → H.264 trên máy chủ** khi xem lại bằng trình duyệt web.
- **Lịch xem lại thông minh**: Chấm **xanh lá** (có video), chấm **đỏ** (có chuyển động/AI).
- **Thanh tua kéo dài thời gian (Zoomable Timeline)**: Thu phóng `24h / 6h / 1h / 15p` bằng nút hoặc con lăn chuột, kéo kim đỏ tua trực tiếp, đánh dấu ghim sự kiện AI Người/Xe/Chuyển động và nhảy nhanh giữa các sự kiện.

### 4. AI Phát hiện Thông minh & Chống báo động giả
- Phát hiện **Người (Person)**, **Xe cộ (Vehicle)**, **Động vật/Khác** trong **Vùng giám sát xâm nhập (Intrusion Zone)**.
- **Chống gió, lá cây, ruồi muỗi, côn trùng bay qua**: Gaussian Blur + lọc kích thước tối thiểu + xác nhận đa khung hình liên tiếp (`ai_min_frames`) + hỗ trợ AI local OpenCV HOG.
- **Lịch kích hoạt AI 7 ngày x 24 giờ** (có nút chọn nhanh `24/7`, `Chỉ ban đêm 18h-06h`, `Ngoài giờ HC`).
- **Tab `🎬 Xem trước CĐ`**: Thư viện ảnh cảnh báo chuyển động/AI, cấu hình tự động lưu/xóa theo số ngày, bấm nhảy thẳng tới đoạn video tương ứng.

### 5. Lưu trữ Ổ cứng Linux, P2P & Bảo mật nhiều lớp
- **Ổ cứng Linux (`lsblk` + `psutil`)**: Đọc danh sách HDD/SSD/NVMe, duyệt thư mục, tạo thư mục lưu trữ NVR, tự động ghi đè FIFO khi đầy.
- **Truyền dẫn P2P (WebRTC Signaling + STUN/TURN)**: Sinh mã `Device SN` và `Access Code`, WebSocket `/ws/p2p/{sn}`.
- **Tự động dò FFmpeg Engine** trên cả Windows và Linux.
- **Bảo mật**: Ma trận phân quyền RBAC 12 quyền ràng buộc chặt Backend & Frontend, chống Brute-Force đăng nhập, mã hóa mật khẩu camera (`enc:v1:`) + PBKDF2-SHA256 cho user, Security Headers (CSP, X-Frame-Options...), nút Ẩn/Hiện mật khẩu (`👁️ / 🙈`) toàn hệ thống.

---

## Cách đẩy lên GitHub bằng VS Code để tự động Build App iOS (`.ipa`)

1. Mở thư mục `d:\CODE\NVR` bằng **VS Code**.
2. Nhấn biểu tượng **Source Control (`Ctrl + Shift + G`)** ở thanh bên trái.
3. Nhấn **Publish Branch** (hoặc **Publish to GitHub**) → Chọn **Private** hoặc **Public Repository** → Xác nhận.
4. Vào GitHub Repository vừa tạo → chọn tab **Actions** → workflow **Build iOS App (IPA)** sẽ tự động chạy trên máy macOS của GitHub (~3–5 phút).
5. Khi xong, tải file **`NVRPro-iOS-IPA`** (`NVRPro-iOS-unsigned.ipa`) ở mục **Artifacts** và cài lên iPhone bằng **AltStore**, **Sideloadly**, hoặc **TrollStore**.
