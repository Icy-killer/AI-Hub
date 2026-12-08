#!/bin/bash
# 收尾编排：等待关键帧与首轮视频跑完 → 补齐缺口 → 出成片
#
# 用法：./finish_pipeline.sh [项目名] [画幅]
# 设计为可重复执行：任何阶段已完成的产物会跳过。

set -u
PROJ="${1:-试播集01}"
ASPECT="${2:-vertical}"
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
ENGINE="$ROOT/engine"
PY="$ENGINE/.venv/bin/python"
LOG="$ROOT/logs/finish.log"

log() { echo "[$(date '+%H:%M:%S')] $*" | tee -a "$LOG"; }

KF_DIR="$ROOT/projects/$PROJ/04_keyframes"
CLIP_DIR="$ROOT/projects/$PROJ/05_clips"

count_kf() { ls "$KF_DIR"/*.png 2>/dev/null | wc -l | tr -d ' '; }
count_clip() { ls "$CLIP_DIR"/*.mp4 2>/dev/null | wc -l | tr -d ' '; }
total_shots() {
  "$PY" -c "
import json,sys
from pathlib import Path
p = Path('$ROOT/projects/$PROJ/02_storyboard/storyboard.json')
print(len(json.loads(p.read_text())['shots']))" 2>/dev/null || echo 15
}

TOTAL=$(total_shots)
log "项目 $PROJ · 画幅 $ASPECT · 共 $TOTAL 镜"

# ── 1. 等关键帧齐 ──────────────────────────────────────────
log "等待关键帧：当前 $(count_kf)/$TOTAL"
while [ "$(count_kf)" -lt "$TOTAL" ]; do
  sleep 60
  # 关键帧进程没了但还没齐 → 可能是失败了，补跑一次
  if ! pgrep -f "manju.cli keyframes" >/dev/null; then
    log "关键帧进程已退出且未齐（$(count_kf)/$TOTAL），补跑"
    "$PY" -m manju.cli keyframes --project "$PROJ" --aspect "$ASPECT" >> "$LOG" 2>&1
    break
  fi
done
log "关键帧就绪：$(count_kf)/$TOTAL"

# ── 2. 等首轮视频退出 ─────────────────────────────────────
while pgrep -f "manju.cli video" >/dev/null; do
  sleep 60
done
log "首轮视频结束：$(count_clip)/$TOTAL 片段"

# ── 3. 补齐缺口（断点续跑会自动跳过已存在的）──────────────
if [ "$(count_clip)" -lt "$TOTAL" ]; then
  log "补齐缺失片段"
  "$PY" -m manju.cli video --project "$PROJ" --aspect "$ASPECT" >> "$LOG" 2>&1
fi
log "片段完成：$(count_clip)/$TOTAL"

# ── 4. 出成片 ─────────────────────────────────────────────
log "开始装配成片"
"$PY" -m manju.cli assemble --project "$PROJ" --aspect "$ASPECT" >> "$LOG" 2>&1
RC=$?

if [ $RC -eq 0 ]; then
  OUT="$ROOT/output/$ASPECT"
  FILE=$(ls -t "$OUT"/${PROJ}* 2>/dev/null | head -1)
  log "✅ 成片完成：$FILE"
  [ -n "$FILE" ] && "$ENGINE/bin/ffprobe" -v error -select_streams v:0 \
    -show_entries stream=width,height,nb_frames \
    -of default=nw=1 "$FILE" 2>/dev/null | tee -a "$LOG"
else
  log "❌ 装配失败（rc=$RC），见 $LOG"
fi
