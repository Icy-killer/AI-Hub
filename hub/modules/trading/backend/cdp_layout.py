#!/usr/bin/env python3
"""
CDP 排版专项检查（v2.7 设计系统守护）
验证：设计系统加载 / 重复 id / 死链接 / 卡片样式一致 / 字号统一 / 切页归零 / 元素重叠
"""
import asyncio, json, subprocess, sys, time, urllib.request
import websockets
from cdp_base import launch_chrome, kill_chrome, chrome_process_count, _cleanup_all

CHROME = "/Users/jiahu/Library/Caches/ms-playwright/chromium-1248/chrome-mac-arm64/Google Chrome for Testing.app/Contents/MacOS/Google Chrome for Testing"
import os
PAGE = os.environ.get("TQ_PAGE", "file:///Users/jiahu/WorkBuddy/股票/AI-Trader/frontend/src/index.html")
PORT = 9351

TABS = ["cockpit", "watchlist", "analysis", "deep", "trade", "replay", "docs"]
LOGS = []


class CDP:
    def __init__(self, ws):
        self.ws = ws
        self.id = 0

    async def send(self, method, **params):
        self.id += 1
        mid = self.id
        await self.ws.send(json.dumps({"id": mid, "method": method, "params": params}))
        while True:
            raw = await asyncio.wait_for(self.ws.recv(), timeout=120)
            msg = json.loads(raw)
            if msg.get("id") == mid:
                if "error" in msg:
                    raise RuntimeError(f"{method}: {msg['error']}")
                return msg.get("result", {})

    async def eval(self, expr, await_promise=False):
        r = await self.send("Runtime.evaluate", expression=expr,
                            returnByValue=True, awaitPromise=await_promise)
        if r.get("exceptionDetails"):
            return {"__error": str(r["exceptionDetails"])[:400]}
        return r.get("result", {}).get("value")


async def main():
    launch_chrome(PORT, f"/tmp/tq_layout_{int(time.time())}", window="1600,1000")

    ws_url = None
    for _ in range(60):
        try:
            with urllib.request.urlopen(f"http://127.0.0.1:{PORT}/json/list", timeout=2) as r:
                tabs = [t for t in json.load(r) if t.get("type") == "page"]
                if tabs:
                    ws_url = tabs[0]["webSocketDebuggerUrl"]
                    break
        except Exception:
            pass
        await asyncio.sleep(0.5)
    if not ws_url:
        print("❌ Chrome 未启动")
        return

    results = []

    def check(name, ok, detail=""):
        results.append((name, ok, detail))
        print(f"  {'✅' if ok else '❌'} {name} {detail}")

    async with websockets.connect(ws_url, max_size=40 * 1024 * 1024) as ws:
        cdp = CDP(ws)
        await cdp.send("Page.enable")
        await cdp.send("Network.enable")
        # ★ file:// 下 Chromium 会缓存旧版前端，导致改了代码不生效 → 必须禁用缓存
        await cdp.send("Network.setCacheDisabled", cacheDisabled=True)
        await cdp.send("Runtime.enable")
        await cdp.send("Log.enable")

        async def collect():
            try:
                while True:
                    raw = await ws.recv()
                    m = json.loads(raw)
                    if m.get("method") == "Runtime.consoleAPICalled":
                        args = [str(a.get("value", a.get("description", ""))) for a in m["params"].get("args", [])]
                        LOGS.append(("console." + m["params"].get("type", ""), " ".join(args)))
                    elif m.get("method") == "Runtime.exceptionThrown":
                        d = m["params"].get("exceptionDetails", {})
                        LOGS.append(("exception", str(d.get("text", "")) + " " +
                                     str((d.get("exception") or {}).get("description", ""))[:300]))
            except Exception:
                pass
        asyncio.create_task(collect())

        await cdp.send("Emulation.setDeviceMetricsOverride",
                       width=1600, height=1000, deviceScaleFactor=1, mobile=False)
        await cdp.send("Page.navigate", url=PAGE)
        await asyncio.sleep(6)

        print("\n【1】设计系统加载")
        r = await cdp.eval("""
        (() => {
          const sheet = [...document.styleSheets].find(s => (s.href||'').includes('tq-style'));
          if (!sheet) return { loaded: false };
          let rules = 0;
          try { rules = sheet.cssRules.length; } catch(e) {}
          const cs = getComputedStyle(document.documentElement);
          return {
            loaded: true, rules,
            hasToken: !!cs.getPropertyValue('--sp-4').trim(),
            bg: cs.getPropertyValue('--bg').trim(),
            fs: cs.getPropertyValue('--fs-13').trim(),
          };
        })()
        """)
        check("外链设计系统已加载", r.get("loaded") is True and r.get("hasToken") is True,
              f"{r.get('rules')} 条规则 · bg={r.get('bg')} · fs-13={r.get('fs')}")

        print("\n【2】结构健康度")
        r = await cdp.eval("""
        (() => {
          // 重复 id
          const ids = {};
          document.querySelectorAll('[id]').forEach(e => { ids[e.id] = (ids[e.id]||0)+1; });
          const dupIds = Object.entries(ids).filter(([,n]) => n > 1).map(([k,n]) => k+'×'+n);
          // 死链接：onclick 引用不存在的全局函数
          const dead = [];
          document.querySelectorAll('[onclick]').forEach(e => {
            const m = (e.getAttribute('onclick')||'').match(/([A-Za-z_$][\\w$]*)\\s*\\(/g);
            if (!m) return;
            m.forEach(fn => {
              const name = fn.replace('(','').trim();
              if (['if','for','while','switch','catch','function','return'].includes(name)) return;
              if (typeof window[name] !== 'function') dead.push(name + '@' + (e.id||e.className||e.tagName));
            });
          });
          // 内联 style 中的裸像素字号（应被 token 取代）
          let rawFont = 0, rawMargin = 0;
          const samples = [];
          document.querySelectorAll('[style]').forEach(e => {
            if (e.closest('.chart') || e.closest('[id^=c]') && e.tagName === 'CANVAS') return;  // 排除 ECharts 生成
            const st = e.getAttribute('style')||'';
            if (/font-size:\\s*[\\d.]+px/.test(st)) { rawFont++; if (samples.length<4) samples.push(st.slice(0,90)); }
            if (/margin[a-z-]*:\\s*[\\d.]+px/.test(st)) rawMargin++;
          });
          return { dupIds, dead: [...new Set(dead)], rawFont, rawMargin, samples,
                   totalIds: Object.keys(ids).length };
        })()
        """)
        check("无重复 id", len(r.get("dupIds") or []) == 0, str(r.get("dupIds"))[:120])
        check("无死按钮（onclick 函数都存在）", len(r.get("dead") or []) == 0, str(r.get("dead"))[:160])
        check("内联样式已收敛到 token", (r.get("rawFont") or 0) == 0,
              f"裸字号 {r.get('rawFont')} 处 {str(r.get('samples'))[:120]} · 裸 margin {r.get('rawMargin')} 处")

        print("\n【3】卡片与控件样式一致性")
        r = await cdp.eval("""
        (() => {
          const radii = new Set(), pads = new Set(), btns = new Set(), inputs = new Set();
          document.querySelectorAll('.card').forEach(c => {
            radii.add(getComputedStyle(c).borderRadius);
            const b = c.querySelector('.card-b');
            if (b) pads.add(getComputedStyle(b).padding);
          });
          document.querySelectorAll('.btn').forEach(b => btns.add(getComputedStyle(b).height));
          document.querySelectorAll('.inp:not([type=hidden])').forEach(i => inputs.add(getComputedStyle(i).height));
          return { radii:[...radii], pads:[...pads], btns:[...btns], inputs:[...inputs] };
        })()
        """)
        check("卡片圆角统一", len(r.get("radii") or []) <= 2, str(r.get("radii")))
        check("卡片内边距统一", len(r.get("pads") or []) <= 2, str(r.get("pads")))
        check("按钮高度统一", len(r.get("btns") or []) <= 3, str(r.get("btns")))
        check("输入框高度统一", len(r.get("inputs") or []) <= 3, str(r.get("inputs")))

        print("\n【4】切页行为")
        r = await cdp.eval("""
        (async () => {
          try {
            window.scrollTo(0, 400);
            await new Promise(r => setTimeout(r, 150));
            const before = window.scrollY;
            go('watchlist');
            await new Promise(r => setTimeout(r, 250));
            return { before, after: window.scrollY, maxScroll: document.body.scrollHeight - window.innerHeight };
          } catch(e) { return { error: String(e) }; }
        })()
        """, await_promise=True)
        check("切换 Tab 后滚动归零", r.get("after") == 0,
              f"{r.get('before')} → {r.get('after')} (可滚动 {r.get('maxScroll')}px) {r.get('error') or r.get('__error') or ''}")

        print("\n【5】元素重叠与溢出（各页扫描）")
        for tab in TABS:
            r = await cdp.eval(f"""
            (async () => {{
              go('{tab}');
              await new Promise(r => setTimeout(r, 900));
              const view = document.getElementById('v-{tab}');
              const vw = document.documentElement.clientWidth;
              let overflow = 0, overlap = 0;
              // 横向溢出
              view.querySelectorAll('.card, .kpi, .stat-strip, .step').forEach(el => {{
                const r = el.getBoundingClientRect();
                if (r.right > vw + 1) overflow++;
              }});
              // 卡片互相重叠（同级）
              const cards = [...view.querySelectorAll(':scope > .card, :scope > .grid > .card')];
              for (let i = 0; i < cards.length; i++) for (let j = i+1; j < cards.length; j++) {{
                const a = cards[i].getBoundingClientRect(), b = cards[j].getBoundingClientRect();
                if (a.left < b.right && b.left < a.right && a.top < b.bottom && b.top < a.bottom) overlap++;
              }}
              return {{ overflow, overlap, cards: cards.length }};
            }})()
            """, await_promise=True)
            check(f"{tab} 页无溢出无重叠",
                  (r.get("overflow") or 0) == 0 and (r.get("overlap") or 0) == 0,
                  f"{r.get('cards')} 卡 · 溢出 {r.get('overflow')} · 重叠 {r.get('overlap')}")

        print("\n【5.5】表格列宽完整性 + 文字裁切（v3.6.7 新增）")
        r = await cdp.eval("""
        (async () => {
          const out = { zeroCols: [], clippedChips: [], mismatchCols: [] };
          const views = ['cockpit','watchlist','analysis','deep','trade','replay','docs'];
          for (const v of views) {
            const view = document.getElementById('v-' + v);
            if (!view) continue;
            // ① 表头列宽塌成 0（★ v3.6.7 真实踩过：15 列表头只定义了 12 个宽度
            //    → 第 13/14/15 列 width=0 → 内容被完全挤没）
            view.querySelectorAll('table').forEach((tbl, ti) => {
              const ths = [...tbl.querySelectorAll('thead th')];
              const zero = ths.map((th, i) => ({ i, t: th.textContent.trim().slice(0,10),
                                                 w: Math.round(th.getBoundingClientRect().width) }))
                              .filter(x => x.w === 0);
              if (zero.length) out.zeroCols.push(v + ' 表' + ti + ' → ' +
                zero.map(x => x.i + 1 + ':' + x.t).join(','));
              // ② 表头列数 vs 第一行 td 数
              const row = tbl.querySelector('tbody tr');
              if (row) {
                const tds = row.querySelectorAll('td').length;
                if (tds === 1 && row.querySelector('td[colspan]')) continue;  // 空态行
                if (tds !== ths.length)
                  out.mismatchCols.push(v + ' 表' + ti + ' → 表头' + ths.length + ' vs 行' + tds);
              }
            });
            // ③ chip 容器裁切（★ v3.6.7 真实踩过：行业 chip 容器 max-height 64px
            //    但内容 101px → 最后一行被硬切一半）
            view.querySelectorAll('.wl-chips-scroll, .chip-scroll, [class*="-scroll"]').forEach(c => {
              if (c.scrollHeight > c.clientHeight + 4) {
                // 正常滚动容器不算错，但如果是 chip 容器且没有滚动条提示 → 记一条
                const style = getComputedStyle(c);
                if (style.overflowY === 'hidden')
                  out.clippedChips.push(v + ' → ' + (c.className||'') + ' 内容' +
                    c.scrollHeight + 'px > 容器' + c.clientHeight + 'px (overflow:hidden 硬切)');
              }
            });
          }
          return out;
        })()
        """, await_promise=True)
        check("表格无 0 宽列（内容不被挤没）", len(r.get("zeroCols") or []) == 0,
              "; ".join(r.get("zeroCols") or [])[:180])
        check("表头列数 = 数据行 td 数", len(r.get("mismatchCols") or []) == 0,
              "; ".join(r.get("mismatchCols") or [])[:180])
        check("无 overflow:hidden 硬切内容", len(r.get("clippedChips") or []) == 0,
              "; ".join(r.get("clippedChips") or [])[:180])

        print("\n【6】控制台错误")
        errs = [l for l in LOGS if l[0] in ("exception", "console.error")]
        check("控制台 0 错误", len(errs) == 0, f"{len(errs)} 条" + (f" :: {errs[:2]}" if errs else ""))

    subprocess.run(["pkill", "-f", f"remote-debugging-port={PORT}"])

    print("\n" + "=" * 60)
    passed = sum(1 for _, ok, _ in results if ok)
    print(f"排版检查：{passed}/{len(results)} 通过")
    for n, ok, d in results:
        if not ok:
            print(f"  ❌ {n} — {d}")
    sys.exit(0 if passed == len(results) else 1)


if __name__ == "__main__":
    asyncio.run(main())

# ★ v3.6.0 显式清理 Chrome 进程组（atexit 再兜底一次）
#   之前的脚本只 pkill 主进程 → Chrome 子进程变孤儿 → 一次会话泄漏 100+ 进程 / 10GB
from cdp_base import _cleanup_all as _tq_cleanup  # noqa: E402
_tq_cleanup()
