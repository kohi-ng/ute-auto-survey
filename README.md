# HCMUTE Auto Khảo Sát

Tool tự động đăng nhập `online.hcmute.edu.vn`, vào mục **Xem điểm**, gom toàn bộ phiếu khảo sát môn học trên `khaosatute.hcmute.edu.vn`, điền theo cấu hình (mặc định: **mức 5 — Hoàn toàn đồng ý**, lời khuyên **`không có`**), bấm gửi và kiểm tra lại kết quả.

## Tính năng chính
- **Cắm là chạy (1-click)**:
  - Mở giao diện Web cục bộ (`http://127.0.0.1:8765`) trực quan, không cần cài server ngoài.
  - Hỗ trợ build sẵn file `.exe` (Windows) và binary (Linux) tự động trên **GitHub Actions** — tải về bấm đúp là chạy (dùng luôn Google Chrome có sẵn trên máy, không cần tải thêm Chromium).
- **Hỗ trợ cả 2 cách đăng nhập**:
  - **MSSV + Mật khẩu**: nhập trực tiếp trên giao diện để tự động điền.
  - **Google Sinh viên**: để trống tài khoản và bấm **Bắt đầu**, cửa sổ Chrome sẽ mở ra để bạn đăng nhập 1 lần; phiên đăng nhập được lưu tại thư mục `browser_profile/` cho các lần sau.
- **Tùy chỉnh linh hoạt**:
  - Chọn mức điểm (`5`, `Ngẫu nhiên 4–5`, `4`, `3`, `2`, `1`).
  - Nhập nội dung lời khuyên mặc định (`không có`).
  - Chế độ tự động gửi luôn hoặc chỉ điền thử 1 phiếu để xem trước.
  - Hỗ trợ cả **CLI** cho người thích chạy bằng dòng lệnh.

---

## Cách dùng nhanh

### Cách 1: Tải file build sẵn từ GitHub Actions / Releases (Dễ nhất)
1. Đẩy thư mục này lên GitHub repo của bạn.
2. Vào tab **Actions** → chọn workflow **Build HCMUTE Auto Khảo Sát** → tải artifact `HCMUTE-Auto-KhaoSat-Windows` (file `.exe`) hoặc `HCMUTE-Auto-KhaoSat-Linux`.
   - *(Hoặc tạo tag `git tag v1.0.0 && git push origin v1.0.0` để GitHub tự tạo trang **Releases** kèm file tải về).*
3. Chạy file `HCMUTE-Auto-KhaoSat.exe` → trình duyệt tự mở giao diện cấu hình → bấm **▶ Bắt đầu tự động khảo sát**.

### Cách 2: Chạy trực tiếp từ mã nguồn (Windows / Linux / macOS)
- **Windows**: Bấm đúp file `run.bat` (lần đầu tự tạo `.venv` và cài Playwright).
- **Linux / macOS**:
  ```bash
  chmod +x run.sh
  ./run.sh
  ```

### Cách 3: Chạy bằng dòng lệnh (CLI)
```bash
# Mặc định: mức 5, lời khuyên "không có", tự động gửi
python app.py --cli

# Tùy chỉnh mức ngẫu nhiên 4-5 và lời khuyên riêng
python app.py --cli --rating random_4_5 --comment "không có"

# Truyền MSSV và mật khẩu trực tiếp
python app.py --cli --username 20110001 --password "mat_khau"

# Chỉ điền thử phiếu đầu tiên để xem trước (không bấm gửi)
python app.py --cli --dry-run
```

---

## Bảo mật & Quyền riêng tư
- 100% chạy cục bộ trên máy của bạn (`127.0.0.1`), không gửi tài khoản hay dữ liệu ra bất kỳ máy chủ bên ngoài nào.
- `config.json` và `browser_profile/` đã được thêm vào `.gitignore` để không bị đẩy nhầm lên GitHub.
