"""出行游玩 · 百度地图检索（Playwright 版，2026-12-03）。

**为什么必须用 Playwright**
---------------------------
实测（2026-12-03，本机）：
- ``map.baidu.com/su``（联想接口）→ **能用**，但只给「省$市$区县$名字$uid」，
  **没有坐标、没有电话、没有评分、没有人均**
- ``map.baidu.com/?qt=s``（搜索接口）**直接请求** → **被验证码挡住**
  （``"need_recaptcha": true``），拿不到 ``content``
- ★ **浏览器里打开 ``map.baidu.com/search/...``** → 页面自己会发
  带 ``auth`` 签名的 ``qt=s`` 请求，**返回完整 POI 数据**（实测 244 KB）

所以：让浏览器去发那个请求，我们在响应里拦下来解析。

**能拿到的字段（全部实测）**
--------------------------
================== ================================================
字段               来源
================== ================================================
店名               ``name``
坐标               ``geo``（百度墨卡托 → 换算成经纬度）
地址               ``addr`` / ``ext.detail_info.poi_address``
电话               ``tel`` / ``ext.detail_info.phone``
评分               ``ext.detail_info.overall_rating``
人均               ``ext.detail_info.price``
营业时间           ``business_time.data[].business_time_text.common``
省/市/区/街道      ``ext.detail_info.admin_info``（含 town_name 镇/街道）
品类               ``std_tag``（如「美食;中餐厅」）
POI 链接           ``https://map.baidu.com/poi/{uid}``
封面图            ``ext.detail_info.image``
图片来源          ``ext.detail_info.image_from``
图片尺寸          ``ext.detail_info.image_size``（[宽, 高, 字节数]）
================== ================================================

★ 拿不到就写「原文未提及」，不编。

**配图字段实测（2026-12-04）**
--------------------------------
百度地图**列表接口给图** —— 不用点进详情页：

- ``qt=s``（搜索页主请求，``pn=0``）→ 每页 **11 条**，**11/11 都有图** ✅
- ``qt=spot``（列表页请求）→ 45 条，但 **0 条有图**（没有 ``ext`` 字段）❌

所以配图**只能从 ``qt=s`` 的 payload 取**。
滚动列表会触发新的 ``qt=s`` 请求（``pn`` 递增），每页都是 11 条带图。

★ ⚠️ 坑：``"qt=s" in url`` **会同时匹配 ``qt=spot``**（子串）——
  过滤时必须用 ``parse_qs`` 取 ``qt`` 参数精确比较，否则会把没有图的
  ``qt=spot`` 当成"带图的那份"，导致覆盖率掉到 0。

**图片 URL 形态**
- 大多是百度 CDN 直链（``poi-pic-gz.cdn.bcebos.com`` / ``lbsugc.cdn.bcebos.com`` …）
- 少数老图是 ``http://hiphotos.baidu.com/...``（**http**，前端要能自动升级 https）
- 实测**无防盗链**（不带 Referer 也能 200 下载）✅

**Playwright 路径**
-----------------
必须用 headless shell：
``~/Library/Caches/ms-playwright/chromium_headless_shell-*/chrome-mac/headless_shell``
（系统 Chrome 会被别的 agent 的 pkill 干掉）
"""
from __future__ import annotations

import asyncio
import glob
import math
import os
import urllib.parse
from typing import Any

from .search_sources import NOT_MENTIONED

_UA = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
       "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36")

#: 百度城市 code（部分城市；没有就用 cid=131 全国）
CITY_CODES: dict[str, int] = {
    "北京": 131, "上海": 289, "广州": 257, "深圳": 340, "成都": 75,
    "杭州": 179, "南京": 315, "西安": 233, "武汉": 149, "重庆": 132,
    "天津": 332, "苏州": 224, "郑州": 415, "长沙": 158, "东莞": 119,
    "青岛": 104, "沈阳": 167, "宁波": 180, "昆明": 331, "合肥": 341,
    "佛山": 140, "无锡": 229, "厦门": 66, "福州": 34, "哈尔滨": 150,
    "济南": 149, "大连": 60, "长春": 61, "太原": 176, "石家庄": 152,
    "南昌": 163, "贵阳": 90, "南宁": 300, "兰州": 157, "海口": 244,
    "三亚": 234, "乌鲁木齐": 344, "银川": 348, "西宁": 349, "拉萨": 365,
    "呼和浩特": 348, "太原": 176,
}


def _chrome_path() -> str | None:
    pat = os.path.expanduser(
        "~/Library/Caches/ms-playwright/chromium_headless_shell-*/chrome-mac/"
        "headless_shell")
    hits = sorted(glob.glob(pat))
    return hits[-1] if hits else None


# ================================================================
# 百度墨卡托 → 经纬度
# ================================================================
#: ★ 实测（2026-12-03）：百度地图返回的 ``geo`` 就是**标准 Web Mercator**
#:   （和 OSM 的 EPSG:3857 同一套系数）。
#:   验证：锦江区某 POI → MC(11590992.72, 3564860.79) → (30.4758, 104.1237) ✅
#:   ⚠️ 别照抄网上那套 MCBAND/MC2LL 常数表 —— 用它会算出 15 亿度。
_MC_R = 20037508.34 / math.pi


def _mc_to_ll(x: float, y: float) -> tuple[float, float]:
    """百度墨卡托坐标 → 经纬度。"""
    lng = x / _MC_R * 180.0 / math.pi
    lat = (2.0 * math.atan(math.exp(y / _MC_R)) - math.pi / 2.0) \
        * 180.0 / math.pi
    return round(lat, 6), round(lng, 6)


def _parse_geo(geo: str) -> tuple[float, float]:
    """解析 ``geo`` 字段。

    实测格式：``1|11590992.72,3564860.79;11590992.72,3564860.79|11590992.72,3564860.79;``
    → 用 ``|`` 切成三段，取中间那段（中心点），再按 ``,`` 拆 x/y。
    """
    try:
        segs = str(geo or "").split("|")
        # 第 2 段是中心点；容错：任何一段能拆出 x,y 都行
        for seg in (segs[1:2] or segs[:1]):
            xy = str(seg).split(";")[0]
            x_str, y_str = xy.split(",")[:2]
            return _mc_to_ll(float(x_str), float(y_str))
    except (ValueError, IndexError, TypeError):
        pass
    return 0.0, 0.0


# ================================================================
# 页面内解析
# ================================================================
#: 「10:30-24:00」/「11:30-14:00,16:30-23:00」/「周一 就餐时间：16:30-24:00」
def _split_hours(text: str) -> tuple[str, str]:
    """把营业时间串拆成 (开始, 结束)。

    实测百度返回的格式有几种：
    - ``10:30-24:00`` → ('10:30', '24:00')
    - ``11:30-14:00,16:30-23:00`` → ('11:30', '23:00')（取首段开始、末段结束）
    - ``周一 就餐时间：16:30-24:00 周二至周日 就餐时间：11:30-14:00,16:30-24:00``
      → ('16:30', '24:00')（取第一个出现的时段）
    """
    import re
    s = str(text or "").strip()
    if not s or s == NOT_MENTIONED:
        return "", ""
    spans = re.findall(r"(\d{1,2}:\d{2})\s*[-~至]\s*(\d{1,2}:\d{2})", s)
    if not spans:
        return "", ""
    return spans[0][0], spans[-1][1]


#: ★ 百度图片 CDN 域名（实测出现过的）
_IMAGE_HOSTS = (
    "poi-pic-gz.cdn.bcebos.com",
    "poi-pic.cdn.bcebos.com",
    "lbsugc.cdn.bcebos.com",
    "se-feed-bucket.cdn.bcebos.com",
    "taojin-his.cdn.bcebos.com",
    "hiphotos.baidu.com",
    "himg.bdimg.com",
    "map-mobile-resource.cdn.bcebos.com",
)

#: ★ 这些是「占位图 / 默认图」—— 不是这个地点自己的照片，别当配图
_IMAGE_PLACEHOLDER_HINTS = (
    "default/huanzijingdiantongyong.png",
    "default/jddsingle.png",
    "default/jingdian_1.png",
    "default_",
    "/icon/rec/search/default/",
    "/icon/service/search/default/",
)


def _norm_image_url(raw: Any) -> str:
    """把百度给的图片字段规整成可直接用的绝对 URL。

    - 空 → 空串
    - 相对路径（``/xxx.jpg``）→ 补 ``https://map.baidu.com``
    - ``http://`` → 升级成 ``https://``（前端在 https 页面里引 http 图会被拦）
    - 占位图 → 空串
    """
    u = str(raw or "").strip()
    if not u:
        return ""
    if u.startswith("//"):
        u = "https:" + u
    elif u.startswith("/"):
        u = "https://map.baidu.com" + u
    if u.startswith("http://"):
        u = "https://" + u[len("http://"):]
    if not u.startswith("https://"):
        return ""
    low = u.lower()
    for hint in _IMAGE_PLACEHOLDER_HINTS:
        if hint in low:
            return ""
    return u


def _extract_image(di: dict[str, Any], it: dict[str, Any]) -> tuple[str, str]:
    """从一条 POI 里挖出 ``(image_url, image_source)``。

    实测字段位置（都在 ``ext.detail_info`` 下）：
    - ``image``       —— 封面图直链
    - ``image_from``  —— 来源标记（``baidumap`` / ``tp_note`` / ``tp_comment`` …）
    - ``image_size``  —— ``[宽, 高, 字节数]``（有的条目没有）

    ★ 本函数返回的是**百度原图直链** + **来源标记**：
      - ``url`` = ``ext.detail_info.image``（百度 CDN 直链）
      - ``tag`` = ``ext.detail_info.image_from``（``baidumap`` / ``tp_note`` /
        ``tp_comment`` / ``ota_pic`` / ``rengong`` …）

    ★ 落库时 ``crawler.download_poi_image()`` 会把直链换成**本地服务地址**，
      并把「来源标记 + 原图直链」拼进 ``image_source``（用于溯源/换源重下）。
    """
    url = _norm_image_url(di.get("image"))
    if not url:
        return "", ""
    tag = str(di.get("image_from") or "").strip()
    if not tag:
        # 没有来源标记时用「百度地图」兜底
        tag = "baidu_map"
    return url, tag


def _extract_pois(payload: dict[str, Any]) -> list[dict[str, Any]]:
    """从搜索响应里挖出 POI 列表。

    实测两种响应：
    - ``qt=s``（搜索页主请求）→ 约 10–20 条，**每条都带
      ``ext.detail_info.overall_rating`` 和 ``price``** ✅ 最全
    - ``qt=spot``（列表页请求）→ 最多 50 条，但**没有评分/人均**，
      只有店名/地址/电话/营业时间 —— 用来补数量

    顶层 ``admin_info`` 给省/市/区/街道（**不在** detail_info 里）。
    """
    out: list[dict[str, Any]] = []

    def _push(it: dict[str, Any]) -> None:
        name = str(it.get("name") or "").strip()
        if not name or len(name) > 60:
            return
        ext = it.get("ext") or {}
        di = ext.get("detail_info") or {}
        # ★ admin_info 在顶层
        admin = it.get("admin_info") or di.get("admin_info") or {}
        lat, lng = _parse_geo(it.get("geo") or "")

        # 营业时间（拆成 open_from / open_to）
        hours = ""
        bt = it.get("business_time") or di.get("business_time") or {}
        try:
            data = (bt.get("data") or [])
            if data:
                txt = ((data[0] or {}).get("business_time_text") or {}).get("common")
                hours = str(txt or "")
        except (AttributeError, IndexError, TypeError):
            hours = ""
        open_from, open_to = _split_hours(hours)

        price = di.get("price")
        try:
            avg_cost = float(price) if price not in (None, "") else None
        except (TypeError, ValueError):
            avg_cost = None

        rating = di.get("overall_rating")
        try:
            rating_v = float(rating) if rating not in (None, "", 0) else None
        except (TypeError, ValueError):
            rating_v = None

        tel = str(it.get("tel") or di.get("phone") or "").strip()
        addr = str(it.get("addr") or di.get("poi_address") or "").strip()
        uid = str(it.get("uid") or "").strip()
        std_tag = str(it.get("std_tag") or di.get("std_tag") or "").strip()

        # ★ 配图（2026-12-04）：只在有 ``ext`` 的响应（qt=s）里才有
        img_url, img_src = _extract_image(di, it)

        out.append({
            "name": name,
            "province": str(admin.get("province_name") or "").strip(),
            "city": str(admin.get("city_name") or it.get("city_name") or "").strip(),
            "county": str(admin.get("area_name") or "").strip(),
            "town": str(admin.get("town_name") or "").strip(),
            "address": addr or NOT_MENTIONED,
            "lat": lat, "lng": lng,
            "phone": tel or NOT_MENTIONED,
            "rating": rating_v if rating_v is not None else NOT_MENTIONED,
            "open_from": open_from or NOT_MENTIONED,
            "open_to": open_to or NOT_MENTIONED,
            "open_hours_text": hours,
            "avg_cost": avg_cost,
            "category": std_tag,
            "uid": uid,
            # ★ 配图：image_url = 图片直链，image_source = 来源标记
            #   （tp_note / tp_comment / baidumap / rengong …）
            "image_url": img_url,
            "image_source": img_src,
            "source": "baidu_map",
            "source_label": "百度地图",
            "source_url": (f"https://map.baidu.com/poi/{uid}"
                           if uid else "https://map.baidu.com/"),
            "note": "",
        })

    ci = payload.get("content")
    if isinstance(ci, list):
        for item in ci:
            if isinstance(item, dict):
                _push(item)
            elif isinstance(item, list):
                for it in item:
                    if isinstance(it, dict):
                        _push(it)
    return out


# ================================================================
# 浏览器抓取
# ================================================================
async def _scrape(keyword: str, city_code: int, limit: int,
                  timeout_ms: int = 50000,
                  _scroll_rounds: int = 3
                  ) -> tuple[list[dict[str, Any]], str]:
    exe = _chrome_path()
    if not exe:
        return [], "本机没找到 Playwright 的 headless shell"
    from playwright.async_api import async_playwright

    kw_enc = urllib.parse.quote(keyword)
    url = (f"https://map.baidu.com/search/{kw_enc}/"
           f"?querytype=s&wd={kw_enc}&c={city_code}")
    rich: list[str] = []      # qt=s —— 带评分/人均
    sparse: list[str] = []    # qt=spot —— 只有店名/地址/电话/营业时间
    try:
        async with async_playwright() as p:
            browser = await p.chromium.launch(executable_path=exe,
                                              headless=True)
            try:
                ctx = await browser.new_context(
                    user_agent=_UA, viewport={"width": 1440, "height": 900},
                    locale="zh-CN")
                page = await ctx.new_page()

                async def _on_resp(r) -> None:
                    try:
                        u = r.url
                        # ★ 必须用 parse_qs 精确取 qt —— 子串匹配会让
                        #   "qt=spot" 命中 "qt=s"，把没图的 spot 当成 rich。
                        qt = (urllib.parse.parse_qs(
                            urllib.parse.urlparse(u).query).get("qt") or [""])[0]
                        if qt == "spot":
                            sparse.append(await r.text())
                        elif qt == "s" and "wd=" in u:
                            rich.append(await r.text())
                    except Exception:       # noqa: BLE001
                        pass

                page.on("response", _on_resp)
                await page.goto(url, wait_until="domcontentloaded",
                                timeout=timeout_ms)
                await page.wait_for_timeout(6000)
                if not rich and not sparse:
                    # 兜底：等一下页面里渲染好的卡片
                    await page.wait_for_timeout(4000)
                # ★ 滚动列表 → 触发更多 qt=s 分页（每页 11 条，**每条都带图**）
                #   qt=spot 能给 45 条但 0 张图；qt=s 每页 11 条 11 张图。
                #   多滚几页 = 覆盖更多地点，代价只是几秒。
                for _ in range(_scroll_rounds):
                    try:
                        await page.mouse.wheel(0, 2500)
                    except Exception:       # noqa: BLE001
                        break
                    await page.wait_for_timeout(2200)
                    if not sparse and len(rich) >= _scroll_rounds:
                        break
            finally:
                await browser.close()
    except Exception as e:       # noqa: BLE001
        return [], f"浏览器抓取失败：{e}"

    import json

    def _parse(raw: str) -> list[dict[str, Any]]:
        i, j = raw.find("{"), raw.rfind("}")
        if i < 0 or j <= i:
            return []
        try:
            return _extract_pois(json.loads(raw[i:j + 1]))
        except (ValueError, TypeError):
            return []

    # ① 先用 qt=s（带评分/人均/**封面图**）
    #    ★ 多页 qt=s 要**全部合并**（每页 11 条，重名的是不同页里的同一地点）
    #    ★ 同名时保留**有图**的那条（配图是最稀缺的字段）
    rows: list[dict[str, Any]] = []
    by_name: dict[str, dict[str, Any]] = {}
    for raw in reversed(rich):
        for r in _parse(raw):
            nm = r["name"]
            old = by_name.get(nm)
            if old is None:
                by_name[nm] = r
                rows.append(r)
                continue
            if not old.get("image_url") and r.get("image_url"):
                old["image_url"] = r["image_url"]
                old["image_source"] = r.get("image_source") or ""
            # 补齐缺失字段
            for k in ("rating", "avg_cost", "phone", "address", "lat",
                      "lng", "source_url", "uid"):
                if not old.get(k) and r.get(k):
                    old[k] = r[k]
    # ② 再用 qt=spot 补数量（同名合并，保留 qt=s 的评分/人均/图）
    seen = {r["name"] for r in rows}
    for raw in reversed(sparse):
        for r in _parse(raw):
            if r["name"] in seen:
                continue
            seen.add(r["name"])
            rows.append(r)
            if len(rows) >= limit * 2:
                break
        if len(rows) >= limit * 2:
            break

    if not rows:
        return [], "百度地图没返回搜索数据（可能触发了验证码）"
    return rows[:limit], ""


# ================================================================
# 配图补采：多关键词 sweep（2026-12-04）
# ================================================================
#: ★ 实测：百度 ``qt=s`` 每次**只给 11 条**（这 11 条 11/11 带图）；
#:   ``qt=spot`` 给 45 条但**一条图都没有**。
#:   → 想提高配图覆盖率，得**多跑几个更窄的关键词**，而不是加大 limit。
#:
#: 扩展方式（都带行政区限定，避免搜到外地）：
#:   主词 → 「主词 + 区」「主词 + 镇/街道」「主词 + 景区/公园/馆」
#:
#: 每次 sweep 都走一次 Playwright（~10 秒），所以默认**只补 2 个变体**。

#: 通用后缀（按顺序试）
_SWEEP_SUFFIXES = ("景区", "公园", "博物馆", "古镇", "美食", "酒店")


def _sweep_keywords(base: str, county: str = "", city: str = "",
                    max_variants: int = 2) -> list[str]:
    """给一个主关键词配出「更窄」的补充关键词。

    实测「景点」这种大词只命中 11 条；「顺德区 景点」「顺德 景点 公园」
    能带出另一批带图的地点。
    """
    out: list[str] = []
    seen = {base.strip()}

    def _add(k: str) -> None:
        k = " ".join(x for x in k.split() if x).strip()
        if k and k not in seen:
            seen.add(k)
            out.append(k)

    # ① 加行政区限定
    for area in (county, city):
        a = str(area or "").strip()
        if a:
            _add(f"{a} {base}")
    # ② 常见品类后缀（只挑 1-2 个，别太多 —— 每个都要开浏览器）
    for suf in _SWEEP_SUFFIXES:
        if len(out) >= max_variants:
            break
        if suf in base:
            continue
        cand = f"{county or city} {base} {suf}".strip()
        _add(cand)
    return out[:max_variants]


# ================================================================
# 对外接口
# ================================================================
def search_baidu_map_pw(keyword: str, city: str = "", county: str = "",
                        limit: int = 15
                        ) -> tuple[list[dict[str, Any]], str]:
    """百度地图地点检索（同步包装）。

    返回 ``(地点列表, 说明)``。**抓不到时说明里会写清楚原因**。
    """
    kw = (keyword or "").strip()
    if not kw:
        return [], "关键词为空"
    q = " ".join(x for x in (county, city, kw) if x)
    cid = CITY_CODES.get((city or "").rstrip("市"), 131)
    rows, err = asyncio.run(_scrape(q, cid, limit))
    if err:
        return [], err
    # 补上用户指定的省/市/县（百度给的更准时不覆盖）
    for r in rows:
        if not r.get("city") and city:
            r["city"] = city
        if not r.get("county") and county:
            r["county"] = county

    # ★ 配图补采（2026-12-04）：主查询带图的太少 → 再跑几个更窄的关键词。
    #   判定：有图的条数 < limit 的一半 → 值得补。
    n_img = sum(1 for r in rows if r.get("image_url"))
    if n_img * 2 < len(rows) or n_img < limit:
        variants = _sweep_keywords(kw, county=county, city=city,
                                   max_variants=2)
        seen_names = {r["name"] for r in rows}
        for v in variants:
            try:
                vq = " ".join(x for x in (county, city, v) if x)
                vrows, verr = asyncio.run(_scrape(vq, cid, limit))
            except Exception:       # noqa: BLE001
                continue
            if verr or not vrows:
                continue
            added = 0
            for r in vrows:
                if r["name"] in seen_names:
                    # 同名 → 补齐缺的字段（尤其 image_url）
                    old = next((x for x in rows if x["name"] == r["name"]), None)
                    if old is not None and not old.get("image_url") \
                            and r.get("image_url"):
                        old["image_url"] = r["image_url"]
                        old["image_source"] = r.get("image_source") or ""
                    continue
                seen_names.add(r["name"])
                if not r.get("city") and city:
                    r["city"] = city
                if not r.get("county") and county:
                    r["county"] = county
                rows.append(r)
                added += 1
            if added:
                n_img += added
            if n_img >= limit:
                break

    n_img = sum(1 for r in rows if r.get("image_url"))
    return rows, f"百度地图：{len(rows)} 条（{n_img} 条有配图）"


def probe() -> dict[str, Any]:
    """自检：Playwright + headless shell 是否可用。"""
    exe = _chrome_path()
    if not exe:
        return {"ok": False, "error": "没找到 headless shell"}
    try:
        from playwright.async_api import async_playwright

        async def _t() -> bool:
            async with async_playwright() as p:
                b = await p.chromium.launch(executable_path=exe, headless=True)
                await b.close()
                return True
        asyncio.run(_t())
    except Exception as e:       # noqa: BLE001
        return {"ok": False, "error": str(e), "exe": exe}
    return {"ok": True, "exe": exe}
