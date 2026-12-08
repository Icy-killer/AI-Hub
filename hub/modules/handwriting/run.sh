#!/usr/bin/env bash
# 仿手写稿 · 启动本地服务
#
# 用法：
#   ./run.sh              启动服务（默认 127.0.0.1:8914）
#   ./run.sh 9000         指定端口
#   ./run.sh --test       运行测试
#   ./run.sh --uicheck    在真实浏览器里检查界面（含 JS 错误检查）
#   ./run.sh --fonts      扫描并登记字体库

set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
HUB_ROOT="$(cd "$ROOT/../../.." && pwd)"
cd "$ROOT"

PY="$HUB_ROOT/.venv/bin/python"
PORT=8914
HOST=127.0.0.1

for arg in "$@"; do
  case "$arg" in
    --install) INSTALL=1 ;;
    --test) TEST=1 ;;
    --uicheck) UICHECK=1 ;;
    --fonts) FONTS=1 ;;
    --dev) DEV=1 ;;
    *) if [[ "$arg" =~ ^[0-9]+$ ]]; then PORT="$arg"; fi ;;
  esac
done

if [[ ! -x "$PY" ]]; then
  echo "▸ 找不到工作台虚拟环境：$PY"
  echo "  请先在 $HUB_ROOT 创建 .venv"
  exit 1
fi

export PYTHONPATH="$HUB_ROOT${PYTHONPATH:+:$PYTHONPATH}"

if [[ "${INSTALL:-0}" == "1" ]]; then
  echo "▸ 安装依赖…"
  uv pip install --python "$PY" \
    "pillow>=11" "numpy>=2" "scipy>=1.13" "fonttools>=4.60" \
    "fastapi" "uvicorn[standard]" "python-docx" "pypdfium2" \
    "img2pdf" "python-multipart" "pillow-heif" \
    "opencv-python-headless" "pytest" "httpx" \
    "rapidocr_onnxruntime" "playwright"
  echo "✓ 依赖就绪"
fi

if [[ "${TEST:-0}" == "1" ]]; then
  exec "$PY" -m pytest tests/ -v
fi

if [[ "${FONTS:-0}" == "1" ]]; then
  exec "$PY" tools/scan_fonts.py --register --register-system --list
fi

if [[ "${UICHECK:-0}" == "1" ]]; then
  # 界面出错时服务端未必报错，所以要开真浏览器看。
  # check_ui.py 用 DevTools 协议（零依赖），ui_verify.py 用 Playwright（更细）。
  "$PY" tools/check_ui.py --url "http://$HOST:$PORT" \
    --screenshot "${SHOT:-$HUB_ROOT/logs/handwriting-ui-check.png}"
  rc=$?
  echo ""
  echo "▸ 深度自检（Playwright，含标点位置与 JS 错误）"
  "$PY" tools/ui_verify.py --url "http://$HOST:$PORT"
  exit $?
fi

echo ""
echo "  仿手写稿 · 本地服务"
echo "  ────────────────────────────────"
echo "  地址   http://$HOST:$PORT"
echo "  字体   $(ls -1 "$HUB_ROOT"/assets/fonts/handwriting/*.ttf 2>/dev/null | wc -l | tr -d ' ') 款"
echo "  纸张   $(ls -1 "$ROOT"/assets/papers/*.png 2>/dev/null | wc -l | tr -d ' ') 种"
echo "  按 Ctrl+C 停止"
echo ""

if [[ "${DEV:-0}" == "1" ]]; then
  exec "$PY" -m uvicorn server.app:app --host "$HOST" --port "$PORT" --reload
else
  exec "$PY" -m uvicorn server.app:app --host "$HOST" --port "$PORT"
fi
