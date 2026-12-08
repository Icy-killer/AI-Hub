"""玄学命理 · 八字信息录入：生辰推四柱 + 真太阳时校正 + 多档案。

**为什么单独一个模块**：
  - 「出生日期 + 时辰 → 四柱」涉及阳历/农历换算、按节气换月、真太阳时校正，
    是整个模块里最容易出错的一块，单独放便于自测与维护。
  - 大运重算要能**和原档案对照**（用户填了出生日期后，
    看算出来的大运跟原来那条是不是一致 —— 一致就说明算法对）。

真太阳时校正：
  真太阳时 = 平太阳时 + 经度时差（每度 4 分钟）+ 均时差
  - 经度时差：出生地经度与时区中央经线（东八区 = 120°E）之差 × 4 分钟
  - 均时差：按日期查太阳时方程近似值（最多 ±16 分钟）
  - 东八区中央经线固定 120°E；`birth_place` 支持「经度」数字或地名
"""
from __future__ import annotations

import datetime
import math
from typing import Any

from lunar_python import Solar

from . import engine as E

# ---------------------------------------------------------------- 时辰

SHICHEN = [
    ("子时", "23:00–00:59"), ("丑时", "01:00–02:59"), ("寅时", "03:00–04:59"),
    ("卯时", "05:00–06:59"), ("辰时", "07:00–08:59"), ("巳时", "09:00–10:59"),
    ("午时", "11:00–12:59"), ("未时", "13:00–14:59"), ("申时", "15:00–16:59"),
    ("酉时", "17:00–18:59"), ("戌时", "19:00–20:59"), ("亥时", "21:00–22:59"),
]


def shichen_of(hour: int, minute: int = 0) -> tuple[str, str]:
    """小时 → (时辰名, 时辰范围)。23 点后归子时。"""
    h = hour % 24
    idx = ((h + 1) // 2) % 12
    name, rng = SHICHEN[idx]
    return name, rng


# ---------------------------------------------------------------- 真太阳时

# 常用城市的经度（东经为正）。覆盖国内主要城市，找不到就返回 None。
CITY_LONGITUDE = {
    "北京": 116.41, "上海": 121.47, "广州": 113.26, "深圳": 114.06,
    "杭州": 120.15, "南京": 118.80, "苏州": 120.62, "宁波": 121.55,
    "温州": 120.70, "合肥": 117.28, "福州": 119.30, "厦门": 118.09,
    "南昌": 115.89, "济南": 117.00, "青岛": 120.38, "郑州": 113.63,
    "武汉": 114.30, "长沙": 112.94, "南昌市": 115.89, "成都": 104.07,
    "重庆": 106.55, "西安": 108.95, "兰州": 103.83, "昆明": 102.83,
    "贵阳": 106.63, "南宁": 108.37, "海口": 110.20, "沈阳": 123.43,
    "大连": 121.62, "长春": 125.32, "哈尔滨": 126.53, "天津": 117.20,
    "石家庄": 114.51, "太原": 112.55, "呼和浩特": 111.75, "银川": 106.23,
    "西宁": 101.78, "乌鲁木齐": 87.62, "拉萨": 91.11, "香港": 114.17,
    "澳门": 113.54, "台北": 121.52, "高雄": 120.30, "台中": 120.68,
}

# 省份/常见别名 → 城市名
ALIASES = {
    "浙江省": "杭州", "江苏省": "南京", "广东省": "广州", "山东省": "济南",
    "河南省": "郑州", "湖北省": "武汉", "湖南省": "长沙", "四川省": "成都",
    "陕西省": "西安", "福建省": "福州", "江西省": "南昌", "河北省": "石家庄",
    "山西省": "太原", "辽宁省": "沈阳", "黑龙江省": "哈尔滨",
    "吉林省": "长春", "安徽省": "合肥", "广西": "南宁", "云南": "昆明",
    "贵州": "贵阳", "甘肃": "兰州", "青海": "西宁", "内蒙古": "呼和浩特",
    "宁夏": "银川", "新疆": "乌鲁木齐", "西藏": "拉萨", "海南": "海口",
}


def longitude_of(place: str) -> float | None:
    """从出生地文本里找经度。

    支持三种写法：
      1. 直接给数字：``"120.15"`` 或 ``"东经120.15"``
      2. 城市名：``"杭州"`` / ``"浙江省杭州市"``
      3. 城市 + 度数：``"杭州 120.15"``
    """
    s = str(place or "").strip()
    if not s:
        return None
    # 纯数字
    for tok in s.replace("，", " ").split():
        t = tok.replace("东经", "").replace("西经", "").replace("E", "").replace("W", "")
        try:
            v = float(t)
            if -180 <= v <= 180:
                return v
        except ValueError:
            continue
    # 城市别名
    for alias, city in ALIASES.items():
        if alias in s:
            return CITY_LONGITUDE.get(city)
    # 城市名（长的优先，"南昌市" 要在 "南昌" 前面）
    for city in sorted(CITY_LONGITUDE, key=len, reverse=True):
        if city in s:
            return CITY_LONGITUDE[city]
    return None


def equation_of_time(date: datetime.date) -> float:
    """太阳时方程（分钟）。一年内在 -14 ~ +16 分钟之间波动。

    用简化公式（B 弧度法）：
      B = 2π (N - 81) / 364
      E = 9.87 sin(2B) - 7.53 cos(B) - 1.5 sin(B)
    """
    n = date.timetuple().tm_yday
    b = 2 * math.pi * (n - 81) / 364.0
    return 9.87 * math.sin(2 * b) - 7.53 * math.cos(b) - 1.5 * math.sin(b)


def true_solar_time(birth_date: str, birth_time: str,
                    longitude: float | None) -> dict[str, Any]:
    """算真太阳时。

    返回 {"平太阳时", "真太阳时", "经度", "经度时差(分钟)",
          "均时差(分钟)", "校正(分钟)", "说明"}
    """
    out: dict[str, Any] = {
        "平太阳时": birth_time or "",
        "真太阳时": birth_time or "",
        "经度": longitude,
        "经度时差(分钟)": 0,
        "均时差(分钟)": 0,
        "校正(分钟)": 0,
        "说明": "",
    }
    if not birth_date:
        return out
    try:
        y, m, d = [int(x) for x in birth_date.split("-")]
    except (ValueError, TypeError):
        return out
    try:
        hh = int(str(birth_time).split(":")[0])
        mm = int(str(birth_time).split(":")[1]) if ":" in str(birth_time) else 0
    except (ValueError, TypeError, IndexError):
        hh, mm = 12, 0

    dt = datetime.datetime(y, m, d, hh, mm)
    eot = equation_of_time(dt.date())
    out["均时差(分钟)"] = round(eot, 1)

    if longitude is None:
        out["说明"] = ("未填出生地（或未识别出经度），"
                       "未做经度时差校正，仅加了均时差")
        total = eot
    else:
        # 东八区中央经线 120°E；每 1° = 4 分钟
        lng_delta = longitude - 120.0
        lng_min = lng_delta * 4.0
        out["经度时差(分钟)"] = round(lng_min, 1)
        total = lng_min + eot
        out["说明"] = (f"经度 {longitude:.2f}°，相对东八区中央经线 120°E "
                       f"时差 {lng_min:+.1f} 分钟；均时差 {eot:+.1f} 分钟")

    out["校正(分钟)"] = round(total, 1)
    new_dt = dt + datetime.timedelta(minutes=total)
    out["真太阳时"] = new_dt.strftime("%H:%M:%S")
    out["_dt"] = new_dt
    return out


# ---------------------------------------------------------------- 推四柱


def pillars_from_birth(birth_date: str, birth_time: str = "12:00",
                       birth_place: str = "",
                       true_solar: bool = True) -> dict[str, Any]:
    """按出生信息推四柱。

    返回 {"四柱": {...}, "农历": str, "真太阳时": {...},
          "时辰": str, "节气月": str, "说明": str}
    """
    if not birth_date:
        return {}
    try:
        y, m, d = [int(x) for x in birth_date.split("-")]
    except (ValueError, TypeError):
        return {}
    try:
        hh = int(str(birth_time).split(":")[0] or 12)
        mi = int(str(birth_time).split(":")[1]) if ":" in str(birth_time) else 0
    except (ValueError, TypeError, IndexError):
        hh, mi = 12, 0

    ts = true_solar_time(birth_date, f"{hh:02d}:{mi:02d}",
                          longitude_of(birth_place))
    ts_dt = ts.get("_dt")
    use_dt = ts_dt if (true_solar and ts_dt) else datetime.datetime(y, m, d, hh, mi)

    try:
        L = Solar.fromYmdHms(use_dt.year, use_dt.month, use_dt.day,
                             use_dt.hour, use_dt.minute, 0).getLunar()
    except Exception:      # noqa: BLE001
        return {}
    ec = L.getEightChar()
    sc, sr = shichen_of(use_dt.hour, use_dt.minute)
    return {
        "四柱": {
            "year": ec.getYear(), "month": ec.getMonth(),
            "day": ec.getDay(), "hour": ec.getTime(),
        },
        "农历": L.toString(),
        "公历": use_dt.strftime("%Y-%m-%d %H:%M"),
        "真太阳时": {k: v for k, v in ts.items() if not k.startswith("_")},
        "时辰": sc,
        "时辰范围": sr,
        "节气": _jieqi_of(L),
    }


def _jieqi_of(L: Any) -> str:
    """取当前节气的名字。"""
    try:
        jieqi = L.getPrevJieQi()
        name = jieqi.getName()
        # 农历库的名字可能是「冬至」这种，也可能带日期
        if name and len(name) > 2:
            name = name[1:]
        return name or ""
    except Exception:      # noqa: BLE001
        return ""


# ---------------------------------------------------------------- 大运对照


def compare_dayun(original: dict[str, Any] | None,
                   recomputed: dict[str, Any] | None) -> dict[str, Any]:
    """把原档案大运与重算大运逐项对照。

    返回 {"一致": bool, "原": [...], "新": [...], "差异": [...]}
    """
    if not original or not recomputed:
        return {"一致": False, "原": [], "新": [], "差异": ["缺少可比数据"]}
    old_list = original.get("list") or []
    new_list = recomputed.get("list") or []
    diffs: list[str] = []
    if original.get("direction") != recomputed.get("direction"):
        diffs.append(f"排运方向不同：原「{original.get('direction')}」"
                     f" vs 新「{recomputed.get('direction')}」")
    if original.get("start_age") != recomputed.get("start_age"):
        diffs.append(f"起运岁数不同：原 {original.get('start_age')} 岁"
                     f" vs 新 {recomputed.get('start_age')} 岁")
    for i, (o, n) in enumerate(zip(old_list, new_list)):
        if o.get("ganzhi") != n.get("ganzhi"):
            diffs.append(f"第 {i + 1} 步大运不同：原 {o.get('ganzhi')} "
                         f"vs 新 {n.get('ganzhi')}")
        elif o.get("start") != n.get("start"):
            diffs.append(f"第 {i + 1} 步起止年份不同：原 "
                         f"{o.get('start')}–{o.get('end')} vs 新 "
                         f"{n.get('start')}–{n.get('end')}")
    return {
        "一致": not diffs,
        "原": old_list,
        "新": new_list,
        "差异": diffs,
        "原起运": original.get("start_age"),
        "新起运": recomputed.get("start_age"),
        "原方向": original.get("direction"),
        "新方向": recomputed.get("direction"),
    }
