"""新闻讯息 · 采集层（扩展版）。

采集链路：
    1. **聚合站 newsnow**（newsnow.busiyi.world）——主力源，25 站一次覆盖。
       一次请求拿一站榜单，字段最全：title / url / extra.info（热度）/
       extra.hover（摘要）/ pubDate。**必须带浏览器 UA**，否则 403。
    2. **历史存档 dataxapi**（知乎热榜）+ **weibotop**（微博热搜）——按日期取，
       需要 Playwright 渲染（前端渲染 + JSON-LD）。

写入工作台统一库 `news_hotlist`（热榜）+ `news_sources`（来源索引）。

**不引入任何品牌名**；采不到就返回空，渲染层如实标「本期暂无」。
"""
from __future__ import annotations

import json
import re
import sys
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

from .sources_map import (
    AGGR,
    ARCH,
    NEWSNOW_SOURCES,
    PER_SOURCE_LIMIT,
    WEIBO_ARCH,
    site_name,
    source_home,
)

UA = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36")

# 采集站（原项目就用的这两个聚合站，直连知乎/微博会 403）
ZHIHU_TPL = "https://dataxapi.com/zh/tools/hot-search/zhihu/{date}/"
WEIBO_TPL = "https://www.weibotop.cn/daily/{date}"

NEWSNOW_API = "https://newsnow.busiyi.world/api/s?id={sid}"

CHROME_PATH = "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"

# 网络超时（秒）
HTTP_TIMEOUT = 15


# ---------------------------------------------------------------- 底层取数


def _http_json(url: str, timeout: int = HTTP_TIMEOUT) -> Any:
    """带 UA 取 JSON。失败返回 None（不抛）。"""
    req = urllib.request.Request(
        url, headers={"User-Agent": UA, "Accept": "application/json,*/*",
                      "Referer": "https://newsnow.busiyi.world/"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            raw = r.read().decode("utf-8", errors="ignore")
    except (urllib.error.URLError, OSError, TimeoutError) as e:
        print(f"  !! 取数失败 {url}: {e}", file=sys.stderr)
        return None
    try:
        return json.loads(raw)
    except json.JSONDecodeError:
        return None


def _playwright():
    from playwright.sync_api import sync_playwright
    return sync_playwright()


def render_html(url: str, timeout: int = 45000) -> tuple[int, str]:
    """用 Playwright 渲染页面并拿 HTML（历史存档站需要）。"""
    with _playwright() as pw:
        kwargs: dict[str, Any] = {"headless": True, "args": ["--no-sandbox"]}
        if Path(CHROME_PATH).exists():
            kwargs["executable_path"] = CHROME_PATH
        browser = pw.chromium.launch(**kwargs)
        ctx = browser.new_context(
            user_agent=UA, viewport={"width": 1440, "height": 2400}, locale="zh-CN")
        page = ctx.new_page()
        try:
            resp = page.goto(url, wait_until="domcontentloaded", timeout=timeout)
            status = resp.status if resp else 0
            page.wait_for_timeout(3500)
            return status, page.content()
        except Exception as e:            # noqa: BLE001
            print(f"  !! 渲染失败 {url}: {e}", file=sys.stderr)
            return 0, ""
        finally:
            browser.close()


# ---------------------------------------------------------------- JSON-LD 解析


def _jsonld_items(html: str) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """从所有 <script type=application/ld+json> 里找 ItemList。"""
    for s in re.findall(r"<script[^>]*>([\s\S]*?)</script>", html):
        st = s.strip()
        if not st.startswith("{"):
            continue
        try:
            d = json.loads(st)
        except Exception:                # noqa: BLE001
            continue
        nodes = d.get("@graph", []) if isinstance(d, dict) else []
        for node in nodes:
            if node.get("@type") == "ItemList":
                return node.get("itemListElement", []), node
        if isinstance(d, dict) and d.get("@type") == "ItemList":
            return d.get("itemListElement", []), d
    return [], {}


def extract_zhihu(html: str) -> list[dict[str, Any]]:
    """知乎热榜：JSON-LD @graph 里 ItemList，30 条，无热度值。"""
    items, _ = _jsonld_items(html)
    out = []
    for i, it in enumerate(items, 1):
        if not isinstance(it, dict):
            continue
        title = str(it.get("name") or "").strip()
        if not title:
            continue
        out.append({
            "position": int(it.get("position") or i),
            "title": title,
            "url": str(it.get("url") or ""),
            "heat": "",
            "heat_num": None,
        })
    return out


def extract_weibo(html: str) -> list[dict[str, Any]]:
    """微博热搜：标题来自 JSON-LD，热度从 <li> 区块里取。"""
    items, _ = _jsonld_items(html)
    # 先剥掉 React 注释，否则 '峰值 <!-- -->278.8万' 取不到
    clean = html.replace("<!-- -->", "")
    # 每个榜单 li：从 <li ...> 到下一个 </li>
    lis = re.findall(r"<li\b[^>]*>([\s\S]*?)</li>", clean)
    heat_map: dict[str, str] = {}
    for blk in lis:
        m_ttl = re.search(r'<div class="truncate[^"]*">([^<]+)</div>', blk)
        m_heat = re.search(r"峰值\s*([\d.]+)\s*万", blk)
        if m_ttl and m_heat:
            heat_map[m_ttl.group(1).strip()] = f"{m_heat.group(1)}万"

    # 「全天综合榜首」卡片
    top_title = top_heat = ""
    m_top = re.search(r'id="daily-top-topic"[^>]*>([^<]+)</h2>([\s\S]{0,900}?)'
                       r"<span[^>]*>([\d.]+万)</span>", clean)
    if m_top:
        top_title = m_top.group(1).strip()
        top_heat = m_top.group(3)

    out = []
    for i, it in enumerate(items, 1):
        if not isinstance(it, dict):
            continue
        title = str(it.get("name") or "").strip()
        if not title:
            continue
        heat = heat_map.get(title, "")
        if not heat and title == top_title:
            heat = top_heat
        hn = float(heat[:-1]) if heat else None
        out.append({
            "position": int(it.get("position") or i),
            "title": title,
            "url": str(it.get("url") or ""),
            "heat": heat,
            "heat_num": hn,
        })
    return out


# ---------------------------------------------------------------- 聚合站解析


def _clean_text(s: Any) -> str:
    """把聚合站的各种摘要字段压成一段干净中文。"""
    if s is None or s is False:
        return ""
    if isinstance(s, list):
        parts = [_clean_text(x) for x in s]
        return " ".join(p for p in parts if p).strip()
    t = str(s).strip()
    if not t or t in ("false", "true", "null"):
        return ""
    # 去掉热度前缀
    t = re.sub(r"^热度[:：]\s*", "", t)
    t = re.sub(r"\s+", " ", t)
    return t.strip()


def extract_aggr(payload: Any) -> list[dict[str, Any]]:
    """newsnow 响应 → 条目列表。

    兼容两种形状：
        {"items": [{title,url,extra:{info,hover}}]}
        {"list":  [{index,title,url,hot_value,extra:{info,timestamp}}]}
    """
    if not isinstance(payload, dict):
        return []
    raw = payload.get("items")
    if not isinstance(raw, list):
        raw = payload.get("list")
    if not isinstance(raw, list):
        return []

    out: list[dict[str, Any]] = []
    for i, it in enumerate(raw, 1):
        if not isinstance(it, dict):
            continue
        title = str(it.get("title") or "").strip()
        if not title:
            continue
        extra = it.get("extra")
        if not isinstance(extra, dict):
            extra = {}
        info = _clean_text(extra.get("info"))
        hover = _clean_text(extra.get("hover"))
        # 摘要优先用 hover（正文摘要），其次 info（热度文字）
        summary = hover or info
        heat = ""
        m = re.search(r"([\d.]+)\s*万热度", info)
        if m:
            heat = f"{m.group(1)}万"
        elif it.get("hot_value"):
            heat = str(it["hot_value"])
        out.append({
            "position": int(it.get("position") or it.get("index") or i),
            "title": title,
            "url": str(it.get("url") or ""),
            "heat": heat,
            "heat_num": None,
            "summary": summary,
            "pub_date": str(it.get("pubDate") or extra.get("timestamp") or ""),
        })
    return out


def collect_aggr_source(source_id: str,
                        limit: int = PER_SOURCE_LIMIT) -> list[dict[str, Any]]:
    """采一个 newsnow 源。失败返回空列表（不抛）。"""
    payload = _http_json(NEWSNOW_API.format(sid=source_id))
    items = extract_aggr(payload)
    if not items:
        return []
    out = []
    for it in items[:limit]:
        it = dict(it)
        it["source_id"] = source_id
        it["source_name"] = site_name(source_id)
        it["section"] = NEWSNOW_SOURCES.get(source_id, ("china", "", ""))[0]
        it["home"] = source_home(source_id)
        out.append(it)
    return out


def collect_aggr_all(limit: int = PER_SOURCE_LIMIT,
                     sources: list[str] | None = None) -> list[dict[str, Any]]:
    """采全部登记源。任一站失败不影响其它站。"""
    ids = sources or list(NEWSNOW_SOURCES.keys())
    out: list[dict[str, Any]] = []
    ok = 0
    for sid in ids:
        rows = collect_aggr_source(sid, limit)
        if rows:
            ok += 1
            print(f"  {site_name(sid):<12} {len(rows):>3} 条")
        else:
            print(f"  {site_name(sid):<12}  —— 采不到（如实留空）")
        out.extend(rows)
        time.sleep(0.25)
    print(f"  → 聚合站合计 {len(out)} 条，来自 {ok}/{len(ids)} 站")
    return out


# ---------------------------------------------------------------- 历史存档


def collect_hot(captured_date: str) -> dict[str, list[dict[str, Any]]]:
    """采一轮历史存档热榜（知乎 + 微博）。任一站失败不影响另一站。"""
    result: dict[str, list[dict[str, Any]]] = {"weibo": [], "zhihu": []}

    status, html = render_html(ZHIHU_TPL.format(date=captured_date))
    if status and html:
        result["zhihu"] = extract_zhihu(html)
        print(f"  知乎热榜 {len(result['zhihu'])} 条 (HTTP {status})")
    else:
        print("  !! 知乎热榜采集失败", file=sys.stderr)

    time.sleep(2)

    status, html = render_html(WEIBO_TPL.format(date=captured_date))
    if status and html:
        result["weibo"] = extract_weibo(html)
        print(f"  微博热搜 {len(result['weibo'])} 条 (HTTP {status})")
    else:
        print("  !! 微博热搜采集失败", file=sys.stderr)

    return result


# ---------------------------------------------------------------- 底稿


def load_content(content_path: Path) -> dict[str, Any]:
    """读采集底稿 JSON。"""
    return json.loads(Path(content_path).read_text(encoding="utf-8"))


def load_images_map(images_path: Path) -> dict[str, Any]:
    if not Path(images_path).exists():
        return {}
    return json.loads(Path(images_path).read_text(encoding="utf-8"))


def collect_sources(content: dict[str, Any]) -> list[dict[str, Any]]:
    """从底稿里把所有 src_links 收拢成来源清单。"""
    out: list[dict[str, Any]] = []
    seen: set[str] = set()

    def walk(node: Any, section: str) -> None:
        if isinstance(node, dict):
            sec = section
            if node.get("title"):
                sec = str(node.get("title"))[:30]
            for link in node.get("src_links") or []:
                url = str(link.get("url") or "").strip()
                if not url or url in seen:
                    continue
                seen.add(url)
                out.append({
                    "site": _site_of(url, link.get("label", "")),
                    "grade": _grade_of(str(node.get("src") or "")),
                    "title": link.get("label", ""),
                    "url": url,
                    "section": sec,
                    "published_at": "",
                })
            for k, v in node.items():
                if k in ("src_links",):
                    continue
                walk(v, sec)
        elif isinstance(node, list):
            for v in node:
                walk(v, section)

    walk(content, "")
    return out


def _site_of(url: str, label: str = "") -> str:
    """从 URL 猜站点名。"""
    m = re.match(r"https?://([^/]+)", url)
    host = m.group(1) if m else ""
    host = host.replace("www.", "").lower()
    known = {
        "zhihu.com": "知乎",
        "weibo.com": "微博",
        "weibotop.cn": "微博热榜",
        "dataxapi.com": "知乎热榜",
        "ce.cn": "中国经济网",
        "xinhuanet.com": "新华社",
        "news.cn": "新华社",
        "people.com.cn": "人民网",
        "cctv.com": "央视网",
        "huanqiu.com": "环球网",
        "sohu.com": "搜狐",
        "sina.com.cn": "新浪",
        "163.com": "网易",
        "qq.com": "腾讯新闻",
        "gov.cn": "政府网",
        "cs.com.cn": "中证网",
        "stcn.com": "证券时报",
        "jiuyangongshe.com": "韭研公社",
        "sinotrade.com.cn": "新华财经",
        "cls.cn": "财联社",
        "wallstreetcn.com": "华尔街见闻",
        "jin10.com": "金十数据",
        "xueqiu.com": "雪球",
        "ithome.com": "IT之家",
        "thepaper.cn": "澎湃新闻",
        "aihot.news": "AIHOT",
        "solidot.org": "Solidot",
        "fastbull.cn": "法布财经",
        "ithome.com": "IT之家",
        "newsnow.busiyi.world": "聚合快报",
        "sputniknews.cn": "卫星通讯社",
        "bilibili.com": "哔哩哔哩",
        "douyin.com": "抖音",
        "iqiyi.com": "爱奇艺",
        "v2ex.com": "V2EX",
        "pcbeta.com": "远景论坛",
        "ycombinator.com": "Hacker News",
        "freebuf.com": "Freebuf",
        "10jqka.com.cn": "同花顺",
        "eastmoney.com": "东方财富",
        "hexun.com": "和讯",
        "csrc.gov.cn": "证监会",
        "pbc.gov.cn": "央行",
        "ndrc.gov.cn": "发改委",
        "mof.gov.cn": "财政部",
        "mofcom.gov.cn": "商务部",
        "gov.cn": "中国政府网",
        "miit.gov.cn": "工信部",
        "stats.gov.cn": "国家统计局",
        "samr.gov.cn": "市场监管总局",
    }
    if host in known:
        return known[host]
    for k, v in known.items():
        if host.endswith(k):
            return v
    return label or host or "未标注"


def _grade_of(src_text: str) -> str:
    """从来源行判定分级。"""
    if "[官]" in src_text:
        return "官"
    if "[权威]" in src_text:
        return "权威"
    if "[二手]" in src_text:
        return "二手"
    return ""


# ================================================================
# ★ 正文摘要增强（2026-12-01）
# ================================================================
# 用户原话：
# > 「现在内容变得非常的少，而且很多甚至都只是标题」
#
# 根因：newsnow 聚合站的 `hover` 字段**大部分源是空的**
#   （实测 130 条里只有 42 条有 → 32%）。
#   没有摘要 → 稿条只能显示标题 → 版面全是「一行标题 + 来源」。
#
# 解法：**回源抓原文页的 meta description**（og:description / description）。
#   这是原文自己写的摘要，不是编的。
#
# ★ 诚实性：抓不到就留空，**绝不用模型编**。
#   抓到的摘要会带上来源标注（``summary_source``）。

_META_PATTERNS = (
    r'<meta[^>]+name=["\']description["\'][^>]*content=["\']([^"\']+)["\']',
    r'<meta[^>]+content=["\']([^"\']+)["\'][^>]*name=["\']description["\']',
    r'<meta[^>]+property=["\']og:description["\'][^>]*content=["\']([^"\']+)["\']',
    r'<meta[^>]+content=["\']([^"\']+)["\'][^>]*property=["\']og:description["\']',
)


def _fetch_meta_description(url: str, timeout: int = 8) -> str:
    """抓原文页的摘要。失败返回空串。

    ★ 2026-12-02 增强：meta description 抓不到时，**回落到正文首段**。
      实测很多站点（澎湃、IT之家、财联社）根本不写 meta description，
      但正文第一段就是摘要 —— 只看 meta 会漏掉一大半。
    """
    if not url or not url.startswith("http"):
        return ""
    try:
        req = urllib.request.Request(url, headers={
            "User-Agent": ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
                           "AppleWebKit/537.36 (KHTML, like Gecko) "
                           "Chrome/124.0 Safari/537.36"),
            "Accept": "text/html,application/xhtml+xml",
            "Accept-Language": "zh-CN,zh;q=0.9",
        })
        with urllib.request.urlopen(req, timeout=timeout) as r:
            html = r.read(400_000).decode("utf-8", "replace")
    except Exception:       # noqa: BLE001 —— 抓不到就算了
        return ""
    for pat in _META_PATTERNS:
        m = re.search(pat, html, re.I)
        if m:
            txt = _clean_text(m.group(1))
            if len(txt) >= 12:
                return txt
    # ── 回落：取正文首段 ──
    txt = _extract_first_paragraph(html)
    if len(txt) >= 20:
        return txt[:200]
    return ""


# 常见的正文容器（按命中优先级）
_ARTICLE_PATTERNS = (
    r'<div[^>]+(?:id|class)=["\'][^"\']*(?:article|content|detail|main-text|'
    r'post-content|entry-content|art_content|news_txt|txt_con)[^"\']*["\'][^>]*>'
    r'(.*?)</div>\s*(?:</div>|<div)',
    r'<article[^>]*>(.*?)</article>',
)


def _extract_first_paragraph(html: str) -> str:
    """从 HTML 里取第一段有实义的正文。

    ★ 保守策略：只取**足够长**（≥24 字）的中文段落，
      避免把导航文字、版权声明、广告文案当成摘要。
    """
    # 先去掉 script/style
    body = re.sub(r"<(script|style|noscript)[^>]*>.*?</\1>", " ", html,
                  flags=re.S | re.I)
    # 找所有 <p>
    for m in re.finditer(r"<p[^>]*>(.*?)</p>", body, re.S | re.I):
        raw = m.group(1)
        txt = _clean_text(re.sub(r"<[^>]+>", "", raw))
        # 过滤：太短、太像导航/版权
        if len(txt) < 24:
            continue
        if any(k in txt for k in ("版权", "转载", "免责声明", "扫码", "关注我们",
                                  "点击查看", "责任编辑", "原标题", "举报",
                                  "更多精彩", "相关推荐", "上一篇", "下一篇")):
            continue
        if len(txt) > 400:
            txt = txt[:400]
        return txt
    return ""


def enrich_summaries(rows: list[dict[str, Any]], workers: int = 10,
                      limit: int = 0) -> int:
    """★ 给缺摘要的条目回源抓 meta description。

    用线程池并发（串行太慢 —— 130 条要好几分钟）。
    返回成功补上的条数。
    """
    targets = [r for r in rows
               if not str(r.get("summary") or "").strip() and r.get("url")]
    if limit:
        targets = targets[:limit]
    if not targets:
        return 0

    def _one(r: dict[str, Any]) -> bool:
        txt = _fetch_meta_description(str(r.get("url") or ""))
        if txt:
            r["summary"] = txt
            r["summary_source"] = "meta"
            return True
        return False

    n = 0
    with ThreadPoolExecutor(max_workers=workers) as ex:
        for ok in ex.map(_one, targets):
            if ok:
                n += 1
    return n
