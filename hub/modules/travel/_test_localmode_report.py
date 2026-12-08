#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""★ 本地人模式（traveler_mode）验收测试 —— 路径 B：/api/v2/report

★ 前端「生成旅行报告」走的正是这条（★ 只测 engine 不算过）。

用真实数据：省=广东省 市=佛山市 区=顺德区 area=北滘
"""
from __future__ import annotations

import io
import json
import sys
import urllib.request

URL = "http://127.0.0.1:8921/api/v2/report"

HOTEL_WORDS = ("酒店", "民宿", "宾馆", "度假村", "客栈", "旅馆", "公寓")


def post(payload: dict) -> dict:
    req = urllib.request.Request(
        URL, data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
        headers={"Content-Type": "application/json"}, method="POST")
    with urllib.request.urlopen(req, timeout=480) as r:
        return json.loads(r.read().decode("utf-8"))


def scan(d: dict) -> dict:
    """扫报告里有没有住宿。"""
    hotels = list(d.get("hotels") or [])
    tl_hits = []
    for dy in (d.get("days") or []):
        for it in (dy.get("timeline") or []):
            cat = str(it.get("category") or "")
            place = str(it.get("place") or "")
            if cat in ("酒店", "住宿", "民宿") or any(w in place for w in HOTEL_WORDS):
                tl_hits.append({"place": place, "category": cat,
                                "time": it.get("time")})
    acts = list(d.get("activities") or [])
    return {"hotels": hotels, "timeline_hotels": tl_hits,
            "act_has_hotel": "hotel" in acts,
            "activities": acts,
            "traveler_mode": d.get("traveler_mode"),
            "lodging_note": d.get("lodging_note")}


def run(mode: str) -> dict:
    payload = {
        "province": "广东省", "city": "佛山市", "county": "顺德区",
        "area": "北滘",
        "activities": ["food", "sight", "coffee"],
        "companion_ids": [7, 8, 12],
        "date_from": "2026-12-12", "date_to": "2026-12-13",
        "start_hour": 9, "end_hour": 21,
        "needs_hotel": True,
        "traveler_mode": mode,
    }
    print("=" * 78)
    print("★ 路径 B  traveler_mode = %s" % mode)
    try:
        r = post(payload)
    except Exception as e:       # noqa: BLE001
        print("  ✗ 请求失败：%s" % e)
        return {"mode": mode, "ok": False, "err": str(e)}

    if not r.get("ok"):
        print("  ✗ 端点返回非 ok：%s" % str(r)[:300])
        return {"mode": mode, "ok": False}

    sc = scan(r)
    print("  ok            : %s" % r.get("ok"))
    print("  ai_used       : %s" % r.get("ai_used"))
    print("  traveler_mode : %r" % sc["traveler_mode"])
    print("  lodging_note  : %r" % sc["lodging_note"])
    print("  activities    : %s" % sc["activities"])
    print("  ★ hotels[]    : %d %s" % (len(sc["hotels"]),
                                       [h.get("name") for h in sc["hotels"]]))
    print("  ★ 时间线住宿  : %d %s" % (len(sc["timeline_hotels"]),
                                       [h["place"] for h in sc["timeline_hotels"]]))
    print("  headline      : %s" % str(r.get("headline") or "")[:120])
    print("  --- 报告片段（逐日时间轴）---")
    for dy in (r.get("days") or []):
        print("   %s %s  主题：%s" % (dy.get("date"), dy.get("weekday"),
                                     str(dy.get("theme") or "")[:50]))
        for it in (dy.get("timeline") or []):
            print("     %-6s %-18s %-10s %s" % (
                it.get("time"), str(it.get("place") or "")[:18],
                str(it.get("category") or "")[:10],
                str(it.get("why") or "")[:58]))
    return {"mode": mode, "ok": True, "scan": sc, "raw": r}


results = {}
for m in ("visitor", "local", "lodged"):
    results[m] = run(m)

print("=" * 78)
print("★ 断言（路径 B）")
ok = True

if not all(results[m].get("ok") for m in results):
    print("✗ 有请求失败")
    ok = False

if results.get("local", {}).get("ok"):
    sc = results["local"]["scan"]
    if sc["hotels"] or sc["timeline_hotels"]:
        print("✗ local 报告里仍有住宿：hotels=%s timeline=%s" % (
            [h.get("name") for h in sc["hotels"]],
            [h["place"] for h in sc["timeline_hotels"]]))
        ok = False
    else:
        print("✓ local → 报告里没有任何住宿（hotels=[]，时间线无住宿）")
    if "hotel" in sc["activities"]:
        print("✗ local 的 activities 里还有 hotel：%s" % sc["activities"])
        ok = False
    else:
        print("✓ local → 检索阶段就没找酒店（activities=%s）" % sc["activities"])
    if "当地人模式" not in (sc["lodging_note"] or ""):
        print("✗ local 缺「当地人模式」说明：%r" % sc["lodging_note"])
        ok = False
    else:
        print("✓ local → 说明含「当地人模式」：%s" % sc["lodging_note"])

if results.get("lodged", {}).get("ok"):
    sc = results["lodged"]["scan"]
    if sc["hotels"] or sc["timeline_hotels"]:
        print("✗ lodged 报告里仍有住宿")
        ok = False
    else:
        print("✓ lodged → 报告里没有任何住宿")
    if "住宿已自行解决" not in (sc["lodging_note"] or ""):
        print("✗ lodged 缺「住宿已自行解决」说明：%r" % sc["lodging_note"])
        ok = False
    else:
        print("✓ lodged → 说明含「住宿已自行解决」：%s" % sc["lodging_note"])

if results.get("visitor", {}).get("ok"):
    sc = results["visitor"]["scan"]
    if sc["act_has_hotel"]:
        print("✓ visitor → 仍会检索酒店（保持现状，activities=%s）"
              % sc["activities"])
    else:
        print("⚠ visitor 没检索酒店（模型可能没返回；activities=%s）"
              % sc["activities"])

print("=" * 78)
print("★ 路径 B 结果：%s" % ("全部通过 ✓" if ok else "有失败 ✗"))
sys.exit(0 if ok else 1)
