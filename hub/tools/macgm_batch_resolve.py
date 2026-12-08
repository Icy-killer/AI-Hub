#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""★ ★ mac-gm 网盘解析**批量实测**（★ 抽 20~50 条）。

★ 目的（★ 上一轮只测过 **1 条**）：★ 确认**提取码链路在不同条目上都通**
  —— ★ 不是「某一条能解析」就当整条链路可用。

★ ★ 安全红线
-----------
  - ★ **账号密码 / Cookie 绝不外传**
  - ★ 只有**验证码图片**发给 OCR
  - ★ 解析结果只写本机 JSON（★ 不含凭据）

★ 用法：
    .venv/bin/python hub/tools/macgm_batch_resolve.py --n 30
"""
from __future__ import annotations

import argparse
import json
import random
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from hub.modules.ebookwall import netdisk as ND          # noqa: E402
from hub.modules.ebookwall import paths as P             # noqa: E402


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--n", type=int, default=30, help="★ 抽多少条")
    ap.add_argument("--seed", type=int, default=20261207)
    ap.add_argument("--out", default=str(P.data_dir() / "macgm_batch_resolve.json"))
    args = ap.parse_args()

    cat = P.data_dir() / "macgm_catalog.json"
    if not cat.exists():
        print("★ 没有目录缓存（★ 先跑爬虫）")
        return 1
    data = json.loads(cat.read_text(encoding="utf-8"))
    rows: list[dict] = []
    for c, items in (data.get("categories") or {}).items():
        for it in items:
            rows.append({"cat": c, "url": it.get("url"),
                         "title": it.get("title", "")})
    if not rows:
        print("★ 目录是空的")
        return 1
    rnd = random.Random(args.seed)
    pick = rnd.sample(rows, min(args.n, len(rows)))

    # ★ 先登录（★ ★ 复用浏览器会话 ⇒ ★ 不要反复登录）
    user, pwd = ND.get_credentials()
    if not (user and pwd):
        print("★ 没配账号（★ data/.env 的 MACGM_USER / MACGM_PASS）")
        return 1
    br, ok, msg = ND.login(user, pwd)
    print(f"★ 登录：{msg}")
    if not ok:
        print("★ 登录失败（★ 后面逐条解析也会失败）")

    results: list[dict] = []
    t0 = time.time()
    for i, it in enumerate(pick, 1):
        item = {"url": it["url"], "href": it["url"].replace(ND.BASE, "").lstrip("/")}
        r: dict = {"cat": it["cat"], "title": it["title"][:70], "url": it["url"]}
        try:
            pan, err = ND.resolve_pan(item)
        except Exception as e:      # noqa: BLE001
            pan, err = {}, f"{type(e).__name__}: {e}"
        r["ok"] = bool(pan)
        r["err"] = err[:160]
        r["pan_host"] = pan.get("pan_host") or ""
        r["pan_code"] = pan.get("pan_code") or ""
        r["zip_code"] = pan.get("zip_code") or ""
        r["has_pan_url"] = bool(pan.get("pan_url"))
        r["cached"] = bool(pan.get("cached"))
        results.append(r)
        mark = "OK " if r["ok"] else "-- "
        print(f"  {mark}{i}/{len(pick)} {r['pan_host'] or '-':<10}"
              f" code={r['pan_code'] or '-':<6} {r['err'][:52]}", flush=True)
        # ★ ★ 限速（★ 站点对高频请求敏感 ⇒ ★ 别硬冲）
        time.sleep(3.0)

    ok = sum(1 for r in results if r["ok"])
    with_code = sum(1 for r in results if r["ok"] and r["pan_code"])
    hosts: dict[str, int] = {}
    for r in results:
        if r["ok"]:
            hosts[r["pan_host"] or "?"] = hosts.get(r["pan_host"] or "?", 0) + 1
    print(f"\n★ 解析成功 {ok}/{len(results)}"
          f"（★ 其中带提取码 {with_code}）★ 耗时 {time.time() - t0:.0f}s")
    print(f"★ 网盘分布：{hosts}")
    print("★ 失败原因分布：")
    errs: dict[str, int] = {}
    for r in results:
        if not r["ok"]:
            key = r["err"][:40] or "（空）"
            errs[key] = errs.get(key, 0) + 1
    for k, v in sorted(errs.items(), key=lambda x: -x[1]):
        print(f"    {v:>3} × {k}")
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps({
        "tested_at": time.strftime("%Y-%m-%d %H:%M:%S"),
        "n": len(results),
        "ok": ok,
        "with_code": with_code,
        "hosts": hosts,
        "results": results,
    }, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"★ 已写入 {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
