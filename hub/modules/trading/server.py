#!/usr/bin/env python3
"""
炒股策略 · 工作台服务入口

    python server.py --port 8910

由工作台 supervisor 拉起（注册表 ``hub/modules/trading`` 的 entry）。

★ 这里只做三件事：
   1. 把 ``backend/`` 加进 sys.path（模块的 Python 代码在那儿）
   2. 把工作台根目录加进 sys.path（这样 ``from hub import paths`` 能用）
   3. 起 uvicorn

端口、主机都可用命令行参数覆盖。
"""
from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

MODULE_DIR = Path(__file__).resolve().parent
BACKEND_DIR = MODULE_DIR / "backend"
HUB_ROOT = MODULE_DIR.parent.parent      # ~/AI-Hub


def _bootstrap() -> None:
    """把 backend/ 与工作台根目录加进 sys.path。"""
    for p in (str(BACKEND_DIR), str(HUB_ROOT)):
        if p not in sys.path:
            sys.path.insert(0, p)
    # 工作台自己的环境变量（data/.env）—— 密钥只在工作台这一处
    try:
        from hub import paths as hub_paths

        hub_paths.load_env()
    except Exception:
        pass


def main() -> int:
    ap = argparse.ArgumentParser(description="炒股策略 · 工作台服务")
    ap.add_argument("--port", type=int, default=int(os.environ.get("TQ_PORT", "8910")))
    ap.add_argument("--host", default=os.environ.get("TQ_HOST", "127.0.0.1"))
    ap.add_argument("--reload", action="store_true", help="开发模式热重载")
    args = ap.parse_args()

    _bootstrap()
    os.chdir(str(BACKEND_DIR))

    import uvicorn

    print(f"🚀 炒股策略 → http://{args.host}:{args.port}")
    print(f"   API 文档: http://{args.host}:{args.port}/docs")
    uvicorn.run(
        "main:app",
        host=args.host,
        port=args.port,
        reload=args.reload,
        log_level="info",
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
