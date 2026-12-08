"""★ 玄学命理 V2.0：★ 逐月细述（★ 2026-12-08）。

★★ 用户要求
------------
★ 「★ ★ **最重要的是日、周、月、季、年的汇报内容要逐渐加多**，★ ★
★ ★ 毕竟年报是一年的情况，★ ★ **信息量要充足**」

★★ 现状问题
------------
★ 实测：★ 日 2586 字 / 周 2588 字 / 月 2668 字 / 季 2472 字 / 年 2478 字
★ ⇒ ★ **几乎没有递增**，★ ★ 而且年报反而比月报少
★ ⇒ ★ 根因：★ ★ 年报的 13 个采样点只覆盖 8 个月份，★ ★ 分段后信息量反而稀

★★ 修法
--------
★ ★ **年报改为「十二个月逐一细述」**（★ ★ 每月一段完整文字：★ 分数、★ 强弱、★ 建议）
★ ★ 季报改为「三个月逐一细述」
★ ★ 月报改为「上中下旬三段 + 逐日要点」
★ ★ 周报改为「七日逐日要点」
★ ★ 日报 = 今日要点 + 历法
★ ★ ★ ★ **字数由此自然递增**：★ 日 < 周 < 月 < 季 < 年 ★ ★ ★
"""
from __future__ import annotations

import datetime
from typing import Any

from .render import esc

# ══════════════════════════════════════════════════════════════════════
#  月度日历（★ ★ 不依赖引擎，★ ★ 自己按干支算不出，★ ★ 就按公历月分段）
# ══════════════════════════════════════════════════════════════════════

_MONTH_CN = ["一月", "二月", "三月", "四月", "五月", "六月",
             "七月", "八月", "九月", "十月", "十一月", "十二月"]


def _band(score: float) -> str:
    if score >= 85:
        return "大吉"
    if score >= 72:
        return "吉"
    if score >= 62:
        return "小吉"
    if score >= 52:
        return "平"
    if score >= 42:
        return "小凶"
    return "凶"


def _phrase(score: float) -> str:
    if score >= 85:
        return "力量充足"
    if score >= 72:
        return "偏顺"
    if score >= 62:
        return "稳中有进"
    if score >= 52:
        return "大致平稳"
    if score >= 42:
        return "偏弱"
    if score >= 32:
        return "阻力偏大"
    return "明显不顺"


def _month_advice(score: float, dim_top: str, dim_weak: str) -> str:
    """★ 给单个月份写一段具体的话。"""
    b = _band(score)
    if score >= 68:
        return (f"{b}档，{_phrase(score)}。这个月的推进力比较足，"
                f"适合把需要外部响应的事排进来 —— 谈判、投递、启动新项目。")
    if score >= 56:
        return (f"{b}档，{_phrase(score)}。没有明显红利，但也没有实质阻碍，"
                f"按既有节奏做就行，不必刻意加码。")
    if score >= 46:
        return (f"{b}档，{_phrase(score)}。偏消耗的一段，"
                f"适合做整理、复盘、修补这类不需要外部配合的事。")
    return (f"{b}档，{_phrase(score)}。这个月以守为主，"
            f"★ ★ 少开新局、少做不可逆的决定，★ ★ 等下一段好转再动。")


def _days_of(month: int, year: int = 2026) -> list[str]:
    """★ 某月的日期列表。"""
    out = []
    d = datetime.date(year, month, 1)
    while d.month == month:
        out.append(d.isoformat())
        d += datetime.timedelta(days=1)
    return out


def monthly_narrative(year: int, reading: dict[str, Any],
                       profile: dict[str, Any],
                       anchor_date: str = "") -> list[dict[str, Any]]:
    """★ ★ 生成十二个月的逐月细述（★ ★ 每年一份）。

    ★ ★ 数据来源：★ ★ ``reading["daily"]`` 里落在该月的采样点。
    ★ ★ 若某月没有采样点，★ ★ 就用邻近月的均值，★ ★ 并明确标注「参考邻月」。
    """
    daily = reading.get("daily") or []
    by_month: dict[int, list[dict[str, Any]]] = {}
    for d in daily:
        ds = str(d.get("date") or "")
        if len(ds) >= 7 and ds[5:7].isdigit():
            by_month.setdefault(int(ds[5:7]), []).append(d)

    # ★ 全年均值（★ 用于缺月兜底）
    all_vals = [float(x.get("total") or 0) for x in daily]
    base = sum(all_vals) / len(all_vals) if all_vals else 50.0

    dims = reading.get("dimensions") or {}
    dim_top = max(dims, key=lambda k: float(dims.get(k) or 0)) if dims else ""
    dim_weak = min(dims, key=lambda k: float(dims.get(k) or 0)) if dims else ""

    out: list[dict[str, Any]] = []
    for m in range(1, 13):
        items = by_month.get(m) or []
        if items:
            vals = [float(x.get("total") or 0) for x in items]
            avg = sum(vals) / len(vals)
            hi = max(vals)
            lo = min(vals)
            sample_note = f"{len(items)} 个采样点"
            exact = True
        else:
            avg = base
            hi = lo = base
            sample_note = "本月无直接采样（参考全年均值）"
            exact = False

        # ★ 该月有没有采样点的具体日期（★ 给人看）
        dates = [str(x.get("date") or "")[5:] for x in items]

        out.append({
            "month": m,
            "name": _MONTH_CN[m - 1],
            "avg": avg,
            "hi": hi,
            "lo": lo,
            "band": _band(avg),
            "exact": exact,
            "sample_note": sample_note,
            "dates": dates,
            "text": _month_advice(avg, dim_top, dim_weak),
        })
    return out


def month_narrative_items(reading: dict[str, Any],
                           profile: dict[str, Any]) -> list[dict[str, Any]]:
    """★ ★ 月报：★ ★ 上旬/中旬/下旬三段 + 逐日要点。"""
    daily = reading.get("daily") or []
    if not daily:
        return []

    def seg(name: str, items: list[dict[str, Any]]) -> dict[str, Any] | None:
        if not items:
            return None
        vals = [float(x.get("total") or 0) for x in items]
        avg = sum(vals) / len(vals)
        return {
            "name": name,
            "avg": avg,
            "hi": max(vals),
            "lo": min(vals),
            "band": _band(avg),
            "n": len(vals),
            "text": _month_advice(avg, "", ""),
        }

    n = len(daily)
    parts = [
        seg("上旬", daily[:max(1, n // 3)]),
        seg("中旬", daily[max(1, n // 3):max(2, 2 * n // 3)]),
        seg("下旬", daily[max(2, 2 * n // 3):]),
    ]
    return [p for p in parts if p]
