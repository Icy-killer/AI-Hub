"""★ 仿手写稿 · 统一服务入口（★ ★ 2026-12-09）★★ ★

★★ ★★ 为什么加这个 ★ ★
------------------
★★ ★ ★ 以前这个模块用 ``run.sh`` 启动（★ ★ ★ 里面 exec uvicorn server.app:app）★★★ ★ ★
★★ ★ ★ ★ ★ 但 run.sh 是 **bash 脚本**，★ ★ ★ ★ ★
★★ ★ ★ ★ ★ ⇒ ★ ★ ★ Windows 上根本跑不了（★ ★ ★ ★ ★ CI 的 Windows runner ★ ★ ★ ★ ★）★★★ ★ ★
★★ ★ ★ ★ ★ ⇒ ★ ★ ★ 桌面版要跨平台，★ ★ ★ ★ ★ 入口必须统一成 .py ★ ★ ★ ★ ★

★★ ★★ 与其它模块一致 ★ ★
---------------------
★★ ★ ★ 其它模块都是 ``server.py`` 里有 ``def main()``，★ ★ ★
★★ ★ ★ 桌面版打包后统一走 ``AIHUB_MODULE_NAME=hub.modules.<id>.server`` ★ ★ ★
"""
from __future__ import annotations

import os
import sys


def _resolve_port(default: int = 8914) -> int:
    """★ ★ 决定端口（★ ★ 2026-12-08）★★ ★

    ★ ★ ★ 优先级：★ ★ ★
    ★ ★ ★ · argv 的 ``--port N``（★ ★ ★ supervisor 传进来的）★★★ ★ ★
    ★ ★ ★ · ``AIHUB_PORT_OFFSET``（★ ★ ★ 桌面版整体偏移，★ ★ ★ 不撞开发版）★★★ ★ ★
    ★ ★ ★ · 默认端口 ★ ★ ★
    """
    argv = list(sys.argv)
    for i, a in enumerate(argv):
        if a == "--port" and i + 1 < len(argv):
            try:
                return int(argv[i + 1])
            except ValueError:
                break
        if a.startswith("--port="):
            try:
                return int(a.split("=", 1)[1])
            except ValueError:
                break
    try:
        off = int(os.environ.get("AIHUB_PORT_OFFSET", "0") or 0)
    except ValueError:
        off = 0
    if off:
        return default + off
    return default


def main() -> None:
    """★ ★ 起 uvicorn（★ ★ 与 run.sh 里的命令一致）★★ ★"""
    import uvicorn

    # ★ ★ ★ server.app 在**模块目录**下，★ ★ ★
    # ★ ★ ★ 打包后要能 import 到，★ ★ ★ 所以把模块目录加进 sys.path ★ ★ ★
    here = os.path.dirname(os.path.abspath(__file__))
    if here not in sys.path:
        sys.path.insert(0, here)

    port = _resolve_port(8914)
    print(f"[handwriting] 服务已起 http://127.0.0.1:{port}")
    uvicorn.run("server.app:app", host="127.0.0.1", port=port,
                log_level="warning")


if __name__ == "__main__":
    main()
