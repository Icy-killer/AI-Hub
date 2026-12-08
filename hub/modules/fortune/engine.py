"""玄学命理 · 推算内核（确定性算法）。

这一层**不碰数据库、不碰网络**，只做纯粹的干支/五行/卦象推算。
同一个输入永远给同一个结果 —— 占卜的可复现性全靠这里。

内容来源：原项目 `proj/_meta/collect.py`（逐行搬运，保留口径自检），
新增：
  - **季度** 周期（quarter）
  - 八字档案的完整推算（四柱 / 五行旺衰 / 大运 / 流年）
"""
from __future__ import annotations

import datetime
import hashlib
import json
import os
import random
from typing import Any

from lunar_python import Solar

try:
    from kinliuren import kinliuren as K
except Exception:      # noqa: BLE001  —— 缺库时降级为纯干支推算
    K = None

# ---------------------------------------------------------------- 基础常量

GAN = "甲乙丙丁戊己庚辛壬癸"
ZHI = "子丑寅卯辰巳午未申酉戌亥"
WX = {"木": 0, "火": 1, "土": 2, "金": 3, "水": 4}
DIMS = ["事业", "财运", "健康", "爱情", "友谊", "人际"]
WEIGHT = {"事业": .20, "财运": .20, "健康": .20, "爱情": .15, "人际": .15, "友谊": .10}

SHENG = {"木": "火", "火": "土", "土": "金", "金": "水", "水": "木"}
KE = {"木": "土", "土": "水", "水": "火", "火": "金", "金": "木"}
GAN_WX = {"甲": "木", "乙": "木", "丙": "火", "丁": "火", "戊": "土", "己": "土",
          "庚": "金", "辛": "金", "壬": "水", "癸": "水"}
ZHI_WX = {"子": "水", "丑": "土", "寅": "木", "卯": "木", "辰": "土", "巳": "火",
          "午": "火", "未": "土", "申": "金", "酉": "金", "戌": "土", "亥": "水"}
ZHI_HIDE = {"子": ["癸"], "丑": ["己", "癸", "辛"], "寅": ["甲", "丙", "戊"], "卯": ["乙"],
            "辰": ["戊", "乙", "癸"], "巳": ["丙", "庚", "戊"], "午": ["丁", "己"],
            "未": ["己", "丁", "乙"], "申": ["庚", "壬", "戊"], "酉": ["辛"],
            "戌": ["戊", "辛", "丁"], "亥": ["壬", "甲"]}
SHICHEN = [
    ("子", "23:00-00:59"), ("丑", "01:00-02:59"), ("寅", "03:00-04:59"),
    ("卯", "05:00-06:59"), ("辰", "07:00-08:59"), ("巳", "09:00-10:59"),
    ("午", "11:00-12:59"), ("未", "13:00-14:59"), ("申", "15:00-16:59"),
    ("酉", "17:00-18:59"), ("戌", "19:00-20:59"), ("亥", "21:00-22:59"),
]
SHICHEN_RANGE = {n: r for n, r in SHICHEN}

# kinliuren 库的节气字典用繁体，lunar_python 返回简体 → 必须映射，否则起课崩
JIEQI_TRAD = {"惊蛰": "驚蟄", "谷雨": "穀雨", "小满": "小滿",
              "芒种": "芒種", "处暑": "處暑"}

CYCLES = ["day", "week", "month", "quarter", "year"]
CYCLE_CN = {"day": "日", "week": "周", "month": "月", "quarter": "季", "year": "年"}


def clamp(v: float, lo: float = 0, hi: float = 100):
    return max(lo, min(hi, v))


def _as_int(v: Any, default: int = 0) -> int:
    try:
        return int(str(v).strip())
    except (TypeError, ValueError):
        return default


# ---------------------------------------------------------------- 十神 / 五行

def shishen_of(day_gan: str, other_gan: str) -> str:
    """以日主 day_gan 论 other_gan 的十神（生克 + 阴阳同性）。"""
    dw, ow = GAN_WX[day_gan], GAN_WX[other_gan]
    same = (GAN.index(other_gan) % 2) == (GAN.index(day_gan) % 2)
    if other_gan == day_gan:
        return "比肩"
    if dw == ow:
        return "比肩" if same else "劫财"
    if SHENG[ow] == dw:                 # other 生 day
        return "偏印" if same else "正印"
    if KE[ow] == dw:                    # other 克 day
        return "七杀" if same else "正官"
    if KE[dw] == ow:                    # day 克 other
        return "偏财" if same else "正财"
    return "食神" if same else "伤官"    # day 生 other


def shishen_table(day_gan: str) -> dict[str, str]:
    """以日主为基准生成「天干 → 十神」对照表。"""
    return {g: shishen_of(day_gan, g) for g in GAN}


def pillar_wuxing(pillars: dict[str, str]) -> dict[str, float]:
    """四柱的五行力量：月令加权，天干/地支本气/中气/余气递减。"""
    score = {"木": 0.0, "火": 0.0, "土": 0.0, "金": 0.0, "水": 0.0}
    weights = {"year": 1.0, "month": 1.6, "day": 1.2, "hour": 1.0}
    for key in ("year", "month", "day", "hour"):
        gz = pillars.get(key) or ""
        if len(gz) < 2:
            continue
        g, z = gz[0], gz[1]
        if g not in GAN_WX or z not in ZHI_HIDE:
            continue
        score[GAN_WX[g]] += weights[key]
        for i, h in enumerate(ZHI_HIDE[z]):
            score[GAN_WX[h]] += weights[key] * (0.9 if i == 0 else 0.4 if i == 1 else 0.2)
    tot = sum(score.values()) or 1.0
    return {k: round(v / tot, 4) for k, v in score.items()}


def wuxing_strength(wx: dict[str, float], day_element: str,
                    pillars: dict[str, str] | None = None) -> dict[str, Any]:
    """五行旺衰：算日主的旺相休囚死 + 强弱判定 + 喜忌。"""
    dw = day_element or "土"
    # 日主同类（土/火 帮身，泄于所生，克耗于所克所生）
    support = wx.get(dw, 0.0)
    # 生我者（印）
    parent = wx.get(_inverse_sheng(dw), 0.0)
    # 我生者（食伤）
    child = wx.get(SHENG[dw], 0.0)
    # 克我者（官杀）
    conqueror = wx.get(_inverse_ke(dw), 0.0)
    # 我克者（财）
    wealth = wx.get(KE[dw], 0.0)

    same = support + parent
    opposite = conqueror + wealth + child
    ratio = same / (same + opposite) if (same + opposite) else 0.5

    if ratio >= 0.62:
        strength = "身强"
    elif ratio <= 0.38:
        strength = "身弱"
    else:
        strength = "中和"

    # 喜用神：身弱则补（印/比劫），身强则泄耗（食伤/财/官杀）
    if strength == "身弱":
        xi = [dw, _inverse_sheng(dw)]
        ji = [KE[dw], _inverse_ke(dw)]
    elif strength == "身强":
        xi = [SHENG[dw], KE[dw]]
        ji = [dw, _inverse_sheng(dw)]
    else:
        xi = sorted(wx, key=lambda k: -wx[k])[:2]
        ji = sorted(wx, key=lambda k: wx[k])[:2]

    # 十二长生：日干在月令的旺相休囚死
    stage = twelve_stage(dw, _month_branch_of(pillars or {}))

    return {
        "support": round(same, 4),
        "opposite": round(opposite, 4),
        "ratio": round(ratio, 4),
        "strength": strength,
        "xi": xi,
        "ji": ji,
        "twelve_stage": stage,
        "detail": {
            "帮身": round(same, 4), "耗身": round(opposite, 4),
            "同类(比劫)": round(support, 4), "印": round(parent, 4),
            "食伤": round(child, 4), "官杀": round(conqueror, 4), "财": round(wealth, 4),
        },
    }


def _inverse_sheng(el: str) -> str:
    """生 el 的那个元素（印）。"""
    for k, v in SHENG.items():
        if v == el:
            return k
    return el


def _inverse_ke(el: str) -> str:
    """克 el 的那个元素（官杀）。"""
    for k, v in KE.items():
        if v == el:
            return k
    return el


def _month_branch_of(pillars: dict[str, str]) -> str:
    mz = (pillars.get("month") or "")[1:2]
    return mz or "子"


_TWELVE_STAGES = ["长生", "沐浴", "冠带", "临官", "帝旺", "衰", "病", "死", "墓", "绝", "胎", "养"]
# 五行在十二地支的长生起点
_STAGE_START = {
    "木": "亥", "火": "寅", "土": "寅", "金": "巳", "水": "申",
}


def twelve_stage(day_element: str, month_branch: str) -> str:
    """日干在月令的十二长生状态。"""
    start = _STAGE_START.get(day_element, "寅")
    idx = (ZHI.index(month_branch) - ZHI.index(start)) % 12
    return _TWELVE_STAGES[idx]


# ---------------------------------------------------------------- 干支历法

def jdn(y: int, m: int, d: int) -> int:
    a = (14 - m) // 12
    yy = y + 4800 - a
    mm = m + 12 * a - 3
    return d + (153 * mm + 2) // 5 + 365 * yy + yy // 4 - yy // 100 + yy // 400 - 32045


def day_ganzhi(y: int, m: int, d: int) -> str:
    """日干支。锚点：2000-01-01 = 戊午。"""
    idx = (jdn(y, m, d) + 49) % 60
    return GAN[idx % 10] + ZHI[idx % 12]


def year_ganzhi(y: int) -> str:
    idx = (y - 4) % 60
    return GAN[idx % 10] + ZHI[idx % 12]


def month_ganzhi(y: int, m: int) -> str:
    """月干支（以节气换月，简化为立春为界 + 五虎遁）。"""
    # 近似：以公历月对应节气月，寅月起
    # 立春(2/4)前属丑月。这里用农历库更准，但纯算时用近似。
    idx_m = (m - 3) % 12          # 0=寅
    zhi = ZHI[(2 + idx_m) % 12]
    # 五虎遁：年干甲己→丙寅起
    yz = year_ganzhi(y)
    y_gan = yz[0]
    gan = GAN[(GAN.index(y_gan) % 5 * 2 + 2 + idx_m) % 10]
    return gan + zhi


def lunar_of(date_str: str):
    y, m, d = [int(x) for x in date_str.split("-")]
    return Solar.fromYmdHms(y, m, d, 8, 0, 0).getLunar()


def self_check(y: int, m: int, d: int, expect_day: str = "",
               birth_day_pillar: str = "") -> dict[str, Any]:
    """口径自检：①锚点 2000-01-01=戊午 ②出生日日柱 ③目标日日柱。"""
    anchor = day_ganzhi(2000, 1, 1)
    birth = birth_day_pillar or ""
    target = day_ganzhi(y, m, d)
    ok = (anchor == "戊午")
    if expect_day:
        ok = ok and (birth == expect_day)
    return {
        "anchor_2000_01_01": anchor, "anchor_ok": anchor == "戊午",
        "birth_day_pillar": birth, "birth_expect": expect_day,
        "birth_ok": (birth == expect_day) if expect_day else None,
        "target_day_pillar": target,
        "ok": ok,
    }


# ---------------------------------------------------------------- 大运 / 流年

def _sexagenary_index(ganzhi: str) -> int:
    """干支 → 六十甲子序号（0 = 甲子）。

    第 n 位 = GAN[n % 10] + ZHI[n % 12]。
    """
    if len(ganzhi) < 2:
        return 0
    g, z = ganzhi[0], ganzhi[1]
    if g not in GAN or z not in ZHI:
        return 0
    for n in range(60):
        if GAN[n % 10] + ZHI[n % 12] == ganzhi:
            return n
    return 0


def compute_dayun(pillars: dict[str, str], gender: int = 1,
                  birth_date: str = "", true_solar_min: int = 0,
                  birth_hour: int = 0, birth_minute: int = 0,
                  longitude: float | None = None) -> dict[str, Any]:
    """推大运。

    规则：
      - 阳男阴女 **顺排**，阴男阳女 **逆排**（以年干阴阳 + 性别）
      - 起运岁数：出生到（顺排）下一个节 / （逆排）上一个节的
        **该月所起的那个「节」**的天数，三日折一年（一日 = 四个月）
      - 每步 10 年一柱，从月柱起

    ★ 关键：起运要数到**月令所起的那个节**，不是离生日最近的节气。
      例：1992-01-03 出生（庚子月，子月从大雪 1991-12-07 起），
      逆排数到大雪 = 27 天 → 27×4 = 108 月 = **9 岁起运**（1996→2001）。
      若误用「离生日最近的节气」（冬至 12-22）只会得到 4 岁，起运整段错位。

    没有出生日期时只能按月柱起算给个近似起运岁（标注 approximate）。
    """
    yz = pillars.get("year") or ""
    mz = pillars.get("month") or ""
    if len(yz) < 2 or len(mz) < 2:
        return {"direction": "", "start_age": None, "list": [], "approximate": True}

    y_gan, y_zhi = yz[0], yz[1]
    yang_year = (GAN.index(y_gan) % 2 == 0)
    forward = (yang_year and gender == 1) or ((not yang_year) and gender == 0)

    # 六十甲子序：从月柱起，每步 ±1 即是相邻干支（干支同进退）
    # 六十甲子第 n 位 = GAN[n % 10] + ZHI[n % 12]
    base_idx = _sexagenary_index(mz)
    steps = []
    for i in range(1, 10):
        idx = base_idx + i if forward else base_idx - i
        g = GAN[idx % 10]
        z = ZHI[idx % 12]
        steps.append(g + z)

    # 起运
    start_age = None
    start_year = None
    start_month = None
    approximate = True
    jieqi_ref = ""
    if birth_date:
        try:
            by, bm, bd = [int(x) for x in birth_date.split("-")]
            hh = int(birth_hour or 0)
            mi = int(birth_minute or 0)
            L = Solar.fromYmdHms(by, bm, bd, hh, mi, 0).getLunar()
            ref = _month_start_jieqi(L, forward)
            jieqi_ref = ref
            if ref:
                ry, rm, rd = [int(x) for x in ref.split("-")]
                days = abs((datetime.date(ry, rm, rd)
                            - datetime.date(by, bm, bd)).days)
                days = max(1, days)
                # 三日折一年：一日 = 四个月
                total_months = days * 4
                start_age = total_months // 12
                start_month = total_months % 12
                start_year = by + start_age
                approximate = False
        except Exception:      # noqa: BLE001
            start_age = None

    if start_age is None:
        # 没有出生日期：给个保守默认值（9 岁起运），标注近似
        start_age = 9
        start_month = 0
        approximate = True

    birth_year = int(birth_date.split("-")[0]) if birth_date else None
    if birth_year is None:
        birth_year = 2000

    lst = []
    for i, gz in enumerate(steps):
        a0 = start_age + i * 10
        y0 = start_year + i * 10 if not approximate else birth_year + a0
        lst.append({
            "ganzhi": gz,
            "age_start": a0, "age_end": a0 + 9,
            "start": y0, "end": y0 + 9,
            "shishen": "",   # 日主未知时留空
        })
    return {
        "direction": "顺排" if forward else "逆排",
        "start_age": start_age,
        "start_month": start_month,
        "start_year": start_year,
        "list": lst,
        "approximate": approximate,
        "jieqi_ref": jieqi_ref,
    }


# 十二节（不含中气），按顺序排列 —— 月令由「节」划分
JIE_NAMES = ["立春", "惊蛰", "清明", "立夏", "芒种", "小暑",
             "立秋", "白露", "寒露", "立冬", "大雪", "小寒"]


def _month_start_jieqi(L, forward: bool) -> str:
    """取「本月所起的那个节」的日期。

    顺排 → 往后数到下一个节；逆排 → 往前数到上一个节。

    ★ lunar_python 的 `getPrevJieQi()` 返回的是「上一个节气」（节或气），
      距离生日最近的不一定是月令所起的那一个；
      月令是由「节」划分的，所以必须用 `getPrevJie()` / `getNextJie()`
      （只取 12 个「节」，不含 12 个「中气」）。

      例：1992-01-03 出生（庚子月，子月自大雪 1991-12-07 起），
      逆排 → `getPrevJie()` = 大雪 1991-12-07，距生日 27 天
      → 27×4 = 108 月 = 9 岁起运 ✓（与原档案一致）
    """
    try:
        if forward:
            jq = L.getNextJie()       # 只要「节」
        else:
            jq = L.getPrevJie()
        return jq.getSolar().toYmd()
    except Exception:      # noqa: BLE001
        try:
            if forward:
                return L.getNextJieQi().getSolar().toYmd()
            return L.getPrevJieQi().getSolar().toYmd()
        except Exception:      # noqa: BLE001
            return ""


def compute_liunian(day_master: str, start_year: int = 1900,
                    end_year: int = 2100) -> list[dict[str, Any]]:
    """流年列表：干支 + 十神。"""
    out = []
    for y in range(start_year, end_year + 1):
        gz = year_ganzhi(y)
        ss = shishen_of(day_master, gz[0]) if day_master else ""
        out.append({
            "year": y,
            "ganzhi": gz,
            "shishen": ss,
            "stem_wx": GAN_WX.get(gz[0], ""),
            "branch_wx": ZHI_WX.get(gz[1], ""),
        })
    return out


# ---------------------------------------------------------------- 历法详情

def calendar_of(date_str: str) -> dict[str, Any]:
    """万年历推算（全部来自 lunar_python，定）。"""
    y, m, d = [int(x) for x in date_str.split("-")]
    L = Solar.fromYmdHms(y, m, d, 8, 0, 0).getLunar()
    cal = {
        "阳历": f"{y}-{m:02d}-{d:02d}",
        "星期": "一二三四五六日"[datetime.date(y, m, d).weekday()],
        "农历": L.toString(),
        "生肖": L.getYearShengXiaoByLiChun(),
        "干支年": L.getYearInGanZhiByLiChun(),
        "干支月": L.getMonthInGanZhiExact(),
        "干支日": L.getDayInGanZhi(),
        "干支时": L.getTimeInGanZhi(),
        "节气": L.getPrevJieQi().getName(),
        "下一节气": L.getNextJieQi().getName(),
        "距下一节气天": _days_to_next_jieqi(L, y, m, d),
        "yi": L.getDayYi(), "ji": L.getDayJi(),
        "chong": L.getDayChongDesc(), "sha": L.getDaySha(),
        "chong_zhi": L.getDayChong(), "chong_sheng": L.getDayChongShengXiao(),
        "财神方位": L.getDayPositionCaiDesc(), "喜神方位": L.getDayPositionXiDesc(),
        "福神方位": L.getDayPositionFuDesc(),
        "阳贵神方位": L.getDayPositionYangGuiDesc(), "阴贵神方位": L.getDayPositionYinGuiDesc(),
        "吉神宜趋": L.getDayJiShen(), "凶煞宜忌": L.getDayXiongSha(),
        "胎神方位": L.getDayPositionTaiSuiDesc(), "值神": L.getDayTianShen(),
        "值神吉凶": L.getDayTianShenLuck(), "星宿吉凶": L.getXiuLuck(), "月相": L.getYueXiang(),
        "建除": L.getZhiXing(), "星宿": L.getXiu(), "纳音": L.getDayNaYin(),
        "天事": L.getDayTianShenType(),
        "彭祖百忌": {"天干": L.getPengZuGan(), "地支": L.getPengZuZhi()},
        "时辰宜忌": {"宜": L.getTimeYi(), "忌": L.getTimeJi()},
        "节日": L.getFestivals(), "其他节日": L.getOtherFestivals(),
    }
    cal["黄道"] = L.getDayJiShen()
    cal["黑道"] = L.getDayXiongSha()
    cal["tian_shen_type"] = ("黄道" if cal["天事"] == "黄道"
                             else ("黑道" if cal["天事"] == "黑道" else "普通"))
    cal["节令"] = _jieqi_of_month(m)
    return cal


def _jieqi_of_month(m: int) -> str:
    return {1: "小寒", 2: "立春", 3: "惊蛰", 4: "清明", 5: "立夏", 6: "芒种",
            7: "小暑", 8: "立秋", 9: "白露", 10: "寒露", 11: "立冬", 12: "大雪"}.get(m, "")


def _days_to_next_jieqi(L, y: int, mo: int, d: int) -> int:
    s = L.getNextJieQi().getSolar().toYmd()
    y2, m2, d2 = [int(x) for x in str(s).split("-")]
    return (datetime.date(y2, m2, d2) - datetime.date(y, mo, d)).days


def hongluan_tianxi(year_zhi: str) -> tuple[str, str]:
    """红鸾 / 天喜（按年支推）。"""
    i = ZHI.index(year_zhi)
    return ZHI[(3 - i) % 12], ZHI[(9 - i) % 12]


def taohua_zhi(year_zhi: str, day_zhi: str) -> set[str]:
    """桃花：申子辰见酉、寅午戌见卯、巳酉丑见午、亥卯未见子。"""
    g = {"寅": "卯", "午": "卯", "戌": "卯", "申": "酉", "子": "酉", "辰": "酉",
         "巳": "午", "酉": "午", "丑": "午", "亥": "子", "卯": "子", "未": "子"}
    return {x for x in (g.get(year_zhi), g.get(day_zhi)) if x}


# ---------------------------------------------------------------- 周期边界

def cycle_bounds(cycle: str, date_str: str) -> dict[str, Any]:
    """算某个周期的时间边界。

    - day     ：当天
    - week    ：ISO 周（周一起）
    - month   ：自然月
    - quarter ：自然季度（★新增）
    - year    ：自然年
    """
    y, m, d = [int(x) for x in date_str.split("-")]
    dt = datetime.date(y, m, d)
    if cycle == "day":
        start, end = dt, dt
        label = f"{y}-{m:02d}-{d:02d}"
    elif cycle == "week":
        start = dt - datetime.timedelta(days=dt.weekday())
        end = start + datetime.timedelta(days=6)
        label = f"{start.isoformat()} ~ {end.isoformat()}"
    elif cycle == "month":
        start = datetime.date(y, m, 1)
        end = _month_end(y, m)
        label = f"{y} 年 {m} 月"
    elif cycle == "quarter":
        q = (m - 1) // 3 + 1
        start = datetime.date(y, 3 * (q - 1) + 1, 1)
        end = _month_end(y, 3 * q)
        label = f"{y} 年第 {q} 季度"
    elif cycle == "year":
        start = datetime.date(y, 1, 1)
        end = datetime.date(y, 12, 31)
        label = f"{y} 年"
    else:
        raise ValueError(f"未知周期：{cycle}")
    return {
        "cycle": cycle, "cycle_cn": CYCLE_CN.get(cycle, cycle),
        "start": start.isoformat(), "end": end.isoformat(),
        "label": label, "days": (end - start).days + 1,
    }


def _month_end(y: int, m: int) -> datetime.date:
    if m == 12:
        return datetime.date(y, 12, 31)
    return datetime.date(y, m + 1, 1) - datetime.timedelta(days=1)


def cycle_anchor_days(cycle: str, date_str: str) -> list[str]:
    """一个周期内的所有日期（★ 短周期全取，★ 长周期按月采样）。

    ★ ★ 2026-12-08：★ **长周期改为按自然月采样**
    ★ ★ 原来是对 365 天均匀抽 12 天，★ ★ 结果只覆盖 8 个月份，
    ★ ★ 「全年逐月细述」根本凑不齐 12 个月（★ ★ 用户明确要「年报信息量充足」★★）
    ★ ★ ⇒ ★ 现在每个自然月取 **上/中/下旬各一个代表日**：
    ★ ★   · 年报 → 12 月 × 3 = **36 个采样点**
    ★ ★   · 季报 → 3 月 × 3 = **9 个采样点**
    ★ ★   · 月报 → 整月全取（≤31 天）
    ★ ★   · 周报 → 整周全取（7 天）
    ★ ★   · 日报 → 当天
    """
    b = cycle_bounds(cycle, date_str)
    start = datetime.date.fromisoformat(b["start"])
    end = datetime.date.fromisoformat(b["end"])
    total = (end - start).days + 1

    # ★ 短周期：★ 全取
    if total <= 32:
        return [(start + datetime.timedelta(days=i)).isoformat()
                for i in range(total)]

    # ★ ★ 长周期：★ ★ 按自然月采样（★ ★ 每月 3 个代表日）
    out: list[str] = []
    cur = start.replace(day=1)
    while cur <= end:
        # ★ 本月的上/中/下旬代表日（★ ★ 落在周期内的才取）
        last_day = _month_last_day(cur.year, cur.month)
        for d in (1, (last_day + 1) // 2, last_day):
            try:
                cand = datetime.date(cur.year, cur.month, d)
            except ValueError:      # pragma: no cover
                continue
            if start <= cand <= end:
                iso = cand.isoformat()
                if iso not in out:
                    out.append(iso)
        # ★ 下个月
        if cur.month == 12:
            cur = datetime.date(cur.year + 1, 1, 1)
        else:
            cur = datetime.date(cur.year, cur.month + 1, 1)
    # ★ ★ 保证包含周期首末日（★ ★ 首尾常常有信息）
    for edge in (start.isoformat(), end.isoformat()):
        if edge not in out:
            out.append(edge)
    out.sort()
    return out


def _month_last_day(year: int, month: int) -> int:
    """★ 某年某月的天数。"""
    if month == 12:
        return 31
    return (datetime.date(year, month + 1, 1) - datetime.timedelta(days=1)).day


# ---------------------------------------------------------------- 大六壬

def liuren_cast(date_str: str, cache_dir: str | None = None) -> dict[str, Any]:
    """起课：节气 + 农历月 + 日干支 + 时干支。

    库在少数干支组合下会抛异常 → 按固定顺序改起课时辰重试（确定性）。
    """
    if cache_dir:
        os.makedirs(cache_dir, exist_ok=True)
        cache = os.path.join(cache_dir, f"{date_str}.json")
        if os.path.exists(cache):
            try:
                with open(cache, encoding="utf-8") as f:
                    return json.load(f)
            except Exception:      # noqa: BLE001
                pass

    y, m, d = [int(x) for x in date_str.split("-")]
    L = Solar.fromYmdHms(y, m, d, 8, 0, 0).getLunar()
    jieqi = JIEQI_TRAD.get(L.getPrevJieQi().getName(), L.getPrevJieQi().getName())
    cmonth = L.getMonthInChinese()
    daygz = L.getDayInGanZhi()

    out: dict[str, Any] = {}
    if K is not None:
        r = None
        used_hour = 8
        hourgz = L.getTimeInGanZhi()
        for hh in (8, 12, 10, 14, 16, 6, 20):
            try:
                _L = Solar.fromYmdHms(y, m, d, hh, 0, 0).getLunar()
                _hz = _L.getTimeInGanZhi()
                r = K.Liuren(jieqi, cmonth, daygz, _hz).result(0)
                hourgz, used_hour = _hz, hh
                break
            except Exception:      # noqa: BLE001
                continue
        if r is not None:
            out = {
                "jieqi": jieqi, "cmonth": cmonth,
                "day_ganzhi": daygz, "hour_ganzhi": hourgz, "hour_used": used_hour,
                "geju": r.get("格局"), "ri_ma": r.get("日馬"),
                "san_chuan": r.get("三傳"), "si_ke": r.get("四課"),
                "tian_di_pan": r.get("天地盤"), "di_zhuan": r.get("地轉天盤"),
            }

    if not out:
        # 降级：纯干支三传（无天地盘），保证 API 永远有数
        out = _fallback_liuren(date_str, jieqi, cmonth, daygz, L.getTimeInGanZhi())
        out["degraded"] = True

    out["date"] = date_str
    out["xiaoliuren_brief"] = xiaoliuren_brief(out)
    if cache_dir:
        try:
            with open(cache, "w", encoding="utf-8") as f:
                json.dump(out, f, ensure_ascii=False, indent=2)
        except OSError:
            pass
    return out


def _fallback_liuren(date_str: str, jieqi: str, cmonth: str,
                      daygz: str, hourgz: str) -> dict[str, Any]:
    """大六壬降级推算：用日干支 + 时干支做简易三传（确定性）。

    规则（简化四课三传法）：
      初传 = 日干寄宫对应的旬首，中传 = 干上神，末传 = 支上神
    """
    dg, dz = daygz[0], daygz[1]
    hg, hz = hourgz[0], hourgz[1]
    # 旬首（甲子戊，甲戌己，甲申庚，甲午辛，甲辰壬，甲寅癸）
    jiazi = ["甲子", "甲戌", "甲申", "甲午", "甲辰", "甲寅"]
    xunshou = jiazi[(GAN.index(dg) % 10) // 2 % 6]
    xunshou_gan = {"甲子": "戊", "甲戌": "己", "甲申": "庚",
                   "甲午": "辛", "甲辰": "壬", "甲寅": "癸"}[xunshou]
    xunshou_zhi = xunshou[1]
    chu = xunshou_gan + xunshou_zhi
    zhong = dg + ZHI_HIDE[dz][0]
    mo = hg + ZHI_HIDE[hz][0]
    san = [chu, zhong, mo]
    labels = ["初傳", "中傳", "末傳"]
    san_chuan = {}
    for lb, gz in zip(labels, san):
        san_chuan[lb] = [gz[1], _tianjiang_of(gz[1]), _liuqin_of(gz[1]), ""]
    return {
        "jieqi": jieqi, "cmonth": cmonth,
        "day_ganzhi": daygz, "hour_ganzhi": hourgz, "hour_used": 8,
        "geju": ["降级推算"], "ri_ma": "",
        "san_chuan": san_chuan,
        "si_ke": {}, "tian_di_pan": {}, "di_zhuan": {},
    }


_TIANJIANG = ["贵人", "螣蛇", "朱雀", "六合", "勾陈", "青龙"]


def _tianjiang_of(zhi: str) -> str:
    """六神（简化：按地支固定排布，确定性）。"""
    idx = ZHI.index(zhi)
    return _TIANJIANG[(idx * 5) % 6]


_LIUQIN_BY_ELEMENT = {
    "木": "兄弟", "火": "父母", "土": "子孙",
    "金": "妻财", "水": "官鬼",
}


def _liuqin_of(zhi: str) -> str:
    return _LIUQIN_BY_ELEMENT.get(ZHI_WX.get(zhi, ""), "")


def xiaoliuren_brief(cast: dict[str, Any]) -> str:
    """小六壬简断：三传 + 六亲 + 神煞（不排天地盘四课）。"""
    sc = cast.get("san_chuan", {}) or {}
    bits = []
    for k in ("初傳", "中傳", "末傳"):
        v = sc.get(k)
        if not v:
            continue
        parts = list(v) + ["", "", "", ""]
        zhi, tianjiang, liuqin, dun = parts[0], parts[1], parts[2], parts[3]
        s = f"{zhi}·{tianjiang}·{liuqin}"
        if dun:
            s += f"({dun})"
        bits.append(s)
    geju = "、".join(cast.get("geju", []) or [])
    return f"课体{geju or '不显'}；三传 {' → '.join(bits)}"


# ---------------------------------------------------------------- 塔罗

def load_deck(deck_path: str) -> list[dict[str, Any]]:
    """牌库：78 张完整库；缺失时用内置精简库。"""
    if deck_path and os.path.exists(deck_path):
        try:
            with open(deck_path, encoding="utf-8") as f:
                d = json.load(f)
            if isinstance(d, dict):
                d = d.get("cards") or []
            if isinstance(d, list) and d:
                return d
        except Exception:      # noqa: BLE001
            pass
    return builtin_deck()


def load_tarot_cn(cn_path: str) -> dict[str, str]:
    if cn_path and os.path.exists(cn_path):
        try:
            with open(cn_path, encoding="utf-8") as f:
                d = json.load(f)
            if isinstance(d, dict):
                return d
        except Exception:      # noqa: BLE001
            pass
    return {}


def builtin_deck() -> list[dict[str, Any]]:
    """内置精简牌库（降级用）。"""
    from .deck_builtin import BUILTIN, SUITS, RANK, CN_RANK
    cards = []
    for name, (cn, up_kw, up_m, rev_m) in BUILTIN.items():
        cards.append({"name": name, "arcana": "major",
                      "upright": {"keywords": up_kw, "meaning": up_m},
                      "reversed": {"keywords": [rev_m], "meaning": rev_m},
                      "prompt": f"{cn}：{up_m}"})
    for suit, (cn, up_kw, rev_kw) in SUITS.items():
        for i, rank in enumerate(RANK):
            nm = f"{rank} of {suit}"
            cards.append({"name": nm, "arcana": "minor", "suit": suit,
                          "upright": {"keywords": up_kw + [f"{cn}{CN_RANK[i]}"],
                                      "meaning": f"{cn}{CN_RANK[i]}：顺势而为"},
                          "reversed": {"keywords": rev_kw + [f"{cn}{CN_RANK[i]}受阻"],
                                       "meaning": f"{cn}{CN_RANK[i]}：能量受阻，需主动处理"},
                          "prompt": f"{cn}{CN_RANK[i]}：{up_kw[0]}"})
    return cards


def draw_tarot(deck: list[dict[str, Any]], seed_text: str, n: int) -> list[dict[str, Any]]:
    """按种子抽牌，保证同种子结果一致可复现。"""
    if not deck or n <= 0:
        return []
    seed = int(hashlib.md5(seed_text.encode()).hexdigest()[:8], 16)
    rnd = random.Random(seed)
    idx = rnd.sample(range(len(deck)), min(n, len(deck)))
    out = []
    for k in idx:
        card = deck[k]
        rev = rnd.random() < 0.35
        side = card.get("reversed") if rev else card.get("upright")
        kws, meaning = _side_words(side)
        out.append({
            "name": card.get("name", f"Card-{k}"),
            "id": card.get("id", ""),
            "arcana": card.get("arcana", ""),
            "suit": card.get("suit", ""),
            "reversed": rev,
            "keywords": kws[:6],
            "meaning": meaning,
            "action": card.get("prompt") or meaning,
        })
    return out


def _side_words(side: Any) -> tuple[list[str], str]:
    if isinstance(side, dict):
        kws = side.get("keywords") or []
        meaning = side.get("meaning") or side.get("interpretation") or side.get("text") or ""
    elif isinstance(side, list):
        kws, meaning = side, ""
    elif isinstance(side, str):
        kws = [x.strip() for x in side.replace("、", ",").replace("，", ",").split(",") if x.strip()]
        meaning = side
    else:
        kws, meaning = [], ""
    if isinstance(kws, str):
        kws = [x.strip() for x in kws.replace("、", ",").replace("，", ",").split(",") if x.strip()]
    return kws, meaning


# ---------------------------------------------------------------- 六维评分

def score_dims(pillars: dict[str, str], wx: dict[str, float],
                ss_day: str, ss_month: str, ss_year: str,
                cast: dict[str, Any], tarot: list[dict[str, Any]],
                cal: dict[str, Any], ss_day_hide: list[str] | None = None,
                cycle: str = "day", calibration: dict[str, Any] | None = None) -> tuple[dict, dict]:
    """按主控 §4.1 计算六维分数。

    维度分 = 结构底分(0–50) + 周期分(0–30) + 课象分(−10~+15) + 牌象微调(−5~+8) + 日历微调(−5~+8)
    """
    cal_cfg = calibration or {}
    bcfg = cal_cfg.get("base", {})
    fixcfg = cal_cfg.get("base_fix", {})
    f, e, m, w = wx.get("火", 0), wx.get("土", 0), wx.get("金", 0), wx.get("水", 0)
    mu = wx.get("木", 0)
    scores: dict[str, int] = {}
    detail: dict[str, dict] = {}
    day_zhi = (pillars.get("day") or "甲子")[1:2]
    flow_zhi = (cal.get("干支日") or "")[1:2]

    FORMULA = {
        "健康": lambda: 12 * e + 8 * f - 12 * w - 5 * m,
        "事业": lambda: 10 * f + 8 * mu + 5 * m - 6 * e,
        "财运": lambda: 10 * w + 8 * m - 7 * e,
        "爱情": lambda: 10 * w + 6 * mu - 5 * m,
        "友谊": lambda: 12 * e - 6 * m,
        "人际": lambda: 10 * f + 7 * mu - 6 * m,
    }
    base = {}
    for _dim in DIMS:
        _b = bcfg.get(_dim, 40) + FORMULA[_dim]()
        base[_dim] = clamp(_b + fixcfg.get(_dim, 0), 0, 50)

    P = {
        "印":   {"健康": 8, "爱情": 3, "事业": 9, "财运": 4, "友谊": 4, "人际": 6},
        "食伤": {"健康": -3, "爱情": -2, "事业": 7, "财运": 8, "友谊": -1, "人际": -4},
        "财":   {"健康": -4, "爱情": 7, "事业": -1, "财运": 9, "友谊": 1, "人际": 2},
        "官杀": {"健康": -2, "爱情": 3, "事业": 8, "财运": 3, "友谊": 0, "人际": 4},
        "比劫": {"健康": 5, "爱情": -3, "事业": -2, "财运": -6, "友谊": 7, "人际": -3},
    }

    def group(ss: str) -> str:
        if ss in ("正印", "偏印"):
            return "印"
        if ss in ("食神", "伤官"):
            return "食伤"
        if ss in ("正财", "偏财"):
            return "财"
        if ss in ("正官", "七杀"):
            return "官杀"
        return "比劫"

    COMMON = {"印": 5.0, "食伤": 3.0, "财": -3.0, "官杀": 1.0, "比劫": 3.0}
    SENS = {"健康": 1.2, "事业": 1.0, "财运": 0.8, "爱情": 1.0, "友谊": 1.0, "人际": 1.1}
    DIM_CENTER = cal_cfg.get("dim_center", {"健康": 12.3, "爱情": 10.3, "事业": 19.3,
                                            "财运": 14.0, "友谊": 13.7, "人际": 10.6})
    CYCLE_MULT = cal_cfg.get("cycle_mult", 2.4)

    def common_pts() -> float:
        v = 0.0
        for ss, wgt in ((ss_day, 1.0), (ss_month, 0.55), (ss_year, 0.35)):
            v += COMMON[group(ss)] * wgt
        for ss in (ss_day_hide or []):
            v += COMMON[group(ss)] * 0.4
        return v

    _common = common_pts()

    def cycle_pts(dim: str) -> float:
        v = _common * SENS[dim]
        for ss, wgt in ((ss_day, 1.0), (ss_month, 0.55), (ss_year, 0.35)):
            v += P[group(ss)][dim] * wgt
        for ss in (ss_day_hide or []):
            v += P[group(ss)][dim] * 0.4
        if flow_zhi:
            chong = {"子": "午", "午": "子", "丑": "未", "未": "丑", "寅": "申", "申": "寅",
                     "卯": "酉", "酉": "卯", "辰": "戌", "戌": "辰", "巳": "亥", "亥": "巳"}
            he = {"子": "丑", "丑": "子", "寅": "亥", "亥": "寅", "卯": "戌", "戌": "卯",
                  "辰": "酉", "酉": "辰", "巳": "申", "申": "巳", "午": "未", "未": "午"}
            if chong.get(flow_zhi) == day_zhi:
                v += {"健康": -6, "爱情": -8, "人际": -6, "事业": 1, "财运": -2, "友谊": 0}[dim]
            if he.get(flow_zhi) == day_zhi:
                v += {"健康": 3, "爱情": 5, "人际": 4, "事业": 2, "财运": 1, "友谊": 1}[dim]
        return v

    TJ = {
        "青龙":   {"财运": 6, "爱情": 6, "事业": 3, "人际": 3, "健康": 5, "友谊": 2},
        "太常":   {"财运": 7, "爱情": 3, "事业": 2, "人际": 2, "健康": 2, "友谊": 1},
        "六合":   {"友谊": 6, "爱情": 5, "人际": 5, "事业": 3, "财运": 3, "健康": 4},
        "贵人":   {"人际": 7, "事业": 5, "财运": 2, "健康": 4, "爱情": 1, "友谊": 1},
        "太阴":   {"爱情": 6, "健康": 5, "人际": 2, "友谊": 1, "事业": 0, "财运": 0},
        "天后":   {"爱情": 6, "健康": 5, "人际": 2, "友谊": 1, "事业": 0, "财运": 0},
        "朱雀":   {"事业": 4, "财运": 3, "人际": -6, "健康": -2, "爱情": -3, "友谊": -2},
        "勾陈":   {"事业": -4, "财运": -3, "人际": -4, "友谊": -5, "健康": -3, "爱情": -3},
        "天空":   {"财运": -6, "事业": -5, "健康": -4, "人际": -4, "爱情": -4, "友谊": -3},
        "白虎":   {"健康": -7, "事业": -3, "财运": -4, "人际": -3, "爱情": -2, "友谊": -2},
        "玄武":   {"财运": -6, "健康": -4, "人际": -4, "事业": -3, "爱情": -3, "友谊": -2},
        "螣蛇":   {"事业": -4, "健康": -3, "爱情": -3, "人际": -3, "财运": -2, "友谊": -2},
    }
    LQ = {
        "父": {"财运": 6, "事业": 4, "爱情": 3, "人际": 1, "健康": 0, "友谊": 1},
        "财": {"财运": 6, "爱情": 5, "事业": 1, "人际": 1, "健康": 0, "友谊": 1},
        "子": {"财运": 4, "健康": 2, "事业": 2, "爱情": 2, "友谊": 2, "人际": 0},
        "兄": {"财运": -6, "友谊": 4, "人际": -3, "事业": -2, "健康": -2, "爱情": -2},
        "官": {"事业": 6, "人际": 3, "爱情": 2, "财运": 2, "健康": 0, "友谊": 0},
    }
    cast_pts = {d: 0 for d in DIMS}
    sc = cast.get("san_chuan", {}) or {}
    for k, kw in (("初傳", 1.0), ("中傳", 0.8), ("末傳", 0.6)):
        v = sc.get(k)
        if not v:
            continue
        parts = list(v) + ["", "", "", ""]
        tj, lq = parts[1], parts[2]
        for dim in DIMS:
            cast_pts[dim] += TJ.get(tj, {}).get(dim, 0) * kw
            for key, tab in LQ.items():
                if key in lq:
                    cast_pts[dim] += tab.get(dim, 0) * kw

    SUIT_PTS = {
        "权杖": {"事业": 6, "财运": 3, "人际": 1, "友谊": 1, "健康": 0, "爱情": 0},
        "圣杯": {"爱情": 6, "健康": 3, "友谊": 3, "财运": 1, "事业": 0, "人际": 0},
        "宝剑": {"事业": 4, "人际": 4, "财运": 2, "健康": -2, "爱情": -1, "友谊": 0},
        "星币": {"财运": 6, "健康": 3, "事业": 2, "友谊": 1, "爱情": 0, "人际": 0},
    }
    CN_SUIT = {"权杖": "权杖", "圣杯": "圣杯", "宝剑": "宝剑", "星币": "星币",
               "杯": "圣杯", "剑": "宝剑", "星": "星币", "Wands": "权杖",
               "Cups": "圣杯", "Swords": "宝剑", "Pentacles": "星币"}
    tar_w = {"day": 1.0, "week": 0.5, "month": 0.35, "quarter": 0.28, "year": 0.2}.get(cycle, 1.0)
    tar_pts = {d: 0 for d in DIMS}
    for c in tarot:
        nm = (c.get("name") or "")
        suit = None
        for k, v in CN_SUIT.items():
            if k in nm:
                suit = v
                break
        for dim in DIMS:
            if suit:
                tar_pts[dim] += SUIT_PTS[suit].get(dim, 0) * tar_w
            else:
                tar_pts[dim] += 2 * tar_w
        if c.get("reversed"):
            for dim in DIMS:
                tar_pts[dim] -= 2 * tar_w

    cal_pts = {d: 0 for d in DIMS}
    _yz = (pillars.get("year") or "子")[1:2] or "子"
    hl, tx = hongluan_tianxi(_yz)
    hx_set = {hl, tx}
    taohua_set = taohua_zhi(_yz, day_zhi)
    if cal.get("天事") == "黑道" or cal.get("值神吉凶") == "凶":
        cal_pts["健康"] -= 4
        cal_pts["事业"] -= 3
        cal_pts["人际"] -= 3
        cal_pts["财运"] -= 2
    jz = cal.get("建除")
    if jz in ("破", "危"):
        cal_pts["事业"] -= 4
        cal_pts["财运"] -= 3
        cal_pts["健康"] -= 2
    elif jz in ("成", "开", "定"):
        cal_pts["事业"] += 3
        cal_pts["财运"] += 2
    if "开市" in (cal.get("ji") or []):
        cal_pts["财运"] -= 3
    if cal.get("财神方位") and cal.get("财神方位") == cal.get("喜神方位"):
        cal_pts["财运"] += 4
    flow_z = flow_zhi
    if flow_z in taohua_set:
        cal_pts["爱情"] += 6
    if flow_z in hx_set:
        cal_pts["爱情"] += 4
    if cal.get("sha") == "东":
        cal_pts["人际"] -= 2

    for dim in DIMS:
        b = base[dim]
        c = clamp((cycle_pts(dim) - DIM_CENTER[dim]) * CYCLE_MULT + 15, 0, 30)
        ca = int(round(clamp(cast_pts[dim], -10, 15)))
        ta = max(-5, min(8, round(tar_pts[dim])))
        ka = max(-5, min(8, cal_pts[dim]))
        total = clamp(round(b + c + ca + ta + ka))
        scores[dim] = total
        detail[dim] = {
            "结构底分": round(b, 1), "周期分": round(c, 1), "课象分": ca,
            "牌象微调": ta, "日历微调": ka, "总分": total,
        }
    return scores, detail


def weighted_total(scores: dict[str, int]) -> float:
    return round(sum(scores.get(d, 0) * WEIGHT[d] for d in DIMS), 1)


def band_of(score: float) -> str:
    return "好" if score >= 85 else ("中" if score >= 60 else "差")
