"""出行游玩 · v3 POI 检索（省/市/县三级 + 多来源）。

**v3 变化（2026-12-03，用户诉求）**
------------------------------------
> 「不要设置区域地点了，我们是全国到处跑的，你可以录入省、市、县，
>   然后全网搜索周边情况，最好可以获取到小红书的信息，做灵活推荐」

v2 的问题：地名写死成佛山/广州/深圳几个城市（PLACE_EN），
搜源只有 Photon（OSM 地理编码），而且本机现在连不上。

v3 的做法：
1. **省/市/县三级** —— 不再限定城市，见 geo.py
2. **多来源** —— 百度地图（主力）/ OpenStreetMap / 网页搜索 / 小红书，
   见 search_sources.py
3. **每条结果都带来源标注** —— 抓不到的字段写「原文未提及」

**v2 踩过的坑（仍然有效，留档）**
--------------------------------
1. Photon 的 osm_tag 参数在这台机器上会让结果直接变 0 条
2. 中文品类词（餐厅/沐足/酒店）匹配不到 Photon 的 OSM name
3. Nominatim / Photon 在本机实测超时或连接拒绝 → 主力源换成百度地图

**检索式**：{县} {市} {关键词}（越细越准），逐个来源试，命中就收。
"""
from __future__ import annotations

import json
import urllib.parse
import urllib.request
from typing import Any

from . import geo
from . import knowledge_v2 as K
from . import search_sources as SS

_UA = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
       "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36")

# ================================================================
# 1. 活动 → 英文 amenity 检索词（核心表）
# ================================================================
#: ★ 用英文 amenity 搜 —— 中文词命中不了
ACTIVITY_EN_TERMS: dict[str, list[str]] = {
    "food": ["restaurant", "fast food", "cafe", "food court"],
    "sight": ["museum", "attraction", "park", "scenic spot"],
    "spa": ["massage", "spa", "foot massage"],
    "massage": ["massage", "spa"],
    "ktv": ["karaoke", "nightclub", "bar", "music venue"],
    "hike": ["peak", "nature reserve", "scenic spot", "trail"],
    "coffee": ["cafe", "coffee", "tea house"],
    "parenting": ["children playground", "zoo", "theme park", "museum"],
    "shopping": ["mall", "department store", "shopping centre"],
    "hotel": ["hotel", "guest house", "resort", "hostel"],
    "night": ["bar", "pub", "nightclub"],
    "sport": ["fitness centre", "sports centre", "swimming pool", "stadium"],
}

#: 地名的拼音/英文写法（Photon 认这些）
#: key = 中文地名/区域名，value = 英文检索词
PLACE_EN: dict[str, str] = {
    # 佛山
    "佛山": "Foshan", "顺德区": "Shunde", "顺德": "Shunde",
    "顺德大良": "Daliang Shunde", "顺德北滘": "Beijiao Shunde",
    "顺德容桂": "Ronggui Shunde", "顺德伦教": "Lunjiao Shunde",
    "顺德陈村": "Chencun Shunde", "顺德乐从": "Lecong Shunde",
    "顺德杏坛": "Xingtan Shunde", "顺德均安": "Jun'an Shunde",
    "禅城区": "Chancheng Foshan", "南海区": "Nanhai Foshan",
    "桂城": "Guicheng Nanhai", "千灯湖": "Qiandenghu Nanhai",
    "祖庙": "Zumiao Chancheng", "西樵山": "Xiqiao Mountain",
    "三水区": "Sanshui Foshan", "高明区": "Gaoming Foshan",
    "佛山祖庙": "Zumiao Foshan", "佛山西站": "Foshan West Railway Station",
    # 广州
    "广州": "Guangzhou", "天河区": "Tianhe Guangzhou",
    "珠江新城": "Zhujiang New Town Guangzhou", "天河路": "Tianhe Road Guangzhou",
    "北京路": "Beijing Road Guangzhou", "上下九": "Shangxiajiu Guangzhou",
    "琶洲": "Pazhou Guangzhou", "番禺长隆": "Chimelong Guangzhou",
    "白云新城": "Baiyun Guangzhou", "广州南沙": "Nansha Guangzhou",
    "南沙区": "Nansha Guangzhou", "灵山岛尖": "Lingshan Island Guangzhou",
    # 深圳
    "深圳": "Shenzhen", "南山区": "Nanshan Shenzhen",
    "福田区": "Futian Shenzhen", "罗湖区": "Luohu Shenzhen",
    "宝安区": "Baoan Shenzhen", "深圳湾": "Shenzhen Bay",
    "福田CBD": "Futian Shenzhen", "华强北": "Huaqiangbei Shenzhen",
    "南山科技园": "Shenzhen High Tech Park", "大梅沙": "Dameisha Shenzhen",
    "较场尾": "Jiaochangwei Shenzhen",
    # 东莞
    "东莞": "Dongguan", "南城街道": "Nancheng Dongguan",
    "东城街道": "Dongcheng Dongguan", "松山湖": "Songshan Lake Dongguan",
    "虎门镇": "Humen Dongguan", "长安镇": "Chang'an Dongguan",
    "厚街镇": "Houjie Dongguan", "东莞市区": "Dongguan City",
    # 中山
    "中山": "Zhongshan", "东区街道": "Dongqu Zhongshan",
    "石岐街道": "Shiqi Zhongshan", "古镇镇": "Guzhen Zhongshan",
    "小榄镇": "Xiaolan Zhongshan", "岐江公园": "Qijiang Park Zhongshan",
    # 通用
    "市中心": "city centre", "中心城区": "city centre",
    "老城区": "old town", "新城": "new town",
}


#: 城市中心坐标（用来算距离，过滤掉跨城的噪声结果）
CITY_CENTER: dict[str, tuple[float, float]] = {
    "佛山": (23.0219, 113.1214),
    "广州": (23.1291, 113.2644),
    "深圳": (22.5431, 114.0579),
    "东莞": (23.0207, 113.7518),
    "中山": (22.5170, 113.3928),
}

#: 允许的最大距离（km）—— 超出说明搜到别的城市去了
MAX_DIST_KM = 80.0


def _haversine(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    import math
    r = 6371.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp = math.radians(lat2 - lat1)
    dl = math.radians(lon2 - lon1)
    a = (math.sin(dp / 2) ** 2
         + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2)
    return 2 * r * math.asin(math.sqrt(a))


def _en_place(area: str, city: str) -> str:
    """中文地名 → 英文检索词。找不到就用拼音兜底。"""
    a = (area or "").strip()
    if a in PLACE_EN:
        return PLACE_EN[a]
    c = (city or "").strip()
    if c in PLACE_EN:
        return PLACE_EN[c]
    # 逐段尝试拼接
    for k, v in PLACE_EN.items():
        if a and k in a:
            return v
    return ""


# ================================================================
# 2. 低层 HTTP
# ================================================================
def _get_json(url: str, params: dict[str, Any],
              timeout: int = 12) -> Any:
    q = urllib.parse.urlencode(params, doseq=True)
    req = urllib.request.Request(f"{url}?{q}", headers={
        "User-Agent": _UA, "Accept": "application/json",
        "Accept-Language": "zh-CN,zh;q=0.9",
    })
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return json.loads(r.read().decode("utf-8", "replace"))
    except Exception:       # noqa: BLE001
        return None


# ================================================================
# 3. 真实性校验
# ================================================================
_ADMIN_SUFFIX = ("市", "区", "县", "镇", "街道", "省", "村", "社区")


def _is_admin_name(name: str) -> bool:
    n = name.strip()
    if len(n) <= 4 and n.endswith(_ADMIN_SUFFIX):
        return True
    if n in ("中国", "广东", "佛山", "佛山市", "顺德", "顺德区", "禅城区",
             "南海区", "三水区", "高明区", "广州", "广州市", "深圳", "深圳市",
             "东莞", "东莞市", "中山", "中山市", "广东省"):
        return True
    return False


def _is_suggestion(name: str) -> bool:
    return any(k in name for k in (
        "想了解", "做旅行", "答疑解惑", "相关搜索", "猜你想问",
        "百度为您推荐", "更多结果", "首页", "导航", "路况",
        "地块", "建设项目", "工程", "中转站", "回收站", "垃圾",
        "临时", "占位", "储备地块", "控制性详细规划",
    ))


#: ★ OSM 类别白名单 —— 只有这些类别才算「能去的地点」
#: 实测不加过滤时，Photon 会把公交站、地铁站、工厂、银行都返回来
#: （搜「佛山 KTV」返回「佛山地铁2号线」×4）。
#: 这些进了 AI 上下文，模型就会把地铁站当 KTV 用。
VALID_OSM_VALUES = {
    # 餐饮
    "restaurant", "fast_food", "cafe", "bar", "pub", "food_court",
    "tea_house", "ice_cream", "confectionery", "bakery", "biergarten",
    # 住宿
    "hotel", "hostel", "guest_house", "apartment", "resort", "motel",
    "chalet", "villa", "camp_site", "caravan_site",
    # 景点 / 文化
    "attraction", "museum", "gallery", "artwork", "viewpoint",
    "monument", "memorial", "ruins", "castle", "zoo", "theme_park",
    "aquarium", "planetarium", "cultural_centre", "arts_centre",
    # 休闲
    "park", "garden", "nature_reserve", "picnic_site", "playground",
    "play_area", "sports_centre", "fitness_centre", "swimming_pool",
    "pitch", "stadium", "golf_course", "sports_hall", "bowling_alley",
    # 购物
    "mall", "department_store", "supermarket", "clothes", "shoes",
    "bag", "jewelry", "watch", "cosmetics", "books", "convenience",
    "marketplace", "electronics", "furniture", "car", "bicycle",
    # 服务
    "massage", "spa", "sauna", "nightclub", "karaoke", "casino",
    "music_venue", "theatre", "cinema", "library", "place_of_worship",
    "community_centre", "post_office", "bank", "pharmacy",
    "hospital", "clinic", "doctor", "police", "fire_station",
    "townhall", "school", "university", "college", "kindergarten",
}


def _looks_real(name: str, osm_value: str = "") -> bool:
    n = (name or "").strip()
    if len(n) < 2 or len(n) > 40:
        return False
    if _is_admin_name(n) or _is_suggestion(n):
        return False
    # ★ OSM 类别白名单 —— 有类别且不在白名单 → 丢掉
    if osm_value:
        v = osm_value.split("=")[-1].strip().lower()
        if v and v not in VALID_OSM_VALUES:
            return False
    return True


# ================================================================
# 4. Photon 检索
# ================================================================
def _photon(keyword: str, limit: int = 12,
            lang: str = "default") -> list[dict[str, Any]]:
    data = _get_json("https://photon.komoot.io/api/", {
        "q": keyword, "limit": max(1, min(limit, 20)), "lang": lang})
    if not isinstance(data, dict):
        return []
    out: list[dict[str, Any]] = []
    for f in (data.get("features") or []):
        if not isinstance(f, dict):
            continue
        props = f.get("properties") or {}
        geom = f.get("geometry") or {}
        coords = geom.get("coordinates") or []
        name = str(props.get("name") or "").strip()
        if not name:
            continue
        lat = float(coords[1]) if len(coords) > 1 else 0.0
        lng = float(coords[0]) if len(coords) > 0 else 0.0
        out.append({
            "name": name,
            "lat": lat, "lng": lng,
            "street": str(props.get("street") or ""),
            "district": str(props.get("district") or props.get("city") or ""),
            "osm_tag": str(props.get("osm_tag") or ""),
            "osm_value": str(props.get("osm_value") or ""),
            "type": str(props.get("type") or ""),
            "state": str(props.get("state") or ""),
            "source": "OpenStreetMap",
            "source_url": (f"https://www.openstreetmap.org/?mlat={lat}&mlon={lng}"
                           f"#map=17/{lat}/{lng}") if lat else "",
        })
    return out


# ================================================================
# 5. 主接口
# ================================================================
# ================================================================
# 缓存（Photon 偶尔限流，缓存能扛住连续点击）
# ================================================================
_CACHE: dict[str, list[dict[str, Any]]] = {}
_CACHE_TTL = 1800        # 30 分钟


def _cache_get(key: str) -> list[dict[str, Any]] | None:
    return _CACHE.get(key)


def _cache_put(key: str, rows: list[dict[str, Any]]) -> None:
    if len(_CACHE) > 200:
        _CACHE.clear()
    _CACHE[key] = rows



def _fmt_hour(v: Any) -> str:
    """把 '9.0' / 9.0 转成 '09:00'。"""
    try:
        h = float(v)
    except (TypeError, ValueError):
        return ""
    if h <= 0:
        return ""
    hh = int(h)
    mm = int(round((h - hh) * 60))
    if mm >= 60:
        hh += 1; mm = 0
    return f"{hh:02d}:{mm:02d}"

def _local_fallback(city: str, area: str, activity: str,
                    limit: int = 8) -> list[dict[str, Any]]:
    """★ 本地点库兜底 —— 外部检索挂掉时至少有真实地点。

    实测 2026-12-02：Photon 会在连续请求后返回空（限流），
    单靠它整条链路就废了。本地库里 22 个已采集的真实地点
    （含品类、人均、地址）虽然少，但**是真的**。
    """
    try:
        from . import store
        allp = store.list_places()
    except Exception:       # noqa: BLE001
        return []
    cats = set(K.activity_cats(activity))
    out: list[dict[str, Any]] = []
    for r in allp:
        if str(r.get("status") or "active") != "active":
            continue
        pc = str(r.get("category") or "")
        # ★ 精确匹配：品类必须命中该活动的 cats。
        #   之前用「大组」宽松匹配，导致 spa 活动里混进「Livehouse」「桌游吧」
        #   （它们属于 play 大组）—— 沐足报告里出现 Livehouse 很不专业。
        if pc not in cats:
            continue
        if city and str(r.get("city") or "") not in ("", city):
            continue
        if area and area not in str(r.get("district") or "") \
                and area not in str(r.get("address") or ""):
            # 区域不匹配也先收着 —— 总比没有强
            pass
        out.append({
            "name": r.get("name"), "lat": r.get("lat") or 0,
            "lng": r.get("lng") or 0,
            "district": r.get("district") or "", "street": r.get("address") or "",
            "address": r.get("address") or "",
            "osm_tag": f"local:{pc}", "osm_value": pc, "type": "",
            "avg_cost": r.get("avg_cost"), "rating": r.get("score"),
            "open_from": _fmt_hour(r.get("open_from")),
            "open_to": _fmt_hour(r.get("open_to")),
            "phone": r.get("phone") or "",
            "source": "本地库", "source_url": "",
            "activity": activity, "activity_name": K.activity_label(activity),
            "query_area": area or city,
        })
        if len(out) >= limit:
            break
    return out


def search_activity(province: str = "", city: str = "", county: str = "",
                    activity: str = "", area: str = "",
                    limit: int = 8) -> list[dict[str, Any]]:
    """按「省/市/县 + 娱乐方式」搜精准 POI。

    ★ v3：签名换成三级地理 —— **不再限定佛山市顺德区**。
    """
    ck = f"{province}|{city}|{county}|{area}|{activity}|{limit}"
    cached = _cache_get(ck)
    if cached is not None:
        return cached[:limit]

    kw = _activity_keyword(activity, area)
    if not kw:
        _cache_put(ck, [])
        return []

    res = SS.search_around(province=province, city=city, county=county,
                           keyword=kw, limit=limit)
    out: list[dict[str, Any]] = []
    for r in res.get("items") or []:
        row = dict(r)
        row["activity"] = activity
        row["activity_name"] = K.activity_label(activity)
        row["query_area"] = geo.geo_label(province, city, county) or area
        out.append(row)
    _cache_put(ck, out[:limit])
    return out[:limit]


def _activity_keyword(activity: str, area: str = "") -> str:
    """娱乐方式 → 中文检索关键词。

    ★ 用中文（百度地图对中文最准）；
    ``ACTIVITY_SEARCH_TERMS`` 的第一个词就是最贴切的品类词。
    """
    terms = K.ACTIVITY_SEARCH_TERMS.get(activity) or []
    if terms:
        return terms[0]
    cats = K.activity_cats(activity)
    if cats:
        return cats[0]
    return activity or ""


def search_multi(province: str = "", city: str = "", county: str = "",
                 activities: list[str] | None = None,
                 area: str = "", per_activity: int = 6,
                 total: int = 40) -> list[dict[str, Any]]:
    """多个娱乐方式一起搜，合并去重。"""
    seen: set[str] = set()
    out: list[dict[str, Any]] = []
    for act in (activities or []):
        for r in search_activity(province=province, city=city, county=county,
                                 activity=act, area=area,
                                 limit=per_activity):
            key = str(r.get("name") or "").lower()
            if not key or key in seen:
                continue
            seen.add(key)
            out.append(r)
            if len(out) >= total:
                return out
    return out


def search_geo(province: str = "", city: str = "", county: str = "",
               keyword: str = "", limit: int = 15,
               use_xhs: bool = True, use_web: bool = True
               ) -> dict[str, Any]:
    """v3 主入口：三级地理 + 关键词的多源检索。

    返回 ``search_sources.search_around`` 的结构（含 ``sources`` /
    ``messages`` / ``center``）。
    """
    return SS.search_around(province=province, city=city, county=county,
                             keyword=keyword, limit=limit,
                             use_xhs=use_xhs, use_web=use_web)


def recommend(province: str = "", city: str = "", county: str = "",
              companions: list[dict[str, Any]] | None = None,
              limit: int = 20) -> dict[str, Any]:
    """灵活推荐：目标县周边 + 同行人偏好。"""
    return SS.recommend(province=province, city=city, county=county,
                        companions=companions, limit=limit)
