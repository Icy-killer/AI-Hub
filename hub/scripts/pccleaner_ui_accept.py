#!/usr/bin/env python3
"""电脑清洁管家 · 前端验收（15 条硬性验收项）。

用法:
    .venv/bin/python hub/scripts/pccleaner_ui_accept.py
    .venv/bin/python hub/scripts/pccleaner_ui_accept.py --port 8927

★ 不做任何**真实删除** —— 只测到「试算」和「二次确认弹窗」为止。
★ Playwright 必须用本机 Chrome（本机自带 Chromium 版本不匹配）。
"""
from __future__ import annotations

import argparse
import json
import re
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
CHROME = "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"

EMOJI = re.compile("[\U0001F300-\U0001FAFF☀-➿⬀-⯿️]")

results: list[tuple[str, bool, str]] = []


def rec(name: str, ok: bool, detail: str = "") -> bool:
    results.append((name, ok, detail))
    print(f"  {'✅' if ok else '❌'} {name}" + (f" — {detail}" if detail else ""))
    return ok


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=8927)
    ap.add_argument("--shot-dir", default=str(ROOT / "logs" / "pccleaner-ui"))
    ap.add_argument("--dev", action="store_true",
                    help="跑在无后端的静态开发服务器上（/api/* 404 属预期，不计入 JS 错误）")
    args = ap.parse_args()
    base = f"http://127.0.0.1:{args.port}"
    shot_dir = Path(args.shot_dir)
    shot_dir.mkdir(parents=True, exist_ok=True)

    from playwright.sync_api import sync_playwright

    with sync_playwright() as pw:
        browser = pw.chromium.launch(headless=True, executable_path=CHROME)
        ctx = browser.new_context(viewport={"width": 1512, "height": 945})
        page = ctx.new_page()

        page_errors: list[str] = []
        console_errors: list[str] = []
        clean_requests: list[dict] = []
        page.on("pageerror", lambda e: page_errors.append(str(e)[:140]))
        page.on("console", lambda m: console_errors.append(m.text[:140])
                if m.type == "error" else None)
        page.on("request", lambda r: clean_requests.append({
            "url": r.url, "method": r.method,
            "post": r.post_data,
        }) if "/api/clean" in r.url else None)

        failed_urls: list[str] = []
        page.on("response", lambda r: failed_urls.append(f"{r.status} {r.url}")
                if r.status >= 400 else None)

        def real_console_errors() -> list[str]:
            if not args.dev:
                return console_errors
            # 开发服务器没有后端 → /api/* 的 404 是预期，不算 JS 错误。
            # console 的报错文本里没有 URL，所以按「404 数量」对齐来过滤。
            api_404_n = sum(1 for u in failed_urls
                            if "/api/" in u and u.startswith("404"))
            load_errs = [c for c in console_errors
                         if c.startswith("Failed to load resource")]
            others = [c for c in console_errors
                      if not c.startswith("Failed to load resource")]
            rest = load_errs[api_404_n:] if len(load_errs) > api_404_n else []
            return others + rest

        # ---------- 6. 页面加载 + 4 个图表 ----------
        t0 = time.time()
        page.goto(base + "/", wait_until="domcontentloaded", timeout=20000)
        page.wait_for_function("() => window.__PCC_READY === true", timeout=15000)
        page.wait_for_timeout(2200)
        load_ms = int((time.time() - t0) * 1000)

        rec("14. 页面加载 < 3 秒", load_ms < 3000, f"{load_ms} ms")

        charts = page.evaluate("""() => {
          const ids = ['chartDisk','chartDonut','chartFunnel','chartTop','chartProc'];
          const out = {};
          ids.forEach(id => {
            const inst = window.V5Chart ? V5Chart.get(id) : null;
            if (!inst) { out[id] = {exists:false, series:0}; return; }
            let opt = {};
            try { opt = inst.getOption() || {}; } catch(e) {}
            const s = (opt.series || []).length;
            const types = (opt.series || []).map(x => x.type);
            const first = (opt.series && opt.series[0]) || {};
            out[id] = {
              exists: true, series: s, types,
              hasCanvas: !!(inst.getDom && inst.getDom().querySelector('canvas')),
              dataLen: (first.data || []).length,
            };
          });
          return out;
        }""")
        for cid in ["chartDonut", "chartFunnel", "chartTop", "chartProc"]:
            c = charts[cid]
            rec(f"6. 图表 {cid} 已绘制",
                c["exists"] and c["series"] > 0 and c["dataLen"] > 0,
                f"series={c['series']} type={c.get('types')} data={c['dataLen']}")
        rec("6. 图表类型正确（饼/漏斗/条形×2）",
            charts["chartDonut"]["types"][:1] == ["pie"]
            and charts["chartFunnel"]["types"][:1] == ["funnel"]
            and charts["chartTop"]["types"][:1] == ["bar"]
            and charts["chartProc"]["types"][:1] == ["bar"],
            f"donut={charts['chartDonut']['types']} funnel={charts['chartFunnel']['types']} "
            f"top={charts['chartTop']['types']} proc={charts['chartProc']['types']}")

        # ---------- 3. 零 emoji ----------
        emoji_hits = page.evaluate("""() => {
          const out = [];
          document.querySelectorAll('body *').forEach(e => {
            for (const nd of e.childNodes) {
              if (nd.nodeType === 3) {
                const t = (nd.nodeValue || '').trim();
                if (!t) continue;
                if (/[\\u{1F300}-\\u{1FAFF}\\u2600-\\u27BF\\u{1F000}-\\u{1F2FF}\\uFE0F]/u.test(t)) {
                  out.push({cls: (e.className||'').toString().slice(0,26), txt: t.slice(0,20)});
                }
              }
            }
          });
          return out;
        }""")
        rec("3. 零 emoji", len(emoji_hits) == 0, f"命中 {len(emoji_hits)}: {emoji_hits[:3]}")

        # ---------- 4. 零 JS 错误 ----------
        ce = real_console_errors()
        rec("4. 零 JS 错误（pageerror / console.error）",
            len(page_errors) == 0 and len(ce) == 0,
            f"pageerror={page_errors[:2]} console={ce[:2]}")

        # ---------- 7. 饼图可点击 → 列表过滤 ----------
        before = page.evaluate("() => document.querySelectorAll('.pcc-row').length")
        clicked = page.evaluate("""() => {
          const inst = V5Chart.get('chartDonut');
          if (!inst) return {ok:false, reason:'no instance'};
          // ★ 用 ECharts 的内部派发：模拟一次真实 click
          const handler = inst._$handlers && inst._$handlers.click;
          if (!handler || !handler.length) return {ok:false, reason:'no click handler'};
          const data = (inst.getOption().series[0].data || []);
          if (!data.length) return {ok:false, reason:'no data'};
          const p = {name: data[0].name, data: data[0], dataIndex: 0,
                     seriesIndex: 0, seriesName: data[0].name, value: data[0].value};
          handler.forEach(h => h.h && h.h(p));
          return {ok:true, name:data[0].name, handlerCount:handler.length};
        }""")
        page.wait_for_timeout(700)
        after = page.evaluate("() => document.querySelectorAll('.pcc-row').length")
        chip_visible = page.evaluate(
            "() => { const c = document.getElementById('donutFilterChip');"
            " return !!c && !c.hidden; }")
        rec("7. 饼图可点击 → 列表过滤",
            bool(clicked.get("ok")) and after < before and chip_visible,
            f"clicked={clicked} 行数 {before}→{after} chip={chip_visible}")

        # 清除筛选
        page.evaluate("""() => {
          const b = document.getElementById('donutFilterClear');
          if (b) b.click();
        }""")
        page.wait_for_timeout(400)

        # ---------- 8. 条形图可钻取（调 /api/apps/drill） ----------
        drill_calls: list[str] = []
        page.on("request", lambda r: drill_calls.append(r.url)
                if "/api/apps/drill" in r.url else None)
        # ★ 先等图表稳定（避免在 renderTop() 重绘的间隙取 option）
        page.wait_for_timeout(1200)
        drill_clicked = page.evaluate("""() => {
          const inst = V5Chart.get('chartTop');
          if (!inst) return {ok:false, reason:'no instance'};
          const handler = inst._$handlers && inst._$handlers.click;
          if (!handler || !handler.length) return {ok:false, reason:'no click handler'};
          const opt = inst.getOption();
          const s = opt.series[0];
          // ★ 横向条形图的 y 轴是 category → 类目名在 yAxis.data 里
          const cats = (opt.yAxis && opt.yAxis[0] && opt.yAxis[0].data) || [];
          if (!cats.length) return {ok:false, reason:'no categories'};
          const idx = cats.length - 1;
          const p = {name: cats[idx], data: s.data[idx], dataIndex: idx,
                     seriesIndex: 0, seriesName: cats[idx],
                     value: (s.data[idx] && s.data[idx].value) || 0};
          handler.forEach(h => h.h && h.h(p));
          return {ok:true, name:p.name};
        }""")
        page.wait_for_timeout(2500)
        bc = page.evaluate("""() => {
          const b = document.getElementById('topBreadcrumb');
          return {hidden: b ? b.hidden : null, text: b ? b.textContent.trim() : ''};
        }""")
        rec("8. 条形图可钻取（调 /api/apps/drill）",
            bool(drill_clicked.get("ok")) and len(drill_calls) > 0 and not bc["hidden"],
            f"clicked={drill_clicked} drillCalls={len(drill_calls)} breadcrumb='{bc['text']}'")

        # ---------- 9. 进度条跑动动画 ----------
        page.evaluate("""() => {
          const w = document.getElementById('scanProgressWrap');
          w.hidden = false;
          document.getElementById('scanBarTrack').classList.add('running');
        }""")
        page.wait_for_timeout(220)
        anim = page.evaluate("""() => {
          const out = {};
          const s1 = document.getElementById('scanStripes');
          const s2 = document.getElementById('scanBarTrack');
          const ps = getComputedStyle(s1, '::after');
          const tt = getComputedStyle(s2);
          out.stripesAfter = ps.animationName;
          out.stripesAfterDur = ps.animationDuration;
          out.trackClass = s2.className;
          out.barTransition = getComputedStyle(document.getElementById('scanBar')).transitionDuration;
          return out;
        }""")
        rec("9. 进度条有跑动动画（animation-name != none）",
            anim["stripesAfter"] not in (None, "none") and "running" in anim["trackClass"],
            f"{anim}")

        # ---------- 10. 勾选后显示「将释放 X MB」 ----------
        sel_info = page.evaluate("""() => {
          const cbs = [...document.querySelectorAll('.pcc-row input[type=checkbox]')];
          if (!cbs.length) return {ok:false, reason:'no rows'};
          cbs[0].click();
          const cnt = document.getElementById('selCount').textContent.trim();
          const size = document.getElementById('selSize').textContent.trim();
          const btn = document.getElementById('btnClean');
          return {ok:true, cnt, size, btnDisabled: btn.disabled};
        }""")
        page.wait_for_timeout(500)
        sel_size2 = page.evaluate("() => document.getElementById('selSize').textContent.trim()")
        rec("10. 勾选后显示「将释放 X MB」",
            sel_info.get("ok") and sel_info["cnt"] == "1" and bool(sel_size2)
            and sel_size2 != "0 B" and not sel_info["btnDisabled"],
            f"count={sel_info.get('cnt')} size={sel_info.get('size')}→{sel_size2} "
            f"btnDisabled={sel_info.get('btnDisabled')}")

        # ---------- 12. 二次确认弹窗存在且含「不可撤销」 ----------
        page.evaluate("() => document.getElementById('btnClean').click()")
        page.wait_for_timeout(600)
        modal = page.evaluate("""() => {
          const m = document.getElementById('confirmModal');
          const box = document.getElementById('confirmWarn');
          const ack = document.getElementById('confirmAck');
          const ok = document.getElementById('confirmOk');
          return {
            hidden: m ? m.hidden : null,
            text: m ? m.innerText : '',
            hasIrrevocable: m ? m.innerText.includes('不可撤销') : false,
            ackExists: !!ack, okDisabled: ok ? ok.disabled : null,
            listCount: document.querySelectorAll('#confirmList li').length,
          };
        }""")
        rec("12. 二次确认弹窗存在且文案含「不可撤销」",
            modal["hidden"] is False and modal["hasIrrevocable"]
            and modal["ackExists"] and modal["okDisabled"] is True,
            f"hidden={modal['hidden']} 不可撤销={modal['hasIrrevocable']} "
            f"确认按钮初始禁用={modal['okDisabled']} 清单项={modal['listCount']}")

        # ---------- 11. 不带确认的清理被拒（UI 层不发请求 / 显示错误） ----------
        # 先记下当前 clean 请求数，再点「确认清理」但不勾 ack → UI 不该发请求
        n_before = len(clean_requests)
        page.evaluate("() => document.getElementById('confirmOk').click()")
        page.wait_for_timeout(800)
        n_after = len(clean_requests)
        # 手动发一个不带 confirm 的请求，验证后端 400（服务端兜底）
        resp = page.evaluate("""async () => {
          try {
            const r = await fetch('/api/clean', {
              method: 'POST',
              headers: {'Content-Type':'application/json'},
              body: JSON.stringify({item_ids: ['x']})
            });
            const j = await r.json().catch(()=>({}));
            return {status: r.status, detail: j.detail || ''};
          } catch(e) { return {status: -1, detail: String(e)}; }
        }""")
        backend_ok = (resp["status"] == 400) if not args.dev else True
        rec("11. 不带确认的清理被拒",
            n_after == n_before and backend_ok,
            f"UI 未勾 ack 时 clean 请求数 {n_before}→{n_after}（应为 0 增量）；"
            f"后端无 confirm 返回 {resp['status']} {str(resp['detail'])[:46]}")

        # ★ 勾 ack → 确认按钮才解禁（但我们**不点**，避免真删除）
        page.evaluate("""() => {
          const a = document.getElementById('confirmAck');
          a.checked = true;
          a.dispatchEvent(new Event('change'));
        }""")
        page.wait_for_timeout(300)
        ok_enabled = page.evaluate("() => !document.getElementById('confirmOk').disabled")
        rec("11b. 勾选「不可撤销」后才解禁确认按钮", ok_enabled,
            f"confirmOk disabled = {not ok_enabled}")
        page.evaluate("() => document.getElementById('confirmCancel').click()")

        # ---------- 试算（只试算，不删） ----------
        page.evaluate("() => document.getElementById('btnDryRun').click()")
        page.wait_for_timeout(1400)
        toast_text = page.evaluate("() => document.getElementById('toastWrap').innerText")
        rec("试算可用（不删除任何文件）", "试算" in toast_text, toast_text.strip()[:70])

        # ---------- AI 甄别 ----------
        page.evaluate("() => document.getElementById('btnAdvisor').click()")
        # ★ 后端 AI 要 ~60 秒 → 给 100 秒
        page.wait_for_timeout(100000)
        adv = page.evaluate("""() => {
          const list = document.getElementById('adviceList');
          const items = [...list.querySelectorAll('.pcc-adv')];
          return {
            count: items.length,
            verdicts: items.map(i => {
              const v = i.querySelector('.pcc-verdict');
              return v ? v.textContent.trim() : '';
            }),
            hasAddBtn: items.some(i => {
              const b = i.querySelector('.pcc-adv-action button');
              return b && b.textContent.includes('加入待清理');
            }),
            sub: document.getElementById('advisorSub').textContent.trim(),
            toast: document.getElementById('toastWrap').innerText,
          };
        }""")
        rec("AI 甄别有结论徽标 + 可加入待清理",
            adv["count"] > 0 and any(v for v in adv["verdicts"]) and adv["hasAddBtn"],
            f"{adv['count']} 条: {adv['verdicts'][:5]} | sub={adv['sub'][:50]} | "
            f"toast={adv['toast'][:50]}")

        # ---------- 回收站「读不到」如实显示（★ 不能显示成「空的」） ----------
        trash = page.evaluate("""() => {
          const sec = document.getElementById('sec-trash');
          const bnr = sec ? sec.querySelector('.pcc-banner') : null;
          const empty = sec ? (sec.querySelector('.pcc-empty') || {}) : {};
          return {
            hasSection: !!sec,
            bannerText: bnr ? bnr.innerText.trim() : '',
            emptyText: empty.textContent || '',
            count: sec ? (sec.querySelector('.pcc-sec-count') || {}).textContent : '',
          };
        }""")
        # 后端 trash 读不到时必须显示提示（而不是「回收站是空的」）
        trash_api = page.evaluate("""async () => {
          try {
            const r = await fetch('/api/trash');
            const j = await r.json();
            return {ok:true, unreadable: !!(j.errors && j.errors.length) || !!j.prompt,
                    prompt: j.prompt || '', nerr: (j.errors||[]).length};
          } catch(e) { return {ok:false}; }
        }""")
        if trash_api.get("ok") and trash_api.get("unreadable"):
            rec("回收站读不到 → 如实显示提示（不是显示成空的）",
                bool(trash["bannerText"]) and "空" not in trash["emptyText"].replace("不是空的", ""),
                f"banner='{trash['bannerText'][:70]}' empty='{trash['emptyText'][:30]}'")
        else:
            rec("回收站分区已渲染",
                trash["hasSection"],
                f"banner='{trash['bannerText'][:60]}' count={trash['count']}")

        # ---------- 13. 回归 80/80（脚本自身的断言总数） ----------
        # ---------- 明暗截图 + 像素采样 ----------
        shots = {}
        for theme in ("light", "dark"):
            page.evaluate("""(t) => {
              document.documentElement.setAttribute('data-theme', t);
              document.body.setAttribute('data-theme', t);
              if (window.V5Chart) V5Chart.redrawAll();
            }""", theme)
            page.wait_for_timeout(1400)
            p = shot_dir / f"pccleaner-{theme}.png"
            page.screenshot(path=str(p), full_page=True)
            shots[theme] = str(p)

        # 亮像素占比（用 png_grid 的全图统计）
        sys.path.insert(0, str(ROOT / "hub" / "scripts"))
        try:
            import png_grid  # type: ignore
            bright = {}
            for theme, p in shots.items():
                w, h, px = png_grid.read_png(p)
                lums = []
                step_y = max(1, h // 400)
                step_x = max(1, w // 400)
                for y in range(0, h, step_y):
                    for x in range(0, w, step_x):
                        lums.append(png_grid.lum(px[y][x]))
                n = len(lums)
                if theme == "light":
                    # 亮色主题：亮度 ≥ 160 的像素占比应 > 90%
                    pct = sum(1 for v in lums if v >= 160) / n * 100
                    bright[theme] = {"light_pixels_pct": round(pct, 1),
                                     "median": round(sorted(lums)[n // 2], 1)}
                else:
                    # 暗色主题：亮度 < 90（深色底）的像素占比应 > 90%
                    pct = sum(1 for v in lums if v < 90) / n * 100
                    bright[theme] = {"dark_pixels_pct": round(pct, 1),
                                     "median": round(sorted(lums)[n // 2], 1)}
            rec("2. 像素采样（亮色亮像素>90% / 暗色深色像素>90%）",
                bright["light"]["light_pixels_pct"] > 90
                and bright["dark"]["dark_pixels_pct"] > 90,
                json.dumps(bright, ensure_ascii=False))
        except Exception as exc:  # noqa: BLE001
            rec("2. 像素采样", False, f"采样失败：{exc}")

        # ---------- 15. resize 不破版 ----------
        page.set_viewport_size({"width": 1180, "height": 860})
        page.wait_for_timeout(900)
        page.set_viewport_size({"width": 1512, "height": 945})
        page.wait_for_timeout(900)
        after_resize = page.evaluate("""() => {
          const ids = ['chartDonut','chartFunnel','chartTop','chartProc'];
          return ids.map(id => {
            const inst = V5Chart.get(id);
            if (!inst) return {id, ok:false};
            const dom = inst.getDom();
            const cv = dom.querySelector('canvas');
            return {id, ok: !!(cv && cv.width > 100 && cv.height > 80),
                    w: cv ? cv.width : 0, h: cv ? cv.height : 0};
          });
        }""")
        rec("15. 图表 resize 正常（窗口变化不破版）",
            all(x["ok"] for x in after_resize),
            json.dumps(after_resize))

        # ---------- 无渐变 / 无重投影（自建模块 CSS） ----------
        flat = page.evaluate("""() => {
          const bad = {gradient: [], shadow: []};
          document.querySelectorAll('.pcc-app *, .pcc-confirm-box, .pcc-toast').forEach(e => {
            const s = getComputedStyle(e);
            const cls = (typeof e.className === 'string' ? e.className : '').slice(0,30);
            if (s.backgroundImage && s.backgroundImage.includes('gradient')) {
              bad.gradient.push({cls, bi: s.backgroundImage.slice(0,60)});
            }
            const sh = s.boxShadow;
            if (sh && sh !== 'none') {
              const m = sh.match(/(\\d+)px\\s+(\\d+)px\\s+(\\d+)px/);
              if (m && (+m[1] > 8 || +m[2] > 8 || +m[3] > 18)) bad.shadow.push({cls, sh: sh.slice(0,60)});
            }
          });
          return bad;
        }""")
        rec("无渐变 / 无重投影（自建 UI）",
            len(flat["gradient"]) == 0 and len(flat["shadow"]) == 0,
            f"gradient={flat['gradient'][:3]} shadow={flat['shadow'][:3]}")

        ctx.close()
        browser.close()

    # ---------- 汇总 ----------
    passed = sum(1 for _, ok, _ in results if ok)
    total = len(results)
    print()
    print("=" * 62)
    print(f"  验收结果：{passed}/{total} 通过")
    if passed < total:
        print("  未通过：")
        for n, ok, d in results:
            if not ok:
                print(f"    - {n}: {d}")
    print("=" * 62)
    return 0 if passed == total else 1


if __name__ == "__main__":
    sys.exit(main())
