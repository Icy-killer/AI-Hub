#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""★ 复测：把「第一次测挂了」的源再测一次（★ 排除瞬时抖动 / 限流）。

★ 判据：一个源至少要**连续 2 次**给出同类结果，才写进目录。
★ 第一次失败、第二次成功 → 记为 ok（说明是瞬时抖动）。
"""
from __future__ import annotations

import json
import ssl
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from hub.modules.ebookwall.directory import DIRECTORY  # noqa: E402

UA = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36")
CTX = ssl.create_default_context()
CTX.check_hostname = False
CTX.verify_mode = ssl.CERT_NONE


def one(url: str) -> tuple[str, int, int]:
    t0 = time.time()
    try:
        req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "*/*"})
        with urllib.request.urlopen(req, timeout=15, context=CTX) as r:
            r.read(1200)
            ms = int((time.time() - t0) * 1000)
            if 200 <= r.status < 300:
                return "ok", r.status, ms
            if 300 <= r.status < 400:
                return "redirect", r.status, ms
            return {403: "blocked", 404: "notfound", 429: "ratelimit"}.get(
                r.status, "server" if r.status >= 500 else "http"), r.status, ms
    except urllib.error.HTTPError as e:
        ms = int((time.time() - t0) * 1000)
        code = e.code
        try:
            e.read(800)
        except Exception:      # noqa: BLE001
            pass
        st = {403: "blocked", 404: "notfound", 429: "ratelimit"}.get(
            code, "server" if code >= 500 else "http")
        return st, code, ms
    except Exception as e:   # noqa: BLE001
        msg = str(e).lower()
        if "name or service not known" in msg or "nodename" in msg \
                or "getaddrinfo" in msg or "name resolution" in msg:
            st = "dns"
        elif "timed out" in msg or "timeout" in msg:
            st = "timeout"
        elif "refused" in msg:
            st = "refused"
        elif "reset" in msg:
            st = "reset"
        elif "ssl" in msg or "handshake" in msg:
            st = "tls"
        else:
            st = "error"
        return st, 0, int((time.time() - t0) * 1000)


def main() -> int:
    targets = sys.argv[1:] or []
    if not targets:
        print("用法: retest_sources.py <id> [id...]")
        return 1
    by_id = {d["id"]: d for d in DIRECTORY}
    for sid in targets:
        d = by_id.get(sid)
        if not d:
            print(f"★ 未知 id: {sid}")
            continue
        urls = [("home", d.get("home", ""))]
        su = d.get("search_url", "")
        if su:
            urls.append(("search", su.replace("{q}", "cyberpunk")))
        print(f"── {sid} ({d['name']}) ──")
        for kind, url in urls:
            if not url:
                continue
            for attempt in (1, 2):
                st, code, ms = one(url)
                print(f"   {kind:6s} #{attempt} {st:9s} {code:4d} {ms:6d}ms")
                if attempt == 1:
                    time.sleep(2.5)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
