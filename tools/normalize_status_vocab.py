#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""统一 ``directory.py`` 的状态词表。

★★ 为什么需要：
   之前的目录里混着两套词（★ 「blocked」/「http_error」都表示 403），
   ★ UI 按词表分组统计 ⇒ ★ 混着会让「可达率」算错。

★★ 统一后的词表（★ 与 ``apply_probe_status.py`` 的实测一致）：
   ok        —— ★ 本机实测可达（HTTP 2xx）
   redirect  —— ★ 本机实测可达（3xx 跳转）
   http_error—— ★ 有响应但被拒（403 / 400 / 401 等，★ 含站点拦爬虫）
   blocked   —— ★ 同上（★ 保留作别名，★ UI 两边都认）
   timeout   —— ★ 连接超时（★ 线路层不通）
   dns       —— ★ DNS 解析失败（★ 域名被污染 / 已失效）
   refused   —— ★ 连接被拒
   reset     —— ★ 连接被重置（★ 线路层拦截）
   server    —— ★ 5xx
   notfound  —— ★ 404
   ratelimit —— ★ 429
   needkey   —— ★ 需要 key
   closed    —— ★ 站点已关闭
   empty     —— ★ 可达但返回空（★ 端点被收窄）
   unknown   —— ★ 未测
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

TARGET = ROOT / "hub" / "modules" / "ebookwall" / "directory.py"

#: ★ 归一映射：★ ★ 「403 类」统一成 http_error
NORMALIZE = {
    "blocked": "http_error",
    "http_error": "http_error",
    "ok": "ok",
    "redirect": "redirect",
    "timeout": "timeout",
    "dns": "dns",
    "refused": "refused",
    "reset": "reset",
    "server": "server",
    "notfound": "notfound",
    "ratelimit": "ratelimit",
    "needkey": "needkey",
    "closed": "closed",
    "empty": "empty",
    "unknown": "unknown",
}


def main() -> int:
    src = TARGET.read_text(encoding="utf-8")
    orig = src
    changed = 0
    # ★ 只改 "status": "xxx" 形式
    def repl(m: re.Match[str]) -> str:
        nonlocal changed
        old = m.group(1)
        new = NORMALIZE.get(old, old)
        if new != old:
            changed += 1
        return f'"status": "{new}"'
    src = re.sub(r'"status":\s*"([^"]+)"', repl, src)
    TARGET.write_text(src, encoding="utf-8")
    print(f"== 归一 {changed} 处 ==")
    if src != orig:
        print("（★ 只改 status 词，★ status_note 原样保留）")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
