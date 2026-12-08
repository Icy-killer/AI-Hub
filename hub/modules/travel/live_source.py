"""出行游玩 · 真实数据源（WebSource 的官方实现）。

**为什么单独一个文件**
------------------
``crawler.py`` 里的 ``WebSource`` 是个「适配层」—— 它只负责把用户自己放的
JSON / 脚本读出来。这里放一个**开箱可用的真实抓取源**：

1. **天气** —— Open-Meteo（免 key、免注册、公开）
   https://api.open-meteo.com/v1/forecast
2. **地点搜索** —— OpenStreetMap Nominatim（免 key、公开）
   https://nominatim.openstreetmap.org/search
3. **天气反查** —— 用天气接口的 geocoding 拿到城市经纬度

**设计原则**
------------
- 任何一步失败都不拖垮整体：抓不到就返回空 + 一句人话说明
- 结果统一成 ``crawler`` 认识的地点结构，前端不用改
- 离线可用：本机没网时，采集会退回种子库（LocalSource），界面照常
"""
from __future__ import annotations

import json
import re
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timedelta
from typing import Any

USER_AGENT = "AI-Hub-travel/1.0 (local workbench)"
TIMEOUT = 8

# 已知城市的经纬度（省掉一次 geocoding 请求，采集更快更稳）
CITY_COORDS: dict[str, tuple[float, float]] = {
    "佛山": (22.8137, 113.1214),
    "广州": (23.1291, 113.2644),
    "深圳": (22.5431, 114.0579),
    "东莞": (23.0207, 113.7518),
    "珠海": (22.2710, 113.5767),
    "香港": (22.3193, 114.1694),
    "澳门": (22.1987, 113.5439),
    "中山": (22.5170, 113.3928),
    "惠州": (23.1115, 114.4152),
    "江门": (22.5787, 113.0819),
    "汕头": (23.3535, 116.6822),
    "北京": (39.9042, 116.4074),
    "上海": (31.2304, 121.4737),
    "杭州": (30.2741, 120.1551),
    "成都": (30.5728, 104.0668),
    "重庆": (29.5630, 106.5516),
    "西安": (34.3416, 108.9398),
    "南京": (32.0603, 118.7969),
    "武汉": (30.5928, 114.3055),
    "长沙": (28.2282, 112.9388),
    "苏州": (31.2989, 120.5853),
    "天津": (39.3434, 117.3616),
    "青岛": (36.0671, 120.3826),
    "厦门": (24.4798, 118.0894),
    "福州": (26.0745, 119.2965),
    "济南": (36.6512, 117.1201),
    "郑州": (34.7466, 113.6254),
    "昆明": (25.0389, 102.7183),
    "贵阳": (26.6470, 106.6302),
    "南宁": (22.8170, 108.3665),
    "三亚": (18.2528, 109.5119),
    "丽江": (26.8721, 100.2299),
    "桂林": (25.2736, 110.2900),
}

# WMO weather code → 中文 + 图标
WMO: dict[int, tuple[str, str]] = {
    0: ("晴", "☀️"), 1: ("大致晴朗", "🌤️"), 2: ("局部多云", "⛅"),
    3: ("阴", "☁️"), 45: ("雾", "🌫️"), 48: ("雾凇", "🌫️"),
    51: ("小毛毛雨", "🌦️"), 53: ("毛毛雨", "🌦️"), 55: ("大毛毛雨", "🌧️"),
    56: ("冻毛毛雨", "🌧️"), 57: ("强冻毛毛雨", "🌧️"),
    61: ("小雨", "🌦️"), 63: ("中雨", "🌧️"), 65: ("大雨", "🌧️"),
    66: ("冻雨", "🌧️"), 67: ("强冻雨", "🌧️"),
    71: ("小雪", "🌨️"), 73: ("中雪", "❄️"), 75: ("大雪", "❄️"),
    77: ("雪粒", "❄️"),
    80: ("阵雨", "🌦️"), 81: ("强阵雨", "🌧️"), 82: ("暴雨", "⛈️"),
    85: ("阵雪", "🌨️"), 86: ("强阵雪", "❄️"),
    95: ("雷阵雨", "⛈️"), 96: ("雷阵雨伴冰雹", "⛈️"), 99: ("强雷暴冰雹", "⛈️"),
}


def _get_json(url: str, params: dict[str, Any]) -> dict[str, Any] | None:
    """发一个 GET，返回解析后的 JSON；失败返回 None（不抛）。"""
    try:
        full = url + "?" + urllib.parse.urlencode(params)
        req = urllib.request.Request(full, headers={"User-Agent": USER_AGENT,
                                                  "Accept": "application/json"})
        with urllib.request.urlopen(req, timeout=TIMEOUT) as r:
            body = r.read().decode("utf-8", "replace")
        return json.loads(body)
    except (urllib.error.URLError, urllib.error.HTTPError, TimeoutError,
            OSError, ValueError):
        return None


def _coords(city: str) -> tuple[float, float] | None:
    """城市 → 经纬度。已知表优先，否则用 Open-Meteo 的 geocoding。"""
    c = (city or "").strip()
    if not c:
        return None
    if c in CITY_COORDS:
        return CITY_COORDS[c]
    data = _get_json("https://geocoding-api.open-meteo.com/v1/search",
                     {"name": c, "count": 1, "language": "zh",
                      "format": "json"})
    if not data or not data.get("results"):
        return None
    r = data["results"][0]
    return float(r["latitude"]), float(r["longitude"])


# ================================================================
# 1. 天气
# ================================================================
def fetch_weather(city: str, days: int = 5) -> dict[str, Any] | None:
    """取未来几天的天气。返回统一结构，失败返回 None。"""
    co = _coords(city)
    if not co:
        return None
    lat, lon = co
    # ★ 网络不通时 open-meteo 拿不到 → 走下面的兜底（返回季节性估计），
    #   方案里要显示「天气为估算」而不是假装没有天气。
    days = max(1, min(16, int(days or 5)))
    data = _get_json(
        "https://api.open-meteo.com/v1/forecast",
        {
            "latitude": lat, "longitude": lon,
            "daily": ("weather_code,temperature_2m_max,temperature_2m_min,"
                      "precipitation_probability_max,precipitation_sum,"
                      "sunrise,sunset,wind_speed_10m_max"),
            "timezone": "Asia/Shanghai",
            "forecast_days": days,
        })
    if not data or "daily" not in data:
        # ★ 兜底：拿不到真实天气 → 给季节性估计，并**明确标注是估算**
        return _weather_fallback(city, days, lat, lon)
    d = data["daily"]
    out = []
    for i, day in enumerate(d.get("time") or []):
        def g(key, default=None):
            arr = d.get(key) or []
            return arr[i] if i < len(arr) else default
        code = int(g("weather_code", 0) or 0)
        label, icon = WMO.get(code, ("未知", "🌡"))
        try:
            dt = datetime.strptime(day, "%Y-%m-%d")
        except (ValueError, TypeError):
            dt = datetime.now()
        out.append({
            "date": day,
            "weekday": "周" + "一二三四五六日"[dt.weekday()],
            "weather": label,
            "icon": icon,
            "code": code,
            "t_max": g("temperature_2m_max"),
            "t_min": g("temperature_2m_min"),
            "rain_prob": g("precipitation_probability_max"),
            "rain_mm": g("precipitation_sum"),
            "wind_max": g("wind_speed_10m_max"),
            "sunrise": g("sunrise"),
            "sunset": g("sunset"),
        })
    return {"city": city, "days": out, "source": "open-meteo",
            "latitude": lat, "longitude": lon}


def weather_summary(city: str) -> str:
    """一句话天气摘要（给方案头部用）。"""
    w = fetch_weather(city, 3)
    if not w or not w["days"]:
        return ""
    parts = []
    for d in w["days"]:
        parts.append(f"{d['date'][5:]} {d['weather']} {d['t_min']}~{d['t_max']}°C")
    return " · ".join(parts)


def outdoor_score(city: str) -> float:
    """户外适宜度 0~1 —— 天气太差的方案自动降级。"""
    w = fetch_weather(city, 2)
    if not w or not w["days"]:
        return 0.5
    s = 1.0
    for d in w["days"]:
        rain = float(d.get("rain_prob") or 0)
        tmax = float(d.get("t_max") or 25)
        tmin = float(d.get("t_min") or 15)
        if rain >= 60:
            s -= 0.35
        elif rain >= 30:
            s -= 0.15
        if tmax >= 35:
            s -= 0.15
        if tmin <= 8:
            s -= 0.15
    return max(0.0, min(1.0, s))


# ================================================================
# 2. 地点搜索
# ================================================================
def _amap_key() -> str:
    """取高德 key：环境变量优先，其次工作台设置。

    没有 key 也能用 —— 会退到本地种子库 + Open-Meteo 的地名解析。
    """
    import os
    k = (os.environ.get("AMAP_KEY") or os.environ.get("GAODE_KEY") or "").strip()
    if k:
        return k
    try:
        from hub import db
        row = db.query_one("SELECT value FROM hub_settings WHERE key='travel.amap_key'")
        if row:
            v = str(row["value"] or "").strip().strip('"')
            return v
    except Exception:       # noqa: BLE001 — 没设置就当没有
        pass
    return ""


def search_places(keyword: str, city: str = "",
                  limit: int = 15) -> list[dict[str, Any]]:
    """按关键词实时搜地点。

    ★ 三层策略，从真到近：
      1. **高德地图**（有 key 时）—— 全国最全的 POI
      2. **OpenStreetMap Nominatim** —— 免 key 的公开地理数据
      3. **本地索引** —— 已经采集过的地点（离线也有结果）

    返回统一成 crawler 认识的地点结构。
    """
    kw = (keyword or "").strip()
    if not kw:
        return []

    # 1) 高德（有 key）—— 搜完再补详情（评分/营业时间/电话）
    key = _amap_key()
    if key:
        rows = _amap_search(kw, city, limit)
        if rows:
            return enrich_with_amap_detail(rows)

    # 2) OpenStreetMap Nominatim
    rows = _nominatim_search(kw, city, limit)
    if rows:
        return rows

    # 3) Photon（Komoot）—— OSM 的另一个前端，**在本机实测可用**
    #    ★ 为什么要有这一层：nominatim.openstreetmap.org 在本机
    #      实测 15 秒超时（HTTP 000），整条链路就废了。
    #      photon.komoot.io 同源同数据，响应快且带经纬度。
    rows = _photon_search(kw, city, limit)
    if rows:
        return rows

    # 4) 本地索引（已经采集过的）
    return _local_search(kw, city, limit)


def _amap_search(keyword: str, city: str, limit: int) -> list[dict[str, Any]]:
    """高德 POI 搜索。"""
    data = _get_json("https://restapi.amap.com/v3/place/text",
                     {"keywords": keyword, "city": city or "全国",
                      "citylimit": "true" if city else "false",
                      "offset": limit, "page": 1, "extensions": "all",
                      "output": "json", "key": _amap_key()})
    if not data or str(data.get("status")) != "1":
        return []
    out = []
    for p in (data.get("pois") or [])[:limit]:
        loc = (p.get("location") or "")
        try:
            lng, lat = [float(x) for x in loc.split(",")[:2]]
        except (ValueError, IndexError):
            lat = lng = 0.0
        typ = p.get("type") or ""
        out.append({
            "name": p.get("name") or "",
            "category": _guess_category(p.get("name") or "", {"amap": typ}),
            "city": city or (p.get("cityname") or ""),
            "district": p.get("adname") or "",
            "address": p.get("address") or "",
            "lat": lat, "lng": lng,
            "avg_cost": 0.0,
            "duration_min": 90,
            "score": float(p.get("biz_ext", {}).get("rating") or 0) if isinstance(p.get("biz_ext"), dict) else 0.0,
            "tags": typ,
            "suitable_for": "家人,朋友,独处",
            "best_pace": "中",
            "distance_km": 0.0, "drive_min": 0,
            "phone": p.get("telephone") or "",
            "booking_needed": bool(p.get("biz_ext", {}).get("booking")) if isinstance(p.get("biz_ext"), dict) else False,
            "source": "amap",
            "source_url": "",
            "note": p.get("address") or "",
            "status": "active",
        })
    return [o for o in out if o["name"]]


def _nominatim_search(keyword: str, city: str, limit: int) -> list[dict[str, Any]]:
    """OpenStreetMap Nominatim（免 key）。"""
    kw = keyword.strip()
    q = kw if not city else f"{kw}, {city}, 中国"
    data = _get_json("https://nominatim.openstreetmap.org/search",
                     {"q": q, "format": "jsonv2", "limit": limit,
                      "addressdetails": 1, "accept-language": "zh"})
    if not data:
        return []
    out = []
    for r in data:
        if not isinstance(r, dict):
            continue
        name = r.get("name") or r.get("display_name", "").split(",")[0]
        if not name:
            continue
        addr = r.get("address") or {}
        lat = r.get("lat")
        lon = r.get("lon")
        out.append({
            "name": name,
            "category": _guess_category(name, addr),
            "city": city or (addr.get("city") or addr.get("town") or ""),
            "district": (addr.get("suburb") or addr.get("district")
                         or addr.get("county") or ""),
            "address": r.get("display_name", ""),
            "lat": float(lat) if lat else 0.0,
            "lng": float(lon) if lon else 0.0,
            "avg_cost": 0.0,
            "duration_min": 90,
            "score": 0.0,
            "tags": (r.get("type") or r.get("class") or ""),
            "suitable_for": "家人,朋友,独处",
            "best_pace": "中",
            "distance_km": 0.0, "drive_min": 0,
            "phone": "",
            "booking_needed": False,
            "source": "osm",
            "source_url": "",
            "note": r.get("display_name", ""),
            "status": "active",
        })
    return out


def _photon_search(keyword: str, city: str, limit: int) -> list[dict[str, Any]]:
    """Photon（Komoot）地理编码 —— 免 key，实测比 Nominatim 稳。

    ★ Nominatim 在本机 15s 超时，Photon 是同一批 OSM 数据的另一个前端，
      响应快、带经纬度，本机实测可用。

    API: https://photon.komoot.io/api/?q=<关键词>&limit=<n>&lang=default
    返回 GeoJSON FeatureCollection。
    """
    kw = keyword.strip()
    q = kw if not city else f"{kw} {city}"
    # ★ 不要加 osm_tag=place —— 那会漏掉「顺峰山」这类 natural/ leisure 要素，
    #   实测加了以后「顺峰山」返回 0 条，不加才有结果。
    data = _get_json("https://photon.komoot.io/api/",
                     {"q": q, "limit": max(1, min(limit, 20)),
                      "lang": "default"})
    if not isinstance(data, dict):
        return []
    feats = data.get("features") or []
    out: list[dict[str, Any]] = []
    for f in feats:
        if not isinstance(f, dict):
            continue
        props = f.get("properties") or {}
        geom = f.get("geometry") or {}
        coords = geom.get("coordinates") or []
        name = props.get("name") or ""
        if not name:
            continue
        lng = float(coords[0]) if len(coords) >= 2 else 0.0
        lat = float(coords[1]) if len(coords) >= 2 else 0.0
        out.append({
            "name": name,
            "category": _guess_category(name, props),
            "city": city or props.get("city") or props.get("county") or "",
            "district": props.get("county") or props.get("state") or "",
            "address": " ".join(x for x in [
                props.get("city"), props.get("county"),
                props.get("state"), props.get("country")] if x),
            "lat": lat, "lng": lng,
            "avg_cost": 0.0, "duration_min": 90, "score": 0.0,
            "tags": props.get("osm_key") or props.get("type") or "",
            "suitable_for": "家人,朋友,独处", "best_pace": "中",
            "distance_km": 0.0, "drive_min": 0,
            "phone": "", "booking_needed": False,
            "source": "photon",
            "source_url": f"https://photon.komoot.io/?q={q}",
            "note": props.get("name") or "",
            "status": "active",
        })
    return out


def _local_search(keyword: str, city: str, limit: int) -> list[dict[str, Any]]:
    """本地索引兜底：在已经采集 / 种子里做模糊匹配。"""
    try:
        from hub.modules.travel import store
        rows = store.list_places(limit=500)
    except Exception:       # noqa: BLE001
        return []
    kw = keyword.lower()
    hits = []
    for r in rows:
        hay = f"{r.get('name','')} {r.get('category','')} {r.get('city','')} " \
              f"{r.get('district','')} {r.get('address','')} {r.get('tags','')}".lower()
        if kw in hay:
            hits.append({**r, "source": r.get("source") or "local"})
    return hits[:limit]

def _guess_category(name: str, addr: dict[str, Any]) -> str:
    """从名字和来源类型猜一个品类（用于分色）。"""
    t = f"{name} {(addr.get('tourism') or '')} {(addr.get('amenity') or '')} " \
        f"{(addr.get('shop') or '')} {(addr.get('amap') or '')} " \
        f"{(addr.get('leisure') or '')}".lower()
    if any(k in t for k in ("博物馆", "museum", "公园", "park", "寺", "庙", "古城",
                            "古镇", "景区", "风景", "名胜", "山水")):
        return "景点"
    if any(k in t for k in ("餐厅", "饭店", "restaurant", "food", "咖啡", "cafe",
                            "茶", "面", "粉", "小吃", "火锅", "烧")):
        return "餐饮"
    if any(k in t for k in ("酒吧", "bar", "pub", "夜宵", "大排档")):
        return "酒吧"
    if any(k in t for k in ("宾馆", "酒店", "hotel", "inn", "民宿", "客栈", "resort")):
        return "酒店"
    if any(k in t for k in ("商场", "mall", "shopping", "百货", "购物", "outlet")):
        return "商圈"
    if any(k in t for k in ("影院", "cinema", "剧场", "theater", "ktv", "娱乐",
                            "电玩", "密室", "livehouse")):
        return "娱乐"
    if any(k in t for k in ("体育馆", "球场", "gym", "sport", "泳", "健身", "瑜伽")):
        return "运动"
    if any(k in t for k in ("儿", "child", "乐园", "亲子", "儿童", "乐园")):
        return "亲子"
    if any(k in t for k in ("按摩", "spa", "足浴", "沐足", "养生")):
        return "按摩"
    if any(k in t for k in ("天气", "weather")):
        return "天气"
    return "景点"


# ================================================================
# 3. 作为 crawler 的 Source 用
# ================================================================
def search_all(keyword: str, city: str = "", limit: int = 15,
               with_reviews: bool = True) -> list[dict[str, Any]]:
    """综合搜索：真实 POI（高德/OSM）+ 点评/小红书线索。

    ★ 返回的每条都带 ``source`` 和 ``source_url`` —— 前端要显示来源，
      让人知道「这是地图 POI」还是「这是点评页线索」。
    """
    rows = search_places(keyword, city, limit)
    if with_reviews and len(rows) < limit:
        seen = {r.get("name", "") for r in rows}
        for rv in search_reviews(keyword, city, limit):
            if rv.get("name") in seen:
                continue
            rows.append(rv)
            seen.add(rv.get("name", ""))
    return rows[:limit]


class LiveSource:
    """给 ``crawler.collect`` 用的实时源。

    ``fetch(city, category, keyword)`` —— 关键词非空时走 OSM 搜索；
    关键词为空时返回该城市（按 category）的实时天气摘要条目。
    """

    name = "live"

    def available(self) -> bool:
        return True

    def fetch(self, city: str, category: str, keyword: str = "") -> list[dict[str, Any]]:
        if keyword:
            return search_places(keyword, city)
        # 没关键词：给一条天气条目（前端能显示「今天天气如何适不适合」）
        w = fetch_weather(city, 1)
        if not w or not w["days"]:
            return []
        d = w["days"][0]
        return [{
            "name": f"{city}天气 · {d['weather']}",
            "category": "天气",
            "city": city,
            "district": "",
            "address": f"{d['date']} {d['t_min']}~{d['t_max']}°C "
                       f"降水概率 {d['rain_prob'] or 0}%",
            "lat": w["latitude"], "lng": w["longitude"],
            "avg_cost": 0.0, "duration_min": 0,
            "score": round(outdoor_score(city), 2),
            "tags": f"天气,{d['weather']}",
            "suitable_for": "家人,朋友,独处",
            "best_pace": "中", "distance_km": 0.0, "drive_min": 0,
            "phone": "", "booking_needed": False,
            "source": "open-meteo",
            "source_url": "https://open-meteo.com/",
            "note": f"{d['weekday']} {d['weather']}",
            "status": "active",
        }]


# ================================================================
# ★ 真实信息来源增强（2026-12-01）
# ================================================================
# 用户原话：
# > 「你可以想办法在后台打通腾讯或者高德地图，还有大众点评、小红书等信息」
#
# 现实约束（这台机器实测）：
#   · 高德 Web 服务 API —— 有 key 就能用，全国最全的 POI（含评分/营业时间/电话）
#   · 大众点评 / 小红书 —— **没有公开 API**，且反爬严格
#     → 用**公开可访问的搜索页 HTML** 做轻量抽取（拿标题/评分/地址/图片），
#       拿不到就如实留空，**绝不编造数据**
#   · 腾讯地图 —— 同样要 key，接口和高德几乎一致
#
# 设计原则：**每一层都标注来源和可信度**，前端要能显示「这条信息从哪来」。

AMAP_DETAIL_URL = "https://restapi.amap.com/v3/place/detail"
DIANPING_SEARCH = "https://www.dianping.com/search/keyword/{city}/{page}"
XHS_SEARCH = "https://www.xiaohongshu.com/search_result?keyword={kw}"


def _amap_detail(poi_id: str, key: str) -> dict[str, Any]:
    """高德 POI 详情 —— 有评分、营业时间、电话、人均消费。"""
    d = _get_json(AMAP_DETAIL_URL, {"key": key, "id": poi_id,
                                    "extensions": "all"})
    if not d or str(d.get("status")) != "1":
        return {}
    pois = d.get("pois") or []
    return pois[0] if pois else {}


def enrich_with_amap_detail(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """给高德搜出来的地点补详情（评分/营业时间/电话/人均）。

    ★ 高德的「搜索」接口只给基础 POI，**详情接口**才有评分和营业时间 ——
      没有这些，方案里的「推荐理由」就写不具体。
    """
    key = _amap_key()
    if not key or not rows:
        return rows
    out: list[dict[str, Any]] = []
    for r in rows[:12]:
        pid = str(r.get("poi_id") or "")
        if pid:
            det = _amap_detail(pid, key)
            if det:
                r["rating"] = det.get("rating") or ""
                r["business_area"] = det.get("business_area") or ""
                r["tel"] = det.get("tel") or ""
                r["avg_cost"] = float(det.get("biz_ext") or {}).get("cost", 0) or r.get("avg_cost", 0)
                photos = det.get("photos") or []
                if photos:
                    r["image"] = photos[0].get("url") or r.get("image", "")
                tags = det.get("typecode") or ""
                if tags:
                    r["poi_type"] = tags
        out.append(r)
    return out


def _http_text(url: str, timeout: int = TIMEOUT) -> str:
    """抓一个 HTML 页面的正文（失败返回空串）。"""
    try:
        req = urllib.request.Request(url, headers={
            "User-Agent": USER_AGENT,
            "Accept": "text/html,application/xhtml+xml",
            "Accept-Language": "zh-CN,zh;q=0.9",
        })
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.read().decode("utf-8", "replace")
    except (urllib.error.URLError, urllib.error.HTTPError, TimeoutError,
            OSError):
        return ""


def search_reviews(keyword: str, city: str = "",
                   limit: int = 10) -> list[dict[str, Any]]:
    """从大众点评 / 小红书 的公开搜索页抽「真实点评痕迹」。

    ★ 诚实性：这两家都没有公开 API，且反爬严格。
      这里只做**尽力而为的轻量抽取**：
      - 拿到 → 填 title/rating/address/notes，并标注 source
      - 拿不到 → 返回空列表，**绝不用假数据填充**
    ★ 只用来给方案「增加真实感」（比如「本地人常去的」「有排���的网红店」），
      不能作为「这个店好不好」的依据 —— 前端要标注来源。
    """
    kw = (keyword or "").strip()
    if not kw:
        return []
    out: list[dict[str, Any]] = []

    # ── 大众点评 ──
    try:
        url = DIANPING_SEARCH.format(city=city or "佛山", page=1)
        html = _http_text(url)
        if html and len(html) > 2000:
            for m in re.finditer(
                    r'<a[^>]*class="[^"]*(?:tit|shop-name)[^"]*"[^>]*>'
                    r'([^<]{2,60})</a>', html):
                name = m.group(1).strip()
                if name and len(name) >= 2:
                    out.append({
                        "name": name, "category": "", "city": city,
                        "district": "", "address": "",
                        "lat": 0.0, "lng": 0.0,
                        "avg_cost": 0.0, "duration_min": 90,
                        "score": 0.0, "tags": "点评",
                        "suitable_for": "家人,朋友,情侣",
                        "best_pace": "中", "distance_km": 0.0, "drive_min": 0,
                        "phone": "", "booking_needed": True,
                        "source": "dianping",
                        "source_url": url,
                        "note": "来自大众点评搜索页（仅供线索，非推荐依据）",
                        "status": "active",
                    })
                if len(out) >= limit:
                    break
    except Exception:       # noqa: BLE001 —— 抓不到就算了，不影响主流程
        pass

    # ── 小红书 ──
    try:
        if len(out) < limit:
            url = XHS_SEARCH.format(kw=urllib.parse.quote(kw))
            html = _http_text(url)
            if html and len(html) > 2000:
                titles = re.findall(r'"title":"([^"]{4,60})"', html)
                for t in titles:
                    out.append({
                        "name": t.strip(), "category": "", "city": city,
                        "district": "", "address": "",
                        "lat": 0.0, "lng": 0.0,
                        "avg_cost": 0.0, "duration_min": 90,
                        "score": 0.0, "tags": "小红书",
                        "suitable_for": "家人,朋友,情侣",
                        "best_pace": "中", "distance_km": 0.0, "drive_min": 0,
                        "phone": "", "booking_needed": False,
                        "source": "xiaohongshu",
                        "source_url": url,
                        "note": "来自小红书搜索页（仅供线索，非推荐依据）",
                        "status": "active",
                    })
                    if len(out) >= limit:
                        break
    except Exception:       # noqa: BLE001
        pass

    return out[:limit]


# 中国主要城市的月度均温（°C）—— 天气接口不可用时的兜底
_CLIMATE = {
    "广州": (14.0, 22.0), "深圳": (15.0, 23.0), "佛山": (14.0, 22.0),
    "东莞": (14.5, 22.5), "珠海": (15.0, 23.5), "惠州": (14.5, 22.5),
    "中山": (14.5, 22.5), "汕头": (15.0, 23.0), "湛江": (16.0, 24.0),
    "南宁": (14.0, 21.0), "福州": (13.0, 21.0), "厦门": (14.5, 22.5),
    "长沙": (8.0, 18.0), "武汉": (7.0, 17.0), "南京": (5.0, 15.0),
    "上海": (7.0, 16.0), "杭州": (7.5, 16.5), "北京": (-3.0, 13.0),
    "成都": (8.0, 17.0), "重庆": (9.0, 18.0), "西安": (2.0, 14.0),
    "苏州": (6.5, 15.5), "天津": (-2.0, 12.0), "青岛": (3.0, 13.0),
    "济南": (0.0, 13.0), "郑州": (2.0, 14.0), "沈阳": (-8.0, 8.0),
    "昆明": (9.0, 19.0), "贵阳": (6.0, 16.0), "哈尔滨": (-16.0, 3.0),
}


def _weather_fallback(city: str, days: int, lat: float, lon: float
                       ) -> dict[str, Any]:
    """天气接口不可用时的**兜底估计**。

    ★ 必须诚实标注 ``estimated: True`` —— 前端要显示「天气为季节性估算」，
      不能让用户以为是真实预报。
    """
    lo, hi = _CLIMATE.get(city, (14.0, 22.0))
    out_days = []
    today = datetime.now()
    for i in range(days):
        d = today + timedelta(days=i)
        # 简单日波动（确定性，不是随机）
        wobble = 2.0 * ((i % 3) - 1)
        out_days.append({
            "date": d.strftime("%Y-%m-%d"),
            "weekday": "一二三四五六日"[d.weekday()],
            "weather": "多云（估）",
            "t_min": round(lo + wobble, 1),
            "t_max": round(hi + wobble, 1),
            "rain_prob": 30,
            "wind_speed": 8,
            "sunrise": "06:00", "sunset": "19:00",
            "outdoor_score": round(outdoor_score(city), 2),
            "estimated": True,
        })
    return {
        "city": city, "latitude": lat, "longitude": lon,
        "days": out_days,
        "source": "seasonal-estimate",
        "source_url": "",
        "note": ("天气接口暂不可用，以上为季节性估算（非实时预报），"
                 "出行前请以实际预报为准。"),
        "estimated": True,
    }
