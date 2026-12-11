#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"

echo "=============================================="
echo "  HCMUTE Auto Khảo Sát - Khởi động nhanh"
echo "=============================================="

if [[ ! -x ".venv/bin/python" ]]; then
  echo "[1/3] Đang tạo môi trường Python (.venv)..."
  python3 -m venv .venv
  echo "[2/3] Đang cài đặt Playwright..."
  .venv/bin/pip install --upgrade pip
  .venv/bin/pip install -r requirements.txt
fi

echo "[3/3] Đang mở giao diện HCMUTE Auto Khảo Sát..."
exec .venv/bin/python app.py "$@"
