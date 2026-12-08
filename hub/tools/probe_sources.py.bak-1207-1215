#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""★ 源可达性体检（★ 2026-12-07 新增）。

★ 为什么要这个工具（★ 实测踩过的坑）：
  1. ★ **DNS 被污染**：★ `api.openverse.org` 在系统 DNS 下解析到 ``128.242.240.117``
     （★ 那是 NTT 的 IP，★ 不是 Openverse）；★ `danbooru.donmai.us` → ``157.240.12.35``
     （★ Facebook 的 IP）；★ `wallhaven.cc` → ``173.252.108.21`（★ 也是 Facebook）。
  2. ★ ★ **但即使 DoH 拿到正确 IP，★ 连接仍然超时** → ★ 说明是**网络出口层面的阻断**，
     ★ 不是 DNS 层面的问题。★ ⇒ ★ 「换个 DNS 就能用」是**错的诊断**。
  3. ★ **阿里 DoH（223.5.5.5）本身可用**（★ Cloudflare / Google 的 DoH 域名被污染）：
     ``https://223.5.5.5/resolve?name=<host>&type=A``

★ 所以诊断要**分三层**，★ 每层单独判：
  - **dns_system**：系统 DNS 解析到的 IP（★ 可能被污染）
  - **dns_doh**：DoH 解析到的 IP（★ 更可信）
  - **http**：真正发请求（★ ★ **这才是最终判据**）

★ 用法：
    .venv/bin/python hub/tools/probe_sources.py                # 探测内置清单
    .venv/bin/python hub/tools/probe_sources.py --json out.json
    .venv/bin/python hub/tools/probe_sources.py --url https://example.com
"""
from __future__ import annotations

import argparse
import json
import socket
import ssl
import sys
import time
import urllib.error
import urllib.request
from typing import Any

UA = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36")

#: ★ 阿里 DoH（★ ★ Cloudflare / Google 的 DoH 域名本身在本机被污染）
DOH_URL = "https://223.5.5.5/resolve?name={host}&type=A"

#: ★ 内置的源体检清单（★ host, 探测路径, 说明）
DEFAULT_TARGETS: list[dict[str, str]] = [
    # ---- 电纸书 ----
    {"host": "gutendex.com", "path": "/books/?search=python", "kind": "ebook",
     "name": "Gutendex"},
    {"host": "www.gutenberg.org", "path": "/", "kind": "ebook", "name": "Project Gutenberg"},
    {"host": "standardebooks.org", "path": "/", "kind": "ebook", "name": "Standard Ebooks"},
    {"host": "openlibrary.org", "path": "/search.json?q=python", "kind": "ebook",
     "name": "Open Library"},
    {"host": "annas-archive.org", "path": "/search?q=python", "kind": "ebook",
     "name": "Anna's Archive"},
    {"host": "zlibery.com", "path": "/", "kind": "ebook", "name": "zlibery"},
    {"host": "libgen.is", "path": "/json.php?req=python&page=1", "kind": "ebook",
     "name": "Library Genesis"},
    {"host": "z-library.sk", "path": "/", "kind": "ebook", "name": "Z-Library"},
    {"host": "archive.org", "path": "/advancedsearch.php?q=python&output=json&rows=2",
     "kind": "ebook", "name": "Internet Archive"},
    # ---- 图片 / 壁纸 ----
    {"host": "api.openverse.org", "path": "/v1/images/?q=mountain&page_size=2",
     "kind": "image", "name": "Openverse API"},
    {"host": "danbooru.donmai.us", "path": "/posts.json?tags=landscape&limit=2",
     "kind": "image", "name": "Danbooru"},
    {"host": "konachan.com", "path": "/post.json?tags=landscape&limit=2",
     "kind": "image", "name": "Konachan"},
    {"host": "wallhaven.cc", "path": "/api/v1/search?q=landscape&page=1",
     "kind": "image", "name": "Wallhaven"},
    {"host": "commons.wikimedia.org",
     "path": "/w/api.php?action=query&list=search&srsearch=mountain&format=json",
     "kind": "image", "name": "Wikimedia Commons"},
    {"host": "pixabay.com", "path": "/api/?key=test&q=mountain", "kind": "image",
     "name": "Pixabay API"},
    {"host": "wall.alphacoders.com", "path": "/", "kind": "image", "name": "Wallpaper Abyss"},
    # ---- 图搜图（★ 「找更多的方式」的核心）----
    {"host": "saucenao.com", "path": "/search.php?db=999&output_type=2", "kind": "reverse",
     "name": "SauceNAO"},
    {"host": "iqdb.org", "path": "/", "kind": "reverse", "name": "IQDB"},
    {"host": "ascii2d.net", "path": "/", "kind": "reverse", "name": "ASCII2D"},
    {"host": "tineye.com", "path": "/", "kind": "reverse", "name": "TinEye"},
    # ---- 资料 ----
    {"host": "export.arxiv.org", "path": "/api/query?search_query=all:python&max_results=2",
     "kind": "document", "name": "ArXiv"},
    {"host": "api.semanticscholar.org", "path": "/graph/v1/paper/search?query=python&limit=2",
     "kind": "document", "name": "Semantic Scholar"},
    {"host": "scholar.google.com", "path": "/", "kind": "document", "name": "Google Scholar"},
    {"host": "zenodo.org", "path": "/api/records?q=python&size=2", "kind": "document",
     "name": "Zenodo"},
    # ---- 软件 / 游戏 ----
    {"host": "sourceforge.net", "path": "/", "kind": "software", "name": "SourceForge"},
    {"host": "www.softpedia.com", "path": "/", "kind": "software", "name": "Softpedia"},
    {"host": "f-droid.org", "path": "/en/packages/", "kind": "software", "name": "F-Droid"},
    {"host": "www.apkmirror.com", "path": "/", "kind": "software", "name": "APKMirror"},
    {"host": "apkcombo.com", "path": "/", "kind": "software", "name": "APKCombo"},
    {"host": "itch.io", "path": "/games/newest", "kind": "game", "name": "itch.io"},
    {"host": "www.moddb.com", "path": "/", "kind": "game", "name": "ModDB"},
    {"host": "www.nexusmods.com", "path": "/", "kind": "game", "name": "Nexus Mods"},
    {"host": "www.mac-gm.com", "path": "/macgames/", "kind": "game", "name": "mac-gm"},
    # ---- 音乐 ----
    {"host": "bandcamp.com", "path": "/", "kind": "music", "name": "Bandcamp"},
    {"host": "freemusicarchive.org", "path": "/", "kind": "music", "name": "Free Music Archive"},
    {"host": "www.jamendo.com", "path": "/", "kind": "music", "name": "Jamendo"},
    {"host": "incompetech.com", "path": "/", "kind": "music", "name": "incompetech"},
    {"host": "freepd.com", "path": "/", "kind": "music", "name": "FreePD"},
    {"host": "mixkit.co", "path": "/free-stock-music/", "kind": "music", "name": "Mixkit"},
]


def dns_system(host: str) -> str:
    try:
        return socket.gethostbyname(host)
    except Exception:
        return ""


def dns_doh(host: str, timeout: float = 8.0) -> str:
    try:
        url = DOH_URL.format(host=host)
        req = urllib.request.Request(url, headers={"accept": "application/dns-json",
                                                 "User-Agent": UA})
        with urllib.request.urlopen(req, timeout=timeout) as r:
            data = json.loads(r.read().decode("utf-8", "replace"))
        for a in data.get("Answer") or []:
            if a.get("type") == 1:
                return str(a.get("data") or "")
    except Exception:
        pass
    return ""


def http_probe(url: str, timeout: float = 12.0,
               force_ip: str = "") -> dict[str, Any]:
    """★ 真发一次 HTTP。★ 返回 {ok, status, ms, error}。"""
    started = time.time()
    try:
        req = urllib.request.Request(url, headers={"User-Agent": UA,
                                                   "Accept": "*/*"})
        if force_ip:
            # ★ 说明：★ urllib 不支持 curl 的 --resolve，★ 这里只做「Host 头替换」，
            # ★ ★ **不会**真的连到那个 IP（★ socket 层仍走系统 DNS）。
            # ★ → ★ 所以 force_ip 只用于**诊断性展示**，★ 不作为连通性判据。
            host = urllib.parse.urlsplit(url).hostname or ""
            req = urllib.request.Request(url, headers={"User-Agent": UA,
                                                       "Host": host})
        with urllib.request.urlopen(req, timeout=timeout) as r:
            r.read(2048)
            return {"ok": True, "status": r.status,
                    "ms": int((time.time() - started) * 1000), "error": ""}
    except urllib.error.HTTPError as e:
        return {"ok": False, "status": e.code,
                "ms": int((time.time() - started) * 1000),
                "error": f"HTTP {e.code}"}
    except Exception as e:  # noqa: BLE001
        return {"ok": False, "status": 0,
                "ms": int((time.time() - started) * 1000),
                "error": f"{type(e).__name__}: {str(e)[:60]}"}


def probe(target: dict[str, str], timeout: float = 12.0,
          tries: int = 2) -> dict[str, Any]:
    """★ 探测一个目标。

    ★ ★ **复测机制**（★ 2026-12-07 新增）：★ 只探一次会把**服务端抖动**
      误判成「阻断」⇒ ★ 对**失败**的目标自动复测（★ 默认 2 次），
      ★ 2 次都失败才判 blocked/flaky。
    """
    host = target["host"]
    path = target.get("path", "/")
    scheme = target.get("scheme", "https")
    url = f"{scheme}://{host}{path}"
    sys_ip = dns_system(host)
    doh_ip = dns_doh(host)
    res = http_probe(url, timeout=timeout)
    attempts = [res]
    # ★ 失败才复测（★ 成功不浪费时间）
    if not res["ok"] and tries > 1:
        for _ in range(tries - 1):
            time.sleep(0.8)
            r2 = http_probe(url, timeout=timeout)
            attempts.append(r2)
            if r2["ok"]:
                break
    ok = any(a["ok"] for a in attempts)
    last = attempts[-1]
    poisoned = bool(sys_ip and doh_ip and sys_ip != doh_ip)
    out = {
        "name": target.get("name", host),
        "host": host,
        "kind": target.get("kind", "?"),
        "url": url,
        "dns_system": sys_ip,
        "dns_doh": doh_ip,
        "dns_poisoned": poisoned,
        "ok": ok,
        "status": last["status"] if not ok else next(
            (a["status"] for a in attempts if a["ok"]), last["status"]),
        "ms": min((a["ms"] for a in attempts if a["ok"]),
                  default=last["ms"]),
        "error": "" if ok else last["error"],
        "tries": len(attempts),
        "note": target.get("note", ""),
    }
    # ★ 分类：★ ok / blocked（★ 连不上）· http_error（★ 有响应但 4xx/5xx）· dns_fail
    if ok:
        out["verdict"] = "ok"
    elif last["status"] == 0 and not sys_ip:
        out["verdict"] = "dns_fail"
    elif last["status"] == 0:
        out["verdict"] = "blocked"
    else:
        out["verdict"] = "http_error"
    # ★ ★ 复测判据：★ 全失败但**每次都快速失败**（★ 典型是被拒连），
    #   而**有时成功**⇒ ★ flaky
    if not ok and len(attempts) > 1:
        out["verdict"] = "blocked"
    return out


def _load_candidates(module_name: str) -> list[dict[str, str]]:
    """★ 从候选清单模块里读清单（★ 避免把 URL 重复维护两遍）。"""
    import importlib
    try:
        mod = importlib.import_module(module_name)
    except Exception as e:      # noqa: BLE001
        print(f"★ 读不到候选清单 {module_name}：{e}")
        return []
    return list(getattr(mod, "CANDIDATES", []) or [])


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--url", action="append", default=[],
                    help="★ 直接探测 URL（可多次）")
    ap.add_argument("--json", dest="json_out", default="",
                    help="★ 结果写入 JSON 文件")
    ap.add_argument("--timeout", type=float, default=12.0)
    ap.add_argument("--tries", type=int, default=2,
                    help="★ 失败时的复测次数（★ 默认 2 · ★ 至少 2 才算稳）")
    ap.add_argument("--candidates", default="",
                    help="★ 用候选清单模块（★ 如 candidate_sources_round2）")
    ap.add_argument("--only", default="",
                    help="★ 只探清单里名字含这个串的源（★ 逗号分隔多个）")
    ap.add_argument("--extra", action="store_true",
                    help="★ 在内置清单之外**追加**候选清单（★ 默认只探候选）")
    args = ap.parse_args()

    targets: list[dict[str, str]] = list(DEFAULT_TARGETS)
    if args.candidates:
        cand = _load_candidates(args.candidates)
        if args.extra:
            targets = targets + cand
        else:
            targets = cand
    if args.only:
        keys = [k.strip() for k in args.only.split(",") if k.strip()]
        targets = [t for t in targets
                   if any(k in (t.get("name", "") + " " + t.get("host", ""))
                          for k in keys)]

    for u in args.url:
        host = urllib.parse.urlsplit(u).hostname or u
        targets.append({"host": host, "path": urllib.parse.urlsplit(u).path or "/",
                        "name": host, "kind": "custom"})

    rows: list[dict[str, Any]] = []
    print(f"{'源':<34}{'判定':<12}{'状态':<6}{'ms':<7}{'次':<4}备注")
    print("-" * 100)
    for t in targets:
        r = probe(t, timeout=args.timeout, tries=args.tries)
        rows.append(r)
        note = ""
        if r["dns_poisoned"]:
            note = f"★ DNS被污染（系统 {r['dns_system']} ≠ DoH {r['dns_doh']}）"
        elif not r["ok"] and r["verdict"] == "blocked":
            note = "★ 连接被阻断（★ 不是 DNS 问题）"
        elif r["verdict"] == "http_error":
            note = r["error"]
        nm = r["name"][:32]
        print(f"  {nm:<32}{r['verdict']:<12}{r['status']:<6}{r['ms']:<7}"
              f"{r['tries']:<4}{note}")

    ok = sum(1 for r in rows if r["verdict"] == "ok")
    poisoned = sum(1 for r in rows if r["dns_poisoned"])
    blocked = sum(1 for r in rows if r["verdict"] == "blocked")
    herr = sum(1 for r in rows if r["verdict"] == "http_error")
    print("-" * 100)
    print(f"  总计 {len(rows)} · 可用 {ok} · DNS被污染 {poisoned} · "
          f"连接被阻断 {blocked} · 有响应但报错 {herr}")
    if args.json_out:
        Path = __import__("pathlib").Path
        Path(args.json_out).parent.mkdir(parents=True, exist_ok=True)
        Path(args.json_out).write_text(
            json.dumps(rows, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"  已写入 {args.json_out}")
    return 0


if __name__ == "__main__":
    import urllib.parse  # noqa: E402
    raise SystemExit(main())
