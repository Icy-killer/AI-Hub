#!/usr/bin/env python3
"""
CDP 浏览器验证脚本（v2.5）
验证：零等待搜索 / 港股录入 / 分析室与深度研判选自选股
"""
import asyncio, json, subprocess, sys, time, urllib.request
import websockets
from cdp_base import launch_chrome, kill_chrome, chrome_process_count, _cleanup_all

CHROME = "/Users/jiahu/Library/Caches/ms-playwright/chromium-1248/chrome-mac-arm64/Google Chrome for Testing.app/Contents/MacOS/Google Chrome for Testing"
PAGE = "file:///Users/jiahu/WorkBuddy/股票/AI-Trader/frontend/src/index.html"
PORT = 9333


class CDP:
    def __init__(self, ws):
        self.ws = ws
        self.id = 0

    async def send(self, method, **params):
        self.id += 1
        mid = self.id
        await self.ws.send(json.dumps({"id": mid, "method": method, "params": params}))
        while True:
            raw = await asyncio.wait_for(self.ws.recv(), timeout=240)
            msg = json.loads(raw)
            if msg.get("id") == mid:
                if "error" in msg:
                    raise RuntimeError(f"{method}: {msg['error']}")
                return msg.get("result", {})
            # 事件忽略

    async def eval(self, expr, await_promise=False):
        r = await self.send("Runtime.evaluate", expression=expr,
                            returnByValue=True, awaitPromise=await_promise)
        if r.get("exceptionDetails"):
            return {"__error": str(r["exceptionDetails"])[:400]}
        return r.get("result", {}).get("value")


async def main():
    launch_chrome(PORT, f"/tmp/tq_cdp_{int(time.time())}", window="1600,1000")

    # 等 devtools 起来
    ws_url = None
    for _ in range(60):
        try:
            with urllib.request.urlopen(f"http://127.0.0.1:{PORT}/json/list", timeout=2) as r:
                tabs = json.load(r)
                pages = [t for t in tabs if t.get("type") == "page"]
                if pages:
                    ws_url = pages[0]["webSocketDebuggerUrl"]
                    break
        except Exception:
            pass
        await asyncio.sleep(0.5)
    if not ws_url:
        print("❌ Chromium 未启动")
        return

    async with websockets.connect(ws_url, max_size=40_000_000) as ws:
        cdp = CDP(ws)
        await cdp.send("Page.enable")
        await cdp.send("Network.enable")
        # ★ file:// 下 Chromium 会缓存旧版前端，导致改了代码不生效 → 必须禁用缓存
        await cdp.send("Network.setCacheDisabled", cacheDisabled=True)
        await cdp.send("Runtime.enable")
        await cdp.send("Log.enable")

        logs = []
        async def collect():
            try:
                while True:
                    raw = await ws.recv()
                    m = json.loads(raw)
                    if m.get("method") == "Runtime.consoleAPICalled":
                        args = [str(a.get("value", a.get("description", ""))) for a in m["params"].get("args", [])]
                        logs.append(("console." + m["params"].get("type", ""), " ".join(args)))
                    elif m.get("method") == "Runtime.exceptionThrown":
                        d = m["params"].get("exceptionDetails", {})
                        logs.append(("exception", str(d.get("text", "")) + " " +
                                     str((d.get("exception") or {}).get("description", ""))[:300]))
            except Exception:
                pass
        asyncio.create_task(collect())

        print("→ 打开页面", PAGE)
        await cdp.send("Page.navigate", url=PAGE)
        await asyncio.sleep(7)
        # ★ 页面必须在前台：headless 下失焦页面 setTimeout 会被节流（1 次/秒 → 用例超时）
        try:
            await cdp.send("Page.bringToFront")
        except Exception:
            pass
        # ★ 全局关闭「进入深度研判自动运行」：自动研判会发起 LLM 云端请求，
        #   云端排队/不可用时会把页面拖住，导致后续用例全部超时（与被测功能无关）
        await cdp.eval("window.__skipAutoDeep = true")

        results = []

        def check(name, ok, detail=""):
            results.append((name, ok, detail))
            print(f"  {'✅' if ok else '❌'} {name} {detail}")

        print("\n【1】符号索引加载（零等待前提）")
        r = await cdp.eval("TQ.localSearch('600519',3).length")
        check("本地索引可用", isinstance(r, int) and r > 0, f"600519 命中 {r} 条")

        # ---- 测试1：输入即出结果，不等网络 ----
        print("\n【2】自选股录入零等待")
        await cdp.eval("go('watchlist')")
        await asyncio.sleep(1.5)

        # 1a) 唯一匹配（00700 港股）→ 自动选中 + 预览卡
        r = await cdp.eval("""
          (async () => {
            const inp = document.getElementById('wCode');
            // ★ 「零等待」的本质 = 本地符号表匹配耗时（不含行情网络往返）
            const tLocal0 = performance.now();
            const localLen = TQ.localSearch('00700', 12).length;
            const localMs = performance.now() - tLocal0;
            inp.value = '00700';
            onSearchInput('00700');
            // 端到端：输入 → 本地匹配完成并自动选中
            // ★ 条件必须「一定会成立」：唯一匹配时联想框会被 pickStock 清空，
            //   若用 .search-item 计数则会等满节流的 60 次定时器（headless 失焦时 1 次/秒）
            for (let i = 0; i < 60; i++) {
              await new Promise(r => setTimeout(r, 25));
              if (typeof selectedStock !== 'undefined' &&
                  selectedStock && selectedStock.code === '00700.HK') break;
            }
            const t1 = performance.now();
            return {
              ms: Math.round(localMs),
              e2e: Math.round(t1 - tLocal0),
              localLen,
              name: document.getElementById('wPvName').textContent,
              code: document.getElementById('wPvCode').textContent,
              price: document.getElementById('wPvPrice').textContent,
              btnEnabled: !document.getElementById('wAddBtn').disabled,
            };
          })()
        """, await_promise=True)
        check("输入 00700 本地零等待匹配（<50ms）",
              "腾讯" in (r.get("name") or "") and (r.get("ms") or 9999) < 50,
              f"本地匹配 {r.get('ms')}ms / 端到端 {r.get('e2e')}ms / 命中 {r.get('localLen')} / {r.get('name')} {r.get('code')}")

        # 1b) 拼音首字母 gzmt → 贵州茅台（唯一匹配）
        r = await cdp.eval("""
          (async () => {
            document.getElementById('wCode').value = 'gzmt';
            onSearchInput('gzmt');
            for (let i = 0; i < 40; i++) {
              await new Promise(r => setTimeout(r, 25));
              if (document.getElementById('wPvName').textContent.includes('茅台')) break;
            }
            return { name: document.getElementById('wPvName').textContent,
                     code: document.getElementById('wPvCode').textContent };
          })()
        """, await_promise=True)
        check("拼音首字母 gzmt → 贵州茅台", "茅台" in (r.get("name") or ""),
              f"{r.get('name')} {r.get('code')}")

        # 1c) 港股拼音 txkg → 联想列表出现腾讯控股（多匹配不自动选中）
        r = await cdp.eval("""
          (async () => {
            document.getElementById('wCode').value = 'txkg';
            onSearchInput('txkg');
            await new Promise(r => setTimeout(r, 350));
            const items = document.querySelectorAll('#searchBox .search-item');
            const names = [...items].map(x => x.textContent.replace(/\\s+/g,' ').trim());
            return { count: items.length,
                     hasTX: names.some(n => n.includes('腾讯')),
                     sample: names.slice(0,3) };
          })()
        """, await_promise=True)
        check("港股拼音 txkg → 联想出腾讯控股", r.get("hasTX") is True,
              f"{r.get('count')} 条 / {r.get('sample')}")

        # 1c-2) 港股中文名「美团」
        r = await cdp.eval("""
          (async () => {
            document.getElementById('wCode').value = '美团';
            onSearchInput('美团');
            await new Promise(r => setTimeout(r, 300));
            const items = document.querySelectorAll('#searchBox .search-item');
            const names = [...items].map(x => x.textContent);
            return { count: items.length,
                     hasMeituan: names.some(n => n.includes('美团')),
                     sample: names.slice(0,2).map(n=>n.replace(/\\s+/g,' ').trim()) };
          })()
        """, await_promise=True)
        check("港股中文名「美团」可搜到", r.get("hasMeituan") is True,
              f"{r.get('count')} 条 / {r.get('sample')}")

        # ---- 测试2：港股自动选中 + 预览 ----
        r = await cdp.eval("""
          (async () => {
            const inp = document.getElementById('wCode');
            inp.value = '00700'; onSearchInput('00700');
            for (let i = 0; i < 60; i++) {
              await new Promise(r => setTimeout(r, 25));
              const p = document.getElementById('wPvPrice').textContent;
              if (selectedStock && p !== '—' && p !== '载入中…') break;
            }
            return {
              selected: selectedStock ? selectedStock.code : null,
              name: document.getElementById('wPvName').textContent,
              price: document.getElementById('wPvPrice').textContent,
              chg: document.getElementById('wPvChg').textContent,
              btnEnabled: !document.getElementById('wAddBtn').disabled,
            };
          })()
        """, await_promise=True)
        check("港股自动选中并显示行情预览",
              r.get("selected") == "00700.HK" and r.get("btnEnabled") is True
              and r.get("price") not in ("—", "载入中…", ""),
              f"{r.get('selected')} {r.get('name')} 现价 {r.get('price')} {r.get('chg')}")

        # ---- 测试5：添加港股到自选股 ----
        r = await cdp.eval("""
          (async () => {
            const before = (await api('/api/v1/watchlist?with_quote=true')).data.total;
            document.getElementById('wCode').value = '03690';
            onSearchInput('03690');
            await new Promise(r => setTimeout(r, 800));
            await addWatch();
            await new Promise(r => setTimeout(r, 1200));
            const after = (await api('/api/v1/watchlist?with_quote=true')).data;
            const me = after.items.find(x => x.stock_code === '03690.HK');
            return { before, after: after.total, added: !!me, price: me ? me.current_price : null };
          })()
        """, await_promise=True)
        check("港股 03690 录入自选股", r.get("added") is True,
              f"{r.get('before')} → {r.get('after')} 只，现价 {r.get('price')}")

        # ---- 测试6：分析室改为选自选股 ----
        print("\n【3】分析室 / 深度研判 选自选股")
        await cdp.eval("go('analysis')")
        await asyncio.sleep(2.5)
        r = await cdp.eval("""
          (() => {
            const p = document.getElementById('anCodePicker');
            const opts = [...p.options].map(o => o.value);
            return {
              optCount: opts.length,
              hasPlaceholder: opts.includes(''),
              hasManual: opts.includes('__manual__'),
              hasHK: opts.some(v => v.endsWith('.HK')),
              selected: p.dataset.code,
              anCode: document.getElementById('anCode').value,
              notMoutai: document.getElementById('anCode').value !== '600519.SH',
              isValid: !!document.getElementById('anCode').value &&
                       [...p.options].some(o => o.value === document.getElementById('anCode').value),
            };
          })()
        """)
        check("分析室有自选股下拉", r.get("optCount", 0) > 3 and r.get("hasPlaceholder"),
              f"{r.get('optCount')} 个选项，含港股 {r.get('hasHK')}")
        check("分析室默认选中真实自选股", r.get("isValid") is True,
              f"当前 {r.get('anCode')}")

        # ---- 测试7：深度研判选自选股 ----
        await cdp.eval("go('deep')")
        await asyncio.sleep(3.0)
        r = await cdp.eval("""
          (() => {
            const p = document.getElementById('dcodePicker');
            const opts = [...p.options].map(o => o.value);
            return {
              optCount: opts.length,
              hasPlaceholder: opts.includes(''),
              hasManual: opts.includes('__manual__'),
              hasHK: opts.some(v => v.endsWith('.HK')),
              selected: p.dataset.code,
              dcode: document.getElementById('dcode').value,
              notMoutai: document.getElementById('dcode').value !== '600519.SH',
              isValid: !!document.getElementById('dcode').value &&
                       [...p.options].some(o => o.value === document.getElementById('dcode').value),
            };
          })()
        """)
        check("深度研判有自选股下拉", r.get("optCount", 0) > 3 and r.get("hasPlaceholder"),
              f"{r.get('optCount')} 个选项，含港股 {r.get('hasHK')}")
        check("深度研判默认选中真实自选股", r.get("isValid") is True,
              f"当前 {r.get('dcode')}")

        # ---- 测试8：切换到港股并跑技术面 ----
        r = await cdp.eval("""
          (async () => {
            const p = document.getElementById('dcodePicker');
            p.value = '00700.HK';
            onPickerChange('dcodePicker','dManualWrap','dManual','dcode');
            const c = getPickerCode('dcodePicker','dManual');
            return { code: c, dcode: document.getElementById('dcode').value };
          })()
        """, await_promise=True)
        check("深度研判可切到港股 00700.HK", r.get("code") == "00700.HK", f"→ {r.get('code')}")

        # ---- 测试9：临时标的模式 ----
        r = await cdp.eval("""
          (() => {
            const p = document.getElementById('dcodePicker');
            p.value = '__manual__';
            onPickerChange('dcodePicker','dManualWrap','dManual','dcode');
            const wrapVisible = document.getElementById('dManualWrap').style.display !== 'none';
            document.getElementById('dManual').value = '03690.HK';
            onManualInput('dManual','dcode');
            return { wrapVisible, code: getPickerCode('dcodePicker','dManual'),
                     dcode: document.getElementById('dcode').value };
          })()
        """)
        check("临时标的模式可手动输入", r.get("wrapVisible") is True and r.get("code") == "03690.HK",
              f"→ {r.get('code')}")

        # ---- 测试10：控制台错误 ----
        errs = [l for l in logs if l[0] in ("exception", "console.error")]
        check("控制台无 JS 错误", len(errs) == 0, f"{len(errs)} 条" + (f" :: {errs[:2]}" if errs else ""))

        # ---- 测试11：自选股表格港股标识 + 研判按钮 ----
        print("\n【4】自选股表格港股标识与研判入口")
        await cdp.eval("go('watchlist')")
        await asyncio.sleep(2.0)
        r = await cdp.eval("""
          (() => {
            const rows = [...document.querySelectorAll('#wBody tr')];
            const hkRow = rows.find(tr => tr.textContent.includes('.HK'));
            return {
              hasHKRow: !!hkRow,
              hkBadge: hkRow ? (hkRow.querySelector('.bdg.h') ? hkRow.querySelector('.bdg.h').textContent : null) : null,
              hasAnalyzeBtn: hkRow ? [...hkRow.querySelectorAll('button')].some(b => b.textContent.includes('研判')) : false,
              totalRows: rows.length,
            };
          })()
        """)
        check("自选股表格有港股行 + 港股徽标", r.get("hasHKRow") is True and r.get("hkBadge") == "港",
              f"{r.get('totalRows')} 行 / 徽标={r.get('hkBadge')}")
        check("港股行有「研判」快捷按钮", r.get("hasAnalyzeBtn") is True, "")

        # ---- 测试12：港股深度研判（API 层面验证 + 前端渲染） ----
        print("\n【5】港股深度研判")
        # ① 后端 API 直接验证：港股四维必须是真实分数（不是中性 5.0）
        #    ★ 从 Python 侧调（file:// 页面 fetch 跨域 POST 会被 CORS 拦）
        try:
            import urllib.request as _urlreq
            _req = _urlreq.Request(
                "http://127.0.0.1:8000/api/v1/analysis/deep/00700.HK?engine=cloud",
                data=b"", method="POST")
            with _urlreq.urlopen(_req, timeout=200) as _resp:
                _j = json.loads(_resp.read())
            _d = _j.get("data") or {}
            _ds = _d.get("dimension_scores") or {}
            _f = _d.get("fundamentals") or {}
            check("港股研判四维为真实分数（非中性 5.0）",
                  _ds.get("valuation", 0) > 5.5 and _ds.get("fundamental", 0) > 5.5
                  and _ds.get("moat", 0) > 5.5,
                  f"估值 {_ds.get('valuation')} / 基本面 {_ds.get('fundamental')} / "
                  f"健康 {_ds.get('quality')} / 护城河 {_ds.get('moat')} · "
                  f"ROE {(_f.get('profitability') or {}).get('roe')} "
                  f"PE {(_f.get('valuation') or {}).get('pe_ttm')}")
            check("港股研判接入真实财报三表", _f.get("report_period") is not None,
                  f"报告期 {_f.get('report_period_label')} · "
                  f"标的 {_d.get('stock_code')} {_d.get('stock_name')}")
        except Exception as _e:
            check("港股研判 API 调用", False, str(_e)[:70])

        # ② 前端渲染检查（不重复调 LLM，用已有结果）
        r = await cdp.eval("""
          (async () => {
            window.__skipAutoDeep = true;
            go('deep');
            await new Promise(r => setTimeout(r, 1200));
            return {
              hasDims: !!document.getElementById('ddims'),
              hasFundCard: !!document.getElementById('dfundCard'),
              dims: document.querySelectorAll('#ddims .dim').length,
            };
          })()
        """, await_promise=True)
        check("深度研判页结构完整（九维卡片位 + 财报区块占位）",
              r.get("hasDims") is True and r.get("hasFundCard") is True,
              f"九维容器 {r.get('hasDims')} · 财报卡片 {r.get('hasFundCard')}")

        # ---- 测试13：v2.6 新功能：行业打标 / 交易台 / 情景概率 ----
        print("\n【6】v2.6 新功能")
        # 13a) 自选股行业自动打标
        await cdp.eval("go('watchlist')")
        await asyncio.sleep(2.0)
        r = await cdp.eval("""
          (() => {
            const rows = [...document.querySelectorAll('#wBody tr')];
            const withInd = rows.filter(tr => tr.querySelector('.bdg.n') &&
              tr.querySelector('.bdg.n').textContent !== '未分类');
            const hkInd = rows.filter(tr => tr.textContent.includes('.HK') &&
              tr.querySelector('.bdg.h') && tr.querySelector('.bdg.h').textContent === '港');
            return {
              total: rows.length,
              withIndustry: withInd.length,
              hkWithBadge: hkInd.length,
              hasFillBtn: !!document.getElementById('wFillIndBtn'),
            };
          })()
        """)
        check("自选股行业自动打标", (r.get("withIndustry") or 0) >= 5,
              f"{r.get('withIndustry')}/{r.get('total')} 只有行业标签")
        check("港股徽标生效", (r.get("hkWithBadge") or 0) >= 1, f"{r.get('hkWithBadge')} 只港股")

        # 13b) 交易台：合并后有持仓 + 委托 + 录入
        await cdp.eval("go('trade')")
        await asyncio.sleep(2.5)
        # 先下一笔 A 股委托（保证表格里有行，能验证删除按钮）
        r = await cdp.eval("""
          (async () => {
            document.getElementById('tCode').value = '600519';
            document.getElementById('tPrice').value = '1471';
            document.getElementById('tQty').value = '100';
            await createOrder();
            await new Promise(r => setTimeout(r, 1500));
            const btns = [...document.querySelectorAll('#ordBody button')].map(b => b.textContent);
            return {
              hasPicker: !!document.getElementById('tCodePicker'),
              hasPositions: !!document.getElementById('recBody'),
              hasOrders: !!document.getElementById('ordBody'),
              hasDeleteBtn: btns.some(t => t.includes('删除')),
              hasClear: !!document.getElementById('ordClearBtn'),
              hasQuoteHint: !!document.getElementById('tQuoteHint'),
              tabs: [...document.querySelectorAll('.tab[data-v]')].map(t => t.dataset.v),
              ordRows: document.querySelectorAll('#ordBody tr').length,
              recRows: document.querySelectorAll('#recBody tr').length,
              btnTexts: btns,
            };
          })()
        """, await_promise=True)
        check("交易台已合并（持仓+委托+录入同页）",
              r.get("hasPicker") and r.get("hasPositions") and r.get("hasOrders") and r.get("hasQuoteHint"),
              f"委托行 {r.get('ordRows')} / 持仓行 {r.get('recRows')}")
        check("委托有删除按钮 + 清空历史", r.get("hasDeleteBtn") and r.get("hasClear"),
              str(r.get("btnTexts")))
        check("Tab 数量为 6（交易记录已合并）", len(r.get("tabs") or []) == 6,
              str(r.get("tabs")))

        # 13b-2) 删除刚才那笔委托
        r = await cdp.eval("""
          (async () => {
            const btn = [...document.querySelectorAll('#ordBody button')].find(b => b.textContent.includes('删除'));
            if (!btn) return { skipped: true };
            const before = document.querySelectorAll('#ordBody tr').length;
            window.confirm = () => true;   // 绕过确认弹窗
            btn.click();
            // 等后端删除 + 表格重渲染
            let after = before;
            for (let i = 0; i < 30; i++) {
              await new Promise(r => setTimeout(r, 300));
              after = document.querySelectorAll('#ordBody tr').length;
              const txt = document.getElementById('ordBody').textContent;
              if (txt.includes('暂无委托')) { after = 0; break; }
            }
            // 后端确认真实状态
            const j = await api('/api/v1/trade/orders');
            const list = (j.data || {}).orders || [];
            return { before, after, deleted: after < before, backendCount: list.length };
          })()
        """, await_promise=True)
        check("委托删除生效（前后端一致减少）",
              r.get("deleted") is True and (r.get("backendCount") or 0) < (r.get("before") or 0),
              f"前端 {r.get('before')} → {r.get('after')} 行 / 后端剩 {r.get('backendCount')} 条")

        # 13c) 港股下单（碎股）
        r = await cdp.eval("""
          (async () => {
            const code = document.getElementById('tCode');
            code.value = '00700';
            await onTradeCodeInput();
            const qty = document.getElementById('tQty');
            const lotHint = document.getElementById('tLotHint').textContent;
            const qh = document.getElementById('tQuoteHint').textContent;
            return { qtyStep: qty.step, qtyMin: qty.min, lotHint, quoteHint: qh.slice(0, 60) };
          })()
        """, await_promise=True)
        check("港股输入自动切换为碎股模式",
              r.get("qtyStep") == "1" and "港股" in (r.get("lotHint") or ""),
              f"step={r.get('qtyStep')} · {r.get('lotHint')}")
        check("港股现价自动带出", "现价" in (r.get("quoteHint") or ""), r.get("quoteHint"))

        # 13d) 分析室 = 纯图表工作台（走 technical 端点，不调 LLM）
        await cdp.eval("go('analysis')")
        await asyncio.sleep(2.0)
        r = await cdp.eval("""
          (async () => {
            const t0 = performance.now();
            document.getElementById('anBtn').click();
            for (let i = 0; i < 60; i++) {
              await new Promise(r => setTimeout(r, 250));
              if (document.getElementById('anStatus').textContent.includes('✅')) break;
            }
            const ms = Math.round(performance.now() - t0);
            const klines = document.querySelectorAll('#cKline canvas').length;
            const radar = document.querySelectorAll('#cRadar canvas').length;
            const inds = document.querySelectorAll('#anInds .ind').length;
            return { ms, klines, radar, inds,
              extraCards: document.querySelectorAll('#anAnalysisExtra .card').length,
              extraText: (document.getElementById('anAnalysisExtra').textContent || '').replace(/\\s+/g,' ').slice(0, 200),
              status: document.getElementById('anStatus').textContent.replace(/\\s+/g,' ').slice(0,110) };
          })()
        """, await_promise=True)
        check("分析室秒级加载图表（不调LLM）",
              (r.get("ms") or 9999) < 15000 and (r.get("klines") or 0) > 0,
              f"{r.get('ms')}ms · K线canvas {r.get('klines')} · 指标 {r.get('inds')} 个")
        check("分析室雷达图 + 全量指标渲染",
              (r.get("radar") or 0) > 0 and (r.get("inds") or 0) > 20, "")
        check("支撑阻力/形态/背离三卡渲染",
              (r.get("extraCards") or 0) == 3 and "支撑" in (r.get("extraText") or ""),
              f"{r.get('extraCards')} 张卡 · {r.get('extraText')[:80]}")

        # 13d-2) v2.6.1 修复：搜索大小写 + 选择器占位项
        print("\n【7】v2.6.1 修复验证")
        await cdp.eval("go('watchlist')")
        await asyncio.sleep(1.5)
        r = await cdp.eval("""
          (() => {
            const inp = document.getElementById('wCode');
            inp.value = 'minimax';
            onSearchInput('minimax');
            return new Promise(res => setTimeout(() => {
              const items = [...document.querySelectorAll('#searchBox .search-item')];
              res({
                count: items.length,
                texts: items.map(x => x.textContent.replace(/\\s+/g,' ').trim()),
                // 唯一匹配时会自动选中（联想框关闭），此时看选中结果
                selected: selectedStock ? selectedStock.code : null,
                selectedName: selectedStock ? selectedStock.name : null,
                inputValue: inp.value,
                previewName: document.getElementById('wPvName').textContent,
              });
            }, 900));
          })()
        """, await_promise=True)
        hit = ((r.get("selected") or "") + " " + (r.get("selectedName") or "")
               + " " + (r.get("inputValue") or "") + " " + (r.get("previewName") or "")
               + " " + " ".join(r.get("texts") or [])).upper()
        check("搜 minimax 命中 MINIMAX-W（大小写修复）", "MINIMAX" in hit,
              f"选中={r.get('selected')} {r.get('selectedName')} / 输入={r.get('inputValue')} / 联想{len(r.get('texts') or [])}条")

        r = await cdp.eval("""
          (() => {
            const p = document.getElementById('anCodePicker');
            return {
              value: p.value,
              datasetCode: p.dataset.code,
              firstOptValue: p.options[0].value,
              options: [...p.options].slice(0,4).map(o => o.value + '|' + o.textContent.slice(0,20)),
            };
          })()
        """)
        check("选择器默认选中真实股票（非占位项）",
              r.get("datasetCode") and r.get("datasetCode") != "" and r.get("value") == r.get("datasetCode"),
              f"value={r.get('value')} dataset={r.get('datasetCode')}")
        check("占位项不再被误标为 selected",
              r.get("firstOptValue") == "" and r.get("value") != "",
              str(r.get("options"))[:120])

        # 13e) 历史推演：情景概率 + 产业链
        await cdp.eval("go('replay')")
        await asyncio.sleep(1.5)
        r = await cdp.eval("""
          (async () => {
            document.getElementById('rCode').value = '000333.SZ';
            const btn = [...document.querySelectorAll('#v-replay button')].find(b => b.textContent.includes('情景概率'));
            btn.click();
            for (let i = 0; i < 90; i++) {
              await new Promise(r => setTimeout(r, 500));
              if (document.querySelectorAll('#scenList .scn-item').length > 0) break;
            }
            return {
              scenItems: document.querySelectorAll('#scenList .scn-item').length,
              selectedText: (document.getElementById('scenSelected').textContent || '').replace(/\\s+/g,' ').slice(0, 130),
              chainVisible: document.getElementById('chainCard').style.display !== 'none',
              chainNodes: document.querySelectorAll('#chainBody .chain-node').length,
              chainText: (document.getElementById('chainSummary').textContent || '').slice(0, 120),
            };
          })()
        """, await_promise=True)
        check("情景概率分布渲染", (r.get("scenItems") or 0) >= 10,
              f"{r.get('scenItems')} 个情景")
        check("默认情景（概率最大）已选中",
              "默认情景" in (r.get("selectedText") or ""), r.get("selectedText"))
        check("产业链传导渲染", r.get("chainVisible") is True and (r.get("chainNodes") or 0) >= 2,
              f"{r.get('chainNodes')} 段")

        print("\n" + "=" * 60)
        passed = sum(1 for _, ok, _ in results if ok)
        print(f"结果：{passed}/{len(results)} 通过")
        for name, ok, detail in results:
            if not ok:
                print(f"  ❌ {name} — {detail}")
        print("=" * 60)
        with open("/tmp/tq_cdp_result.json", "w") as f:
            json.dump([{"name": n, "ok": o, "detail": d} for n, o, d in results], f,
                      ensure_ascii=False, indent=2)


asyncio.run(main())

# ★ v3.6.0 显式清理 Chrome 进程组（atexit 再兜底一次）
#   之前的脚本只 pkill 主进程 → Chrome 子进程变孤儿 → 一次会话泄漏 100+ 进程 / 10GB
from cdp_base import _cleanup_all as _tq_cleanup  # noqa: E402
_tq_cleanup()
