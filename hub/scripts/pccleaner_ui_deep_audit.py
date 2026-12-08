#!/usr/bin/env python3
"""电脑清洁管家 · ui_deep_audit 适配器（把 pccleaner 注入 PORTS 后跑官方体检）。

★ 为什么不直接改 hub/scripts/ui_deep_audit.py：
  那个文件是共享脚本，多个 agent 在用；这里只在**运行时**往 PORTS 里
  塞一条 "pccleaner": 8927，然后调用它自己的 run() —— 体检逻辑
  一行都不改，跑出来的就是官方口径。

用法:
    .venv/bin/python hub/scripts/pccleaner_ui_deep_audit.py           # 亮色
    .venv/bin/python hub/scripts/pccleaner_ui_deep_audit.py --dark    # 暗色
    .venv/bin/python hub/scripts/pccleaner_ui_deep_audit.py --both
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "hub" / "scripts"))

import ui_deep_audit as U  # noqa: E402


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dark", action="store_true")
    ap.add_argument("--both", action="store_true")
    ap.add_argument("--port", type=int, default=8927)
    args = ap.parse_args()

    # ★ 只在内存里注入，不动共享脚本文件
    U.PORTS["pccleaner"] = args.port

    rc = 0
    if args.both:
        print("=== UI 深度体检（亮色）===")
        rc |= U.run(["pccleaner"], dark=False)
        print()
        print("=== UI 深度体检（暗色）===")
        rc |= U.run(["pccleaner"], dark=True)
    elif args.dark:
        rc = U.run(["pccleaner"], dark=True)
    else:
        rc = U.run(["pccleaner"], dark=False)
    sys.exit(0 if rc == 0 else 1)


if __name__ == "__main__":
    main()
