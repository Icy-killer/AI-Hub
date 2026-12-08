"""出行游玩 · 综合验收（2026-12-04）。

覆盖用户提的 7 个点：
  1. 布局占满视口（不是窄条居中）
  2. 流式生成 + 进度可见
  3. 真实配图（不是 emoji）
  4. 地图/拨号链接可点
  5. 一键导出
  6. 本地人模式不推荐酒店
  7. 地址/电话数据真实

用法：
    .venv/bin/python hub/scripts/travel_acceptance.py
"""
import json
import pathlib
import re
import subprocess
import sys
import urllib.request

ROOT = pathlib.Path("/Users/jiahu/AI-Hub")
BASE = "http://127.0.0.1:8921"

results = []


def check(name, ok, detail=""):
    results.append((name, bool(ok), detail))
    print(f"  {'✅' if ok else '❌'} {name}" + (f"  — {detail}" if detail else ""))


def api(path, data=None, method=None):
    url = BASE + path
    if data is None:
        req = urllib.request.Request(url)
    else:
        req = urllib.request.Request(
            url, data=json.dumps(data).encode(),
            headers={"Content-Type": "application/json"},
            method=method or "POST")
    with urllib.request.urlopen(req, timeout=600) as r:
        return json.loads(r.read().decode("utf-8", "ignore"))


def main():
    print("=" * 62)
    print(" 出行游玩 · 综合验收")
    print("=" * 62)

    # ── 7. 数据层：地址/电话/坐标/图片 ──────────────────────
    try:
        import sqlite3
        c = sqlite3.connect(str(ROOT / "data" / "hub.db"))
        q = lambda s: c.execute(s).fetchone()[0]
        total = q("SELECT COUNT(*) FROM travel_places")
        coord = q("SELECT COUNT(*) FROM travel_places WHERE lat IS NOT NULL AND lat!=0")
        phone = q("SELECT COUNT(*) FROM travel_places WHERE phone IS NOT NULL "
                  "AND phone!='' AND phone!='原文未提及'")
        addr = q("SELECT COUNT(*) FROM travel_places WHERE address IS NOT NULL AND address!=''")
        cols = [r[1] for r in c.execute("PRAGMA table_info(travel_places)")]
        has_img = any(x in cols for x in ("image_url", "image", "photos"))
        print("\n【7. 数据层真实性】")
        check("地点库有数据", total > 20, f"{total} 条")
        check("有真实坐标", coord > 0, f"{coord}/{total}")
        check("有真实电话", phone > 0, f"{phone}/{total}")
        check("有真实地址", addr > 0, f"{addr}/{total}")
        check("表里有图片字段", has_img,
              "image_url" if "image_url" in cols else ("image" if "image" in cols else "无"))
    except Exception as e:
        check("数据层检查", False, str(e)[:80])

    # ── 6. 本地人模式 ───────────────────────────────────────
    print("\n【6. 本地人模式不推荐酒店】")
    try:
        r = api("/api/v2/report", {
            "city": "佛山", "province": "广东省", "county": "顺德区",
            "area": "北滘", "date_from": "2026-12-05", "date_to": "2026-12-06",
            "traveler_mode": "local",
        })
        hotels = r.get("hotels") or []
        days = r.get("days") or []
        nitems = sum(len(d.get("timeline") or []) for d in days)
        check("本地人模式：无酒店", len(hotels) == 0, f"找到 {len(hotels)} 个酒店")
        check("本地人模式：行程非空", nitems > 0, f"{len(days)} 天 / {nitems} 项")
        headline = str(r.get("headline") or "")
        check("方案说明了不安排住宿",
              "住宿" in headline or "当地" in headline or "不过夜" in headline,
              headline[-40:])
    except Exception as e:
        check("本地人模式", False, str(e)[:90])

    # ── 对照：visitor 模式应该有酒店 ────────────────────────
    try:
        r = api("/api/v2/report", {
            "city": "佛山", "province": "广东省", "county": "顺德区",
            "area": "北滘", "date_from": "2026-12-05", "date_to": "2026-12-06",
            "traveler_mode": "visitor",
        })
        hotels = r.get("hotels") or []
        check("visitor 模式：保持原行为（有酒店）", len(hotels) > 0, f"{len(hotels)} 个酒店")
    except Exception as e:
        check("visitor 模式", False, str(e)[:90])

    # ── 2. 流式接口 ─────────────────────────────────────────
    print("\n【2. 流式输出】")
    try:
        req = urllib.request.Request(
            BASE + "/api/v2/report/stream",
            data=json.dumps({"city": "佛山", "province": "广东省",
                             "county": "顺德区", "area": "北滘",
                             "date_from": "2026-12-05", "date_to": "2026-12-05"}).encode(),
            headers={"Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=600) as r:
            raw = r.read().decode("utf-8", "ignore")
        types = re.findall(r'"type"\s*:\s*"(\w+)"', raw)
        check("流式接口可用", r.status == 200, f"HTTP {r.status}")
        check("有 stage 阶段事件", "stage" in types, f"types={sorted(set(types))}")
        check("有 delta 文本事件", "delta" in types, f"delta x{types.count('delta')}")
        check("有 done 结束事件", "done" in types)
    except Exception as e:
        check("流式接口", False, str(e)[:90])

    # ── 4. 地图/拨号/配图（注入报告数据后检查渲染）──────────
    print("\n【4. 地图 / 拨号 / 配图】")
    try:
        from playwright.sync_api import sync_playwright
        with sync_playwright() as pw:
            b = pw.chromium.launch(
                headless=True,
                executable_path="/Applications/Google Chrome.app/Contents/MacOS/Google Chrome")
            p = b.new_page(viewport={"width": 1512, "height": 945})
            errs = []
            p.on("pageerror", lambda e: errs.append(str(e)[:80]))
            p.goto(BASE + "/", wait_until="domcontentloaded", timeout=30000)
            p.wait_for_timeout(5000)
            rep = p.evaluate("""async () => {
              const body = {city:'佛山',province:'广东省',county:'顺德区',area:'北滘',
                date_from:'2026-12-05',date_to:'2026-12-06',traveler_mode:'visitor'};
              const r = await fetch('/api/v2/report', {method:'POST',
                headers:{'Content-Type':'application/json'}, body:JSON.stringify(body)});
              return await r.json();
            }""")
            p.evaluate("(rep) => { S.report = rep; render(); }", rep)
            p.wait_for_timeout(4000)
            r = p.evaluate("""() => {
              const links=[...document.querySelectorAll('a[href]')].map(a=>a.href);
              return {
                地图链接: links.filter(h=>/amap|baidu|api\\.map/i.test(h)).length,
                拨号链接: links.filter(h=>h.startsWith('tel:')).length,
                导出按钮: document.querySelectorAll('[data-tv-export]').length,
                图片: document.querySelectorAll('.tvstop-img,.tvr-place-img,.tvr-hotel-img').length,
                无图占位: document.querySelectorAll('.tvstop-nophoto,.tvr-place-nophoto').length,
                emoji: [...document.querySelectorAll('body *')].filter(e=>!e.children.length &&
                  /^[\\uD800-\\uDBFF][\\uDC00-\\uDFFF]/.test((e.textContent||'').trim())).length,
                内容宽: Math.round(document.querySelector('.tv-split')?.getBoundingClientRect().width || 0),
                视口宽: window.innerWidth,
              };
            }""")
            print(f"     地图 {r['地图链接']} · 拨号 {r['拨号链接']} · 导出 {r['导出按钮']} · "
                  f"图 {r['图片']} · 占位 {r['无图占位']} · 宽度 {r['内容宽']}/{r['视口宽']}")
            check("布局占满视口", r["内容宽"] >= 1100,
                  f"{r['内容宽']}px / 视口 {r['视口宽']}px")
            check("有地图链接", r["地图链接"] > 0, f"{r['地图链接']} 个")
            check("有拨号链接", r["拨号链接"] > 0, f"{r['拨号链接']} 个")
            check("有一键导出", r["导出按钮"] > 0, f"{r['导出按钮']} 个")
            check("有真实配图", r["图片"] > 0, f"{r['图片']} 张")
            check("无图用占位而非 emoji", r["emoji"] == 0, f"emoji {r['emoji']} 个")
            check("无 JS 错误", len(errs) == 0, str(errs[:1]))
            b.close()
    except Exception as e:
        check("浏览器检查", False, str(e)[:90])

    # ── 5. 导出 ────────────────────────────────────────────
    print("\n【5. 一键导出】")
    try:
        _rep = api("/api/v2/report", {
            "city": "佛山", "province": "广东省", "county": "顺德区",
            "area": "北滘", "date_from": "2026-12-05", "date_to": "2026-12-06",
            "traveler_mode": "local"});
        r = api("/api/export", {"report": _rep or {}, "format": "html"})
        check("导出接口可用", r.get("ok") is not False,
              f"keys={list(r.keys())[:5]}")
    except Exception as e:
        check("导出接口", False, str(e)[:90])

    print("\n" + "=" * 62)
    ok = sum(1 for _, o, _ in results if o)
    print(f"  通过 {ok} / {len(results)}")
    bad = [n for n, o, _ in results if not o]
    if bad:
        print(f"  未通过：{', '.join(bad)}")
    print("=" * 62)
    return 0 if ok == len(results) else 1


if __name__ == "__main__":
    sys.exit(main())
