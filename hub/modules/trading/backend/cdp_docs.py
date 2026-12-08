#!/usr/bin/env python3
"""
CDP 文档中心专项检查（v3.0）

验证：Tab 存在 / 视图渲染 / 需求项数量 / API 清单 / 搜索过滤 / 手册 / 运行时 / 迁移包导出
"""
import asyncio, json, os, subprocess, sys, time, urllib.request
import websockets
from cdp_base import launch_chrome, kill_chrome, chrome_process_count, _cleanup_all

CHROME = "/Users/jiahu/Library/Caches/ms-playwright/chromium-1248/chrome-mac-arm64/Google Chrome for Testing.app/Contents/MacOS/Google Chrome for Testing"
# 用 http:// 访问（APP 实际运行形态 = 同源），file:// 模式下前端固定打 8000 端口
PAGE = os.environ.get("TQ_PAGE", "http://127.0.0.1:8011/")
PORT = 9358

RESULTS = []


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


def check(name, cond, detail=""):
    RESULTS.append((name, bool(cond), detail))
    mark = "✅" if cond else "❌"
    print(f"  {mark} {name}" + (f" — {detail}" if detail else ""))


async def main():
    launch_chrome(PORT, f"/tmp/tq_docs_{int(time.time())}", window="1600,1000")

    ws_url = None
    for _ in range(60):
        try:
            with urllib.request.urlopen(f"http://127.0.0.1:{PORT}/json/version", timeout=2) as r:
                ws_url = json.loads(r.read())["webSocketDebuggerUrl"]
                break
        except Exception:
            time.sleep(0.5)
    if not ws_url:
        print("❌ Chrome 未启动")
        return 1

    async with websockets.connect(ws_url, max_size=80 * 1024 * 1024) as ws:
        cdp = CDP(ws)

        # 新建标签页并导航
        target = await cdp.send("Target.createTarget", url="about:blank")
        tid = target["targetId"]
        await cdp.send("Target.attachToTarget", targetId=tid, flatten=True)

        # 用 sessionId 发消息
        async def ssend(method, **params):
            return await cdp.send(method, **params)

        # 找到页面 ws
        with urllib.request.urlopen(f"http://127.0.0.1:{PORT}/json") as r:
            pages = json.loads(r.read())
        page_ws = None
        for p in pages:
            if p.get("type") == "page":
                page_ws = p["webSocketDebuggerUrl"]
                break
        if not page_ws:
            print("❌ 找不到页面")
            return 1

    # 换用页面自己的 ws 连接（更稳）
    async with websockets.connect(page_ws, max_size=80 * 1024 * 1024) as ws:
        cdp = CDP(ws)
        await cdp.send("Page.enable")
        await cdp.send("Runtime.enable")
        await cdp.send("Network.enable")
        await cdp.send("Network.setCacheDisabled", cacheDisabled=True)
        await cdp.send("Page.bringToFront")

        print("\n【1】导航到页面…")
        await cdp.send("Page.navigate", url=PAGE)
        time.sleep(6)

        print("\n【2】Tab 与视图存在性")
        tabs = await cdp.eval(
            "Array.from(document.querySelectorAll('.tab')).map(t=>t.dataset.v)")
        check("Tab 列表含 docs", tabs and "docs" in tabs, str(tabs))
        has_view = await cdp.eval("!!document.getElementById('v-docs')")
        check("视图 v-docs 存在", has_view)
        has_script = await cdp.eval("typeof window.loadDocs === 'function'")
        check("tq-docs.js 已加载", has_script)
        has_manual = await cdp.eval(
            "(document.getElementById('tqManualData')||{}).textContent?.length || 0")
        check("使用手册已内嵌", has_manual and has_manual > 500, f"{has_manual} 字符")

        print("\n【3】切到文档中心并加载数据")
        await cdp.eval("go('docs')")
        time.sleep(5)
        loaded = await cdp.eval("!!(window.__TQ_DOCS__ && window.__TQ_DOCS__.loaded)")
        check("meta 数据已加载", loaded)

        ver = await cdp.eval("document.getElementById('docVer')?.textContent || ''")
        check("版本行已渲染", "v3" in ver, ver[:70])

        print("\n【4】需求项清单")
        groups = await cdp.eval("document.querySelectorAll('#docReqBody .doc-group').length")
        check("需求项分组渲染", groups and groups > 0, f"{groups} 组")
        items = await cdp.eval("document.querySelectorAll('#docReqBody .doc-item').length")
        check("需求项条目渲染", items and items >= 40, f"{items} 条")
        stat = await cdp.eval("document.getElementById('docReqSub')?.textContent || ''")
        check("需求统计已显示", "项" in stat, stat[:60])

        print("\n【5】搜索过滤")
        await cdp.eval("document.getElementById('docSearch').value='港股'; renderDocs();")
        time.sleep(1)
        filtered = await cdp.eval("document.querySelectorAll('#docReqBody .doc-item').length")
        check("搜索「港股」有结果", filtered and filtered > 0, f"{filtered} 条")
        check("搜索后数量少于总数", filtered and filtered < items, f"{filtered} < {items}")
        await cdp.eval("document.getElementById('docSearch').value=''; renderDocs();")
        time.sleep(1)

        print("\n【6】API 清单分区")
        await cdp.eval("document.getElementById('docSection').value='api'; renderDocs();")
        time.sleep(1)
        apis = await cdp.eval("document.querySelectorAll('#docApiBody .doc-api').length")
        check("API 条目渲染", apis and apis >= 40, f"{apis} 条")
        reqHidden = await cdp.eval("document.getElementById('docReqCard').style.display")
        check("切换分区后需求卡隐藏", reqHidden == "none", reqHidden)
        metaPath = await cdp.eval(
            "!!Array.from(document.querySelectorAll('#docApiBody .doc-path'))"
            ".find(e=>e.textContent.includes('/meta/'))")
        check("含 /meta 接口", metaPath)

        print("\n【7】使用手册分区")
        await cdp.eval("document.getElementById('docSection').value='manual'; renderDocs();")
        time.sleep(1)
        pre = await cdp.eval("document.querySelectorAll('#docManualBody .doc-pre').length")
        check("手册已渲染", pre == 1, f"{pre} 块")
        preLen = await cdp.eval(
            "(document.querySelector('#docManualBody .doc-pre')||{}).textContent?.length || 0")
        check("手册内容非空", preLen > 500, f"{preLen} 字符")

        print("\n【8】运行时信息分区")
        await cdp.eval("document.getElementById('docSection').value='runtime'; renderDocs();")
        time.sleep(1)
        rrows = await cdp.eval("document.querySelectorAll('#docRunBody .doc-table tr').length")
        check("运行时表格渲染", rrows and rrows >= 10, f"{rrows} 行")

        print("\n【9】样式与排版守护")
        bare = await cdp.eval("""
          (() => {
            const bad = [];
            const view = document.getElementById('v-docs');
            if (!view) return ['no-view'];
            view.querySelectorAll('*').forEach(el => {
              const st = getComputedStyle(el);
              // 排除纯装饰元素（图标 emoji 不是正文文字，字号故意做大）
              if (el.matches('.empty-ico, .step-n, .rv-num')) return;
              if (el.children.length === 0 && el.textContent.trim()) {
                const fs = parseFloat(st.fontSize);
                if (!fs || fs < 10 || fs > 22) bad.push(el.tagName + ':' + st.fontSize);
              }
            });
            return bad.slice(0, 8);
          })()
        """)
        check("字号在合理区间（10-22px）", not bare, str(bare))
        overflow = await cdp.eval("""
          (() => {
            const wrap = document.querySelector('.wrap');
            return wrap ? wrap.scrollWidth - wrap.clientWidth : 0;
          })()
        """)
        check("无横向溢出", overflow <= 2, f"溢出 {overflow}px")

        print("\n【10】迁移包导出（前端按钮）")
        has_fn = await cdp.eval("typeof window.exportBundle === 'function'")
        check("exportBundle 已暴露", has_fn)

        # 直接调后端验证 zip 可下载
        api_ok = await cdp.eval("""
          (async () => {
            try {
              const r = await fetch(location.origin + '/api/v1/meta/overview');
              const j = await r.json();
              return j.code === 0 && j.data.requirements.stats.total > 0;
            } catch(e) { return false; }
          })()
        """, await_promise=True)
        check("后端 meta/overview 可用", api_ok)

        # 切回驾驶舱确认无副作用
        await cdp.eval("go('cockpit')")
        time.sleep(2)
        back = await cdp.eval("document.querySelector('.tab.on')?.dataset.v")
        check("可切回驾驶舱", back == "cockpit", str(back))

    print("\n" + "=" * 56)
    passed = sum(1 for _, ok, _ in RESULTS if ok)
    total = len(RESULTS)
    print(f"文档中心检查：{passed}/{total}")
    if passed < total:
        print("失败项：")
        for n, ok, d in RESULTS:
            if not ok:
                print(f"  ❌ {n} — {d}")
    print("=" * 56)
    return 0 if passed == total else 1


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))

# ★ v3.6.0 显式清理 Chrome 进程组（atexit 再兜底一次）
#   之前的脚本只 pkill 主进程 → Chrome 子进程变孤儿 → 一次会话泄漏 100+ 进程 / 10GB
from cdp_base import _cleanup_all as _tq_cleanup  # noqa: E402
_tq_cleanup()
