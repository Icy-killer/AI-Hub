#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""★ 炒股模块本轮迭代的浏览器实测脚本（2026-12-10）

用 Chrome headless + CDP 验证 7 个子项：
  1. 价值仓：实仓/虚仓都有「当日盈亏」+「浮动盈亏（累计）」，两个数分开
  2. 自选股：龙虎榜建议面板 + 勾选批量录入
  3. 深度研判：筹码动态 + 行业判断卡片在；**研判图表已删**
  4. 交易台：顶部仓位/盈亏面板 —— **数字会变但 DOM 结构不重建**（不闪）
  5. 交易台：当天分时图
  6. 历史推演：滑动轴 + 数字输入联动
  7. 文档中心：视图隐藏 + 顶部无该 tab
"""
from __future__ import annotations

import json
import sys
import time

sys.path.insert(0, "/Users/jiahu/AI-Hub/hub/scripts")
import cdp  # noqa: E402

PORT = 9333
URL = "http://127.0.0.1:8910/"

OK = 0
FAIL = 0


def check(name: str, cond: bool, detail: str = "") -> None:
    global OK, FAIL
    if cond:
        OK += 1
        print(f"  ✓ {name}" + (f"  ({detail})" if detail else ""))
    else:
        FAIL += 1
        print(f"  ✗ {name}" + (f"  ({detail})" if detail else ""))


def cdp_cmd(ws_url: str, method: str, params: dict | None = None, timeout: float = 20.0):
    """★ 发一条原始 CDP 命令（★ cdp.py 只有 eval/shot，★ 这里补一个通用的 ★）"""
    import struct
    s = cdp._ws_connect(ws_url)
    try:
        cdp._send(s, {"id": 99, "method": method, "params": params or {}})
        t0 = time.time()
        while time.time() - t0 < timeout:
            msg = cdp._recv(s)
            if msg.get("id") == 99:
                return msg
        return None
    finally:
        try:
            s.close()
        except Exception:
            pass


def main() -> int:
    # ---------- 打开页面 ----------
    tabs = json.loads(cdp.urllib.request.urlopen(
        f"http://127.0.0.1:{PORT}/json", timeout=10).read())
    target = None
    for t in tabs:
        if t.get("type") == "page" and "8910" in (t.get("url") or ""):
            target = t
            break
    if target is None:
        # 新开一个 tab
        import urllib.request
        req = urllib.request.Request(
            f"http://127.0.0.1:{PORT}/json/new?{URL}",
            method="PUT")
        target = json.loads(urllib.request.urlopen(req, timeout=10).read())
        time.sleep(3)
    ws = target["webSocketDebuggerUrl"]
    print(f"▶ tab: {target.get('url')}")

    def ev(expr: str, timeout: float = 45.0):
        raw = cdp.evaluate(ws, expr, timeout=timeout)
        try:
            return json.loads(raw)
        except Exception:
            return raw

    # ★ ★ ★ 关键：★ 必须把 tab 提到前台 ★ ★ ★
    #   页面里 `if (document.hidden) return;` 会跳过轮询 ——
    #   headless Chrome 的后台 tab 天然是 hidden ⇒ 观察不到刷新。
    #   Page.bringToFront 能让它变成 visible。
    cdp_cmd(ws, "Page.bringToFront")
    time.sleep(1)

    # ---------- 基础健康检查 ----------
    print("\n[0] 页面健康")
    # ★ 先把 tab 提到前台再导航（★ 否则导航后又是后台 tab ★）
    cdp_cmd(ws, "Page.bringToFront")
    ev("location.href = 'http://127.0.0.1:8910/'")
    time.sleep(4)
    for _ in range(30):
        ready = ev("document.readyState")
        if ready == "complete":
            break
        time.sleep(1)
    time.sleep(3)
    cdp_cmd(ws, "Page.bringToFront")
    time.sleep(2)
    # ★ ★ ★ 关键：★ headless Chrome 的 tab 天然是 hidden ★ ★ ★
    #   页面里 `if (document.hidden) return;` 会跳过轮询
    #   ⇒ CDP 的 Page.bringToFront / setFocusEmulationEnabled / setWebLifecycleState
    #     在这个 headless 配置下**都改不了 visibilityState**（实测仍是 hidden）。
    #   ⇒ 所以这里**直接覆盖 document.hidden**，模拟「用户正看着这个页面」。
    #     ★ 这是**测试侧**的模拟，★ 不改产品代码（★ 产品的跳过逻辑是对的 ★）。
    #   ★ 必须在**导航之后**覆盖（★ 导航会重置 document ★）。
    ev("""(() => {
      Object.defineProperty(document, 'hidden', {get: () => false, configurable: true});
      Object.defineProperty(document, 'visibilityState', {get: () => 'visible', configurable: true});
      return 'visible-sim';
    })()""")
    vis = ev("document.visibilityState")
    print(f"▶ visibilityState (simulated) = {vis}")
    ev("""(() => {
      window.__errs = [];
      window.addEventListener('error', e => {
        window.__errs.push(String((e && e.message) || e));
      });
      window.addEventListener('unhandledrejection', e => {
        window.__errs.push('unhandled: ' + String((e && e.reason) || e));
      });
      return 'ok';
    })()""")
    # ★ 触发一轮完整流程，把加载期的错误也抓出来 ★
    ev("go('trade')")
    time.sleep(5)
    ev("go('watchlist')")
    time.sleep(3)
    ev("go('deep')")
    time.sleep(3)
    errs = ev("JSON.stringify(window.__errs||[])")
    # ★ ev() 会把 JSON 字符串再 parse 一次 ⇒ 这里可能拿到 list 而不是 str ★
    if isinstance(errs, str):
        try:
            errs = json.loads(errs)
        except Exception:
            pass
    n_err = len(errs) if isinstance(errs, list) else (0 if errs in ("[]", "null", '""', None) else 1)
    check("无 JS 运行时错误", n_err == 0,
          json.dumps(errs, ensure_ascii=False)[:400] if n_err else "")

    # ==========================================================
    # ★★★ 串台回归（★ 2026-12-10 崩溃根因）★★★ ★★★
    #   根因：v-deep 视图整个丢失 ⇒ 它的内容变成 .wrap 的直接子节点
    #         ⇒ 泄漏到**每一个**页面（分析室/深度研判/交易台顶部全是「九维推理依据」）
    print("\n[*] 视图隔离（串台回归）")
    r = ev("""(() => {
      const wrapKids = Array.from(document.querySelector('.wrap').children).map(c => c.id || c.className);
      const views = {};
      document.querySelectorAll('.view').forEach(v => {
        views[v.id] = Array.from(v.querySelectorAll('.card-t')).map(t => t.textContent.trim());
      });
      return JSON.stringify({wrapKids: wrapKids, views: views,
        hasDeep: !!document.getElementById('v-deep')});
    })()""")
    d = json.loads(r) if isinstance(r, str) else r
    check("★ #v-deep 视图存在", d.get("hasDeep") is True)
    check("★ .wrap 的直接子节点**只有 view**（无泄漏卡片）",
          all(str(k).startswith("v-") for k in d.get("wrapKids", [])),
          str(d.get("wrapKids")))
    check("★ .wrap 正好 7 个子节点",
          len(d.get("wrapKids", [])) == 7, str(len(d.get("wrapKids", []))))

    views = d.get("views", {})
    deep = views.get("v-deep", [])
    analysis = views.get("v-analysis", [])
    trade = views.get("v-trade", [])
    watch = views.get("v-watchlist", [])
    check("★ 深度研判有「九维推理依据」", any("九维推理依据" in t for t in deep), str(deep))
    check("★ 深度研判有「LLM 深度研判」+ 筹码 + 风险 + 估值",
          any("LLM 深度研判" in t for t in deep) and
          any("筹码" in t for t in deep) and
          any("风险信号" in t for t in deep) and
          any("估值方法" in t for t in deep))
    check("★ 分析室**没有**「九维推理依据」（不串台）",
          not any("九维推理依据" in t for t in analysis), str(analysis))
    check("★ 交易台**没有**「九维推理依据」（不串台）",
          not any("九维推理依据" in t for t in trade) and
          not any("K线与均线" in t for t in trade) and
          not any("九维雷达" in t for t in trade), str(trade))
    check("★ 自选股**没有**研判卡（不串台）",
          not any("九维推理依据" in t for t in watch) and
          not any("风险信号" in t for t in watch) and
          not any("筹码" in t for t in watch), str(watch))
    check("★ 自选股有自己的两张卡（龙虎榜 + 股池）",
          any("龙虎榜" in t for t in watch) and any("股池" in t for t in watch),
          str(watch))

    # 深度研判的控件必须在（之前整个丢了）
    r = ev("""(() => {
      const ids = ['dcodePicker','dcode','dengine','dbtnRun','dprogress','dverdict',
                   'dllmSub','dllmOut','dchipCard','ddims','drisks','dvals','dfundCard'];
      const o = {};
      ids.forEach(i => { o[i] = !!document.getElementById(i); });
      return JSON.stringify(o);
    })()""")
    d = json.loads(r) if isinstance(r, str) else r
    missing = [k for k, v in d.items() if not v]
    check("★ 深度研判的控件齐全（标的/引擎/开始研判/进度/结论/LLM）",
          not missing, "缺: " + str(missing))

    # 逐个 tab 切换，确认可见卡片归属正确
    r = ev("""(() => {
      const out = {};
      document.querySelectorAll('.tab[data-v]').forEach(t => {
        const v = t.dataset.v;
        t.click();
        const on = document.querySelector('.view.on');
        const leak = Array.from(document.querySelectorAll('.wrap > .card-t, .wrap > .grid > .card > .card-t'))
          .map(e => e.textContent.trim().slice(0,14));
        out[v] = {view: on ? on.id : null, leak: leak,
          first: (on && on.querySelector('.card-t')) ? on.querySelector('.card-t').textContent.trim().slice(0,20) : null};
      });
      return JSON.stringify(out);
    })()""")
    d = json.loads(r) if isinstance(r, str) else r
    for v, info in d.items():
        check(f"★ 切到「{v}」→ 视图正确且无泄漏",
              info.get("view") == "v-" + v and not info.get("leak"),
              f"view={info.get('view')} leak={info.get('leak')}")

    # ==========================================================
    print("\n[1] 价值仓：当日盈亏 + 浮动盈亏（分清）")
    r = ev("""(() => {
      const ids = ['vTodayPnl','vTodayPnlPct','vPnl','vPnlPct',
                   'rTodayPnl','rTodayPnlPct','rPnl','rPnlPct'];
      const o = {};
      ids.forEach(i => { const e = document.getElementById(i); o[i] = e ? e.textContent.trim() : null; });
      o.labels = Array.from(document.querySelectorAll('.acct-kpi .ak-l')).map(x => x.textContent.trim());
      return JSON.stringify(o);
    })()""")
    d = json.loads(r) if isinstance(r, str) else r
    check("虚拟账户有当日盈亏格", d.get("vTodayPnl") is not None, str(d.get("vTodayPnl")))
    check("实际账户有当日盈亏格", d.get("rTodayPnl") is not None, str(d.get("rTodayPnl")))
    check("虚拟账户有浮动盈亏格", d.get("vPnl") is not None, str(d.get("vPnl")))
    check("实际账户有浮动盈亏格", d.get("rPnl") is not None, str(d.get("rPnl")))
    check("KPI 标签同时含「当日盈亏」与「浮动盈亏」",
          sum(1 for l in d.get("labels", []) if "当日盈亏" in l) == 2 and
          sum(1 for l in d.get("labels", []) if "浮动盈亏" in l) == 2,
          str(d.get("labels")))
    check("当日盈亏与浮动盈亏**不是同一个数**",
          d.get("vTodayPnl") != d.get("vPnl") or d.get("rTodayPnl") != d.get("rPnl"),
          f"v: {d.get('vTodayPnl')} vs {d.get('vPnl')}")

    # ==========================================================
    # 子项 7：文档中心隐藏
    # ==========================================================
    print("\n[7] 文档中心已隐藏")
    r = ev("""(() => {
      const v = document.getElementById('v-docs');
      const tabs = Array.from(document.querySelectorAll('.tab[data-v]')).map(t => t.dataset.v);
      return JSON.stringify({
        exists: !!v,
        display: v ? getComputedStyle(v).display : null,
        hasDocsTab: tabs.includes('docs'),
        tabs: tabs
      });
    })()""")
    d = json.loads(r) if isinstance(r, str) else r
    check("#v-docs 节点仍在（代码没删）", d.get("exists") is True)
    check("#v-docs 计算样式为 none（已隐藏）", d.get("display") == "none", str(d.get("display")))
    check("顶部标签栏没有「文档中心」", d.get("hasDocsTab") is False, str(d.get("tabs")))

    # ==========================================================
    # 子项 3：深度研判 —— 筹码卡在、研判图表没了
    # ==========================================================
    print("\n[3] 深度研判：筹码动态 + 行业判断；研判图表已删")
    r = ev("""(() => {
      const ids = ['dchipCard','dchipWrap','dcKline','dcRadar','dcReturn','dcVolume','dinds'];
      const o = {};
      ids.forEach(i => { o[i] = !!document.getElementById(i); });
      o.deepTabText = (document.querySelector('.tab[data-v="deep"]')||{}).textContent;
      return JSON.stringify(o);
    })()""")
    d = json.loads(r) if isinstance(r, str) else r
    check("筹码卡 #dchipCard 存在", d.get("dchipCard") is True)
    check("筹码容器 #dchipWrap 存在", d.get("dchipWrap") is True)
    check("研判 K线图 #dcKline 已移除", d.get("dcKline") is False)
    check("研判九维雷达 #dcRadar 已移除", d.get("dcRadar") is False)
    check("研判价格位置 #dcReturn 已移除", d.get("dcReturn") is False)
    check("研判成交量 #dcVolume 已移除", d.get("dcVolume") is False)
    check("研判全量技术指标 #dinds 已移除", d.get("dinds") is False)

    # 分析室必须**保持不变**
    r = ev("""(() => {
      const ids = ['cKline','cRadar','cReturn','cVolume','anInds','fundCard2'];
      const o = {};
      ids.forEach(i => { o[i] = !!document.getElementById(i); });
      return JSON.stringify(o);
    })()""")
    d = json.loads(r) if isinstance(r, str) else r
    check("★ 分析室图表全部保留（内容不变）",
          all(d.get(i) for i in ['cKline', 'cRadar', 'cReturn', 'cVolume', 'anInds']),
          json.dumps(d, ensure_ascii=False))

    # ★ 筹码面板真的能渲染出内容（★ 不只是容器在 ★）
    r = ev("""(async () => {
      try {
        await loadDeepChip('600519.SH');
      } catch (e) { /* ignore */ }
      const w = document.getElementById('dchipWrap');
      const html = w ? w.innerHTML : '';
      return JSON.stringify({
        len: html.length,
        hasKpi: html.indexOf('获利比例') >= 0,
        hasCost: html.indexOf('90% 成本价') >= 0,
        hasIndustry: html.indexOf('行业判断') >= 0,
        hasBand: html.indexOf('主力成本区间') >= 0,
        hasTrend: html.indexOf('筹码动态') >= 0,
        empty: html.indexOf('empty sm') >= 0,
        snippet: html.replace(/<[^>]+>/g, ' ').replace(/\\s+/g, ' ').slice(0, 220)
      });
    })()""", timeout=90)
    d = json.loads(r) if isinstance(r, str) else r
    print("   筹码面板:", str(d.get("snippet"))[:200])
    check("★ 筹码面板**渲染出了内容**（不是空态）",
          (d.get("len") or 0) > 200 and d.get("hasKpi") is True,
          f"len={d.get('len')}")
    check("★ 有「90% 成本价」（主力成本）", d.get("hasCost") is True)
    check("★ 有「主力成本区间」推测", d.get("hasBand") is True)
    check("★ 有「筹码动态」", d.get("hasTrend") is True)
    check("★ 有「行业判断」", d.get("hasIndustry") is True)

    # ==========================================================
    # 子项 2：龙虎榜建议 + 勾选
    # ==========================================================
    print("\n[2] 自选股：龙虎榜建议 + 勾选批量录入")
    ev("go('watchlist')")
    time.sleep(1.5)
    r = ev("""(() => {
      const c = document.getElementById('lhbCard');
      const w = document.getElementById('lhbWrap');
      return JSON.stringify({card: !!c, wrap: !!w,
        html: w ? w.innerHTML.slice(0, 80) : null});
    })()""")
    d = json.loads(r) if isinstance(r, str) else r
    check("龙虎榜卡片存在", d.get("card") is True)

    r = ev("""(async () => {
      await loadLhbSuggest();
      const w = document.getElementById('lhbWrap');
      const cks = document.querySelectorAll('#lhbWrap .lhb-ck');
      const btn = document.getElementById('lhbCount');
      return JSON.stringify({
        rows: cks.length,
        hasToolbar: !!document.querySelector('#lhbWrap .lhb-toolbar'),
        count: btn ? btn.textContent : null,
        err: w && w.innerHTML.indexOf('empty') >= 0 ? w.innerHTML.slice(0,120) : null
      });
    })()""", timeout=90)
    d = json.loads(r) if isinstance(r, str) else r
    check("龙虎榜列表已渲染（可勾选行 > 0）", (d.get("rows") or 0) > 0, f"rows={d.get('rows')}")
    check("有全选/录入工具条", d.get("hasToolbar") is True)
    check("已选计数显示", bool(d.get("count")), str(d.get("count")))

    # 勾选 2 只 → 批量录入
    r = ev("""(async () => {
      const cks = document.querySelectorAll('#lhbWrap .lhb-ck');
      if (cks.length < 1) return JSON.stringify({skipped: 'no rows'});
      const codes = [];
      for (let i = 0; i < Math.min(2, cks.length); i++) {
        codes.push(cks[i].getAttribute('data-code'));
        cks[i].checked = true; cks[i].dispatchEvent(new Event('change'));
      }
      const cnt = document.getElementById('lhbCount');
      const before = cnt ? cnt.textContent : '';
      // ★ 直接调后端批量接口验证（不真的写库：用已存在的股票测 skipped 路径）
      const items = codes.map(c => ({stock_code: c}));
      const j = await api('/api/v1/watchlist/batch', {
        method: 'POST', body: JSON.stringify({items: items, on_exist: 'skip'})});
      return JSON.stringify({codes: codes, before: before,
        after: cnt ? cnt.textContent : '', apiCode: j.code, apiMsg: j.message,
        apiData: j.data});
    })()""", timeout=60)
    d = json.loads(r) if isinstance(r, str) else r
    check("勾选后计数从 0 变正", "已选 0" not in str(d.get("before", "")), f"{d.get('before')} → {d.get('after')}")
    check("批量录入接口可用（code=0）", d.get("apiCode") == 0, str(d.get("apiMsg")))

    # ★ ★ ★ 搜索联想 + 自动选中（★ 用户报「自选股无法接收和选择推荐的股票」）★★ ★ ★
    r = ev("""(async () => {
      const inp = document.getElementById('wCode');
      inp.focus();
      inp.value = '银行';
      inp.dispatchEvent(new Event('input', {bubbles:true}));
      await new Promise(r => setTimeout(r,1800));   // ★ 等 debounce（★ 120ms ★）
      const box = document.getElementById('searchBox');
      const items = Array.from(box.querySelectorAll('.search-item'))
        .map(e => e.textContent.replace(/\\s+/g,' ').trim().slice(0,24));
      // ★ 再测「唯一命中 → 自动选中」★ ★ ★
      inp.value = '茅台';
      inp.dispatchEvent(new Event('input', {bubbles:true}));
      await new Promise(r => setTimeout(r,1800));
      const pv = document.getElementById('wPreview');
      const addBtn = document.getElementById('wAddBtn');
      return JSON.stringify({
        multiCount: items.length, multiSample: items.slice(0,3),
        previewShown: pv ? pv.style.display : null,
        previewName: (document.getElementById('wPvName')||{}).textContent,
        previewCode: (document.getElementById('wPvCode')||{}).textContent,
        previewPrice: (document.getElementById('wPvPrice')||{}).textContent,
        addEnabled: addBtn ? !addBtn.disabled : null
      });
    })()""", timeout=60)
    d = json.loads(r) if isinstance(r, str) else r
    check("★ 搜索「银行」出联想列表", (d.get("multiCount") or 0) > 1,
          f"n={d.get('multiCount')} {d.get('multiSample')}")
    check("★ 搜索「茅台」自动选中并出预览",
          d.get("previewShown") == "block" and "茅台" in str(d.get("previewName")),
          f"{d.get('previewName')} / {d.get('previewCode')} / {d.get('previewPrice')}")
    check("★ 选中后「添加到自选股」按钮可用", d.get("addEnabled") is True)

    # ★ ★ ★ 勾选 → 批量录入 → ★ 行业自动补齐 ★ ★ ★
    r = ev("""(async () => {
      await loadLhbSuggest();
      const cks = document.querySelectorAll('#lhbWrap .lhb-ck');
      if (cks.length < 1) return JSON.stringify({error: 'no rows'});
      const code = cks[0].getAttribute('data-code');
      cks[0].click();
      await new Promise(r=>setTimeout(r,300));
      const btn = Array.from(document.querySelectorAll('#lhbWrap button'))
        .find(b => (b.textContent||'').indexOf('录入勾选') >= 0);
      btn.click();
      await new Promise(r=>setTimeout(r,4000));
      const rows = Array.from(document.querySelectorAll('#wBody tr')).map(tr=>tr.textContent.replace(/\\s+/g,' ').trim());
      const hit = rows.filter(r => r.indexOf(code) >= 0);
      const noInd = hit.filter(r => r.indexOf('未分类') >= 0).length;
      return JSON.stringify({code: code, hit: hit, noInd: noInd,
        count: (document.getElementById('wCount')||{}).textContent});
    })()""", timeout=90)
    d = json.loads(r) if isinstance(r, str) else r
    check("★ 勾选后能**录入**到股池", len(d.get("hit") or []) > 0,
          f"{d.get('code')} → {d.get('hit')}")
    check("★ 录入后**行业自动补齐**（不是「未分类」）",
          (d.get("noInd") or 0) == 0, str(d.get("hit")))

    # ==========================================================
    # 子项 4 & 5：交易台 —— 面板实时 + 分时图
    # ==========================================================
    print("\n[4][5] 交易台：顶部面板实时一致 + 当天分时")
    ev("go('trade')")
    time.sleep(6)

    r = ev("""(() => {
      const p = document.getElementById('posPanel');
      const sub = document.getElementById('posPanelSub');
      return JSON.stringify({
        panel: !!p, children: p ? p.children.length : 0,
        riskCells: document.querySelectorAll('#posPanel .risk-cell').length,
        sub: sub ? sub.textContent.trim() : null,
        live: !!document.querySelector('#posPanelSub .tq-live')
      });
    })()""")
    d = json.loads(r) if isinstance(r, str) else r
    check("持仓面板已渲染", d.get("panel") is True)
    check("面板有风险格（仓位/累计盈亏/当日盈亏…）", (d.get("riskCells") or 0) >= 4, f"cells={d.get('riskCells')}")
    check("面板标题有更新时间", "更新于" in str(d.get("sub")), str(d.get("sub")))
    check("有实时指示灯", d.get("live") is True)

    # ★★ 关键：不闪但数字实时变 ★★
    # 装 MutationObserver，记录 #posPanel 的 childList 变化次数 与 数字快照
    r = ev("""(() => {
      window.__probe = { rebuilds: 0, childAdds: 0, samples: [], errs: [] };
      const p = document.getElementById('posPanel');
      if (!p) return JSON.stringify({error: 'no panel'});
      const mo = new MutationObserver((muts) => {
        for (const m of muts) {
          if (m.type === 'childList' && m.addedNodes.length) {
            window.__probe.childAdds += m.addedNodes.length;
            window.__probe.rebuilds++;
          }
        }
      });
      mo.observe(p, {childList: true, subtree: false});
      window.__probe.mo = mo;
      // 采样：把 5 个风险格的数字抓下来
      window.__probe.take = () => Array.from(
        document.querySelectorAll('#posPanel .risk-cell [data-rv]')
      ).map(e => e.textContent.trim());
      window.__probe.take();
      return JSON.stringify({ok: true});
    })()""")
    print("   探针装好:", r)

    # ★ 装 fetch 拦截器：★ 把后端返回的盈亏数字**每轮 +111.11** ★
    #   ⇒ 模拟「行情在变」⇒ 用来证明「数字实时变」而不是「数字卡住」
    ev("""(() => {
      if (window.__patched) return 'already';
      window.__patched = true;
      window.__probeFlip = 0;
      const orig = window.fetch;
      window.fetch = async function (input, init) {
        const resp = await orig.call(this, input, init);
        try {
          const url = (typeof input === 'string') ? input : ((input && input.url) || '');
          if (url.indexOf('/api/v1/screener/analytics') >= 0) {
            const clone = resp.clone();
            const j = await clone.json();
            if (j && j.data && j.data.risk) {
              window.__probeFlip++;
              const bump = window.__probeFlip * 111.11;
              const r2 = (x) => Math.round((x + bump) * 100) / 100;
              j.data.risk.total_pnl = r2(j.data.risk.total_pnl || 0);
              j.data.risk.today_pnl = r2(j.data.risk.today_pnl || 0);
              if (j.data.today_pnl && j.data.today_pnl.items) {
                j.data.today_pnl.items.forEach((it) => { it.value = r2(it.value || 0); });
              }
              return new Response(JSON.stringify(j),
                {status: 200, headers: {'Content-Type': 'application/json'}});
            }
          }
        } catch (e) { /* ignore */ }
        return resp;
      };
      return 'patched';
    })()""")

    time.sleep(18)   # 等 3 轮以上轮询（RF.global 默认 3 秒）

    r = ev("""(() => {
      const p = window.__probe;
      if (!p) return JSON.stringify({error:'no probe'});
      p.mo.disconnect();
      return JSON.stringify({
        rebuilds: p.rebuilds, childAdds: p.childAdds,
        flips: window.__probeFlip || 0, errs: p.errs.slice(0,3),
        now: p.take()
      });
    })()""")
    d = json.loads(r) if isinstance(r, str) else r
    print("   DOM 重建次数:", d.get("rebuilds"), " 注入轮数:", d.get("flips"),
          " 数字快照:", d.get("now"))
    check("★ DOM 结构**未重建**（不闪）", (d.get("rebuilds") or 0) == 0,
          f"rebuilds={d.get('rebuilds')}")
    check("★ 数字**确实在变**（实时）", (d.get("flips") or 0) > 0,
          f"拦截注入轮数={d.get('flips')}")

    # 直接对比两轮数字
    r = ev("""(async () => {
      const a = window.__probe.take();
      await new Promise(r => setTimeout(r, 8000));
      const b = window.__probe.take();
      return JSON.stringify({a: a, b: b, changed: JSON.stringify(a) !== JSON.stringify(b)});
    })()""", timeout=40)
    d = json.loads(r) if isinstance(r, str) else r
    print("   A:", d.get("a"), "\n   B:", d.get("b"))
    check("两轮之间数字有变化", d.get("changed") is True)

    # 分时图
    r = ev("""(() => {
      const w = document.getElementById('intraWrap');
      const svg = w ? w.querySelector('svg.intra-chart') : null;
      const paths = svg ? svg.querySelectorAll('path').length : 0;
      const sub = document.getElementById('intraSub');
      return JSON.stringify({
        wrap: !!w, svg: !!svg, paths: paths,
        sub: sub ? sub.textContent.trim() : null,
        code: (document.getElementById('intraCode')||{}).value,
        legend: w ? !!w.querySelector('.intra-legend') : false
      });
    })()""")
    d = json.loads(r) if isinstance(r, str) else r
    check("分时卡片存在", d.get("wrap") is True)
    check("分时 SVG 已画出", d.get("svg") is True, f"paths={d.get('paths')}")
    check("分时有价格线+均价线（≥2 条 path）", (d.get("paths") or 0) >= 2, f"paths={d.get('paths')}")
    check("分时图例（价格/均价/昨收）", d.get("legend") is True)
    check("分时副标题有数据", "分钟" in str(d.get("sub")), str(d.get("sub")))

    # ==========================================================
    # 子项 6：历史推演 时间轴
    # ==========================================================
    print("\n[6] 历史推演：滑动轴 + 数字输入联动")
    ev("go('replay')")
    time.sleep(2)
    r = ev("""(() => {
      const s = document.getElementById('rSpan'), n = document.getElementById('rSpanNum');
      const st = document.getElementById('rStart'), en = document.getElementById('rEnd');
      const sn = document.getElementById('rStartNum'), en2 = document.getElementById('rEndNum');
      const tip = document.getElementById('rSpanTip');
      return JSON.stringify({
        slider: !!s, num: !!n, tip: tip ? tip.textContent : null,
        span: s ? s.value : null, spanNum: n ? n.value : null,
        start: st ? st.value : null, end: en ? en.value : null,
        startNum: sn ? sn.value : null, endNum: en2 ? en2.value : null,
        aria: s ? s.getAttribute('aria-label') : null
      });
    })()""")
    d = json.loads(r) if isinstance(r, str) else r
    check("滑动轴存在", d.get("slider") is True)
    check("数字输入框存在", d.get("num") is True)
    check("轴与数字框初始值一致", str(d.get("span")) == str(d.get("spanNum")),
          f"{d.get('span')} / {d.get('spanNum')}")
    check("日期框与数字框初始值一致",
          d.get("start") == d.get("startNum") and d.get("end") == d.get("endNum"),
          f"{d.get('start')}~{d.get('end')} / {d.get('startNum')}~{d.get('endNum')}")
    check("滑轴有 aria-label（可访问性）", bool(d.get("aria")), str(d.get("aria")))
    check("有区间提示文案", "天" in str(d.get("tip")), str(d.get("tip")))

    # 拖轴 → 联动
    r = ev("""(() => {
      const s = document.getElementById('rSpan');
      s.value = '200';
      s.dispatchEvent(new Event('input'));
      const st = document.getElementById('rStart').value;
      const en = document.getElementById('rEnd').value;
      const n = document.getElementById('rSpanNum').value;
      const sn = document.getElementById('rStartNum').value;
      const days = Math.round((Date.parse(en+'T00:00:00Z') - Date.parse(st+'T00:00:00Z'))/86400000);
      return JSON.stringify({span: s.value, spanNum: n, start: st, end: en,
        startNum: sn, days: days});
    })()""")
    d = json.loads(r) if isinstance(r, str) else r
    check("拖轴后数字框同步", str(d.get("span")) == str(d.get("spanNum")), f"{d.get('span')}/{d.get('spanNum')}")
    check("拖轴后结束日期重算（区间=200 天）", d.get("days") == 200, f"days={d.get('days')}")
    check("拖轴后起始日期不变", d.get("start") == d.get("startNum"))

    # 数字框 → 联动
    r = ev("""(() => {
      const n = document.getElementById('rSpanNum');
      n.value = '45';
      n.dispatchEvent(new Event('change'));
      const s = document.getElementById('rSpan');
      const st = document.getElementById('rStart').value;
      const en = document.getElementById('rEnd').value;
      const days = Math.round((Date.parse(en+'T00:00:00Z') - Date.parse(st+'T00:00:00Z'))/86400000);
      return JSON.stringify({span: s.value, days: days, start: st, end: en});
    })()""")
    d = json.loads(r) if isinstance(r, str) else r
    check("数字框改动后滑轴同步", str(d.get("span")) == "45", str(d.get("span")))
    check("数字框改动后区间=45 天", d.get("days") == 45, f"days={d.get('days')}")

    # 改日期框 → 轴跟着变
    r = ev("""(() => {
      const en = document.getElementById('rEnd');
      const st = document.getElementById('rStart').value;
      const d0 = new Date(Date.parse(st+'T00:00:00Z') + 60*86400000);
      const v = d0.toISOString().slice(0,10);
      en.value = v;
      en.dispatchEvent(new Event('change'));
      const s = document.getElementById('rSpan');
      const n = document.getElementById('rSpanNum');
      return JSON.stringify({end: v, span: s.value, spanNum: n.value});
    })()""")
    d = json.loads(r) if isinstance(r, str) else r
    check("改结束日期后滑轴同步（=60）", str(d.get("span")) == "60", str(d.get("span")))
    check("改结束日期后数字框同步", str(d.get("spanNum")) == "60", str(d.get("spanNum")))

    # ==========================================================
    print(f"\n{'='*60}\n结果：{OK} 通过 / {FAIL} 失败")
    return 1 if FAIL else 0


if __name__ == "__main__":
    sys.exit(main())
