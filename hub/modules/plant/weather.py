"""植物看台 · 天气服务。

给「智能录入」提供**当地的实时天气**，让养护建议真正有针对性。

**免费、免密钥**，按优先级降级：

1. ``wttr.in``      —— ``?format=j1`` 返回 JSON（含日小时预报、日照时长、紫外线）
2. ``api.met.no``   —— 官方预报 API（需 User-Agent），按经纬度
3. ``api.open-meteo`` —— 按经纬度的免费 API

地理编码（城市名 → 经纬度）：
1. ``geocoding-api.open-meteo.com``（中文城市名可用）
2. 本地兜底：一张中国主要城市的经纬度小表

**任何一步失败都不抛异常给上层** —— 返回 ``{"ok": False, ...}``，
调用方（智能识别）会降级成「无天气但仍给通用建议」。
"""
from __future__ import annotations

import json
import time
from typing import Any

import httpx

_UA = "AIHub-PlantLook/1.0 (local workbench)"

# 简单内存缓存：天气 30 分钟、地理编码 24 小时
_weather_cache: dict[str, tuple[float, dict[str, Any]]] = {}
_geo_cache: dict[str, tuple[float, dict[str, Any]]] = {}
_WEATHER_TTL = 1800.0
_GEO_TTL = 86400.0


# ---------------------------------------------------------------- 中国主要城市兜底表

_CN_CITIES: dict[str, tuple[float, float]] = {
    "北京": (39.9042, 116.4074), "上海": (31.2304, 121.4737),
    "广州": (23.1291, 113.2644), "深圳": (22.5431, 114.0579),
    "杭州": (30.2741, 120.1551), "南京": (32.0603, 118.7969),
    "成都": (30.5728, 104.0668), "重庆": (29.5630, 106.5516),
    "武汉": (30.5928, 114.3055), "西安": (34.3416, 108.9398),
    "天津": (39.3434, 117.3616), "苏州": (31.2989, 120.5853),
    "长沙": (28.2282, 112.9388), "郑州": (34.7466, 113.6254),
    "青岛": (36.0671, 120.3826), "沈阳": (41.8057, 123.4315),
    "大连": (38.9140, 121.6147), "厦门": (24.4798, 118.0894),
    "福州": (26.0745, 119.2965), "合肥": (31.8206, 117.2272),
    "济南": (36.6512, 117.1201), "昆明": (24.8801, 102.8329),
    "贵阳": (26.6470, 106.6302), "南宁": (22.8170, 108.3665),
    "海口": (20.0444, 110.1999), "三亚": (18.2528, 109.5119),
    "哈尔滨": (45.8038, 126.5349), "长春": (43.8171, 125.3235),
    "石家庄": (38.0428, 114.5149), "太原": (37.8706, 112.5489),
    "南昌": (28.6820, 115.8579), "兰州": (36.0611, 103.8343),
    "乌鲁木齐": (43.8256, 87.6168), "拉萨": (29.6520, 91.1721),
    "银川": (38.4872, 106.2309), "西宁": (36.6171, 101.7782),
    "呼和浩特": (40.8424, 111.7500), "香港": (22.3193, 114.1694),
    "澳门": (22.1987, 113.5439), "台北": (25.0330, 121.5654),
    # 广东（用户档案在佛山顺德，必须能查到）
    "佛山": (23.0215, 113.1214), "顺德": (22.8010, 113.2920),
    "东莞": (23.0207, 113.7518), "珠海": (22.2707, 113.5767),
    "中山": (22.5176, 113.3928), "惠州": (23.1115, 114.4162),
    "汕头": (23.3540, 116.6819), "湛江": (21.2707, 110.3594),
    "江门": (22.5789, 113.0815), "肇庆": (23.0469, 112.4653),
    "清远": (23.6818, 113.0560), "韶关": (24.8100, 113.5972),
    "梅州": (24.2886, 116.1225), "潮州": (23.6567, 116.6225),
    "揭阳": (23.5497, 116.3729), "汕尾": (22.7862, 115.3752),
    "河源": (23.7437, 114.7002), "阳江": (21.8592, 111.9822),
    "茂名": (21.6633, 110.9255), "云浮": (22.9152, 112.0444),
    # 浙江
    "宁波": (29.8683, 121.5440), "温州": (27.9938, 120.6994),
    "绍兴": (30.0303, 120.5802), "嘉兴": (30.7522, 120.7500),
    "金华": (29.0784, 119.6474), "台州": (28.6564, 121.4208),
    "湖州": (30.8703, 120.0933), "丽水": (28.4517, 119.9217),
    "衢州": (28.9417, 118.8736), "舟山": (29.9853, 122.2072),
    # 江苏 / 山东 / 河北 / 河南
    "无锡": (31.4912, 120.3119), "常州": (31.8112, 119.9740),
    "南通": (31.9802, 120.8943), "徐州": (34.2058, 117.2841),
    "扬州": (32.3942, 119.4129), "盐城": (33.3496, 120.1615),
    "泰州": (32.4557, 119.9250), "镇江": (32.1878, 119.4250),
    "淮安": (33.6104, 119.0153), "连云港": (34.5967, 119.2216),
    "烟台": (37.4638, 121.4479), "潍坊": (36.7069, 119.1618),
    "淄博": (36.8131, 118.0548), "临沂": (35.1045, 118.3564),
    "济宁": (35.4152, 116.5871), "泰安": (36.1992, 117.0898),
    "威海": (37.5128, 122.1204), "唐山": (39.6304, 118.1804),
    "保定": (38.8739, 115.4646), "廊坊": (39.5379, 116.6836),
    "秦皇岛": (39.9354, 119.6005), "洛阳": (34.6197, 112.4540),
    "开封": (34.7970, 114.3076), "新乡": (35.3026, 113.9268),
    # 湖北 / 湖南 / 四川 / 福建 / 安徽 / 江西 / 广西 / 云南 / 东北
    "宜昌": (30.6919, 111.2865), "襄阳": (32.0090, 112.1224),
    "株洲": (27.8275, 113.1341), "岳阳": (29.3742, 113.1290),
    "常德": (29.0316, 111.6985), "绵阳": (31.4675, 104.6796),
    "泉州": (24.8741, 118.6757), "莆田": (25.4310, 119.0078),
    "漳州": (24.5130, 117.6471), "龙岩": (25.0751, 117.0173),
    "芜湖": (31.3263, 118.4331), "蚌埠": (32.9161, 117.3893),
    "赣州": (25.8311, 114.9350), "九江": (29.7051, 116.0019),
    "柳州": (24.3146, 109.4281), "桂林": (25.2736, 110.2900),
    "北海": (21.4733, 109.1194), "大理": (25.6065, 100.2676),
    "丽江": (26.8721, 100.2299), "鞍山": (41.1086, 122.9946),
}

# 县级市 / 市辖区 → 上级地级市（这些名字地理编码常常查不到，
# 但换个上级市就一定查得到，坐标差别只有十几公里，对天气没影响）
_COUNTY_TO_CITY: dict[str, str] = {
    "晋江": "泉州", "石狮": "泉州", "南安": "泉州", "惠安": "泉州",
    "义乌": "金华", "东阳": "金华", "永康": "金华",
    "慈溪": "宁波", "余姚": "宁波", "奉化": "宁波", "鄞州": "宁波",
    "昆山": "苏州", "常熟": "苏州", "张家港": "苏州", "太仓": "苏州",
    "吴江": "苏州", "吴中": "苏州", "工业园区": "苏州",
    "江阴": "无锡", "宜兴": "无锡", "锡山": "无锡",
    "乐清": "温州", "瑞安": "温州", "瓯海": "温州", "鹿城": "温州",
    "温岭": "台州", "临海": "台州", "椒江": "台州", "黄岩": "台州",
    "诸暨": "绍兴", "上虞": "绍兴", "柯桥": "绍兴", "越城": "绍兴",
    "海宁": "嘉兴", "桐乡": "嘉兴", "平湖": "嘉兴", "嘉善": "嘉兴",
    "增城": "广州", "从化": "广州", "番禺": "广州", "花都": "广州",
    "南沙": "广州", "白云": "广州", "天河": "广州", "海珠": "广州",
    "龙岗": "深圳", "宝安": "深圳", "龙华": "深圳", "南山": "深圳",
    "南海": "佛山", "禅城": "佛山", "三水": "佛山", "高明": "佛山",
    "新会": "江门", "台山": "江门", "开平": "江门", "鹤山": "江门",
    "四会": "肇庆", "高要": "肇庆", "博罗": "惠州", "惠东": "惠州",
    "清城": "清远", "英德": "清远", "龙岗区": "深圳",
}

# 省份名（用于校验 open-meteo 返回的 admin1，避免「佛山」被解析到云南同名村）
_PROVINCES = (
    "北京", "天津", "上海", "重庆", "河北", "山西", "辽宁", "吉林", "黑龙江",
    "江苏", "浙江", "安徽", "福建", "江西", "山东", "河南", "湖北", "湖南",
    "广东", "海南", "四川", "贵州", "云南", "陕西", "甘肃", "青海", "台湾",
    "内蒙古", "广西", "西藏", "宁夏", "新疆", "香港", "澳门",
)


# ---------------------------------------------------------------- 工具


def _get_json(url: str, *, params: dict[str, Any] | None = None,
              timeout: float = 12.0,
              headers: dict[str, str] | None = None) -> Any:
    h = {"User-Agent": _UA}
    if headers:
        h.update(headers)
    with httpx.Client(timeout=timeout, follow_redirects=True) as c:
        r = c.get(url, params=params, headers=h)
        r.raise_for_status()
        return r.json()


def _cache_get(store: dict[str, tuple[float, dict[str, Any]]],
               key: str, ttl: float) -> dict[str, Any] | None:
    hit = store.get(key)
    if hit and (time.time() - hit[0]) < ttl:
        return hit[1]
    return None


def _cache_put(store: dict[str, tuple[float, dict[str, Any]]],
                key: str, value: dict[str, Any]) -> None:
    store[key] = (time.time(), value)


# ---------------------------------------------------------------- 地理编码


def _addr_candidates(q: str) -> list[str]:
    """从中文详细地址里拆出可查的地点候选（由精确到宽泛）。

    「广东省佛山市顺德区北滘镇绿城杨柳郡二期 21 栋 3103」
      → ["顺德", "顺德区", "佛山", "佛山市", "佛山 顺德", 原文]

    为什么要拆：地理编码接口对「佛山市顺德区」这种组合名往往查不到，
    但对「顺德」「佛山」都能查到 —— 拆开逐个试才有命中率。
    """
    raw = (q or "").strip()
    key = raw.replace(" ", "").replace("　", "")
    out: list[str] = []

    def push(x: str) -> None:
        x = x.strip(" ，,、")
        if not x or x in out:
            return
        if len(x) < 2:
            return
        out.append(x)

    # 1) 区/县（最精确）
    districts: list[str] = []
    for suffix in ("区", "县", "市", "旗"):
        idx = 0
        while True:
            i = key.find(suffix, idx)
            if i < 0:
                break
            seg = key[: i + 1]
            # 只要最后两级（市 + 区县）
            for cut in ("省", "自治区"):
                j = seg.rfind(cut)
                if j >= 0:
                    seg = seg[j + len(cut):]
            districts.append(seg)
            idx = i + 1
    for seg in districts:
        # 「佛山市顺德区」→ 取最后一段「顺德区」
        last = seg
        for cut in ("市",):
            j = last.rfind(cut)
            if j > 0:
                last = last[j + 1:]
        if last:
            push(last)
            push(last.rstrip("区县市旗"))
            # 带上级的「佛山 顺德」
            if seg != last:
                parent = seg[: seg.rfind("市") + 1] if "市" in seg else ""
                if parent:
                    push(parent.strip("市") + " " + last.rstrip("区县市旗"))

    # 2) 市
    if "市" in key:
        head = key
        for cut in ("省", "自治区"):
            j = head.rfind(cut)
            if j >= 0:
                head = head[j + len(cut):]
        j = head.find("市")
        if j > 0:
            push(head[: j + 1])
            push(head[:j])
    # 3) 省
    for prov in _PROVINCES:
        if key.startswith(prov) or prov in key[:6]:
            push(prov)
            break
    # 3.5) 县级市 → 上级地级市
    for county_name, city_name in _COUNTY_TO_CITY.items():
        if county_name in key:
            push(city_name)
            break

    # 4) 原文 / 去掉门牌号后的原文
    push(raw)
    m = raw.find("路")
    if m > 0:
        push(raw[: m + 1])
    return out[:8]


def _province_of(q: str) -> str:
    key = (q or "").replace(" ", "")
    for prov in _PROVINCES:
        if key.startswith(prov) or prov in key[:6]:
            return prov
    return ""


def _pick_geo(results: list[dict[str, Any]], want_name: str,
              province: str) -> dict[str, Any] | None:
    """从地理编码结果里挑最可能是「用户想要的」那一个。

    规则：省份匹配优先 → 名字完整匹配 → 人口多（真的城市而不是同名村）。
    """
    if not results:
        return None
    scored: list[tuple[float, dict[str, Any]]] = []
    for r in results:
        name = str(r.get("name") or "")
        admin = str(r.get("admin1") or "")
        score = 0.0
        if province and (province in admin or admin in province or
                         province.rstrip("省市") in admin):
            score += 100.0
        if name == want_name:
            score += 40.0
        elif want_name and want_name in name:
            score += 15.0
        score += min(float(r.get("population") or 0), 5_000_000.0) / 100_000.0
        scored.append((score, r))
    scored.sort(key=lambda x: x[0], reverse=True)
    best_score, best = scored[0]
    # 完全对不上省份的结果只当兜底（≤ 本地知识可用时）
    if province and best_score < 20:
        return None
    return best


def geocode(query: str) -> dict[str, Any]:
    """城市名 / 详细地址 → 经纬度。

    策略（按命中率排序）：
      1. **本地城市表**（坐标可靠，覆盖全国主要城市 + 佛山/顺德等）
      2. open-meteo 地理编码，按候选逐个试，并用省份/人口给结果打分
         （否则「佛山」会被匹配到云南的同名村）

    返回 ``{"ok": True, "latitude": .., "longitude": .., "name": ..}``
    或 ``{"ok": False, "error": "..."}``。
    """
    q = (query or "").strip()
    if not q:
        return {"ok": False, "error": "没填地址"}

    cached = _cache_get(_geo_cache, q, _GEO_TTL)
    if cached is not None:
        return dict(cached)

    province = _province_of(q)
    candidates = _addr_candidates(q)

    # ---- 1) 本地城市表优先（权威坐标，且不会张冠李戴）----
    for cand in candidates:
        bare = cand.replace(" ", "")
        for suffix in ("市", "地区", "特别行政区", "自治区", "区", "县", "旗"):
            if bare.endswith(suffix):
                bare = bare[: -len(suffix)]
                break
        for cname, (lat, lon) in _CN_CITIES.items():
            if bare and (cname == bare or
                         (len(bare) >= 2 and bare.startswith(cname))):
                out = {"ok": True, "latitude": lat, "longitude": lon,
                       "name": cname, "admin": province, "country": "中国",
                       "source": "本地城市表", "matched_on": cand}
                _cache_put(_geo_cache, q, out)
                return out

    # ---- 2) open-meteo 地理编码（逐候选 + 打分）----
    for cand in candidates:
        try:
            data = _get_json(
                "https://geocoding-api.open-meteo.com/v1/search",
                params={"name": cand, "count": 8, "language": "zh",
                        "format": "json"},
                timeout=10.0,
            )
        except Exception:      # noqa: BLE001
            continue
        res = (data.get("results") or [])
        best = _pick_geo(res, cand.replace(" ", ""), province)
        if best is None:
            continue
        try:
            out = {
                "ok": True,
                "latitude": float(best.get("latitude")),
                "longitude": float(best.get("longitude")),
                "name": str(best.get("name") or cand),
                "admin": str(best.get("admin1") or province or ""),
                "country": str(best.get("country") or ""),
                "source": "open-meteo",
                "matched_on": cand,
            }
        except (TypeError, ValueError):
            continue
        _cache_put(_geo_cache, q, out)
        return out

    return {"ok": False,
            "error": f"查不到「{q}」的位置（试过：{'、'.join(candidates[:4])}）"}


# ---------------------------------------------------------------- 天气


def _norm_desc(raw: Any) -> str:
    """把 wttr.in 的英文天气描述翻成中文。"""
    s = str(raw or "").strip()
    if not s:
        return ""
    table = {
        "sunny": "晴", "clear": "晴", "partly cloudy": "多云",
        "cloudy": "阴", "overcast": "阴天", "mist": "有雾",
        "fog": "有雾", "haze": "霾", "smoky haze": "烟霾",
        "light rain": "小雨", "light rain shower": "阵雨",
        "moderate rain": "中雨", "moderate rain at times": "间歇中雨",
        "heavy rain": "大雨", "heavy rain at times": "间歇大雨",
        "patchy rain possible": "局部有雨",
        "patchy light rain": "零星小雨",
        "thundery outbreaks possible": "可能有雷暴",
        "thundery outbreaks in nearby": "附近有雷暴",
        "light snow": "小雪", "patchy snow possible": "局部有雪",
        "blizzard": "暴风雪", "ice pellets": "冰粒",
        "drizzle": "毛毛雨", "freezing fog": "冻雾",
    }
    low = s.lower()
    if low in table:
        return table[low]
    for k, v in table.items():
        if k in low:
            return v
    return s


def _from_wttr(lat: float, lon: float, label: str) -> dict[str, Any]:
    """wttr.in：``?format=j1&lat=..&lon=..``"""
    data = _get_json(
        "https://wttr.in/" + label,
        params={"format": "j1", "lat": f"{lat:.4f}", "lon": f"{lon:.4f}"},
        timeout=15.0,
    )
    cur = (data.get("current_condition") or [{}])[0]
    days = data.get("weather") or []
    d0 = days[0] if days else {}

    def _num(v: Any, d: float = 0.0) -> float:
        try:
            return float(v)
        except (TypeError, ValueError):
            return d

    hourly = d0.get("hourly") or []
    rain_chance = max([_num(h.get("chanceofrain")) for h in hourly] or [0.0])

    return {
        "ok": True,
        "source": "wttr.in",
        "location": label,
        "latitude": lat,
        "longitude": lon,
        "temp_c": _num(cur.get("temp_C")),
        "feels_like_c": _num(cur.get("FeelsLikeC")),
        "humidity": _num(cur.get("humidity")),
        "precip_mm": _num(cur.get("precipMM")),
        "wind_kph": _num(cur.get("windspeedKmph")),
        "condition": _norm_desc(
            (cur.get("weatherDesc") or [{}])[0].get("value")),
        "uv_index": _num(cur.get("uvIndex")),
        "today_max_c": _num(d0.get("maxtempC")),
        "today_min_c": _num(d0.get("mintempC")),
        "sun_hours": _num(d0.get("sunHour")),
        "rain_chance_pct": rain_chance,
        "forecast": [
            {
                "date": str(d.get("date") or ""),
                "max_c": _num(d.get("maxtempC")),
                "min_c": _num(d.get("mintempC")),
                "sun_hours": _num(d.get("sunHour")),
                "uv_index": _num(d.get("uvIndex")),
                "rain_chance_pct": max(
                    [_num(h.get("chanceofrain")) for h in (d.get("hourly") or [])]
                    or [0.0]),
            }
            for d in days[:3]
        ],
        "fetched_at": time.strftime("%Y-%m-%d %H:%M:%S"),
    }


def _from_metno(lat: float, lon: float, label: str) -> dict[str, Any]:
    """api.met.no：按经纬度，返回近 24 小时逐 3 小时预报。"""
    data = _get_json(
        f"https://api.met.no/weatherapi/locationforecast/2.0/compact"
        f"?lat={lat:.4f}&lon={lon:.4f}",
        timeout=15.0,
    )
    ts = (data.get("properties") or {}).get("timeseries") or []
    if not ts:
        raise ValueError("met.no 无数据")
    cur = ts[0].get("data", {}).get("instant", {}).get("details", {})

    def _num(v: Any, d: float = 0.0) -> float:
        try:
            return float(v)
        except (TypeError, ValueError):
            return d

    # 未来 24 小时的降水与温度极值
    nxt = ts[:9]
    rains = [_num(t.get("data", {}).get("next_1_hours", {})
                   .get("details", {}).get("precipitation_amount"))
             for t in nxt]
    temps = [_num(t.get("data", {}).get("instant", {})
                   .get("details", {}).get("air_temperature"))
             for t in nxt]
    clouds = [_num(t.get("data", {}).get("instant", {})
                    .get("details", {}).get("cloud_area_fraction"))
              for t in nxt]

    return {
        "ok": True,
        "source": "met.no",
        "location": label,
        "latitude": lat,
        "longitude": lon,
        "temp_c": _num(cur.get("air_temperature")),
        "feels_like_c": _num(cur.get("air_temperature")),
        "humidity": _num(cur.get("relative_humidity")),
        "precip_mm": sum(r for r in rains if r > 0),
        "wind_kph": _num(cur.get("wind_speed")) * 3.6,
        "condition": _norm_desc(
            "cloudy" if (max(clouds) if clouds else 0) > 70 else "clear"),
        "uv_index": 0.0,
        "today_max_c": max(temps) if temps else 0.0,
        "today_min_c": min(temps) if temps else 0.0,
        "sun_hours": round((100 - (sum(clouds) / len(clouds) if clouds else 50))
                           / 100 * 12, 1),
        "rain_chance_pct": 0.0,
        "forecast": [],
        "fetched_at": time.strftime("%Y-%m-%d %H:%M:%S"),
    }


def _from_openmeteo(lat: float, lon: float, label: str) -> dict[str, Any]:
    """api.open-meteo：按经纬度。"""
    data = _get_json(
        "https://api.open-meteo.com/v1/forecast",
        params={
            "latitude": f"{lat:.4f}", "longitude": f"{lon:.4f}",
            "current": "temperature_2m,relative_humidity_2m,precipitation,"
                       "weather_code,wind_speed_10m",
            "daily": "temperature_2m_max,temperature_2m_min,precipitation_sum,"
                     "daylight_duration,uv_index_max",
            "timezone": "auto", "forecast_days": 3,
        },
        timeout=15.0,
    )
    cur = data.get("current") or {}
    daily = data.get("daily") or {}

    def _num(v: Any, d: float = 0.0) -> float:
        try:
            return float(v)
        except (TypeError, ValueError):
            return d

    dates = daily.get("time") or []
    forecast = []
    for i, d in enumerate(dates[:3]):
        forecast.append({
            "date": str(d),
            "max_c": _num((daily.get("temperature_2m_max") or [0] * 9)[i]
                          if i < len(daily.get("temperature_2m_max") or []) else 0),
            "min_c": _num((daily.get("temperature_2m_min") or [0] * 9)[i]
                          if i < len(daily.get("temperature_2m_min") or []) else 0),
            "sun_hours": round(_num((daily.get("daylight_duration") or [0] * 9)[i]
                                    if i < len(daily.get("daylight_duration") or []) else 0) / 3600, 1),
            "uv_index": _num((daily.get("uv_index_max") or [0] * 9)[i]
                              if i < len(daily.get("uv_index_max") or []) else 0),
            "rain_chance_pct": 0.0,
        })

    return {
        "ok": True,
        "source": "open-meteo",
        "location": label,
        "latitude": lat,
        "longitude": lon,
        "temp_c": _num(cur.get("temperature_2m")),
        "feels_like_c": _num(cur.get("temperature_2m")),
        "humidity": _num(cur.get("relative_humidity_2m")),
        "precip_mm": _num(cur.get("precipitation")),
        "wind_kph": _num(cur.get("wind_speed_10m")),
        "condition": _norm_desc(_wmo_desc(cur.get("weather_code"))),
        "uv_index": forecast[0]["uv_index"] if forecast else 0.0,
        "today_max_c": forecast[0]["max_c"] if forecast else 0.0,
        "today_min_c": forecast[0]["min_c"] if forecast else 0.0,
        "sun_hours": forecast[0]["sun_hours"] if forecast else 0.0,
        "rain_chance_pct": 0.0,
        "forecast": forecast,
        "fetched_at": time.strftime("%Y-%m-%d %H:%M:%S"),
    }


def _wmo_desc(code: Any) -> str:
    try:
        c = int(code)
    except (TypeError, ValueError):
        return "clear"
    if c == 0:
        return "clear"
    if c in (1, 2):
        return "partly cloudy"
    if c == 3:
        return "overcast"
    if c in (45, 48):
        return "fog"
    if c in (51, 53, 55, 56, 57):
        return "drizzle"
    if c in (61, 63, 65, 66, 67):
        return "moderate rain"
    if c in (71, 73, 75, 77):
        return "light snow"
    if c in (80, 81, 82):
        return "moderate rain"
    if c in (85, 86):
        return "light snow"
    if c in (95, 96, 99):
        return "thundery outbreaks possible"
    return "clear"


# ---------------------------------------------------------------- 对外


def fetch_weather(address: str = "", latitude: float | None = None,
                  longitude: float | None = None) -> dict[str, Any]:
    """取某地的天气。三个来源依次降级，全失败返回 ok=False。

    - ``address``  非空时优先用它做地理编码
    - ``latitude`` / ``longitude`` 都给了就直接用坐标（跳过地理编码）
    """
    lat, lon, label = None, None, address.strip()

    if latitude is not None and longitude is not None and \
            (abs(latitude) > 0.001 or abs(longitude) > 0.001):
        lat, lon = float(latitude), float(longitude)
        label = label or f"{lat:.3f},{lon:.3f}"
    elif address.strip():
        geo = geocode(address)
        if not geo.get("ok"):
            return {"ok": False, "error": geo.get("error") or "地址解析失败",
                    "address": address}
        lat, lon = geo["latitude"], geo["longitude"]
        label = geo.get("name") or address
        if geo.get("admin") and geo["admin"] not in label:
            label = f"{geo['admin']}·{label}"
    else:
        return {"ok": False, "error": "没有地址也没有坐标"}

    key = f"{lat:.3f},{lon:.3f}"
    cached = _cache_get(_weather_cache, key, _WEATHER_TTL)
    if cached is not None:
        out = dict(cached)
        out["cached"] = True
        return out

    errors: list[str] = []
    for fn in (_from_wttr, _from_metno, _from_openmeteo):
        try:
            w = fn(lat, lon, label)
            if w.get("ok"):
                w["address"] = address
                _cache_put(_weather_cache, key, w)
                return w
        except Exception as e:      # noqa: BLE001
            errors.append(f"{fn.__name__}: {e}")

    return {"ok": False, "error": "天气服务都连不上",
            "detail": "; ".join(errors[:3]), "address": address}


def weather_summary(w: dict[str, Any]) -> str:
    """把天气压成一段给 LLM 看的中文摘要。"""
    if not w or not w.get("ok"):
        return ""
    bits = [
        f"当前 {w.get('temp_c')}℃（体感 {w.get('feels_like_c')}℃）",
        f"空气湿度 {w.get('humidity')}%",
        f"天气 {w.get('condition') or '未知'}",
    ]
    if w.get("precip_mm"):
        bits.append(f"近期降水 {w['precip_mm']}mm")
    if w.get("rain_chance_pct"):
        bits.append(f"今日降水概率 {w['rain_chance_pct']}%")
    if w.get("today_max_c") or w.get("today_min_c"):
        bits.append(f"今日 {w.get('today_min_c')}~{w.get('today_max_c')}℃")
    if w.get("sun_hours"):
        bits.append(f"日照 {w['sun_hours']} 小时")
    if w.get("humidity"):
        bits.append(f"相对湿度 {w['humidity']}%")
    fc = w.get("forecast") or []
    if len(fc) > 1:
        bits.append("未来几天："
                    + "；".join(f"{d.get('date')} {d.get('min_c')}~{d.get('max_c')}℃"
                                for d in fc[:3]))
    return "，".join(bits)


def to_json_text(w: dict[str, Any]) -> str:
    """天气存库用的紧凑 JSON。"""
    if not w:
        return ""
    if not w.get("ok"):
        return json.dumps({"ok": False, "error": w.get("error")},
                          ensure_ascii=False)
    keep = ("source", "location", "latitude", "longitude", "temp_c",
            "feels_like_c", "humidity", "precip_mm", "condition", "uv_index",
            "today_max_c", "today_min_c", "sun_hours", "rain_chance_pct")
    out = {k: w.get(k) for k in keep}
    out["ok"] = True
    if w.get("forecast"):
        out["forecast"] = w["forecast"][:3]
    return json.dumps(out, ensure_ascii=False)
