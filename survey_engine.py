from __future__ import annotations

import os
import sys
import time
import threading
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Optional


LOGIN_URL = "https://online.hcmute.edu.vn/"
MARKS_URL = "https://online.hcmute.edu.vn/student/marks"


def get_app_dir() -> Path:
    """Return writable base directory (works both in normal Python and PyInstaller exe)."""
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent


@dataclass
class SurveyConfig:
    username: str = ""
    password: str = ""
    rating_mode: str = "5"          # "5", "4", "3", "2", "1", "random_4_5"
    comment: str = "không có"
    auto_submit: bool = True
    headless: bool = False
    use_system_chrome: bool = True
    login_wait_seconds: int = 180   # Wait time for manual Google login if credentials omitted


@dataclass
class RunResult:
    total: int = 0
    succeeded: int = 0
    skipped: int = 0
    failed: int = 0
    remaining: int = -1
    stopped: bool = False
    error: str = ""
    details: list[dict] = field(default_factory=list)


FILL_SURVEY_JS = r"""
async ({ ratingMode, comment, autoSubmit }) => {
  const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
  const bodyText = document.body.innerText || "";
  if (
    bodyText.includes("Bạn đã thực hiện khảo sát") ||
    bodyText.includes("Đã khảo sát")
  ) {
    return { alreadyDone: true, success: true };
  }

  // 1. Table radio buttons (5-point Likert scale)
  const rows = Array.from(document.querySelectorAll("table tbody tr"));
  let radioRowsFilled = 0;
  for (const tr of rows) {
    const radios = Array.from(tr.querySelectorAll('input[type="radio"]'));
    if (radios.length === 0) continue;
    let idx = radios.length - 1;
    if (ratingMode === "random_4_5") {
      idx = Math.random() < 0.5 ? radios.length - 1 : Math.max(0, radios.length - 2);
    } else {
      const num = parseInt(ratingMode, 10);
      if (!Number.isNaN(num) && num >= 1 && num <= radios.length) {
        idx = num - 1;
      }
    }
    radios[idx].click();
    radioRowsFilled++;
  }

  // 2. MUI Autocomplete dropdowns (e.g. attendance %, self-study time, CLO %)
  const autoInputs = Array.from(
    document.querySelectorAll('input[name="deparment"], input.MuiAutocomplete-input')
  );
  const seen = new Set();
  let dropdownCount = 0;
  for (const inp of autoInputs) {
    if (seen.has(inp)) continue;
    seen.add(inp);
    const btn = inp.parentElement?.querySelector('button[aria-label="Open"]') || inp;
    btn.click();
    await sleep(250);
    const opts = Array.from(document.querySelectorAll('[role="listbox"] li, [role="option"]'));
    if (opts.length > 0) {
      let optIdx = opts.length - 1;
      if (ratingMode === "1") optIdx = 0;
      else if (ratingMode === "2") optIdx = Math.min(1, opts.length - 1);
      else if (ratingMode === "3") optIdx = Math.floor(opts.length / 2);
      opts[optIdx].click();
      dropdownCount++;
      await sleep(150);
    }
  }

  // 3. Non-table radio groups (e.g. Q4 "Những điều Anh/chị hài lòng nhất")
  const nonTableRadios = Array.from(
    document.querySelectorAll('input[type="radio"]')
  ).filter((r) => !r.closest("table"));
  const grouped = new Map();
  for (const r of nonTableRadios) {
    const key = r.name || "__unnamed__";
    if (!grouped.has(key)) grouped.set(key, []);
    grouped.get(key).push(r);
  }
  for (const group of grouped.values()) {
    if (group.length > 0) {
      group[0].click();
    }
  }

  // 4. Comment / advice text inputs (React-compatible native value setter)
  const commentInputs = Array.from(
    document.querySelectorAll('textarea, input[type="text"]')
  ).filter(
    (el) => !el.classList.contains("MuiAutocomplete-input") && el.name !== "deparment"
  );
  const commentText = comment && comment.trim() ? comment : "không có";
  for (const el of commentInputs) {
    const proto =
      el.tagName === "TEXTAREA"
        ? HTMLTextAreaElement.prototype
        : HTMLInputElement.prototype;
    const descriptor = Object.getOwnPropertyDescriptor(proto, "value");
    if (descriptor && descriptor.set) {
      descriptor.set.call(el, commentText);
    } else {
      el.value = commentText;
    }
    el.dispatchEvent(new Event("input", { bubbles: true }));
    el.dispatchEvent(new Event("change", { bubbles: true }));
  }

  if (!autoSubmit) {
    return {
      alreadyDone: false,
      dryRun: true,
      radioRowsFilled,
      dropdownCount,
      commentCount: commentInputs.length,
      success: true,
    };
  }

  // 5. Submit
  const submitBtn = Array.from(document.querySelectorAll("button")).find((b) =>
    (b.innerText || "").toUpperCase().includes("GỬI ĐÁNH GIÁ")
  );
  if (!submitBtn) {
    return {
      alreadyDone: false,
      radioRowsFilled,
      dropdownCount,
      commentCount: commentInputs.length,
      success: false,
      reason: "Không tìm thấy nút GỬI ĐÁNH GIÁ",
    };
  }
  submitBtn.click();

  // Wait up to 6s for success toast
  let success = false;
  for (let i = 0; i < 24; i++) {
    await sleep(250);
    const t = document.body.innerText || "";
    if (t.includes("Khảo sát thành công") || t.includes("Thành công")) {
      success = true;
      break;
    }
  }

  return {
    alreadyDone: false,
    radioRowsFilled,
    dropdownCount,
    commentCount: commentInputs.length,
    success,
  };
}
"""


class SurveyRunner:
    """Runs the HCMUTE auto-survey workflow using Playwright."""

    def __init__(
        self,
        config: SurveyConfig,
        on_log: Optional[Callable[[str, str], None]] = None,
        on_progress: Optional[Callable[[int, int, str], None]] = None,
        stop_event: Optional[threading.Event] = None,
    ) -> None:
        self.config = config
        self.on_log = on_log or (lambda msg, level="info": print(f"[{level.upper()}] {msg}"))
        self.on_progress = on_progress or (lambda cur, tot, label="": None)
        self.stop_event = stop_event or threading.Event()

    def log(self, message: str, level: str = "info") -> None:
        self.on_log(message, level)

    def _is_stopped(self) -> bool:
        return self.stop_event.is_set()

    def _launch_context(self, playwright):
        profile_dir = get_app_dir() / "browser_profile"
        profile_dir.mkdir(parents=True, exist_ok=True)
        args = ["--disable-blink-features=AutomationControlled"]

        if self.config.use_system_chrome:
            try:
                self.log("Đang mở Google Chrome (lưu phiên đăng nhập tại browser_profile)...", "info")
                return playwright.chromium.launch_persistent_context(
                    user_data_dir=str(profile_dir),
                    channel="chrome",
                    headless=self.config.headless,
                    args=args,
                    viewport={"width": 1280, "height": 860},
                )
            except Exception as exc:
                self.log(
                    f"Không mở được Chrome hệ thống ({exc.__class__.__name__}), chuyển sang Chromium tích hợp...",
                    "warn",
                )

        self.log("Đang mở Chromium (Playwright)...", "info")
        return playwright.chromium.launch_persistent_context(
            user_data_dir=str(profile_dir),
            headless=self.config.headless,
            args=args,
            viewport={"width": 1280, "height": 860},
        )

    def _is_login_page(self, page) -> bool:
        try:
            url = page.url.lower()
            if "/student/" in url:
                return False
            text = page.evaluate("() => document.body ? document.body.innerText : ''")
            return (
                "ĐĂNG NHẬP" in text
                or "Đăng nhập với Google Sinh viên" in text
                or "Tên đăng nhập" in text
            )
        except Exception:
            return False

    def _ensure_logged_in(self, page) -> bool:
        self.log("Đang mở trang Xem điểm online.hcmute.edu.vn...", "info")
        page.goto(MARKS_URL, wait_until="domcontentloaded", timeout=30000)
        page.wait_for_timeout(2500)

        if not self._is_login_page(page):
            self.log("Đã có phiên đăng nhập sẵn!", "success")
            return True

        # Need to log in
        if self.config.username.strip() and self.config.password:
            self.log(f"Đang tự động đăng nhập với MSSV: {self.config.username.strip()}...", "info")
            filled = page.evaluate(
                """({ username, password }) => {
                  const inputs = Array.from(document.querySelectorAll('input'));
                  const userInp = inputs.find(i => i.type === 'text' || i.type === 'email' || !i.type);
                  const passInp = inputs.find(i => i.type === 'password');
                  if (!userInp || !passInp) return false;
                  const setter = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value').set;
                  setter.call(userInp, username);
                  userInp.dispatchEvent(new Event('input', { bubbles: true }));
                  userInp.dispatchEvent(new Event('change', { bubbles: true }));
                  setter.call(passInp, password);
                  passInp.dispatchEvent(new Event('input', { bubbles: true }));
                  passInp.dispatchEvent(new Event('change', { bubbles: true }));
                  const loginBtn = Array.from(document.querySelectorAll('button')).find(
                    b => (b.innerText || '').trim().toLowerCase() === 'đăng nhập'
                  );
                  if (loginBtn) loginBtn.click();
                  return Boolean(loginBtn);
                }""",
                {"username": self.config.username.strip(), "password": self.config.password},
            )
            if not filled:
                self.log("Không tìm thấy ô nhập Tên đăng nhập / Mật khẩu trên trang.", "error")
                return False

            # Wait up to 15s for redirect to /student/
            for _ in range(30):
                if self._is_stopped():
                    return False
                page.wait_for_timeout(500)
                if "/student/" in page.url.lower():
                    self.log("Đăng nhập thành công!", "success")
                    page.goto(MARKS_URL, wait_until="domcontentloaded", timeout=30000)
                    page.wait_for_timeout(1500)
                    return True

            self.log(
                "Đăng nhập bằng MSSV/Mật khẩu chưa thành công (sai mật khẩu hoặc cần đăng nhập Google).",
                "error",
            )
            return False

        # No credentials provided -> wait for manual login if browser is visible
        if self.config.headless:
            self.log(
                "Chưa đăng nhập và đang chạy chế độ ẩn (Headless). Hãy nhập MSSV/Mật khẩu hoặc tắt chế độ ẩn để đăng nhập Google.",
                "error",
            )
            return False

        self.log(
            f"Chưa đăng nhập! Hãy đăng nhập trên cửa sổ Chrome vừa mở (Google Sinh viên hoặc MSSV). Tool sẽ tự động chạy tiếp ngay khi vào được cổng (chờ tối đa {self.config.login_wait_seconds}s)...",
            "warn",
        )
        deadline = time.time() + self.config.login_wait_seconds
        while time.time() < deadline:
            if self._is_stopped():
                return False
            page.wait_for_timeout(1000)
            if "/student/" in page.url.lower():
                self.log("Phát hiện đã đăng nhập thành công! Đang chuyển sang mục Xem điểm...", "success")
                page.goto(MARKS_URL, wait_until="domcontentloaded", timeout=30000)
                page.wait_for_timeout(1500)
                return True

        self.log("Hết thời gian chờ đăng nhập.", "error")
        return False

    def _collect_surveys(self, page) -> list[dict]:
        try:
            page.wait_for_selector("table tbody tr", timeout=20000)
        except Exception:
            self.log("Không thấy bảng điểm trên /student/marks, đang kiểm tra lại...", "warn")
        page.wait_for_timeout(1200)

        surveys = page.evaluate(
            """() => {
              const links = Array.from(document.querySelectorAll('a[href*="khaosatute.hcmute.edu.vn"]'));
              const seen = new Set();
              const out = [];
              for (const a of links) {
                if (!a.href || seen.has(a.href)) continue;
                seen.add(a.href);
                const row = a.closest('tr');
                const cells = row ? Array.from(row.querySelectorAll('td')).map(td => td.innerText.trim()) : [];
                out.push({
                  href: a.href,
                  courseCode: cells[1] || '',
                  courseName: cells[2] || 'Phiếu khảo sát'
                });
              }
              return out;
            }"""
        )
        return surveys or []

    def run(self) -> RunResult:
        result = RunResult()
        try:
            from playwright.sync_api import sync_playwright
        except ImportError:
            msg = "Chưa cài thư viện Playwright. Chạy: pip install playwright && playwright install chromium"
            self.log(msg, "error")
            result.error = msg
            return result

        with sync_playwright() as p:
            context = None
            try:
                context = self._launch_context(p)
                page = context.pages[0] if context.pages else context.new_page()

                if not self._ensure_logged_in(page):
                    if self._is_stopped():
                        result.stopped = True
                        self.log("Đã dừng theo yêu cầu người dùng.", "warn")
                    else:
                        result.error = "Chưa đăng nhập được vào online.hcmute.edu.vn"
                    return result

                surveys = self._collect_surveys(page)
                result.total = len(surveys)
                self.on_progress(0, result.total, "Đã quét danh sách khảo sát")

                if result.total == 0:
                    self.log("Không còn phiếu khảo sát nào cần thực hiện! 🎉", "success")
                    result.remaining = 0
                    return result

                self.log(f"Tìm thấy {result.total} phiếu khảo sát. Bắt đầu thực hiện...", "info")

                for idx, item in enumerate(surveys, start=1):
                    if self._is_stopped():
                        result.stopped = True
                        self.log("Đã dừng theo yêu cầu người dùng.", "warn")
                        break

                    label = f"{item['courseCode']} - {item['courseName']}".strip(" -")
                    self.on_progress(idx - 1, result.total, f"Đang làm: {label}")
                    self.log(f"[{idx}/{result.total}] Đang mở: {label}", "info")

                    try:
                        page.goto(item["href"], wait_until="domcontentloaded", timeout=30000)
                        try:
                            page.wait_for_selector(
                                'table tbody tr input[type="radio"]', timeout=18000
                            )
                        except Exception:
                            # Maybe already completed
                            pass
                        page.wait_for_timeout(400)

                        res = page.evaluate(
                            FILL_SURVEY_JS,
                            {
                                "ratingMode": self.config.rating_mode,
                                "comment": self.config.comment,
                                "autoSubmit": self.config.auto_submit,
                            },
                        )

                        if res.get("alreadyDone"):
                            result.skipped += 1
                            self.log(f"[{idx}/{result.total}] ⏭ {label} — Đã khảo sát trước đó", "info")
                        elif res.get("dryRun"):
                            result.succeeded += 1
                            self.log(
                                f"[{idx}/{result.total}] 📝 {label} — Đã điền sẵn (chế độ không tự gửi). Dừng để bạn kiểm tra.",
                                "warn",
                            )
                            result.details.append({"course": label, **res})
                            self.on_progress(idx, result.total, label)
                            # Keep window open for 60s or until user stops
                            for _ in range(60):
                                if self._is_stopped():
                                    break
                                time.sleep(1)
                            break
                        elif res.get("success"):
                            result.succeeded += 1
                            self.log(
                                f"[{idx}/{result.total}] ✅ {label} — Thành công ({res.get('radioRowsFilled', 0)} tiêu chí)",
                                "success",
                            )
                        else:
                            result.failed += 1
                            reason = res.get("reason", "Không nhận được thông báo thành công")
                            self.log(f"[{idx}/{result.total}] ❌ {label} — Thất bại: {reason}", "error")

                        result.details.append({"course": label, **res})
                    except Exception as exc:
                        result.failed += 1
                        self.log(f"[{idx}/{result.total}] ❌ {label} — Lỗi: {exc}", "error")
                        result.details.append({"course": label, "success": False, "error": str(exc)})

                    self.on_progress(idx, result.total, label)

                # Final verification on /student/marks
                if self.config.auto_submit and not result.stopped:
                    self.log("Đang kiểm tra lại trang Xem điểm...", "info")
                    page.goto(MARKS_URL, wait_until="domcontentloaded", timeout=30000)
                    remaining = self._collect_surveys(page)
                    result.remaining = len(remaining)
                    if result.remaining == 0:
                        self.log(
                            f"Hoàn tất! Đã xử lý {result.succeeded}/{result.total} phiếu. Còn lại: 0 phiếu. 🎉",
                            "success",
                        )
                    else:
                        self.log(
                            f"Đã xong lượt chạy ({result.succeeded} thành công, {result.failed} lỗi). Còn lại {result.remaining} phiếu chưa xong.",
                            "warn",
                        )
            except Exception as exc:
                result.error = str(exc)
                self.log(f"Lỗi hệ thống: {exc}", "error")
            finally:
                if context is not None:
                    try:
                        context.close()
                    except Exception:
                        pass

        return result
