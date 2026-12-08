"""个人行程 · 目的地天气（open-meteo 免费 API，无需 key）。

**诚实性红线**
------------
- 天气必须来自真实 API —— 每次抓取记录 ``fetched_at``（本地时间），前端原样展示
- 地理编码结果按城市缓存到 ``data/schedule/cache/geo_<name>.json``
- 预报按「城市 + 日期段」缓存 3 小时（``wx_<hash>.json``），避免反复打 API
- API 挂了 / 城市找不到 → 如实返回 error，**不编数据**

**API**
------
- geocoding: ``https://geocoding-api.open-meteo.com/v1/search?name=城市&count=8&language=zh``
- forecast:  ``https://api.open-meteo.com/v1/forecast?latitude=..&longitude=..
  &daily=temperature_2m_max,temperature_2m_min,precipitation_probability_max,
  precipitation_sum,weathercode&timezone=Asia/Shanghai&start_date=..&end_date=..``

★ 踩过的坑：daily 变量叫 ``precipitation_probability_max``，
  直接写 ``precipitation_probability`` 会 400（Cannot initialize ForecastVariableDaily）。
"""
from __future__ import annotations

import hashlib
import json
import time
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any

import httpx

from hub.modules.schedule import paths as sched_paths

GEO_URL = "https://geocoding-api.open-meteo.com/v1/search"
FC_URL = "https://api.open-meteo.com/v1/forecast"
CACHE_DIR: Path = sched_paths.CACHE_DIR          # data/schedule/cache
GEO_TTL = 30 * 86400                             # 地理编码几乎不变 → 缓存 30 天
FC_TTL = 3 * 3600                                # 预报缓存 3 小时

#: WMO weathercode → 中文（open-meteo 官方码表常用段）
WMO_CODES = {
    0: "晴", 1: "基本晴", 2: "多云", 3: "阴",
    45: "雾", 48: "雾凇",
    51: "毛毛雨", 53: "小雨", 55: "浓毛毛雨",
    56: "冻毛毛雨", 57: "冻毛毛雨",
    61: "小雷阵雨", 63: "中雷阵雨", 65: "大雷阵雨",
    66: "冻雨", 67: "冻雨",
    71: "小雪", 73: "中雪", 75: "大雪", 77: "米雪",
    80: "小阵雨", 81: "中阵雨", 82: "强阵雨",
    85: "小阵雪", 86: "大阵雪",
    95: "雷暴", 96: "雷暴伴冰雹", 99: "强雷暴伴冰雹",
}


# ================================================================
# 建表（★ 天气缓存）
# ================================================================
_WX_TABLE_DDL = """
CREATE TABLE IF NOT EXISTS schedule_weather_cache (
    city       TEXT NOT NULL,
    day        TEXT NOT NULL,
    payload    TEXT DEFAULT '{}',
    fetched_at TEXT NOT NULL,
    PRIMARY KEY (city, day)
);
"""


def ensure_tables() -> None:
    """建表（★ 幂等）。"""
    from hub import db
    for stmt in _WX_TABLE_DDL.strip().split(";"):
        if stmt.strip():
            db.execute(stmt.strip())


def _now() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def _cache_get(name: str, ttl: int) -> Any | None:
    p = CACHE_DIR / name
    if not p.exists():
        return None
    try:
        if time.time() - p.stat().st_mtime > ttl:
            return None
        return json.loads(p.read_text("utf-8"))
    except (OSError, ValueError):
        return None


def _cache_put(name: str, data: Any) -> None:
    try:
        CACHE_DIR.mkdir(parents=True, exist_ok=True)
        (CACHE_DIR / name).write_text(
            json.dumps(data, ensure_ascii=False), "utf-8")
    except OSError:
        pass


# ================================================================
# 地理编码
# ================================================================

#: feature_code 优先级：行政中心 > 普通城市 > 其它（岛屿/山峰不要当目的地）
_FEATURE_RANK = {"PPLC": 0, "PPLA": 1, "PPL": 2}


def geocode(city: str) -> dict[str, Any]:
    """城市名 → {name, latitude, longitude, admin1, country, ...}。

    找不到返回 ``{"error": ...}``。结果缓存 30 天。
    ★ 「青岛」会先搜出大连的青岛**岛**（PPL）—— 按 feature_code 排序，
      行政中心/城市优先，国家限中国。
    """
    city = str(city or "").strip()
    if not city:
        return {"error": "城市名为空"}
    cache_name = f"geo_{hashlib.sha1(city.encode()).hexdigest()[:12]}.json"
    cached = _cache_get(cache_name, GEO_TTL)
    if cached is not None and not cached.get("error"):
        return cached

    try:
        r = httpx.get(GEO_URL, params={"name": city, "count": 8, "language": "zh"},
                      timeout=15.0)
        r.raise_for_status()
        results = (r.json() or {}).get("results") or []
    except (httpx.HTTPError, ValueError) as e:
        return {"error": f"地理编码请求失败：{e}"}

    if not results:
        out = {"city": city, "error": "地理编码没找到这个城市"}
        _cache_put(cache_name, out)          # 负缓存也存，别反复打
        return out

    def rank(x: dict[str, Any]) -> tuple:
        fc = str(x.get("feature_code") or "")
        country_cn = 0 if str(x.get("country_code") or "") == "CN" else 1
        return (_FEATURE_RANK.get(fc, 3), country_cn, -int(x.get("population") or 0))

    best = sorted(results, key=rank)[0]
    out = {
        "city": city,
        "name": best.get("name"),
        "latitude": best.get("latitude"),
        "longitude": best.get("longitude"),
        "admin1": best.get("admin1"),
        "country": best.get("country"),
        "feature_code": best.get("feature_code"),
        "fetched_at": _now(),
    }
    _cache_put(cache_name, out)
    return out


# ================================================================
# 预报
# ================================================================

def forecast(city: str, start: str, end: str, force: bool = False
             ) -> dict[str, Any]:
    """某城市一段日期的逐日预报。

    ``start``/``end`` 为 ``YYYY-MM-DD``。返回：
    ``{"city", "geo", "days": [{"date","tmax","tmin","pop","precip","code","desc"}],
       "fetched_at", "cached": bool}``
    """
    start = str(start or "")[:10]
    end = str(end or "")[:10]
    if not start or not end:
        return {"city": city, "error": "缺少日期范围"}

    cache_name = "wx_" + hashlib.sha1(
        f"{city}|{start}|{end}".encode()).hexdigest()[:12] + ".json"
    if not force:
        cached = _cache_get(cache_name, FC_TTL)
        if cached is not None and not cached.get("error"):
            cached["cached"] = True
            return cached

    geo = geocode(city)
    if geo.get("error") or geo.get("latitude") is None:
        return {"city": city, "geo": geo, "error": geo.get("error", "找不到坐标")}

    params = {
        "latitude": geo["latitude"], "longitude": geo["longitude"],
        "daily": ("temperature_2m_max,temperature_2m_min,"
                  "precipitation_probability_max,precipitation_sum,weathercode"),
        "timezone": "Asia/Shanghai",
        "start_date": start, "end_date": end,
    }
    try:
        r = httpx.get(FC_URL, params=params, timeout=20.0)
        r.raise_for_status()
        data = r.json() or {}
    except (httpx.HTTPError, ValueError) as e:
        return {"city": city, "geo": geo, "error": f"预报请求失败：{e}"}

    daily = data.get("daily") or {}
    dates = daily.get("time") or []
    if not dates:
        return {"city": city, "geo": geo,
                "error": str(data.get("reason") or "API 没返回逐日数据")}

    days = []
    for i, d in enumerate(dates):
        code = daily.get("weathercode", [None] * len(dates))[i]
        days.append({
            "date": d,
            "tmax": _num(daily.get("temperature_2m_max"), i),
            "tmin": _num(daily.get("temperature_2m_min"), i),
            "pop": _num(daily.get("precipitation_probability_max"), i),
            "precip": _num(daily.get("precipitation_sum"), i),
            "code": code,
            "desc": WMO_CODES.get(int(code), f"代码{code}") if code is not None else "",
        })
    out = {
        "city": city,
        "geo": {"name": geo.get("name"), "admin1": geo.get("admin1"),
                "latitude": geo["latitude"], "longitude": geo["longitude"]},
        "days": days,
        "fetched_at": _now(),          # ★ 诚实性：真实抓取时间，前端展示
        "cached": False,
    }
    _cache_put(cache_name, out)
    return out


def _num(seq: Any, i: int) -> float | None:
    try:
        v = seq[i]
        return None if v is None else round(float(v), 1)
    except (TypeError, IndexError, ValueError):
        return None


# ================================================================
# 着装 / 行程建议（规则版 —— AI 版在 trips.py 里叠加）
# ================================================================

def dress_for_day(day: dict[str, Any]) -> str:
    """按温度 + 降雨给一条着装建议（纯规则，可解释）。"""
    tmax = day.get("tmax")
    tmin = day.get("tmin")
    pop = day.get("pop") or 0
    if tmax is None and tmin is None:
        return "温度数据缺失"
    hi = tmax if tmax is not None else (tmin or 0)
    lo = tmin if tmin is not None else (tmax or 0)

    parts: list[str] = []
    if hi >= 28:
        parts.append("短袖/薄透气为主")
    elif hi >= 22:
        parts.append("长袖衬衫或 T 恤 + 薄外套备用")
    elif hi >= 16:
        parts.append("卫衣/针织衫 + 夹克")
    elif hi >= 10:
        parts.append("毛衣 + 风衣或厚外套")
    elif hi >= 4:
        parts.append("大衣/羽绒服 + 围巾")
    else:
        parts.append("重羽绒 + 保暖内衣 + 手套帽子")
    if lo <= 4 and hi - lo >= 8:
        parts.append(f"早晚只有 {lo:.0f}°，洋葱式穿法")
    if pop >= 60:
        parts.append(f"降雨概率 {pop:.0f}% → 带伞/防水外套")
    elif pop >= 35:
        parts.append(f"降雨概率 {pop:.0f}% → 包里塞把折叠伞")
    return "；".join(parts)


def trip_summary_line(wx: dict[str, Any]) -> str:
    """一段日期的天气一句话总结（规则版）。"""
    days = wx.get("days") or []
    if not days:
        return ""
    tmaxs = [d["tmax"] for d in days if d.get("tmax") is not None]
    tmins = [d["tmin"] for d in days if d.get("tmin") is not None]
    pops = [d.get("pop") or 0 for d in days]
    rainy = sum(1 for p in pops if p >= 50)
    seg = []
    if tmaxs:
        seg.append(f"{min(tmins):.0f}~{max(tmaxs):.0f}°" if tmins else f"最高 {max(tmaxs):.0f}°")
    if rainy:
        seg.append(f"{rainy} 天有雨")
    descs = [d["desc"] for d in days if d.get("desc")]
    if descs:
        uniq = list(dict.fromkeys(descs))
        seg.append("/".join(uniq[:3]))
    return " · ".join(seg)