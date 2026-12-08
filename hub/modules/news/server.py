#!/usr/bin/env python3
"""新闻讯息 · 服务入口（别名）。

真正的实现在 `service.py`。本文件存在的意义是让注册表里
`entry: server.py` 和 `entry: service.py` 两种写法都能起得来。

用法：
    ~/AI-Hub/.venv/bin/python hub/modules/news/server.py --port 8912
"""
from __future__ import annotations

import sys
from pathlib import Path

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
    __package__ = "hub.modules.news"

from hub.modules.news.service import main   # noqa: E402

if __name__ == "__main__":
    main()
