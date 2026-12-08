#!/usr/bin/env bash
# ============================================================
#  会议录音 · 工作台模块启动脚本
#
#  用法：
#    ./run.sh            前台启动（工作台 supervisor 用这个）
#    ./run.sh --bg       后台启动（写日志到工作台 logs/）
#    ./run.sh --lan      局域网模式：监听 0.0.0.0 + HTTPS（手机/iPad 可录音）
#    ./run.sh --lan --bg  局域网 + 后台
# ============================================================
set -euo pipefail

DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$DIR"

# 端口：工作台统一走 8911（避开旧的 8790）
PORT="${RECORDER_PORT:-8911}"
HOST="${RECORDER_HOST:-127.0.0.1}"

# 工作台根目录（往上三级：meeting → modules → hub → AI-Hub）
HUB_ROOT="$(cd "$DIR/../../.." && pwd)"
PY="$HUB_ROOT/.venv/bin/python"
LOG_DIR="$HUB_ROOT/logs"

LAN=0
BG=0
for arg in "$@"; do
  case "$arg" in
    --lan) LAN=1 ;;
    --bg)  BG=1 ;;
    *) echo "未知参数: $arg"; exit 1 ;;
  esac
done

if [ ! -x "$PY" ]; then
  echo "❌ 工作台虚拟环境缺失：$PY"
  echo "   创建：python3 -m venv $HUB_ROOT/.venv"
  exit 1
fi

# ffmpeg：系统级优先，其次 imageio-ffmpeg 自带
if command -v ffmpeg >/dev/null 2>&1; then
  echo "▸ ffmpeg: $(command -v ffmpeg)"
else
  echo "▸ ffmpeg: 用 imageio-ffmpeg 自带二进制"
fi

# 局域网模式
if [ "$LAN" = "1" ]; then
  export RECORDER_HOST="0.0.0.0"
  export RECORDER_HTTPS="1"
fi
export RECORDER_PORT="$PORT"

echo "▸ Python: $PY"
echo "▸ 目录  : $DIR"
echo "▸ 端口  : $PORT"
echo "▸ 数据  : $HUB_ROOT/data/hub.db（会议_* 表）"
[ "$LAN" = "1" ] && echo "▸ 模式  : 局域网 + HTTPS（手机/iPad 可用）"

if [ "$BG" = "1" ]; then
  mkdir -p "$LOG_DIR" "$HUB_ROOT/data/meeting/_work"
  nohup "$PY" server.py > "$LOG_DIR/meeting.log" 2>&1 &
  echo $! > "$HUB_ROOT/data/meeting/_work/server.pid"
  sleep 2
  echo "▸ 后台已启动 (PID $(cat "$HUB_ROOT/data/meeting/_work/server.pid"))"
  echo "▸ 日志  : $LOG_DIR/meeting.log"
  echo "▸ 浏览器: http://127.0.0.1:${PORT}"
  tail -12 "$LOG_DIR/meeting.log" 2>/dev/null || true
else
  exec "$PY" server.py
fi
