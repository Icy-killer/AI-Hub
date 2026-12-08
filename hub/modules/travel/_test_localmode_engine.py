#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""★ 本地人模式（traveler_mode）验收测试 —— 路径 A：engine.generate_plan

★ 用真实数据：goal_id=10（周末自驾 2 日游，8-20 点），同行人 7/8/12。
"""
from __future__ import annotations

import io
import json
import sys

sys.path.insert(0, "/Users/jiahu/AI-Hub")

from hub.modules.travel import engine   # noqa: E402

GOAL_ID = 10
COMP_IDS = [7, 8, 12]

HOTEL_WORDS = ("酒店", "民宿", "宾馆", "度假村", "客栈", "旅馆", "公寓")


def has_hotel(tl: list) -> list:
    out = []
    for it in tl:
        if str(it.get("category") or "") == "酒店":
            out.append(it)
        else:
            for w in HOTEL_WORDS:
                if w in str(it.get("title") or ""):
                    out.append(it)
                    break
    return out


def run(mode: str) -> dict:
    r = engine.generate_plan(
        COMP_IDS, GOAL_ID,
        date_from="2026-12-12",
        city="佛山",
        save=False,
        traveler_mode=mode,
    )
    tl = r["timeline"]
    hotels = has_hotel(tl)
    print("=" * 78)
    print("模式 traveler_mode = %s" % mode)
    print("  方案 traveler_mode 字段 : %r" % r.get("traveler_mode"))
    print("  方案标签               : %r" % r.get("traveler_mode_label"))
    print("  住宿说明               : %r" % r.get("lodging_note"))
    print("  行程条数               : %d" % len(tl))
    print("  ★ 酒店条目             : %d  %s" % (
        len(hotels), [h.get("title") for h in hotels]))
    print("  summary                : %s" % r.get("summary"))
    print("  warnings:")
    for w in (r.get("warnings") or []):
        print("     - %s" % w)
    print("  --- 方案片段 ---")
    for it in tl:
        print("     %-3s %-5s %-9s %-22s %s" % (
            it.get("seq"), it.get("day"), it.get("start_at"),
            str(it.get("title") or "")[:22], str(it.get("why") or "")[:76]))
    return {"mode": mode, "r": r, "hotels": hotels}


results = {}

# ---------- visitor（现状，必须完全一致） ----------
rv = run("visitor")
results["visitor"] = rv

# ---------- local ----------
rl = run("local")
results["local"] = rl

# ---------- lodged ----------
rd = run("lodged")
results["lodged"] = rd

print("=" * 78)
print("★ 断言")
ok = True

# 1. local → 没有酒店
if results["local"]["hotels"]:
    print("✗ local 仍然有酒店：%s" % [h.get("title") for h in results["local"]["hotels"]])
    ok = False
else:
    print("✓ local → 方案里没有酒店")

# 2. local → 说明「按当地人模式编排」
ln = results["local"]["r"].get("lodging_note") or ""
if "当地人模式" not in ln:
    print("✗ local 缺少「按当地人模式编排」说明：%r" % ln)
    ok = False
else:
    print("✓ local → 说明含「按当地人模式编排」：%s" % ln)

# 3. lodged → 没有酒店
if results["lodged"]["hotels"]:
    print("✗ lodged 仍然有酒店：%s" % [h.get("title") for h in results["lodged"]["hotels"]])
    ok = False
else:
    print("✓ lodged → 方案里没有酒店")

# 4. lodged → 标注住宿已自行解决
ln2 = results["local"]["r"].get("lodging_note") or ""
ln3 = results["lodged"]["r"].get("lodging_note") or ""
if "住宿已自行解决" not in ln3:
    print("✗ lodged 缺少「住宿已自行解决」说明：%r" % ln3)
    ok = False
else:
    print("✓ lodged → 说明含「住宿已自行解决」：%s" % ln3)

# 5. visitor → 有酒店（保持现状）
if not results["visitor"]["hotels"]:
    print("✗ visitor 没有酒店 —— 行为变了（回归失败）")
    ok = False
else:
    print("✓ visitor → 仍然有酒店（保持现状）")

# 6. local → 晚间有活动，不是 11 小时空档
ltl = results["local"]["r"]["timeline"]
ev = [i for i in ltl if i.get("category") == "晚间活动"]
if ev:
    print("✓ local → 有晚间活动 %d 站：%s" % (
        len(ev), [e.get("title") for e in ev]))
else:
    print("⚠ local → 没有晚间活动（地点库可能没夜间品类）")

# 7. 酒店 why 是动态的（不再是硬编码「选山顶民宿方向」）
hv = results["visitor"]["hotels"]
if hv:
    why = str(hv[0].get("why") or "")
    if "山顶民宿方向" in why:
        print("✗ 酒店 why 还是硬编码：%s" % why)
        ok = False
    else:
        print("✓ visitor 酒店 why 已动态化：%s" % why)

# 8. local 行程密度 ≥ visitor
print("   密度对比：visitor %d 站 / local %d 站" % (
    len(results["visitor"]["r"]["timeline"]),
    len(results["local"]["r"]["timeline"])))
if len(results["local"]["r"]["timeline"]) < len(results["visitor"]["r"]["timeline"]):
    print("✗ local 行程密度比 visitor 还低")
    ok = False

print("=" * 78)
print("★ 结果：%s" % ("全部通过 ✓" if ok else "有失败 ✗"))
sys.exit(0 if ok else 1)
