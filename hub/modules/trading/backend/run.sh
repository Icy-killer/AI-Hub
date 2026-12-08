#!/bin/bash
# ============================================================
# 炒股策略 · 启动脚本（迁入工作台版）
#
#   ./run.sh          启动服务（端口 8910）
#   ./run.sh test     跑端到端自检
#
# ★ 与旧版的差别：
#   - 用**工作台自己的 venv**（~/AI-Hub/.venv），不再建模块私有 .venv
#   - **不再创建 .env**：模型配置与密钥只由工作台维护（~/AI-Hub/data/.env）
#   - 数据落在工作台统一库 ~/AI-Hub/data/hub.db（本模块表带 trading_ 前缀）
# ============================================================
set -e

DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$DIR"

# 工作台根目录：本脚本在 ~/AI-Hub/hub/modules/trading/backend/
HUB_ROOT="$(cd "$DIR/../../.." && pwd)"
PY="$HUB_ROOT/.venv/bin/python"

if [ ! -x "$PY" ]; then
  echo "❌ 未找到工作台虚拟环境：$PY"
  echo "   请先在 ~/AI-Hub 建好 .venv 并安装依赖"
  exit 1
fi

case "${1:-serve}" in
  test)
    echo "🔍 端到端自检..."
    "$PY" -c "
from main import app
paths = app.openapi().get('paths', {})
print(f'✅ 应用加载成功，{len(paths)} 个路由')
for p in sorted(paths):
    print('  ', ','.join(sorted(paths[p].keys())).upper(), p)
"
    ;;
  serve)
    PORT="${TQ_PORT:-8910}"
    echo "🚀 启动炒股策略 → http://127.0.0.1:${PORT}"
    echo "   API 文档: http://127.0.0.1:${PORT}/docs"
    exec "$PY" -m uvicorn main:app --host 127.0.0.1 --port "$PORT"
    ;;
  *)
    echo "用法: ./run.sh [serve|test]"
    exit 1
    ;;
esac
