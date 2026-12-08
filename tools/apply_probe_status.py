#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""把 ``probe_results.json`` 的实测结果**写回** ``directory.py`` 的 status 字段。

★★ 只改 ``status`` 与 ``status_note`` 两个字段，★ 不动任何其他内容。
★★ 状态映射（★ 与实测原因一一对应）：
   ok / redirect / blocked(403) / ratelimit(429) / notfound(404)
   server(5xx) / timeout / dns / refused / reset / closed
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from hub.modules.ebookwall.directory import DIRECTORY  # noqa: E402

PROBE = ROOT / "data" / "ebookwall" / "probe_results.json"
TARGET = ROOT / "hub" / "modules" / "ebookwall" / "directory.py"

#: 实测状态 → 目录里的 status 词
STATUS_MAP = {
    "ok": "ok",
    "redirect": "redirect",
    "blocked": "blocked",
    "ratelimit": "ratelimit",
    "notfound": "notfound",
    "server": "server",
    "timeout": "timeout",
    "dns": "dns",
    "refused": "refused",
    "reset": "reset",
    "http": "blocked",
    "error": "error",
    "unknown": "unknown",
}

#: 原因 → 人话说明模板
REASON_TEXT = {
    "dns": "★ DNS 解析失败（域名被污染 / 已失效）",
    "timeout": "★ 连接超时（TCP 被重置 / 线路不通）",
    "refused": "★ 连接被拒绝（目标站主动拒连）",
    "reset": "★ 连接被重置（线路层拦截）",
    "blocked": "★ 返回 403（站点拦爬虫 / 需 cookie）",
    "ratelimit": "★ 返回 429（匿名限流）",
    "notfound": "★ 返回 404（页面路径变更）",
    "server": "★ 返回 5xx（服务端错误）",
    "ok": "本机实测可达",
    "redirect": "本机实测可达（3xx 跳转）",
}


def build_note(res: dict, dns: dict) -> tuple[str, str]:
    """由实测结果算出 ``(status, status_note)``。"""
    home = res.get("home") or {}
    sear = res.get("search") or {}
    # ★ 取「home 与 search 里更好的那个」—— ★ 一个能通就算这个源能通
    cands = [c for c in (home, sear) if c]
    if not cands:
        return "unknown", "★ 未测到"
    rank = {"ok": 0, "redirect": 1, "notfound": 5, "ratelimit": 4,
            "blocked": 3, "server": 3, "reset": 6, "refused": 7,
            "timeout": 8, "dns": 9, "error": 8, "http": 3, "unknown": 10}
    best = sorted(cands, key=lambda c: rank.get(c.get("status", "unknown"), 10))[0]
    st = STATUS_MAP.get(best.get("status", "unknown"), "unknown")
    reason = REASON_TEXT.get(best.get("status", ""), best.get("err", "")[:40])

    bits = [reason]
    if dns and not dns.get("dns_ok", True):
        bits.append("DNS 解析失败")
    elif dns:
        bits.append("DNS 正常")
    ms = best.get("ms", 0)
    if ms:
        bits.append(f"耗时 {ms}ms")
    code = best.get("code", 0)
    if code:
        bits.append(f"HTTP {code}")
    # 哪个入口可用
    if home.get("status") in ("ok", "redirect"):
        bits.append("首页可用")
    if sear.get("status") in ("ok", "redirect"):
        bits.append("搜索页可用")
    return st, "（" + " · ".join(bits) + "）"


def main() -> int:
    data = json.loads(PROBE.read_text(encoding="utf-8"))
    results = data.get("results", {})
    dns_map = data.get("dns", {})

    src = TARGET.read_text(encoding="utf-8")
    changed = 0
    report = []

    for item in DIRECTORY:
        sid = item["id"]
        res = results.get(sid)
        if not res:
            continue
        st, note = build_note(res, dns_map.get(sid, {}))
        # 找该条目在源码里的 status / status_note 行
        # ★ 用条目 id 定位段落，避免同名 status 误伤
        pat = re.compile(
            r'(\{"id":\s*"' + re.escape(sid) + r'".*?'
            r'"status":\s*")([^"]*)("\s*,\s*"status_note":\s*")([^"]*)(")',
            re.S)
        m = pat.search(src)
        if not m:
            report.append((sid, "★ 未定位到条目"))
            continue
        old_st, old_note = m.group(2), m.group(4)
        if old_st == st and old_note == note:
            continue
        src = src[:m.start(2)] + st + src[m.end(2):]
        # note 的位置在替换后变了，重新找
        pat2 = re.compile(
            r'(\{"id":\s*"' + re.escape(sid) + r'".*?'
            r'"status":\s*"' + re.escape(st) + r'"\s*,\s*"status_note":\s*")([^"]*)(")',
            re.S)
        m2 = pat2.search(src)
        if not m2:
            report.append((sid, "★ note 未定位"))
            continue
        src = src[:m2.start(2)] + note + src[m2.end(2):]
        changed += 1
        report.append((sid, f"{old_st} → {st} | {note}"))

    TARGET.write_text(src, encoding="utf-8")
    print(f"== 已更新 {changed} 条 ==")
    for sid, line in report:
        print(f"  {sid:24s} {line}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
