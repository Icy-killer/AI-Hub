#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""下载中心 · 来源目录逐条重新实测（2026-12-07 网络恢复后）。

★★ 对 ``hub/modules/ebookwall/directory.py`` 里每条源发**真实 HTTP 请求**，
   记录：状态码 · 响应时间 · 是否超时 · 是否 DNS 解析失败。

★ **关键区分**（★ 这两个原因完全不同，必须分开报）：
   - ``dns``      —— ★ DNS 解析失败（域名被污染 / 解析到黑洞）
   - ``timeout``  —— ★ DNS 成功、TCP 连上（或连不上）但读超时
   - ``refused``  —— ★ 连接被拒绝
   - ``blocked``  —— ★ 服务端返回 403
   - ``ratelimit``—— ★ 429
   - ``notfound`` —— ★ 404
   - ``server``   —— ★ 5xx
   - ``ok``       —— ★ 2xx
   - ``redirect`` —— ★ 3xx（本机可达）

★ 输出 ``data/ebookwall/probe_results.json``。
"""
from __future__ import annotations

import json
import socket
import ssl
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from hub.modules.ebookwall.directory import DIRECTORY  # noqa: E402

_UA = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
       "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36")
_SSL_CTX = ssl.create_default_context()
_SSL_CTX.check_hostname = False
_SSL_CTX.verify_mode = ssl.CERT_NONE

TIMEOUT = 15


def classify(err: str) -> str:
    """把异常字符串映射成原因分类。"""
    e = (err or "").lower()
    if not e:
        return "unknown"
    if "name or service not known" in e or "nodename nor servname" in e \
            or "temporary failure in name resolution" in e \
            or "getaddrinfo" in e or "no address associated" in e \
            or "name resolution" in e:
        return "dns"
    if "timed out" in e or "timeout" in e:
        return "timeout"
    if "connection refused" in e or "refused" in e:
        return "refused"
    if "connection reset" in e or "reset by peer" in e:
        return "reset"
    if "ssl" in e or "certificate" in e or "handshake" in e:
        return "tls"
    if "no route to host" in e or "unreachable" in e:
        return "unreachable"
    return "error"


def probe_url(url: str) -> dict:
    """对单个 URL 做一次真实请求。"""
    out = {"url": url, "status": "unknown", "code": 0, "ms": 0, "err": ""}
    t0 = time.time()
    try:
        req = urllib.request.Request(url, headers={
            "User-Agent": _UA,
            "Accept": "*/*",
            "Accept-Language": "en-US,en;q=0.9,zh-CN;q=0.8",
        })
        with urllib.request.urlopen(req, timeout=TIMEOUT,
                                    context=_SSL_CTX) as r:
            body = r.read(2048)
            out["code"] = r.status
            out["ms"] = int((time.time() - t0) * 1000)
            out["bytes"] = len(body)
            out["final"] = r.geturl()
            if 200 <= r.status < 300:
                out["status"] = "ok"
            elif 300 <= r.status < 400:
                out["status"] = "redirect"
            else:
                out["status"] = "server" if r.status >= 500 else "http"
            return out
    except urllib.error.HTTPError as e:
        out["ms"] = int((time.time() - t0) * 1000)
        out["code"] = e.code
        try:
            e.read(2048)
        except Exception:      # noqa: BLE001
            pass
        if e.code == 403:
            out["status"] = "blocked"
        elif e.code == 404:
            out["status"] = "notfound"
        elif e.code == 429:
            out["status"] = "ratelimit"
        elif e.code >= 500:
            out["status"] = "server"
        else:
            out["status"] = "http"
        out["err"] = f"HTTP {e.code}"
        return out
    except Exception as e:   # noqa: BLE001
        out["ms"] = int((time.time() - t0) * 1000)
        out["err"] = f"{type(e).__name__}: {e}"
        out["status"] = classify(out["err"])
        return out


def dns_check(host: str) -> dict:
    """单独做一次 DNS 解析，★ 用来确认到底是 DNS 还是服务端的问题。"""
    t0 = time.time()
    try:
        infos = socket.getaddrinfo(host, 443, proto=socket.IPPROTO_TCP)
        addrs = sorted({i[4][0] for i in infos})
        return {"host": host, "dns_ok": True, "addrs": addrs[:4],
                "ms": int((time.time() - t0) * 1000)}
    except Exception as e:   # noqa: BLE001
        return {"host": host, "dns_ok": False, "addrs": [],
                "ms": int((time.time() - t0) * 1000),
                "err": f"{type(e).__name__}: {e}"}


def main() -> int:
    # 目录里每条源，取 home + search_url（把 {q} 换成实际关键词）
    q = "cyberpunk"
    jobs = []
    seen = set()
    for item in DIRECTORY:
        sid = item.get("id", "?")
        home = item.get("home", "")
        if home and home not in seen:
            seen.add(home)
            jobs.append((sid, "home", home))
        su = item.get("search_url", "")
        if su:
            real = su.replace("{q}", q)
            if real not in seen:
                seen.add(real)
                jobs.append((sid, "search", real))

    print(f"== 共 {len(jobs)} 个 URL 待测（{len(DIRECTORY)} 条源）==", flush=True)

    results = {}
    with ThreadPoolExecutor(max_workers=12) as pool:
        futs = {}
        for sid, kind, url in jobs:
            futs[pool.submit(probe_url, url)] = (sid, kind, url)
        done = 0
        for fut in as_completed(futs):
            sid, kind, url = futs[fut]
            r = fut.result()
            results.setdefault(sid, {})[kind] = r
            done += 1
            if done % 20 == 0:
                print(f"  ... {done}/{len(jobs)}", flush=True)

    # 逐源做 DNS 解析（只对 home 的 host）
    dns_map = {}
    hosts = {}
    for item in DIRECTORY:
        home = item.get("home", "")
        if not home:
            continue
        h = urllib.parse.urlparse(home).netloc
        if h and h not in hosts:
            hosts[h] = item.get("id", "?")
    with ThreadPoolExecutor(max_workers=12) as pool:
        futs = {pool.submit(dns_check, h): h for h in hosts}
        for fut in as_completed(futs):
            h = futs[fut]
            dns_map[hosts[h]] = fut.result()

    payload = {
        "probed_at": time.strftime("%Y-%m-%d %H:%M:%S"),
        "results": results,
        "dns": dns_map,
    }
    outp = Path(__file__).resolve().parent.parent / "data" / "ebookwall" / \
        "probe_results.json"
    outp.parent.mkdir(parents=True, exist_ok=True)
    outp.write_text(json.dumps(payload, ensure_ascii=False, indent=2),
                    encoding="utf-8")
    print(f"\n== 结果已写入 {outp} ==")

    # 控制台摘要
    print("\n=== 逐源摘要 ===")
    for item in DIRECTORY:
        sid = item.get("id", "?")
        r = results.get(sid, {})
        home = r.get("home", {})
        s = r.get("search", {})
        d = dns_map.get(sid, {})
        best = home if home.get("status") in ("ok", "redirect") else (
            s if s.get("status") in ("ok", "redirect") else (home or s))
        print(f"{sid:24s} home={home.get('status','-'):9s}"
              f" search={s.get('status','-'):9s}"
              f" dns={'Y' if d.get('dns_ok') else 'N'}"
              f" {best.get('code',0):4d} {best.get('ms',0):6d}ms"
              f"  {best.get('err','')[:50]}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
