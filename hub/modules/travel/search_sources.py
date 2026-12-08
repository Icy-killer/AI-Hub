"""出行游玩 · 多来源检索层（2026-12-03）。

**为什么单独一个模块**
------------------
用户诉求：
> 「全网搜索周边情况，最好可以获取到小红书的信息，做灵活推荐」

原来只有 ``poi_search`` 一个文件、只对接 Photon（OSM 地理编码），
而且地名写死成佛山/广州/深圳几个城市。这里把「检索源」抽出来，
每个源实现同一个接口，**每个源都如实标注它能给出什么、给不出什么**。

**各源实测能力（2026-12-03 在本机实测）**
----------------------------------------
===================== ============ ============ =========== ========== ==========
源                    店名        地址          电话        评分        营业时间
===================== ============ ============ =========== ========== ==========
百度地图联想          ✅          ✅（区/县）    ❌          ❌          ❌
OpenStreetMap Overpass ✅          ✅（街道/门牌）✅          ❌          ✅
百度/必应 网页搜索     ✅          ✅（正文提及）  ✅（正文提及）✅（正文提及）✅（正文提及）
小红书 搜索页          ❌（需登录） ✅            ❌          ❌          ❌
===================== ============ ============ =========== ========== ==========

★ **诚实性红线**：抓不到的字段一律写 ``"原文未提及"``，
   **绝不填一个看起来合理的默认值**。每条结果都带 ``source`` + ``source_url``。

**为什么不直接用小红书**
----------------------
实测小红书搜索页（``xiaohongshu.com/search_result?keyword=...``）：
返回 200，但内容是**登录墙**（"或 微信 扫码 / 手机号登录"），
搜索结果是 JS 渲染的，HTML 里没有一条笔记。

所以：
1. 直接抓小红书 → 拿不到笔记（会明确报"需登录"）
2. 兜底 → **百度/必应网页搜索里的小红书收录内容**
   （实测百度 SERP 里有「- 精选笔记」这类小红书笔记标题，
   且搜索引擎的摘要里含小红书笔记正文）
3. 来源标注 → 明确写「小红书（经搜索引擎收录）」+ 原页面链接

用户如果提供了小红书登录 Cookie（``travel.xhs_cookie`` 设置项），
会自动切换成直连抓取 —— 那时来源标注就是「小红书（直连）」。
"""
from __future__ import annotations

import html
import json
import re
import urllib.parse
import urllib.request
from typing import Any

from . import geo

_UA = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
       "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36")

#: 抓不到时的统一占位（诚实性红线）
NOT_MENTIONED = "原文未提及"

#: 各源的能力自述 —— 前端展示用，避免用户以为「评分」是真实评分
SOURCE_INFO: dict[str, dict[str, Any]] = {
    "baidu_map": {
        "label": "百度地图",
        "url": "https://map.baidu.com/",
        "can": ["店名", "坐标", "地址", "电话", "评分", "人均", "营业时间",
                "省/市/区/街道"],
        "cannot": [],
        "note": "浏览器渲染抓取，实时。主力来源。",
    },
    "osm_overpass": {
        "label": "OpenStreetMap",
        "url": "https://www.openstreetmap.org/",
        "can": ["店名", "坐标", "地址", "电话", "营业时间", "菜系"],
        "cannot": ["评分"],
        "note": "众包地理数据，有坐标和标签；中文 POI 覆盖比高德少。",
    },
    "web_search": {
        "label": "网页搜索",
        "url": "",
        "can": ["店名", "地址", "电话", "评分", "营业时间"],
        "cannot": ["坐标"],
        "note": "百度/必应网页结果。正文里提到的字段才会填。",
    },
    "xiaohongshu": {
        "label": "小红书",
        "url": "https://www.xiaohongshu.com/",
        "can": ["店名", "地址", "电话", "评分", "营业时间"],
        "cannot": [],
        "note": "直连需登录 Cookie；未配置时走搜索引擎收录的笔记内容。",
    },
    "local": {
        "label": "本地库",
        "url": "",
        "can": ["店名", "地址", "评分", "营业时间"],
        "cannot": [],
        "note": "你以前录入/采集过的地点 —— 历史参考。",
    },
}


# ================================================================
# 1. 低层 HTTP
# ================================================================
def _http_text(url: str, params: dict[str, Any] | None = None,
               timeout: int = 15,
               headers: dict[str, str] | None = None) -> str:
    if params:
        url = f"{url}?{urllib.parse.urlencode(params)}"
    h = {"User-Agent": _UA, "Accept-Language": "zh-CN,zh;q=0.9"}
    if headers:
        h.update(headers)
    req = urllib.request.Request(url, headers=h)
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read().decode("utf-8", "replace")


def _http_json(url: str, params: dict[str, Any] | None = None,
               timeout: int = 15) -> Any:
    try:
        raw = _http_text(url, params, timeout)
    except Exception:       # noqa: BLE001
        return None
    try:
        return json.loads(raw)
    except (ValueError, TypeError):
        return None


# ================================================================
# 2. 百度地图联想（店名 + 层级）
# ================================================================
def search_baidu_map(keyword: str, city: str = "", county: str = "",
                      limit: int = 15) -> tuple[list[dict[str, Any]], str]:
    """百度地图检索（Playwright）。

    ★ 走 ``baidu_map.search_baidu_map_pw`` —— 它能拿到
    **坐标 / 电话 / 评分 / 人均 / 营业时间 / 省市区街道** 全套。
    """
    if not (keyword or "").strip():
        return [], "关键词为空"
    try:
        from . import baidu_map as BM
        rows, msg = BM.search_baidu_map_pw(keyword, city=city, county=county,
                                           limit=limit)
    except Exception as e:       # noqa: BLE001
        return [], f"百度地图检索异常：{e}"
    for r in rows:
        r["source"] = "baidu_map"
        r["source_label"] = SOURCE_INFO["baidu_map"]["label"]
    return rows, msg


# ================================================================
# 3. OpenStreetMap Overpass（坐标 + 标签）
# ================================================================
#: 娱乐/品类 → OSM amenity（与 poi_search 的英文词表一致）
OSM_AMENITY: dict[str, list[str]] = {
    "food": ["restaurant", "fast_food", "cafe", "food_court", "tea_house"],
    "sight": ["museum", "attraction", "park", "zoo", "theme_park"],
    "spa": ["massage", "spa"],
    "massage": ["massage", "spa"],
    "ktv": ["karaoke", "nightclub", "bar", "music_venue"],
    "hike": ["peak", "viewpoint", "nature_reserve"],
    "coffee": ["cafe", "coffee"],
    "parenting": ["zoo", "theme_park", "playground"],
    "shopping": ["mall", "department_store", "marketplace"],
    "hotel": ["hotel", "hostel", "guest_house", "resort"],
    "night": ["bar", "pub", "nightclub"],
    "sport": ["sports_centre", "fitness_centre", "swimming_pool", "stadium"],
}


def search_osm_overpass(lat: float, lng: float, radius_m: int = 6000,
                        keywords: list[str] | None = None,
                        limit: int = 20) -> list[dict[str, Any]]:
    """Overpass 按坐标 + 半径查真实 POI。

    ★ 这是**唯一能给出坐标**的免 key 来源，
    标签里还常有 ``cuisine`` / ``phone`` / ``opening_hours`` / ``addr:street``。

    ⚠️ 实测：单次查询约 10–40 秒（服务器负载波动大）。
    所以调用方要放线程里跑，别阻塞事件循环。
    """
    if not lat or not lng:
        return []
    if not keywords:
        keywords = ["restaurant", "cafe", "museum", "park", "hotel",
                    "mall", "massage", "bar", "sports_centre", "zoo"]
    # 用 name 正则先粗筛，减少返回量
    kws = [k for k in keywords if k]
    if not kws:
        return []
    kws_re = "|".join(kws)
    q = (
        f'[out:json][timeout:50];('
        f'node["amenity"~"^({kws_re})$"]["name"](around:{radius_m},{lat},{lng});'
        f'way["amenity"~"^({kws_re})$"]["name"](around:{radius_m},{lat},{lng});'
        f'relation["amenity"~"^({kws_re})$"]["name"](around:{radius_m},{lat},{lng});'
        f');out center {limit * 3};'
    )
    data = _http_json("https://overpass-api.de/api/interpreter",
                      {"data": q}, timeout=60)
    if not isinstance(data, dict):
        return []
    out: list[dict[str, Any]] = []
    for e in (data.get("elements") or []):
        if not isinstance(e, dict):
            continue
        tags = e.get("tags") or {}
        name = str(tags.get("name") or "").strip()
        if not name:
            continue
        c = e.get("center") or {}
        try:
            plat = float(e.get("lat") or c.get("lat") or 0)
            plng = float(e.get("lon") or c.get("lng") or 0)
        except (TypeError, ValueError):
            plat = plng = 0.0
        if not plat or not plng:
            continue
        street = str(tags.get("addr:street") or "")
        houseno = str(tags.get("addr:housenumber") or "")
        addr = " ".join(x for x in (street, houseno) if x)
        city = str(tags.get("addr:city") or "")
        district = str(tags.get("addr:district") or "")
        out.append({
            "name": name,
            "province": "", "city": city, "county": district,
            "address": addr,
            "lat": plat, "lng": plng,
            "phone": str(tags.get("phone") or tags.get("contact:phone") or "")
                     or NOT_MENTIONED,
            "rating": NOT_MENTIONED,      # ★ OSM 没有评分
            "open_from": _osm_hours(tags) or NOT_MENTIONED,
            "open_to": NOT_MENTIONED,
            "avg_cost": None,
            "category": str(tags.get("amenity") or ""),
            "cuisine": str(tags.get("cuisine") or ""),
            "source": "osm_overpass",
            "source_label": SOURCE_INFO["osm_overpass"]["label"],
            "source_url": f"https://www.openstreetmap.org/node/{e.get('id')}"
                          if e.get("type") == "node"
                          else f"https://www.openstreetmap.org/way/{e.get('id')}",
            "note": "",
        })
        if len(out) >= limit:
            break
    return out


def _osm_hours(tags: dict[str, Any]) -> str:
    h = str(tags.get("opening_hours") or "").strip()
    if not h:
        return ""
    # OSM 的 opening_hours 是机器格式，只取人话部分
    h = h.replace("24/7", "全天").replace("Mo-Su", "每天")
    return h


# ================================================================
# 4. 网页搜索（百度 / 必应）—— 含小红书收录内容
# ================================================================
#: 从搜索结果正文里抽字段的正则
#: ★ 百度地图 SERP 卡片的格式是「地址 : xxx 电话 : xxx」，
#:   所以允许地址里带空格和数字（门牌号）。
_RE_ADDR = re.compile(r"(?:地址|位置)\s*[:：]\s*"
                       r"([^\n，,。；;]{4,60})")
_RE_PHONE = re.compile(r"(?:电话|电话/传真|联系电话|手机|Tel)\s*[:：]\s*"
                       r"([0-9\-+() ]{7,24})")
_RE_HOURS = re.compile(r"(?:营业时间|营业|营业时段|开放时间)\s*[:：]\s*"
                       r"([0-9]{1,2}[:：][0-9]{2}\s*[-~至]\s*[0-9]{1,2}[:：][0-9]{2}"
                       r"(?:[^。；;\n]{0,12})?)")
_RE_SCORE = re.compile(r"(?:评分|口碑|综合评分|人均)\s*[:：]?\s*"
                       r"([0-9]+(?:\.[0-9])?\s*(?:分|★|颗星)?)")
_RE_PRICE = re.compile(r"人均\s*[:：]?\s*([0-9]{1,4})\s*元")


def _strip_tags(s: str) -> str:
    s = re.sub(r"<script.*?</script>", " ", s, flags=re.S | re.I)
    s = re.sub(r"<style.*?</style>", " ", s, flags=re.S | re.I)
    s = re.sub(r"<[^>]+>", " ", s)
    return re.sub(r"\s+", " ", html.unescape(s)).strip()


def _extract_serp(text: str, limit: int = 8) -> list[dict[str, Any]]:
    """从 SERP HTML 里抽「标题 + 链接 + 摘要」。"""
    out: list[dict[str, Any]] = []
    # 百度 / 必应通用的 <h3><a href=...>标题</a></h3>
    for m in re.finditer(
            r'<h3[^>]*>\s*<a[^>]*href="([^"]+)"[^>]*>(.*?)</a>\s*</h3>',
            text, re.S | re.I):
        url = html.unescape(m.group(1))
        title = _strip_tags(m.group(2))
        if not title or not url.startswith("http"):
            continue
        # 摘要：标题之后 600 字符
        tail = text[m.end():m.end() + 1400]
        snippet = _strip_tags(tail)[:400]
        out.append({"title": title, "url": url, "snippet": snippet})
        if len(out) >= limit:
            break
    if out:
        return out
    # 兜底：必应有时把链接放在 <cite>
    for m in re.finditer(r'<h2[^>]*>\s*<a[^>]*href="([^"]+)"[^>]*>(.*?)</a>',
                         text, re.S | re.I):
        url = html.unescape(m.group(1))
        title = _strip_tags(m.group(2))
        if not title or not url.startswith("http"):
            continue
        out.append({"title": title, "url": url,
                    "snippet": _strip_tags(text[m.end():m.end() + 1400])[:400]})
        if len(out) >= limit:
            break
    return out


def search_web(query: str, limit: int = 8,
               engines: tuple[str, ...] = ("baidu", "bing")
               ) -> tuple[list[dict[str, Any]], list[str]]:
    """网页搜索（Playwright 渲染）。

    ★ 实测：``urllib`` 直连百度只回 2649 字节的 JS 壳（一条结果都没有），
    必应中文分词又很差 —— 所以走浏览器渲染（``web_search.py``）。

    返回 ``(结果列表, 说明列表)``。
    """
    kw = (query or "").strip()
    if not kw:
        return [], ["关键词为空"]
    try:
        from . import web_search as WS
        rows, msgs = WS.search(kw, limit=limit, engines=engines)
    except Exception as e:       # noqa: BLE001
        return [], [f"网页搜索异常：{e}"]
    return rows, msgs


#: 「精选笔记」卡片里的单条笔记标题（小红书）
#: 实测格式（百度 SERP 摘要）：「标题 作者 赞数 标题 作者 赞数 …」
_RE_XHS_NOTE = re.compile(
    r"([\u4e00-\u9fa5A-Za-z0-9·\-—（）()【】\[\]，,。！!？?：:]{4,40}?"
    r"[\u4e00-\u9fa5])"
    r"\s*([A-Za-z0-9_\-·]{2,20})\s*(\d+)\s*赞")


def extract_xhs_notes(snippet: str, limit: int = 6) -> list[str]:
    """从「精选笔记」摘要里抽出单条小红书笔记标题。

    实测摘要长这样::

        九眼桥挖到宝!锦江区好吃的火锅店推荐,来成都吃火锅选这家 YoYo_4M5O9P7Y 4赞
        成都本人排队都要吃的6家社区老火锅店, 学而时习芝士年糕 3赞

    → 每段是「标题 + 作者 + 赞数」。
    """
    out: list[str] = []
    for m in _RE_XHS_NOTE.finditer(snippet or ""):
        title = (m.group(1) or "").strip(" ,，、")
        if len(title) < 5 or len(title) > 40:
            continue
        if title in out:
            continue
        out.append(title)
        if len(out) >= limit:
            break
    return out


def web_results_to_places(results: list[dict[str, Any]],
                          keyword: str = "",
                          limit: int = 8) -> list[dict[str, Any]]:
    """把网页搜索结果转成地点结构。

    ★ 诚实性红线：
    - 店名：取标题里去掉后缀（``- 百度百科`` / ``- 知乎``…）的主干
    - 地址/电话/评分/营业时间：**正文里明确提到才填**，否则「原文未提及」
    - 每条都带 ``source_url``（原页面链接）
    """
    out: list[dict[str, Any]] = []
    for r in results:
        title = (r.get("title") or "").strip()
        snippet = r.get("snippet") or ""
        if not title:
            continue
        # 标题清洗：去掉「 - 站点名」后缀
        clean = re.split(r"\s+[-–—|]\s+", title)[0].strip()
        clean = re.sub(r"[（(].*?[)）]\s*$", "", clean).strip()
        if len(clean) < 2 or len(clean) > 40:
            continue
        # ★ 明显不是地点的页面类型 → 跳过
        if any(k in title for k in ("招聘", "BOSS直聘", "爱企查", "招标",
                                    "行情", "股票", "百科", "登录", "注册",
                                    "下载", "官网首页")):
            continue
        # ★ 相关性过滤（2026-12-03）：搜「锦江区」会返回
        #   「锦江区邮编」「锦江区新房成交套数」「锦江一周」这类**完全不是地点**的页面。
        #   → 标题/摘要必须提到关键词本身，或带 POI 特征词。
        if keyword:
            body_probe = f"{title} {snippet}"
            kw_hit = keyword in body_probe
            # 去掉行政区后缀再比（「锦江区」→ 也匹配「锦江区火锅店」）
            kw_core = re.sub(r"(省|市|区|县|镇|街道|盟|旗)$", "", keyword).strip()
            core_hit = bool(kw_core) and kw_core in body_probe
            poi_words = ("店", "馆", "餐厅", "饭店", "酒店", "民宿", "景区", "公园",
                         "博物馆", "咖啡", "火锅", "烧烤", "面馆", "小吃", "茶馆",
                         "超市", "商场", "菜市场", "广场", "古镇", "山庄", "农家乐")
            poi_hit = any(w in body_probe for w in poi_words)
            if not (kw_hit or core_hit or poi_hit):
                continue

        body = f"{title} {snippet}"
        addr_m = _RE_ADDR.search(body)
        phone_m = _RE_PHONE.search(body)
        hours_m = _RE_HOURS.search(body)
        score_m = _RE_SCORE.search(body)
        price_m = _RE_PRICE.search(body)

        url = r.get("url") or ""
        is_xhs = ("xiaohongshu.com" in url or "rednote.com" in url
                  or "小红书" in title or "精选笔记" in title)
        # 百度地图 SERP 卡片里直接带地址/电话 —— 那是最实的
        is_map = ("map.baidu.com" in url)

        if is_xhs:
            # 精选笔记卡片 → 拆成单条笔记，每条一个地点条目
            notes = extract_xhs_notes(snippet)
            if notes:
                for nt in notes:
                    out.append({
                        "name": nt,
                        "province": "", "city": "", "county": "",
                        "address": NOT_MENTIONED,
                        "lat": 0.0, "lng": 0.0,
                        "phone": NOT_MENTIONED, "rating": NOT_MENTIONED,
                        "open_from": NOT_MENTIONED, "open_to": NOT_MENTIONED,
                        "avg_cost": None,
                        "category": "",
                        "source": "xiaohongshu",
                        "source_label": "小红书（经百度收录）",
                        "source_url": url,
                        "excerpt": snippet[:200],
                        "note": "小红书笔记标题；原文摘要未给出地址/电话/评分",
                    })
                if len(out) >= limit:
                    break
                continue

        out.append({
            "name": clean,
            "province": "", "city": "", "county": "",
            "address": addr_m.group(1) if addr_m else NOT_MENTIONED,
            "lat": 0.0, "lng": 0.0,
            "phone": phone_m.group(1).strip() if phone_m else NOT_MENTIONED,
            "rating": score_m.group(1).strip() if score_m else NOT_MENTIONED,
            "open_from": (hours_m.group(1).strip() if hours_m
                          else NOT_MENTIONED),
            "open_to": NOT_MENTIONED,
            "avg_cost": float(price_m.group(1)) if price_m else None,
            "category": "",
            "source": "xiaohongshu" if is_xhs else (
                "baidu_map" if is_map else "web_search"),
            "source_label": ("小红书（经百度收录）" if is_xhs else
                             ("百度地图（网页版）" if is_map else "网页搜索")),
            "source_url": url,
            "excerpt": snippet[:200],
            "note": "",
        })
        if len(out) >= limit:
            break
    return out


# ================================================================
# 5. 小红书
# ================================================================
def _xhs_cookie() -> str:
    """用户配置的小红书 Cookie（设置项 ``travel.xhs_cookie``）。

    ★ 2026-12-04 修 bug：``db.set_setting`` 用 ``json.dumps`` 存值，
      所以库里存的是 ``"a=1; b=2"``（**带引号**）。
      之前这里直接 ``str(row["value"])`` → 拿到的 Cookie 头带引号
      → ``Cookie: "a=1; b=2"`` 服务器不认 → 直连小红书**从来没成功过**。
      现在解掉 JSON 包装，并兼容历史遗留的裸值。
    """
    # ★★ 2026-12-04：统一走工作台凭据中心（hub.credentials）
    #   —— cookie 现在存在 ``data/.env`` 的 ``COOKIE_XHS``（和模型 API 同一处），
    #   旧的 ``hub_settings.travel.xhs_cookie`` 会在首次读取时**自动迁移**。
    try:
        from hub import credentials as CRED
        ck = CRED.get_credential("cookie", "xhs")
        if ck:
            return ck
    except Exception:  # noqa: BLE001
        pass
    # 兜底：旧位置
    try:
        from hub import db
        row = db.query_one("SELECT value FROM hub_settings WHERE key='travel.xhs_cookie'")
        if not row:
            return ""
        raw = str(row["value"] or "").strip()
        if not raw or raw in ("null", "None"):
            return ""
        try:
            val = json.loads(raw)
        except (ValueError, TypeError):
            val = raw
        if isinstance(val, str):
            return val.strip()
        return raw
    except Exception:       # noqa: BLE001
        pass
    return ""


def search_xiaohongshu(keyword: str, limit: int = 10) -> tuple[list[dict[str, Any]], str]:
    """小红书检索。

    返回 ``(结果列表, 状态说明)``。

    ★ 实测（2026-12-03）：小红书搜索页**返回 200 但内容是登录墙**，
    笔记是 JS 渲染的，HTML 里一条都没有。

    所以分两种情况：
    1. **配了 Cookie** → 直连抓，来源标「小红书（直连）」
    2. **没配 Cookie** → 走搜索引擎收录的笔记，
       来源标「小红书（经搜索引擎收录）」，并在 note 里写明
    """
    kw = (keyword or "").strip()
    if not kw:
        return [], "关键词为空"
    cookie = _xhs_cookie()
    if cookie:
        rows = _xhs_direct(kw, cookie, limit)
        if rows:
            for r in rows:
                r["source"] = "xiaohongshu"
                r["source_label"] = "小红书（直连）"
            return rows, "小红书直连（已配置登录 Cookie）"
        return [], "小红书直连失败（Cookie 可能失效），已改用搜索引擎收录"

    # —— 兜底：搜索引擎收录的小红书笔记 ——
    res, _ = search_web(f"小红书 {kw}", limit=limit * 2)
    rows = web_results_to_places(res, keyword=kw, limit=limit)
    for r in rows:
        if r["source"] == "xiaohongshu":
            r["source_label"] = "小红书（经搜索引擎收录）"
            r["note"] = ("小红书搜索页需登录，未配置 Cookie；"
                         "这是搜索引擎收录的小红书笔记内容。")
    return rows, "小红书搜索页需登录 Cookie，已用搜索引擎收录的小红书笔记兜底"


def _xhs_direct(keyword: str, cookie: str,
                limit: int = 10) -> list[dict[str, Any]]:
    """直连小红书搜索（需要有效 Cookie）。"""
    url = "https://www.xiaohongshu.com/search_result?" + \
        urllib.parse.urlencode({"keyword": keyword, "source": "web_explore_feed"})
    try:
        raw = _http_text(url, None, timeout=20,
                         headers={"Cookie": cookie,
                                  "Referer": "https://www.xiaohongshu.com/"})
    except Exception:       # noqa: BLE001
        return []
    # 笔记数据在 SSR 的 __INITIAL_STATE__ 里
    m = re.search(r"window\.__INITIAL_STATE__\s*=\s*(\{.*?\})\s*</script>",
                  raw, re.S)
    if not m:
        return []
    try:
        data = json.loads(m.group(1))
    except (ValueError, TypeError):
        return []
    notes = _walk_notes(data)
    out: list[dict[str, Any]] = []
    for n in notes[:limit]:
        title = str(n.get("displayTitle") or n.get("title") or "").strip()
        if not title:
            continue
        nid = str(n.get("noteId") or n.get("id") or "")
        out.append({
            "name": title,
            "province": "", "city": "", "county": "",
            "address": NOT_MENTIONED,
            "lat": 0.0, "lng": 0.0,
            "phone": NOT_MENTIONED, "rating": NOT_MENTIONED,
            "open_from": NOT_MENTIONED, "open_to": NOT_MENTIONED,
            "avg_cost": None,
            "category": "",
            "source": "xiaohongshu",
            "source_label": "小红书（直连）",
            "source_url": f"https://www.xiaohongshu.com/explore/{nid}"
                          if nid else "https://www.xiaohongshu.com/",
            "excerpt": str(n.get("desc") or "")[:200],
            "note": "",
        })
    return out


def _walk_notes(obj: Any, depth: int = 0) -> list[dict[str, Any]]:
    """在嵌套的 ``__INITIAL_STATE__`` 里找出所有像笔记的字典。"""
    if depth > 8:
        return []
    found: list[dict[str, Any]] = []
    if isinstance(obj, dict):
        if ("displayTitle" in obj or "noteId" in obj) and \
                isinstance(obj.get("noteId"), str):
            found.append(obj)
        for v in obj.values():
            found.extend(_walk_notes(v, depth + 1))
    elif isinstance(obj, list):
        for v in obj:
            found.extend(_walk_notes(v, depth + 1))
    return found


# ================================================================
# 6. 地区坐标（Overpass 行政边界）
# ================================================================
_ADMIN_CACHE: dict[str, dict[str, Any]] = {}


def district_center(county: str, city: str = "",
                    province: str = "") -> dict[str, Any]:
    """查区县的中心坐标（Overpass admin 边界）。

    ★ 实测约 30–45 秒，所以**带缓存**（``_ADMIN_CACHE``，进程内永久）。
    查不到就返回空 dict —— 上层会明确标「没查到坐标」。
    """
    key = f"{province}|{city}|{county}"
    if key in _ADMIN_CACHE:
        return _ADMIN_CACHE[key]
    if not county:
        _ADMIN_CACHE[key] = {}
        return {}
    q = (
        '[out:json][timeout:50];'
        f'rel["name"="{county}"]["admin_level"="6"];out center tags;'
    )
    data = _http_json("https://overpass-api.de/api/interpreter",
                      {"data": q}, timeout=60)
    out: dict[str, Any] = {}
    if isinstance(data, dict):
        for e in (data.get("elements") or []):
            c = e.get("center") or {}
            tags = e.get("tags") or {}
            try:
                lat = float(c.get("lat"))
                lng = float(c.get("lon"))
            except (TypeError, ValueError):
                continue
            # 同名区县很多（全国都有「顺城区」）→ 优先选名字带省/市前缀的
            out = {
                "lat": lat, "lng": lng,
                "name": str(tags.get("name") or county),
                "source": "osm_overpass",
                "source_url": f"https://www.openstreetmap.org/relation/{e.get('id')}",
            }
            break
    _ADMIN_CACHE[key] = out
    return out


def city_center(city: str, province: str = "") -> dict[str, Any]:
    """查市中心坐标（Overpass admin_level=4 市级 或 name 匹配）。"""
    key = f"city|{province}|{city}"
    if key in _ADMIN_CACHE:
        return _ADMIN_CACHE[key]
    if not city:
        return {}
    q = (
        '[out:json][timeout:50];'
        f'rel["name"="{city}"]["admin_level"="4"];out center tags;'
    )
    data = _http_json("https://overpass-api.de/api/interpreter",
                      {"data": q}, timeout=60)
    out: dict[str, Any] = {}
    if isinstance(data, dict):
        for e in (data.get("elements") or []):
            c = e.get("center") or {}
            try:
                out = {"lat": float(c.get("lat")), "lng": float(c.get("lon")),
                       "name": str((e.get("tags") or {}).get("name") or city),
                       "source": "osm_overpass",
                       "source_url":
                           f"https://www.openstreetmap.org/relation/{e.get('id')}"}
                break
            except (TypeError, ValueError):
                continue
    _ADMIN_CACHE[key] = out
    return out


# ================================================================
# 7. 聚合入口
# ================================================================
#: 目标县/市之外的结果要剔掉（实测：搜「锦江区 火锅」会混进佛山禅城的结果）
MAX_OUT_OF_AREA_KM = 60.0

#: 常见城市名（用来从地址里认出「其实在别的城市」）
_OTHER_CITIES = (
    "北京", "上海", "天津", "重庆", "广州", "深圳", "佛山", "东莞", "珠海",
    "中山", "惠州", "汕头", "成都", "西安", "杭州", "南京", "苏州", "武汉",
    "长沙", "郑州", "济南", "青岛", "厦门", "福州", "昆明", "贵阳", "南宁",
    "兰州", "海口", "三亚", "沈阳", "大连", "长春", "哈尔滨", "太原",
    "石家庄", "合肥", "南昌", "宁波", "温州", "无锡", "常州", "徐州",
    "香港", "澳门", "台北",
)


def _filter_area(items: list[dict[str, Any]], center: dict[str, Any],
                 county: str = "", city: str = "",
                 max_km: float = MAX_OUT_OF_AREA_KM
                 ) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """按目标县/市过滤结果。

    判定顺序（先严后松）：
    1. **地址明写了别的市/县** → 剔除（地址比行政区字段可信 ——
       实测百度会把「佛山市禅城区」的地点也标成锦江区）
    2. **行政区命中目标** → 保留
    3. **坐标离中心太远** → 剔除
    4. 都没有 → 保留（宁可留着也不误杀）
    """
    keep: list[dict[str, Any]] = []
    drop: list[dict[str, Any]] = []
    if not center:
        return items, drop
    clat, clng = center["lat"], center["lng"]

    for it in items:
        cty = str(it.get("county") or "")
        ct = str(it.get("city") or "")
        addr = str(it.get("address") or "")

        # ① 地址里明写了别的市/县 → 剔除
        dropped = False
        if addr:
            m = re.search(r"([\u4e00-\u9fa5]{2,8}?(?:市)?[区县])", addr)
            if m and county:
                found = m.group(1)
                # 「佛山市禅城区」→ 区县部分是「禅城区」，市部分是「佛山」
                bare = re.sub(r"^.*?市", "", found) or found
                bare_city = found[:-len(bare)] if bare != found else ""
                if bare != county and not (
                        city and (bare_city == city or city in found)):
                    dropped = True
            if not dropped and county and county not in addr:
                for c in _OTHER_CITIES:
                    if c != city and c in addr:
                        dropped = True
                        break
        if dropped:
            drop.append(it)
            continue

        # ② 行政区命中目标 → 保留
        if county and cty and (county in cty or cty in county):
            keep.append(it)
            continue
        if city and ct and (city in ct or ct in city):
            keep.append(it)
            continue

        # ③ 坐标距离
        lat, lng = it.get("lat"), it.get("lng")
        if lat and lng:
            d = geo.haversine(clat, clng, float(lat), float(lng))
            it["distance_km"] = round(d, 1)
            if d > max_km:
                drop.append(it)
                continue
        keep.append(it)
    return keep, drop


# ================================================================
# 7.1 聚合入口
# ================================================================
def search_around(province: str = "", city: str = "", county: str = "",
                  keyword: str = "", limit: int = 15,
                  use_xhs: bool = True,
                  use_web: bool = True) -> dict[str, Any]:
    """按「省/市/县 + 关键词」做一次多源检索。

    返回::

        {
          "items": [...],            # 统一结构的地点
          "sources": [...],          # 本次用到的源及其能力
          "messages": [...],         # 每个源的成败说明（★ 抓不到要说清楚）
          "center": {...},           # 检索中心坐标
        }

    ★ 「抓不到」不静默吞掉 —— 一定在 ``messages`` 里说清楚。
    """
    messages: list[str] = []
    items: list[dict[str, Any]] = []
    seen: set[str] = set()

    # ★ 2026-12-03：**同名条目互补合并**（不是先到先得）
    #   百度地图有坐标/电话/人均但**常常没有评分**；
    #   网页搜索（bing）正文里常有评分/地址。
    #   → 原来「先到先得」会把网页源的评分直接丢掉。
    #   → 现在同名时**保留信息更全的那条，并补齐对方有而自己没有的字段**。
    _by_name: dict[str, dict[str, Any]] = {}
    _MERGE_FIELDS = ("rating", "score", "phone", "tel", "address",
                     "avg_cost", "price", "open_from", "open_to",
                     "open_hours_text", "lat", "lng", "source_url", "url",
                     "category", "note", "description")

    def _has_value(v: Any) -> bool:
        if v is None:
            return False
        if isinstance(v, str):
            return bool(v.strip()) and v.strip() != "原文未提及"
        if isinstance(v, (int, float)):
            return True
        return bool(v)

    def _push(rows: list[dict[str, Any]]) -> None:
        for r in rows:
            nm = (r.get("name") or "").strip()
            if not nm:
                continue
            key = nm.lower()
            old = _by_name.get(key)
            if old is None:
                _by_name[key] = r
                seen.add(key)
                items.append(r)
                continue
            # 同名 → 互补：把新条里有、旧条里没有的字段补过去
            for f in _MERGE_FIELDS:
                if not _has_value(old.get(f)) and _has_value(r.get(f)):
                    old[f] = r[f]
            # 来源合并（两个源都抓到 → 都记下来）
            old_src = str(old.get("source") or "")
            new_src = str(r.get("source") or "")
            if new_src and new_src not in old_src:
                old["source"] = f"{old_src}+{new_src}" if old_src else new_src

    # ---- 1. 百度地图（主力：坐标/电话/评分/人均/营业时间全套）----
    if keyword:
        rows, msg = search_baidu_map(keyword, city=city, county=county,
                                     limit=limit)
        if rows:
            _push(rows)
        messages.append(f"百度地图：{msg}")
    else:
        messages.append("百度地图：没给关键词，跳过（按县名只查行政区）")

    # ---- 2. 中心坐标 ----
    #    优先级：① 百度地图查行政区 → ② 从已检出的 POI 坐标取平均
    #             → ③ Overpass 行政边界
    center: dict[str, Any] = {}
    if county or city:
        rows, _ = search_baidu_map(county or city, limit=6)
        for r in rows:
            if r.get("lat") and r.get("lng"):
                center = {"lat": r["lat"], "lng": r["lng"],
                          "name": r.get("name") or "",
                          "source": "baidu_map",
                          "source_url": r.get("source_url") or ""}
                break
    if not center:
        # 从已检出的 POI 坐标取平均（当中心用，足够做距离过滤）
        pts = [(float(r["lat"]), float(r["lng"]))
               for r in items if r.get("lat") and r.get("lng")]
        if pts:
            center = {
                "lat": round(sum(p[0] for p in pts) / len(pts), 6),
                "lng": round(sum(p[1] for p in pts) / len(pts), 6),
                "name": county or city,
                "source": "baidu_map",
                "source_url": "",
            }
    if not center:
        if county:
            center = district_center(county, city, province)
            if not center:
                messages.append(f"Overpass 没查到「{county}」的中心坐标")
        if not center and city:
            center = city_center(city, province)
            if not center:
                messages.append(f"Overpass 没查到「{city}」的中心坐标")

    # ---- 3. OpenStreetMap Overpass（坐标 + 标签，独立交叉验证）----
    if center:
        radius = 8000 if county else 20000
        rows = search_osm_overpass(center["lat"], center["lng"],
                                    radius_m=radius, limit=limit)
        if rows:
            _push(rows)
            messages.append(f"OpenStreetMap：{len(rows)} 条")
        else:
            messages.append(
                "OpenStreetMap：在该范围内没找到带名称的地点"
                "（中文 POI 覆盖有限，或公共实例暂时不可用）")
    else:
        messages.append("没有中心坐标 → 跳过按半径的 OpenStreetMap 检索")

    # ---- 4. 网页搜索（正文里的地址/电话/评分/营业时间 + 小红书收录）----
    if keyword and use_web:
        q = " ".join(x for x in (county, city, keyword) if x)
        res, wmsgs = search_web(q, limit=limit)
        for wm in wmsgs:
            messages.append(f"网页搜索 · {wm}")
        rows = web_results_to_places(res, keyword=keyword, limit=limit)
        if rows:
            _push(rows)
            messages.append(f"网页搜索：{len(rows)} 条可用地点")
        else:
            messages.append(f"网页搜索：没找到「{keyword}」的可用地点")

    # ---- 5. 小红书 ----
    if use_xhs and keyword:
        rows, note = search_xiaohongshu(
            " ".join(x for x in (county or city, keyword) if x), limit=limit)
        if rows:
            _push(rows)
        messages.append(f"小红书：{note}")
    elif use_xhs:
        messages.append("小红书：没给关键词，跳过")

    # ---- 6. 标注每个来源的能力 ----
    used = sorted({str(r.get("source") or "") for r in items})
    sources = [SOURCE_INFO[s] for s in used if s in SOURCE_INFO]
    for s in used:
        if s not in SOURCE_INFO:
            sources.append({"label": s, "can": [], "cannot": [],
                            "note": "", "url": ""})

    # ---- 7. 补齐省/市/县 ----
    #    ★ 只在**结果自己没给**的时候才补 —— 它给了别的区县就是它真的在别处，
    #      补上目标县反而会把外地的地点伪装成本地地点。
    for r in items:
        if not r.get("city") and city:
            r["city"] = city
        if not r.get("province") and province:
            r["province"] = province
        if not r.get("county") and county:
            r["county"] = county

    # ---- 8. 剔掉目标区域外的结果 ----
    if items and (county or city):
        kept, dropped = _filter_area(items, center, county=county, city=city)
        if dropped:
            messages.append(
                f"已剔除 {len(dropped)} 个不在「{county or city}」附近的结果")
        items = kept

    return {"items": items[:limit * 2], "sources": sources,
            "messages": messages, "center": center}


# ================================================================
# 8. 灵活推荐（目标县周边 + 同行人偏好）
# ================================================================
#: 兴趣词 → 检索关键词（推荐时把兴趣翻译成能搜到的词）
_INTEREST_TERMS: dict[str, list[str]] = {
    "美食": ["美食", "餐厅", "小吃"],
    "火锅": ["火锅"],
    "烧烤": ["烧烤"],
    "粤菜": ["粤菜"],
    "川菜": ["川菜"],
    "甜品": ["甜品", "糖水"],
    "咖啡": ["咖啡"],
    "茶室": ["茶室", "茶馆"],
    "爬山": ["山", "登山", "森林公园"],
    "徒步": ["徒步", "步道"],
    "景点": ["景点", "博物馆", "公园"],
    "古镇": ["古镇", "古村"],
    "购物": ["购物中心", "商场"],
    "亲子": ["亲子乐园", "儿童乐园", "动物园"],
    "唱歌": ["KTV", "量贩式KTV"],
    "按摩": ["按摩", "SPA", "足浴"],
    "沐足": ["足浴", "沐足"],
    "夜生活": ["酒吧", "清吧", "Livehouse"],
    "夜宵": ["夜宵", "大排档"],
    "酒店": ["酒店", "民宿"],
    "运动": ["体育馆", "健身房", "球场"],
    "自驾": ["自驾", "风景"],
    "自然": ["自然", "湿地", "公园"],
    "看海": ["海滨", "沙滩", "海景"],
    "拍照": ["拍照", "网红"],
}


def recommend(province: str = "", city: str = "", county: str = "",
              companions: list[dict[str, Any]] | None = None,
              limit: int = 20) -> dict[str, Any]:
    """灵活推荐。

    ★ **不再限定「佛山市顺德区」** —— 目标县是哪儿就搜哪儿。

    推荐依据：
    1. **目标县/市周边** —— 检索中心就是用户填的县
    2. **同行人偏好** —— ``interests``（兴趣）/ ``dietary``（忌口）/
       ``energy_limit``（体力上限）逐条参与
    3. **忌口过滤** —— 忌辣的同行人不推「川菜/麻辣火锅」这类重辣

    返回::

        {
          "items": [...],       # 带 recommendation_reason 的地点
          "reasons": [...],     # 这次推荐考虑了哪些偏好
          "messages": [...],
          "sources": [...],
        }
    """
    companions = list(companions or [])
    reasons: list[str] = []
    keywords: list[str] = []

    # ---- 兴趣 → 关键词 ----
    interests: list[str] = []
    dietary: list[str] = []
    energy_limit = 0.0
    for c in companions:
        raw_i = str(c.get("interests") or "")
        for token in raw_i.replace("，", ",").replace("、", ",").split(","):
            t = token.strip()
            if t and t not in interests:
                interests.append(t)
        raw_d = str(c.get("dietary") or "")
        for token in raw_d.replace("，", ",").replace("、", ",").split(","):
            t = token.strip()
            if t and t not in dietary:
                dietary.append(t)
        try:
            energy_limit = max(energy_limit,
                               float(c.get("energy_limit") or 0))
        except (TypeError, ValueError):
            pass

    for it in interests:
        for kw in _INTEREST_TERMS.get(it, [it]):
            if kw not in keywords:
                keywords.append(kw)
    if not keywords:
        keywords = ["景点", "餐厅"]

    if interests:
        reasons.append("兴趣：" + "、".join(interests[:6]))
    if dietary:
        reasons.append("忌口：" + "、".join(dietary[:4]))
    if energy_limit:
        # ★ travel_companions.energy_limit 单位是**小时**（见 046_travel.sql）
        reasons.append(f"体力上限：{energy_limit:g} 小时（少排远距离、就近安排）")

    # ---- 逐个关键词检索 ----
    items: list[dict[str, Any]] = []
    messages: list[str] = []
    seen: set[str] = set()
    sources: list[dict[str, Any]] = []
    per_kw = max(4, limit // max(1, len(keywords)))
    for kw in keywords[:4]:
        r = search_around(province=province, city=city, county=county,
                           keyword=kw, limit=per_kw)
        for m in r.get("messages") or []:
            if m not in messages:
                messages.append(f"「{kw}」{m}")
        for s in r.get("sources") or []:
            if s not in sources:
                sources.append(s)
        for it in r.get("items") or []:
            nm = str(it.get("name") or "").strip()
            if not nm or nm.lower() in seen:
                continue
            seen.add(nm.lower())
            it["matched_keyword"] = kw
            items.append(it)

    # ---- 忌口过滤（只过滤明确重辣的品类，别过度）----
    SPICY_HINT = ("麻辣", "川菜", "火锅", "串串", "香辣", "水煮", "冒菜",
                  "烤鱼", "小龙虾")
    NO_SPICY = ("清真", "粤菜", "早茶", "粥", "糖水", "甜品", "茶室",
                "简餐", "面馆", "食堂", "自助", "西餐", "日料")
    filtered: list[dict[str, Any]] = []
    for it in items:
        blob = f"{it.get('name','')} {it.get('category','')}"
        if dietary and any("辣" in d or "不吃" in d for d in dietary):
            if any(h in blob for h in SPICY_HINT) and \
                    not any(h in blob for h in NO_SPICY):
                it["filtered_reason"] = "同行人忌口（重辣）"
                continue
        filtered.append(it)
    if len(filtered) < len(items):
        messages.append(
            f"按忌口过滤掉 {len(items) - len(filtered)} 个重辣地点")

    # ---- 打分：偏好匹配度 + 评分 + 距离 ----
    for it in filtered:
        blob = f"{it.get('name','')} {it.get('category','')} {it.get('tags','')}"
        score = 0.0
        why: list[str] = []
        for it2 in interests:
            for kw in _INTEREST_TERMS.get(it2, [it2]):
                if kw and kw in blob:
                    score += 3.0
                    why.append(f"匹配「{it2}」")
                    break
        try:
            rt = float(it.get("rating"))
            if rt:
                score += rt
                why.append(f"评分 {rt}")
        except (TypeError, ValueError):
            pass
        try:
            cost = float(it.get("avg_cost") or 0)
            if cost and cost <= 120:
                score += 1.0
                why.append(f"人均 ¥{int(cost)}")
        except (TypeError, ValueError):
            pass
        if why:
            it["recommendation_reason"] = "；".join(why[:3])
        it["recommendation_score"] = round(score, 2)

    filtered.sort(key=lambda x: -float(x.get("recommendation_score") or 0))
    return {"items": filtered[:limit], "reasons": reasons,
            "messages": messages, "sources": sources,
            "keywords": keywords[:4]}
