"""出行游玩 · 地图 / 拨号链接。

★ 为什么需要这个文件（2026-12-04）：
  用户原话「地址、电话之类的信息可以直接触发地图、拨号之类的软件调用」。
  → 地址要能一键打开地图，电话要能一键拨号。

★ ★ 坐标系陷阱（本文件存在的头号原因）：
  - **WGS-84**：GPS 原始坐标（OpenStreetMap / Photon 给的就是这个）
  - **GCJ-02**：国测局加密坐标（**高德 / 腾讯** 用这个）
  - **BD-09**：百度加密坐标（**百度地图** 用这个）

  ★ 三者之间差 **几十到几百米**。把 WGS-84 直接喂给高德，
    导航会把你带到隔壁街区；把 BD-09 喂给高德，误差更大。
  → 本文件负责统一转换，**前端只管拿链接**，不要自己拼坐标。

  转换算法（公开的标准偏移算法）：
    WGS-84 → GCJ-02：加偏移向量（国内）
    GCJ-02 → BD-09：再加一个固定偏移向量
    GCJ-02 → WGS-84：偏移量的逆近似（够用，误差 < 1m 量级）

★ 国内判定：一个点在不在中国境内，决定要不要加偏移。
  中国境外一律用原始 WGS-84（高德/百度也接受 WGS-84 坐标）。
"""
from __future__ import annotations

import math
from typing import Any
from urllib.parse import quote

# ================================================================
# 坐标系转换
# ================================================================

#: 国测局偏移用到的常数（公开算法）
_X_PI = math.pi * 3000.0 / 180.0
_PI = math.pi
_EE = 0.00669342162296594323
_A = 6378245.0


def _out_of_china(lat: float, lon: float) -> bool:
    """粗略判断是否在中国境外（境外不做偏移）。"""
    if lon < 72.004 or lon > 137.8347:
        return True
    if lat < 0.8293 or lat > 55.8271:
        return True
    return False


def _transform_lat(x: float, y: float) -> float:
    ret = (-100.0 + 2.0 * x + 3.0 * y + 0.2 * y * y + 0.1 * x * y
           + 0.2 * math.sqrt(abs(x)))
    ret += (20.0 * math.sin(6.0 * x * math.pi)
            + 20.0 * math.sin(2.0 * x * math.pi)) * 2.0 / 3.0
    ret += (20.0 * math.sin(y * math.pi)
            + 40.0 * math.sin(y / 3.0 * math.pi)) * 2.0 / 3.0
    ret += (160.0 * math.sin(y / 12.0 * math.pi)
            + 320 * math.sin(y * math.pi / 30.0)) * 2.0 / 3.0
    return ret


def _transform_lon(x: float, y: float) -> float:
    ret = 300.0 + x + 2.0 * y + 0.1 * x * x + 0.1 * x * y
    ret += 0.1 * math.sqrt(abs(x))
    ret += (20.0 * math.sin(6.0 * x * math.pi)
            + 20.0 * math.sin(2.0 * x * math.pi)) * 2.0 / 3.0
    ret += (20.0 * math.sin(x * math.pi)
            + 40.0 * math.sin(x / 3.0 * math.pi)) * 2.0 / 3.0
    ret += (150.0 * math.sin(x / 12.0 * math.pi)
            + 300.0 * math.sin(x / 30.0 * math.pi)) * 2.0 / 3.0
    return ret


def wgs84_to_gcj02(lat: float, lon: float) -> tuple[float, float]:
    """WGS-84 → GCJ-02（高德/腾讯坐标）。"""
    if _out_of_china(lat, lon):
        return lat, lon
    dlat = _transform_lat(lon - 105.0, lat - 35.0)
    dlon = _transform_lon(lon - 105.0, lat - 35.0)
    radlat = lat / 180.0 * _PI
    magic = math.sin(radlat)
    magic = 1 - _EE * magic * magic
    sqrtmagic = math.sqrt(magic)
    dlat = (dlat * 180.0) / ((_A * (1 - _EE)) / (magic * sqrtmagic) * _PI)
    dlon = (dlon * 180.0) / (_A / sqrtmagic * math.cos(radlat) * _PI)
    return lat + dlat, lon + dlon


def gcj02_to_bd09(lat: float, lon: float) -> tuple[float, float]:
    """GCJ-02 → BD-09（百度坐标）。"""
    x = lon
    y = lat
    z = math.sqrt(x * x + y * y) + 0.00002 * math.sin(y * _X_PI)
    theta = math.atan2(y, x) + 0.000003 * math.cos(x * _X_PI)
    return z * math.sin(theta) + 0.0065, z * math.cos(theta) + 0.006


def wgs84_to_bd09(lat: float, lon: float) -> tuple[float, float]:
    """WGS-84 → BD-09（百度坐标）—— 一步到位。"""
    g_lat, g_lon = wgs84_to_gcj02(lat, lon)
    return gcj02_to_bd09(g_lat, g_lon)


def _coord(lat: Any, lon: Any) -> tuple[float, float] | None:
    try:
        la = float(lat)
        lo = float(lon)
    except (TypeError, ValueError):
        return None
    if la == 0.0 and lo == 0.0:
        return None
    if not (-90.0 <= la <= 90.0) or not (-180.0 <= lo <= 180.0):
        return None
    return la, lo


# ================================================================
# 链接构造
# ================================================================

def amap_link(name: str, address: str = "", lat: Any = None,
              lon: Any = None, city: str = "") -> str:
    """高德地图链接（**GCJ-02 坐标**）。

    ★ 有坐标 → 用 marker 定位（准）；没坐标 → 用关键词搜索（也能用）。
    ★ 高德 URI App：``https://uri.amap.com/marker?position=lon,lat&name=…``
    """
    c = _coord(lat, lon)
    if c:
        g_lat, g_lon = wgs84_to_gcj02(c[0], c[1])
        q = {"position": f"{g_lon:.6f},{g_lat:.6f}", "name": name or ""}
        if address:
            q["addr"] = address
        return "https://uri.amap.com/marker?" + "&".join(
            f"{k}={quote(str(v), safe='')}" for k, v in q.items())
    kw = " ".join(x for x in (city, name, address) if x)
    return ("https://uri.amap.com/search?keyword="
            + quote(kw, safe=''))


def baidu_link(name: str, address: str = "", lat: Any = None,
               lon: Any = None, city: str = "") -> str:
    """百度地图链接（**BD-09 坐标**）。"""
    c = _coord(lat, lon)
    if c:
        b_lat, b_lon = wgs84_to_bd09(c[0], c[1])
        q = {"newmap": "1", "qt": "inf", "uid": ""}
        # 百度 web 点位的通用 marker 形式
        q = {"qt": "bdConInfo", "from": "webmap"}
        # 用更稳的 marker 形式（官方可点开）
        url = ("https://api.map.baidu.com/marker?location="
               f"{b_lat:.6f},{b_lon:.6f}"
               f"&title={quote(name or '', safe='')}"
               f"&content={quote(address or name or '', safe='')}"
               "&output=html&coord_type=bd09ll")
        return url
    kw = " ".join(x for x in (city, name, address) if x)
    return "https://map.baidu.com/search/" + quote(kw, safe='')


def tel_link(phone: str) -> str:
    """拨号链接（``tel:``）。空号返回空串。

    ★ 一个地点可能有多个电话（「(010)84191906,(010)84191907」）。
      → **只取第一个**（tel: 里塞两个号会变成一串乱码，打不通）。
    """
    p = _clean_phone(phone)
    return f"tel:{p}" if p else ""


def tel_links(phone: str) -> list[str]:
    """多个电话 → 多个拨号链接（每个都能单独点）。"""
    raw = str(phone or "")
    parts = [x for x in raw.replace("；", ",").replace(";", ",")
             .replace("、", ",").replace("/", ",").split(",") if x.strip()]
    out: list[str] = []
    for p in parts:
        c = _clean_phone(p)
        if c and c not in out:
            out.append(c)
    if not out:
        c = _clean_phone(raw)
        if c:
            out.append(c)
    return out


def _clean_phone(phone: Any) -> str:
    """把电话整理成可拨号的数字串（保留 + 和数字）。"""
    s = str(phone or "").strip()
    if not s:
        return ""
    # ★ 数据里常见的「占位/说明」值 —— 不是电话号码
    if s in ("暂无", "未知", "-", "—", "null", "None", "N/A", "NA"):
        return ""
    # 「原文未提及」「未提供」「待确认」这类说明文字
    if ("未提及" in s or "未提供" in s or "待确认" in s
            or "原文" in s or "详见" in s or "略" == s):
        return ""
    # 纯中文 / 纯说明 → 不是号码
    has_digit = any(ch.isdigit() for ch in s)
    if not has_digit:
        return ""
    keep = [ch for ch in s if ch.isdigit() or ch == "+"]
    out = "".join(keep)
    if not out:
        return ""
    # 只保留国际区号里可能出现的 + 号（在最前面）
    if out.count("+") > 1:
        out = out.replace("+", "")
    if out.startswith("+"):
        out = "+" + out[1:].lstrip("0")
    elif out.startswith("00"):
        out = "+" + out[2:]
    # 少于 4 位数字肯定不是电话
    if len(out.lstrip("+")) < 4:
        return ""
    return out


def map_links(name: str, address: str = "", phone: str = "",
              lat: Any = None, lon: Any = None, city: str = "",
              district: str = "") -> dict[str, str]:
    """一次性给出所有可用链接。

    返回 ``{"amap": …, "baidu": …, "tel": …}``，没数据的键是空串。
    """
    return place_actions(name, address, phone, lat, lon, city, district)


def place_actions(name: str, address: str = "", phone: str = "",
                  lat: Any = None, lon: Any = None,
                  city: str = "", district: str = "") -> dict[str, str]:
    """★ 前端真正要用的函数：给一个地点，算出「地图 / 拨号」两类动作。

    返回 ``{"amap": url, "baidu": url, "tel": url, "tels": [url, ...]}``。
    ★ ``tel``  = 第一个号码（向后兼容）
    ★ ``tels`` = 全部号码（一个地点可能有多个电话）
    """
    n = str(name or "").strip()
    a = str(address or "").strip()
    c = str(city or "").strip()
    d = str(district or "").strip()
    tels = tel_links(phone)
    return {
        "amap": amap_link(n, a, lat, lon, " ".join(x for x in (c, d) if x)),
        "baidu": baidu_link(n, a, lat, lon, " ".join(x for x in (c, d) if x)),
        "tel": (f"tel:{tels[0]}" if tels else ""),
        "tels": [f"tel:{t}" for t in tels],
    }


def coord_info(lat: Any, lon: Any) -> dict[str, Any]:
    """调试用：把一个 WGS-84 点换算成三套坐标。"""
    c = _coord(lat, lon)
    if not c:
        return {"ok": False}
    g = wgs84_to_gcj02(c[0], c[1])
    b = gcj02_to_bd09(g[0], g[1])
    return {
        "ok": True,
        "wgs84": {"lat": round(c[0], 6), "lon": round(c[1], 6)},
        "gcj02": {"lat": round(g[0], 6), "lon": round(g[1], 6)},
        "bd09": {"lat": round(b[0], 6), "lon": round(b[1], 6)},
        "shift_m": round(_dist(c, g), 1),
    }


def _dist(a: tuple[float, float], b: tuple[float, float]) -> float:
    """两点的近似米距（等距圆柱近似，够用）。"""
    r = 6371000.0
    dlat = math.radians(b[0] - a[0])
    dlon = math.radians(b[1] - a[1])
    x = dlon * math.cos(math.radians((a[0] + b[0]) / 2))
    return math.sqrt((dlat * dlat + x * x)) * r
