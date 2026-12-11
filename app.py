from __future__ import annotations

import argparse
import json
import socket
import sys
import threading
import time
import webbrowser
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from survey_engine import SurveyConfig, SurveyRunner, get_app_dir


CONFIG_FILE = get_app_dir() / "config.json"


def load_saved_config() -> dict:
    defaults = {
        "username": "",
        "password": "",
        "save_credentials": False,
        "rating_mode": "5",
        "comment": "không có",
        "auto_submit": True,
        "headless": False,
    }
    if CONFIG_FILE.exists():
        try:
            data = json.loads(CONFIG_FILE.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                defaults.update(data)
        except Exception:
            pass
    return defaults


def save_config(data: dict) -> None:
    payload = {
        "rating_mode": data.get("rating_mode", "5"),
        "comment": data.get("comment", "không có"),
        "auto_submit": bool(data.get("auto_submit", True)),
        "headless": bool(data.get("headless", False)),
        "save_credentials": bool(data.get("save_credentials", False)),
    }
    if payload["save_credentials"]:
        payload["username"] = data.get("username", "")
        payload["password"] = data.get("password", "")
    else:
        payload["username"] = ""
        payload["password"] = ""
    CONFIG_FILE.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")


class AppState:
    def __init__(self) -> None:
        self.lock = threading.Lock()
        self.running = False
        self.status = "idle"  # idle | running | done | error | stopped
        self.current = 0
        self.total = 0
        self.current_label = ""
        self.logs: list[dict] = []
        self.stop_event: threading.Event | None = None
        self.worker_thread: threading.Thread | None = None

    def add_log(self, msg: str, level: str = "info") -> None:
        ts = time.strftime("%H:%M:%S")
        with self.lock:
            self.logs.append({"ts": ts, "level": level, "msg": msg})
            if len(self.logs) > 200:
                self.logs = self.logs[-200:]

    def set_progress(self, cur: int, tot: int, label: str = "") -> None:
        with self.lock:
            self.current = cur
            self.total = tot
            self.current_label = label

    def snapshot(self) -> dict:
        with self.lock:
            return {
                "running": self.running,
                "status": self.status,
                "current": self.current,
                "total": self.total,
                "current_label": self.current_label,
                "logs": list(self.logs),
            }

    def start(self, cfg_dict: dict) -> tuple[bool, str]:
        with self.lock:
            if self.running:
                return False, "Đang có tiến trình chạy rồi."
            self.running = True
            self.status = "running"
            self.current = 0
            self.total = 0
            self.current_label = "Đang khởi động..."
            self.logs = []
            self.stop_event = threading.Event()

        save_config(cfg_dict)
        cfg = SurveyConfig(
            username=str(cfg_dict.get("username", "") or ""),
            password=str(cfg_dict.get("password", "") or ""),
            rating_mode=str(cfg_dict.get("rating_mode", "5") or "5"),
            comment=str(cfg_dict.get("comment", "không có") or "không có"),
            auto_submit=bool(cfg_dict.get("auto_submit", True)),
            headless=bool(cfg_dict.get("headless", False)),
        )

        def worker():
            runner = SurveyRunner(
                config=cfg,
                on_log=self.add_log,
                on_progress=self.set_progress,
                stop_event=self.stop_event,
            )
            res = runner.run()
            with self.lock:
                self.running = False
                if res.stopped:
                    self.status = "stopped"
                elif res.error:
                    self.status = "error"
                else:
                    self.status = "done"

        self.worker_thread = threading.Thread(target=worker, daemon=True)
        self.worker_thread.start()
        return True, "Đã bắt đầu chạy."

    def stop(self) -> None:
        with self.lock:
            if self.stop_event:
                self.stop_event.set()
        self.add_log("Đang yêu cầu dừng...", "warn")


STATE = AppState()


HTML_PAGE = r"""<!DOCTYPE html>
<html lang="vi">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>HCMUTE Auto Khảo Sát</title>
  <style>
    * { box-sizing: border-box; margin: 0; padding: 0; }
    body {
      font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, Arial, sans-serif;
      background: #f1f5f9;
      color: #0f172a;
      min-height: 100vh;
      display: flex;
      justify-content: center;
      padding: 24px 16px;
    }
    .wrap {
      width: 100%;
      max-width: 560px;
      display: flex;
      flex-direction: column;
      gap: 14px;
    }
    .header {
      display: flex;
      align-items: center;
      justify-content: space-between;
    }
    .brand {
      display: flex;
      align-items: center;
      gap: 10px;
    }
    .badge {
      background: #0b5ed7;
      color: #fff;
      font-weight: 800;
      font-size: 12px;
      padding: 5px 10px;
      border-radius: 8px;
      letter-spacing: 0.5px;
    }
    h1 { font-size: 20px; font-weight: 800; }
    .pill {
      font-size: 12px;
      font-weight: 700;
      padding: 5px 12px;
      border-radius: 999px;
    }
    .pill-idle { background: #e2e8f0; color: #475569; }
    .pill-running { background: #dbeafe; color: #1d4ed8; }
    .pill-done { background: #dcfce7; color: #15803d; }
    .pill-error { background: #fee2e2; color: #b91c1c; }
    .pill-stopped { background: #fef3c7; color: #b45309; }

    .card {
      background: #fff;
      border: 1px solid #e2e8f0;
      border-radius: 12px;
      padding: 16px;
      display: flex;
      flex-direction: column;
      gap: 12px;
      box-shadow: 0 2px 6px rgba(15, 23, 42, 0.04);
    }
    .card-title {
      font-size: 12px;
      font-weight: 800;
      color: #334155;
      text-transform: uppercase;
      letter-spacing: 0.4px;
    }
    .hint {
      font-size: 12.5px;
      color: #64748b;
      line-height: 1.45;
    }
    .grid-2 {
      display: grid;
      grid-template-columns: 1fr 1fr;
      gap: 10px;
    }
    .field {
      display: flex;
      flex-direction: column;
      gap: 5px;
    }
    label {
      font-size: 13px;
      font-weight: 600;
      color: #334155;
    }
    input[type="text"], input[type="password"], select {
      width: 100%;
      padding: 9px 11px;
      border: 1px solid #cbd5e1;
      border-radius: 8px;
      font-size: 13.5px;
      outline: none;
      background: #fff;
    }
    input:focus, select:focus {
      border-color: #0b5ed7;
      box-shadow: 0 0 0 3px rgba(11, 94, 215, 0.12);
    }
    .pwd-wrap { position: relative; display: flex; align-items: center; }
    .pwd-wrap input { padding-right: 36px; }
    .eye-btn {
      position: absolute;
      right: 6px;
      border: none;
      background: none;
      cursor: pointer;
      font-size: 15px;
      opacity: 0.7;
    }
    .eye-btn:hover { opacity: 1; }
    .check-row {
      display: flex;
      align-items: center;
      gap: 8px;
      font-size: 13px;
      color: #334155;
      cursor: pointer;
      user-select: none;
    }
    .check-row input { width: 15px; height: 15px; accent-color: #0b5ed7; cursor: pointer; }
    .actions { display: flex; gap: 10px; }
    .btn {
      flex: 1;
      padding: 12px 16px;
      border: none;
      border-radius: 10px;
      font-size: 14px;
      font-weight: 700;
      cursor: pointer;
    }
    .btn:disabled { opacity: 0.55; cursor: not-allowed; }
    .btn-primary { background: #0b5ed7; color: #fff; }
    .btn-primary:hover:not(:disabled) { background: #094db3; }
    .btn-danger { background: #dc2626; color: #fff; }
    .btn-danger:hover:not(:disabled) { background: #b91c1c; }
    .hidden { display: none !important; }

    .prog-head {
      display: flex;
      justify-content: space-between;
      font-size: 13px;
      font-weight: 600;
      color: #334155;
    }
    .prog-track {
      width: 100%;
      height: 9px;
      background: #e2e8f0;
      border-radius: 999px;
      overflow: hidden;
    }
    .prog-fill {
      height: 100%;
      background: linear-gradient(90deg, #0b5ed7, #2563eb);
      width: 0%;
      transition: width 0.25s ease;
    }
    .log-box {
      height: 200px;
      overflow-y: auto;
      background: #0f172a;
      color: #e2e8f0;
      border-radius: 8px;
      padding: 10px 12px;
      font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
      font-size: 12px;
      line-height: 1.5;
      display: flex;
      flex-direction: column;
      gap: 4px;
    }
    .log-info { color: #cbd5e1; }
    .log-success { color: #4ade80; }
    .log-warn { color: #fbbf24; }
    .log-error { color: #f87171; }
    .ts { color: #64748b; margin-right: 6px; }
  </style>
</head>
<body>
  <div class="wrap">
    <div class="header">
      <div class="brand">
        <span class="badge">HCMUTE</span>
        <h1>Auto Khảo Sát</h1>
      </div>
      <span id="statusPill" class="pill pill-idle">Sẵn sàng</span>
    </div>

    <div class="card">
      <div class="card-title">1. Đăng nhập online.hcmute.edu.vn (Tùy chọn)</div>
      <p class="hint">
        • Nếu dùng <strong>MSSV + Mật khẩu</strong>: nhập bên dưới để tự động điền.<br />
        • Nếu dùng <strong>Google Sinh viên</strong>: cứ để trống rồi bấm <strong>Bắt đầu</strong> — cửa sổ Chrome sẽ mở ra để bạn đăng nhập 1 lần (phiên đăng nhập được lưu lại cho các lần sau).
      </p>
      <div class="grid-2">
        <div class="field">
          <label for="username">Tên đăng nhập (MSSV)</label>
          <input id="username" type="text" placeholder="VD: 20110001" />
        </div>
        <div class="field">
          <label for="password">Mật khẩu</label>
          <div class="pwd-wrap">
            <input id="password" type="password" placeholder="••••••" />
            <button id="eyeBtn" class="eye-btn" type="button" title="Hiện/Ẩn">👁</button>
          </div>
        </div>
      </div>
      <label class="check-row">
        <input id="saveCredentials" type="checkbox" />
        <span>Lưu tài khoản vào <code>config.json</code> trên máy này</span>
      </label>
    </div>

    <div class="card">
      <div class="card-title">2. Cấu hình khảo sát</div>
      <div class="field">
        <label for="ratingMode">Mức đánh giá các tiêu chí</label>
        <select id="ratingMode">
          <option value="5">5 — Hoàn toàn đồng ý (Tốt nhất)</option>
          <option value="random_4_5">Ngẫu nhiên 4 – 5 (Đồng ý / Hoàn toàn đồng ý)</option>
          <option value="4">4 — Đồng ý</option>
          <option value="3">3 — Phân vân</option>
          <option value="2">2 — Không đồng ý</option>
          <option value="1">1 — Hoàn toàn không đồng ý</option>
        </select>
      </div>
      <div class="field">
        <label for="comment">Lời khuyên / Ý kiến đóng góp</label>
        <input id="comment" type="text" value="không có" placeholder="không có" />
      </div>
      <label class="check-row">
        <input id="autoSubmit" type="checkbox" checked />
        <span>Tự động bấm <strong>GỬI ĐÁNH GIÁ</strong> cho tất cả phiếu</span>
      </label>
      <label class="check-row">
        <input id="headless" type="checkbox" />
        <span>Chạy ẩn trình duyệt (chỉ dùng khi đã đăng nhập sẵn hoặc có MSSV/Mật khẩu)</span>
      </label>
    </div>

    <div class="actions">
      <button id="startBtn" class="btn btn-primary" type="button">▶ Bắt đầu tự động khảo sát</button>
      <button id="stopBtn" class="btn btn-danger hidden" type="button">⏹ Dừng lại</button>
    </div>

    <div class="card">
      <div class="prog-head">
        <span id="progLabel">Tiến độ</span>
        <span id="progCount">0 / 0</span>
      </div>
      <div class="prog-track"><div id="progFill" class="prog-fill"></div></div>
      <div id="logBox" class="log-box">
        <div class="log-info">Nhấn "Bắt đầu tự động khảo sát" để mở Chrome và thực hiện tự động.</div>
      </div>
    </div>
  </div>

  <script>
    const $ = (id) => document.getElementById(id);
    const pillMap = {
      idle: ["Sẵn sàng", "pill-idle"],
      running: ["Đang chạy...", "pill-running"],
      done: ["Hoàn tất", "pill-done"],
      error: ["Có lỗi", "pill-error"],
      stopped: ["Đã dừng", "pill-stopped"]
    };

    $("eyeBtn").addEventListener("click", () => {
      const p = $("password");
      p.type = p.type === "password" ? "text" : "password";
    });

    async function loadConfig() {
      const res = await fetch("/api/config");
      const cfg = await res.json();
      $("username").value = cfg.username || "";
      $("password").value = cfg.password || "";
      $("saveCredentials").checked = Boolean(cfg.save_credentials);
      $("ratingMode").value = cfg.rating_mode || "5";
      $("comment").value = cfg.comment || "không có";
      $("autoSubmit").checked = cfg.auto_submit !== false;
      $("headless").checked = Boolean(cfg.headless);
    }

    $("startBtn").addEventListener("click", async () => {
      const payload = {
        username: $("username").value.trim(),
        password: $("password").value,
        save_credentials: $("saveCredentials").checked,
        rating_mode: $("ratingMode").value,
        comment: $("comment").value.trim() || "không có",
        auto_submit: $("autoSubmit").checked,
        headless: $("headless").checked
      };
      const res = await fetch("/api/start", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload)
      });
      const data = await res.json();
      if (!res.ok) alert(data.error || "Không thể bắt đầu");
      pollState();
    });

    $("stopBtn").addEventListener("click", async () => {
      await fetch("/api/stop", { method: "POST" });
      pollState();
    });

    let lastLogCount = 0;
    async function pollState() {
      try {
        const res = await fetch("/api/status");
        const st = await res.json();
        const [label, cls] = pillMap[st.status] || pillMap.idle;
        const pill = $("statusPill");
        pill.textContent = label;
        pill.className = "pill " + cls;

        $("startBtn").disabled = st.running;
        $("stopBtn").classList.toggle("hidden", !st.running);

        const tot = st.total || 0;
        const cur = st.current || 0;
        $("progCount").textContent = `${cur} / ${tot}`;
        $("progLabel").textContent = st.current_label || "Tiến độ";
        const pct = tot > 0 ? Math.min(100, Math.round((cur / tot) * 100)) : (st.status === "done" ? 100 : 0);
        $("progFill").style.width = pct + "%";

        if (st.logs && st.logs.length !== lastLogCount) {
          lastLogCount = st.logs.length;
          const box = $("logBox");
          box.innerHTML = "";
          for (const item of st.logs) {
            const div = document.createElement("div");
            div.className = "log-" + (item.level || "info");
            const ts = document.createElement("span");
            ts.className = "ts";
            ts.textContent = `[${item.ts}]`;
            div.appendChild(ts);
            div.appendChild(document.createTextNode(item.msg));
            box.appendChild(div);
          }
          box.scrollTop = box.scrollHeight;
        }
      } catch (e) {}
    }

    loadConfig();
    pollState();
    setInterval(pollState, 800);
  </script>
</body>
</html>
"""


class Handler(BaseHTTPRequestHandler):
    def log_message(self, format: str, *args) -> None:
        return  # Keep console clean

    def _send_json(self, data: dict, status: int = HTTPStatus.OK) -> None:
        body = json.dumps(data, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self) -> None:
        if self.path == "/" or self.path.startswith("/?"):
            body = HTML_PAGE.encode("utf-8")
            self.send_response(HTTPStatus.OK)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        if self.path == "/api/config":
            self._send_json(load_saved_config())
            return
        if self.path == "/api/status":
            self._send_json(STATE.snapshot())
            return
        self.send_error(HTTPStatus.NOT_FOUND)

    def do_POST(self) -> None:
        length = int(self.headers.get("Content-Length", "0") or "0")
        raw = self.rfile.read(length) if length > 0 else b"{}"
        try:
            body = json.loads(raw.decode("utf-8"))
        except Exception:
            body = {}

        if self.path == "/api/start":
            ok, msg = STATE.start(body)
            if ok:
                self._send_json({"ok": True, "message": msg})
            else:
                self._send_json({"ok": False, "error": msg}, status=HTTPStatus.CONFLICT)
            return
        if self.path == "/api/stop":
            STATE.stop()
            self._send_json({"ok": True})
            return
        self.send_error(HTTPStatus.NOT_FOUND)


def find_free_port(preferred: int = 8765) -> int:
    for port in range(preferred, preferred + 20):
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            try:
                s.bind(("127.0.0.1", port))
                return port
            except OSError:
                continue
    return 0


def run_cli(args: argparse.Namespace) -> int:
    saved = load_saved_config()
    cfg = SurveyConfig(
        username=args.username if args.username is not None else saved.get("username", ""),
        password=args.password if args.password is not None else saved.get("password", ""),
        rating_mode=args.rating or saved.get("rating_mode", "5"),
        comment=args.comment if args.comment is not None else saved.get("comment", "không có"),
        auto_submit=not args.dry_run,
        headless=args.headless,
    )
    runner = SurveyRunner(config=cfg)
    res = runner.run()
    print(
        f"\nKết quả: thành công={res.succeeded}, đã làm trước={res.skipped}, "
        f"lỗi={res.failed}, còn lại={res.remaining}"
    )
    return 0 if not res.error and res.failed == 0 else 1


def run_web_ui(port: int, no_browser: bool) -> int:
    actual_port = find_free_port(port)
    server = ThreadingHTTPServer(("127.0.0.1", actual_port), Handler)
    url = f"http://127.0.0.1:{actual_port}"
    print("==============================================")
    print("  HCMUTE Auto Khảo Sát đang chạy!")
    print(f"  Mở trình duyệt tại: {url}")
    print("  Nhấn Ctrl+C để thoát.")
    print("==============================================")
    if not no_browser:
        threading.Timer(0.6, lambda: webbrowser.open(url)).start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nĐã thoát.")
    finally:
        server.server_close()
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="HCMUTE Auto Khảo Sát (Web UI + CLI)")
    parser.add_argument("--cli", action="store_true", help="Chạy trực tiếp trên terminal (không mở Web UI)")
    parser.add_argument("--username", type=str, default=None, help="Tên đăng nhập (MSSV)")
    parser.add_argument("--password", type=str, default=None, help="Mật khẩu")
    parser.add_argument(
        "--rating",
        type=str,
        default=None,
        choices=["1", "2", "3", "4", "5", "random_4_5"],
        help="Mức đánh giá (mặc định: 5)",
    )
    parser.add_argument("--comment", type=str, default=None, help='Lời khuyên (mặc định: "không có")')
    parser.add_argument("--dry-run", action="store_true", help="Chỉ điền thử phiếu đầu tiên, không bấm Gửi")
    parser.add_argument("--headless", action="store_true", help="Chạy ẩn trình duyệt")
    parser.add_argument("--port", type=int, default=8765, help="Cổng Web UI local (mặc định: 8765)")
    parser.add_argument("--no-browser", action="store_true", help="Không tự mở trình duyệt khi chạy Web UI")

    args = parser.parse_args()
    if args.cli:
        return run_cli(args)
    return run_web_ui(args.port, args.no_browser)


if __name__ == "__main__":
    sys.exit(main())
