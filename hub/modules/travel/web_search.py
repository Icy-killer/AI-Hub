"""出行游玩 · 网页搜索（Playwright 版，2026-12-03）。

**为什么必须用 Playwright**
---------------------------
实测（2026-12-03，本机）：
- ``urllib`` 直接请求 ``baidu.com/s`` → 只回 **2649 字节**的 JS 壳，
  **一条结果都没有**
- ``urllib`` 请求 ``cn.bing.com`` → 有结果，但**中文分词很差**，
  搜「小红书 成都 火锅」会返回「小游戏网站」
- ★ **浏览器渲染** → 百度正常出结果，而且带「精选笔记」（= 小红书笔记）

所以网页搜索走浏览器。

**能拿到的字段**
----------------
标题 + 链接 + 摘要。摘要里明确写了电话/评分/营业时间/人均的才填，
否则写「原文未提及」。

**小红书怎么接**
----------------
1. 百度结果里标题带「**精选笔记**」的，就是**小红书笔记**收录
   → 来源标「小红书（经百度收录）」，链接给到笔记原文
2. 链接本身是 ``xiaohongshu.com`` 的 → 直接标「小红书」
3. 用户配置了 Cookie（``travel.xhs_cookie``）→
   走 ``search_sources.search_xiaohongshu`` 的直连路径

★ 抓不到就在 ``messages`` 里写清楚，不静默。
"""
from __future__ import annotations

import asyncio
import glob
import os
import re
import urllib.parse
from typing import Any

_UA = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
       "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36")


def _chrome_path() -> str | None:
    pat = os.path.expanduser(
        "~/Library/Caches/ms-playwright/chromium_headless_shell-*/chrome-mac/"
        "headless_shell")
    hits = sorted(glob.glob(pat))
    return hits[-1] if hits else None


#: 页面内抽取脚本
_EXTRACT_JS = """
() => {
  const out = [];
  const isBing = !!document.querySelector('li.b_algo');
  // 必应优先：li.b_algo
  if (isBing) {
    for (const li of document.querySelectorAll('li.b_algo')) {
      const a = li.querySelector('h2 a[href]') || li.querySelector('a[href]');
      if (!a) continue;
      const p = li.querySelector('p');
      out.push({
        title: (a.innerText || '').trim(),
        href: a.getAttribute('href') || '',
        snippet: ((p && p.innerText) || '').trim().slice(0, 500)
      });
    }
    if (out.length) return out;
  }
  // 百度：h3 + 容器摘要
  const hs = Array.from(document.querySelectorAll('h3'));
  for (const h of hs) {
    const a = h.querySelector('a[href]');
    if (!a) continue;
    const title = (a.innerText || '').trim();
    if (!title) continue;
    // 摘要：往上找结果容器
    let box = h.closest('div[class*=result], div[class*=c-container], div.result') || h.parentElement;
    let snippet = '';
    let hops = 0;
    while (box && hops < 4) {
      const t = (box.innerText || '').trim();
      if (t.length > title.length + 20 && t.length < 900) { snippet = t.slice(title.length); break; }
      box = box.parentElement; hops++;
    }
    out.push({title, href: a.getAttribute('href') || '', snippet: snippet.slice(0, 500)});
  }
  // 必应：li.b_algo
  if (!out.length) {
    for (const li of document.querySelectorAll('li.b_algo')) {
      const a = li.querySelector('h2 a[href]');
      if (!a) continue;
      const p = li.querySelector('p');
      out.push({
        title: (a.innerText || '').trim(),
        href: a.getAttribute('href') || '',
        snippet: ((p && p.innerText) || '').trim().slice(0, 500)
      });
    }
  }
  return out;
}
"""


def _relevant(title: str, snippet: str, query: str) -> bool:
    """★ 2026-12-03 相关性校验。

    实测 bing 会返回**完全无关的广告/劫持页**
    （搜「小龙坎火锅 成都 锦江区」返回「腾讯手游助手下载」「搜狗输入法」）。
    → 标题+摘要里必须出现查询词的关键部分，否则丢弃。

    ★ 这是**诚实性**的一部分：宁可少给结果，也不给不相干的。
    """
    t = (title or "") + " " + (snippet or "")
    if not t.strip():
        return False
    # 查询词按空格拆，取「有意义」的词（≥2 字）
    toks = [x for x in re.split(r"[\s、，,]+", query or "") if len(x) >= 2]
    if not toks:
        return True
    # 至少命中一半的词（要求全部太严）
    hit = sum(1 for x in toks if x in t)
    return hit >= max(1, len(toks) // 2)


async def _scrape(query: str, engine: str, limit: int,
                  timeout_ms: int = 40000) -> list[dict[str, Any]]:
    exe = _chrome_path()
    if not exe:
        return []
    from playwright.async_api import async_playwright

    if engine == "baidu":
        url = "https://www.baidu.com/s?" + urllib.parse.urlencode({"wd": query})
    else:
        url = "https://cn.bing.com/search?" + urllib.parse.urlencode(
            {"q": query, "count": 20, "setlang": "zh-CN"})
    try:
        async with async_playwright() as p:
            browser = await p.chromium.launch(executable_path=exe, headless=True)
            try:
                ctx = await browser.new_context(
                    user_agent=_UA, viewport={"width": 1440, "height": 900},
                    locale="zh-CN")
                page = await ctx.new_page()
                await page.goto(url, wait_until="domcontentloaded",
                                timeout=timeout_ms)
                await page.wait_for_timeout(4500)
                rows = await page.evaluate(_EXTRACT_JS)
            finally:
                await browser.close()
    except Exception:       # noqa: BLE001
        return []
    # ★ 相关性过滤（去掉广告/劫持页）
    rows = [r for r in rows if _relevant(str(r.get("title") or ""),
                                          str(r.get("snippet") or ""), query)]
    return rows[:limit]


async def _resolve_baidu_links(page_hrefs: list[str],
                                timeout_ms: int = 30000) -> dict[str, str]:
    """把百度 ``/link?url=`` 跳转链接解析成真实 URL。

    实测：百度的 ``http://www.baidu.com/link?url=xxx`` 是 302 跳转，
    直接读 ``Location`` 头就能拿到真实地址（不需要开浏览器）。
    """
    import urllib.request
    out: dict[str, str] = {}
    for href in page_hrefs[:14]:
        if not href.startswith("http"):
            continue
        if "baidu.com/link?" in href:
            try:
                req = urllib.request.Request(href, headers={"User-Agent": _UA})
                with urllib.request.urlopen(req, timeout=timeout_ms // 1000
                                           or 10) as r:
                    out[href] = r.geturl()
            except Exception:       # noqa: BLE001
                out[href] = href
        else:
            out[href] = href
    return out


def search(query: str, limit: int = 10,
           engines: tuple[str, ...] = ("baidu", "bing")
           ) -> tuple[list[dict[str, Any]], list[str]]:
    """网页搜索。

    返回 ``(结果列表, 说明列表)``。说明里会写每个引擎的成败。
    """
    q = (query or "").strip()
    if not q:
        return [], ["关键词为空"]
    rows: list[dict[str, Any]] = []
    msgs: list[str] = []
    seen: set[str] = set()

    for eng in engines:
        got = asyncio.run(_scrape(q, eng, limit=limit * 2))
        if not got:
            msgs.append(f"{eng}：没抓到结果")
            continue
        # 解析百度跳转链接
        if eng == "baidu":
            hrefs = [g.get("href") or "" for g in got]
            resolved = asyncio.run(_resolve_baidu_links(hrefs))
            for g in got:
                g["href"] = resolved.get(g.get("href") or "", g.get("href") or "")
        n = 0
        for g in got:
            url = g.get("href") or ""
            title = (g.get("title") or "").strip()
            if not title or not url.startswith("http"):
                continue
            key = url.split("?")[0]
            if key in seen:
                continue
            seen.add(key)
            rows.append({"title": title, "url": url,
                         "snippet": (g.get("snippet") or "").strip(),
                         "engine": eng})
            n += 1
            if len(rows) >= limit:
                break
        msgs.append(f"{eng}：{n} 条")
        if len(rows) >= limit:
            break
    return rows, msgs
