#!/usr/bin/env python3
"""
全量排版审计（v3.6.9）
逐页扫描 + 自动识别问题类型，输出问题清单。

比 cdp_layout.py 更细，专门抓「视觉错乱」：
  ① 0 宽列 / 表头与数据列数不符
  ② 文字被容器裁切（overflow:hidden）
  ③ 元素重叠
  ④ 文字溢出单元格
  ⑤ 中文名缺失（显示成编码）
  ⑥ 字号混乱（同层级元素字号不一致）
  ⑦ 图表区域为空 / 变形
  ⑧ 横向溢出页面
"""
import asyncio, base64, json, os, sys, time, urllib.request
import websockets

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from cdp_base import launch_chrome, kill_chrome, _cleanup_all

PAGE = os.environ.get("TQ_PAGE") or "http://127.0.0.1:8971/"
PORT = int(os.environ.get("TQ_CDP_PORT") or 9441)
TABS = ["cockpit", "watchlist", "analysis", "deep", "trade", "replay", "docs"]


class CDP:
    def __init__(self, ws):
        self.ws = ws
        self.id = 0

    async def send(self, method, **params):
        self.id += 1
        mid = self.id
        await self.ws.send(json.dumps({"id": mid, "method": method, "params": params}))
        while True:
            msg = json.loads(await asyncio.wait_for(self.ws.recv(), timeout=180))
            if msg.get("id") == mid:
                if "error" in msg:
                    return {}
                return msg.get("result", {})

    async def eval(self, expr, await_promise=False):
        r = await self.send("Runtime.evaluate", expression=expr,
                            returnByValue=True, awaitPromise=await_promise)
        if r.get("exceptionDetails"):
            return {"__error": str(r["exceptionDetails"])[:300]}
        return r.get("result", {}).get("value")

    async def shot(self, path):
        r = await self.send("Page.captureScreenshot", format="png", captureBeyondViewport=False)
        with open(path, "wb") as f:
            f.write(base64.b64decode(r["data"]))


SCAN = r"""
(() => {
  const out = { zeroCols: [], mismatch: [], clipped: [], overlap: [], overflowText: [],
                noCnName: [], fontJitter: [], emptyCharts: [], pageOverflow: [] };
  const vw = document.documentElement.clientWidth;
  // ★ 扫描所有**可见**的 view（隐藏的 view 里表格宽度自然是 0 → 误报）
  const views = [...document.querySelectorAll('.view')].filter(v => {
    const r = v.getBoundingClientRect();
    return r.width > 0 && r.height > 0 && getComputedStyle(v).display !== 'none';
  });
  const view = views[0];
  if (!view) return out;

  // ① 表格：0 宽列 + 表头/数据列数不符 + 单元格文字溢出
  views.flatMap(v => [...v.querySelectorAll('table')]).forEach((tbl, ti) => {
    const tr = tbl.getBoundingClientRect();
    if (tr.width === 0 || tr.height === 0) return;   // 隐藏的表跳过
    const ths = [...tbl.querySelectorAll('thead th')];
    ths.forEach((th, i) => {
      if (Math.round(th.getBoundingClientRect().width) === 0)
        out.zeroCols.push(`表${ti} 第${i+1}列「${th.textContent.trim().slice(0,8)}」宽=0`);
    });
    const row = tbl.querySelector('tbody tr');
    if (row) {
      const tds = row.querySelectorAll('td').length;
      const isEmpty = row.querySelector('td[colspan]');
      if (!isEmpty && tds !== ths.length)
        out.mismatch.push(`表${ti} 表头${ths.length}列 vs 行${tds}td`);
    }
    // 单元格文字溢出（被截断）
    [...tbl.querySelectorAll('tbody td')].slice(0, 40).forEach(td => {
      if (td.scrollWidth > td.clientWidth + 3 && td.clientWidth > 0) {
        const t = td.textContent.trim().slice(0, 16);
        if (t) out.overflowText.push(`表${ti}「${t}」${td.scrollWidth}>${td.clientWidth}`);
      }
    });
  });

  // ② overflow:hidden 硬切
  views.flatMap(v => [...v.querySelectorAll('*')]).forEach(el => {
    const st = getComputedStyle(el);
    if (st.overflow === 'hidden' && el.scrollHeight > el.clientHeight + 6 && el.clientHeight > 0) {
      const t = el.textContent.trim().slice(0, 14);
      if (t) out.clipped.push(`「${t}」内容${el.scrollHeight}>容器${el.clientHeight}`);
    }
  });

  // ③ 同级卡片重叠
  const cards = views.flatMap(v => [...v.querySelectorAll('.card')]);
  for (let i = 0; i < cards.length; i++) for (let j = i+1; j < cards.length; j++) {
    const a = cards[i].getBoundingClientRect(), b = cards[j].getBoundingClientRect();
    if (a.left < b.right && b.left < a.right && a.top < b.bottom && b.top < a.bottom)
      out.overlap.push(`${cards[i].querySelector('.card-t')?.textContent?.slice(0,8)} ↔ ${cards[j].querySelector('.card-t')?.textContent?.slice(0,8)}`);
  }

  // ④ 中文名缺失
  //   ★ 自选股表「代码」「名称」是两个**独立列**（不是 sub2 折叠）→ 不能只看 td.code
  //   判定：整行里如果只有代码、没有任何中文名称 → 记一条
  views.flatMap(v => [...v.querySelectorAll('tbody tr')]).forEach(tr => {
    const tds = [...tr.querySelectorAll('td')];
    if (tds.length === 1 && tr.querySelector('td[colspan]')) return;   // 空态行
    const codeTd = tds.find(td => td.classList.contains('code'));
    if (!codeTd) return;
    const code = (codeTd.textContent || '').trim().split(/\s+/)[0];
    if (!code) return;
    // 全行文本里找中文（去掉代码后还有中文 → 有名字）
    const rest = tds.map(td => td.textContent || '').join(' ').replace(code, '');
    const hasCn = /[\u4e00-\u9fa5]/.test(rest);
    if (!hasCn) out.noCnName.push(code);
  });

  // ⑤ 字号混乱：同一 class 的元素字号不一致
  const byCls = {};
  [...view.querySelectorAll('*')].forEach(el => {
    if (el.children.length) return;
    const t = el.textContent.trim();
    if (!t) return;
    const c = (el.className || '').toString().trim();
    if (!c) return;
    const s = getComputedStyle(el).fontSize;
    (byCls[c] = byCls[c] || new Set()).add(s);
  });
  // ★ 只对**语义固定**的类查字号一致性（不同用途的 .num 可以不同字号）
  ['.card-t', '.card-h .sub', '.kpi-l', '.kpi-v', '.stat-l', '.stat-v', '.sub2'].forEach(c => {
    const sel = c.replace('.', '');
    const set = new Set();
    views.forEach(v => v.querySelectorAll(sel).forEach(el => {
      if (!el.children.length && el.textContent.trim()) set.add(getComputedStyle(el).fontSize);
    }));
    if (set.size > 1) out.fontJitter.push(`${c}: ${[...set].join('/')}`);
  });

  // ⑥ 图表区为空
  views.flatMap(v => [...v.querySelectorAll('.chart-card, .chart-body, .chart-donut')]).forEach(el => {
    if (!el.textContent.trim() && !el.querySelector('svg, canvas')) {
      const t = el.querySelector('.chart-t')?.textContent || el.className;
      out.emptyCharts.push(t.slice(0, 18));
    }
  });

  // ⑦ 横向溢出页面
  views.flatMap(v => [...v.querySelectorAll('.card, .kpi, .stat-strip, .ai-stat-strip')]).forEach(el => {
    const r = el.getBoundingClientRect();
    if (r.right > vw + 2) out.pageOverflow.push((el.querySelector('.card-t')?.textContent || el.className).slice(0, 16));
  });

  return out;
})()
"""


async def main():
    out_dir = sys.argv[1] if len(sys.argv) > 1 else "/tmp/tq_audit"
    os.makedirs(out_dir, exist_ok=True)
    launch_chrome(PORT, f"/tmp/tq_audit_{int(time.time())}", window="1600,1100")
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

    async with websockets.connect(ws_url, max_size=80 * 1024 * 1024) as ws:
        cdp = CDP(ws)
        await cdp.send("Page.enable")
        await cdp.send("Runtime.enable")
        await cdp.send("Page.navigate", url=PAGE)
        await asyncio.sleep(6)

        total = 0
        for tab in TABS:
            await cdp.eval(f"go('{tab}')")
            await asyncio.sleep(3.5)
            if tab == "trade":
                await cdp.eval("switchTradeAcc('virtual')")
                await asyncio.sleep(10)
            r = await cdp.eval(SCAN)
            if not isinstance(r, dict):
                print(f"  ⚠️ {tab}: 扫描失败 {r}")
                continue
            n = sum(len(v) for v in r.values())
            total += n
            await cdp.shot(f"{out_dir}/{tab}.png")
            flag = "✅" if n == 0 else "❌"
            print(f"\n{flag} {tab}：{n} 个问题")
            for k, v in r.items():
                if v:
                    print(f"    [{k}] {len(v)}")
                    for item in v[:4]:
                        print(f"       · {item}")
        print("\n" + "=" * 52)
        print(f"排版审计：{'✅ 全清' if total == 0 else f'❌ 共 {total} 个问题'}")
        print("=" * 52)


if __name__ == "__main__":
    try:
        asyncio.run(main())
    finally:
        kill_chrome()
        _cleanup_all()
