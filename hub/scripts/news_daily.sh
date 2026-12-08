#!/usr/bin/env bash
# ================================================================
# 新闻讯息 · 每日自动采集 + 出报
# ---------------------------------------------------------------
# 用法：
#   ~/AI-Hub/hub/scripts/news_daily.sh            # 采今天
#   ~/AI-Hub/hub/scripts/news_daily.sh 2026-12-04
#
# 由 launchd 每天 07:12 调用（避开整点，减少与其它任务撞车）。
# ★ 幂等：同一天跑第二次会跳过（除非 --force）。
# ================================================================
set -uo pipefail

HUB="/Users/jiahu/AI-Hub"
PY="$HUB/.venv/bin/python"
LOG_DIR="$HUB/logs"
DATE_ARG="${1:-}"

mkdir -p "$LOG_DIR"
LOG="$LOG_DIR/news_daily.log"

{
  echo ""
  echo "===== $(date '+%Y-%m-%d %H:%M:%S') 新闻自动采集 ====="
} >> "$LOG"

cd "$HUB" || { echo "cd 失败" >> "$LOG"; exit 1; }

# 已有当天产物就跳过（避免 launchd 重跑造成重复期次）
if [ -z "$DATE_ARG" ]; then
  TODAY="$(date '+%Y-%m-%d')"
  if [ -f "$HUB/data/news/content-$TODAY.json" ] || \
     [ -f "$HUB/data/news/issues/day-$TODAY.html" ]; then
    echo "今天（${TODAY}）已有产物，跳过" >> "$LOG"
    exit 0
  fi
else
  TODAY="$DATE_ARG"
  if [ -f "$HUB/data/news/issues/day-$TODAY.html" ]; then
    echo "指定日期 ${TODAY} 已有产物，跳过" >> "$LOG"
    exit 0
  fi
fi

# 采集 + 出报（内部有 try，出错不炸 launchd）
"$PY" -m hub.modules.news.collect_and_publish --date "$TODAY" >> "$LOG" 2>&1
RC=$?

if [ $RC -eq 0 ]; then
  echo "完成：$TODAY" >> "$LOG"
else
  echo "失败（rc=$RC）" >> "$LOG"
  # 保留最近 30 天日志
  find "$LOG_DIR" -name 'news_daily.log' -mtime +30 -delete 2>/dev/null
fi

exit $RC
