"""出行游玩 · 初始化（从 IMA 家庭档案灌数据）。

**数据来源**：IMA「过往使用」知识库
- ``10-家庭/人员档案-贾虎.md``（车辆表、行程默认值）
- ``10-家庭/人员档案-雪宝（王如雪）.md``
- ``10-家庭/人员档案-雷嘉诚+周嘉怡.md``
- ``20261022-213000_02-资料_习惯偏好节日与车辆.md``（出行规则）

**原则**：IMA 明确写了「禁止擅自假设车型（曾被打回）」，
所以车辆和相关规则**照抄 IMA**，不推断。
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

from hub import db                                          # noqa: E402
from hub.modules.travel import crawler, knowledge as K        # noqa: E402
from hub.modules.travel import store                        # noqa: E402

# ================================================================
# 同行人
# ================================================================
COMPANIONS = [
    {
        "name": "贾虎", "relation": "本人", "phone": "185 6557 5757",
        "city": "佛山顺德北滘",
        "dietary": "", "drinks": "",
        "pace": "中", "bedtime": "23:30",
        "budget_level": "中",
        "interests": "自驾,美食,咖啡,放松",
        "energy_limit": 0,
        "notes": "1992-01-03 生｜美的 GTM 部长｜现居顺德区北滘镇绿城杨柳郡二期｜"
                 "偏好：数据 > 感性、结果导向、不喜欢浮夸｜"
                 "车辆按用途选：市内/近郊极氪 7X，长途问界 M9，短程台铃",
        "is_core": 1, "is_default": 1,
    },
    {
        "name": "王如雪", "relation": "妻子", "phone": "188 0407 6178",
        "city": "佛山顺德北滘",
        "dietary": "", "drinks": "",
        "pace": "慢", "bedtime": "23:00",
        "budget_level": "中",
        "interests": "美食,拍照,咖啡,放松,购物",
        "energy_limit": 0,
        "notes": "雪宝 / Sherry｜2000-11-14 生，天蝎座｜"
                 "重视仪式感（提前过七夕）｜心情好的时候可以陪她走远一点",
        "is_core": 1, "is_default": 1,
    },
    {
        "name": "贾煜辰", "relation": "女儿", "phone": "",
        "city": "佛山顺德北滘",
        "dietary": "", "drinks": "",
        "pace": "慢", "bedtime": "20:30",
        "budget_level": "实惠",
        "interests": "亲子,动物,乐园",
        "energy_limit": 4,
        "notes": "星宝｜2024-12-29 生，不足 2 岁｜"
                 "带她出门要留午睡，行程别超过半天，别选太吵的地方",
        "is_core": 1, "is_default": 0,
    },
    {
        "name": "雷嘉诚", "relation": "好友", "phone": "",
        "city": "广州",
        "dietary": "", "drinks": "",
        "pace": "中", "bedtime": "",
        "budget_level": "中",
        "interests": "自驾,美食",
        "energy_limit": 0,
        "notes": "自驾游长期搭子｜广州本地人，对珠三角自驾路线熟｜"
                 "★ 出行规划默认询问是否同行；涉及接人送站时主动安排",
        "is_core": 1, "is_default": 1,
    },
    {
        "name": "周嘉怡", "relation": "好友", "phone": "",
        "city": "广州",
        "dietary": "", "drinks": "",
        "pace": "中", "bedtime": "",
        "budget_level": "中",
        "interests": "自驾,美食",
        "energy_limit": 0,
        "notes": "雷嘉诚妻子｜出行规划默认询问是否同行",
        "is_core": 0, "is_default": 1,
    },
    {
        "name": "赵月平", "relation": "母亲", "phone": "135 0762 6379",
        "city": "河南平顶山",
        "dietary": "", "drinks": "",
        "pace": "慢", "bedtime": "21:30",
        "budget_level": "实惠",
        "interests": "自然,美食",
        "energy_limit": 4,
        "notes": "独居河南平顶山｜节日提前 7 天提醒｜来顺德小住时节奏要慢",
        "is_core": 0, "is_default": 0,
    },
]

# ================================================================
# 出行工具（照抄 IMA 车辆档案，不推断）
# ================================================================
VEHICLES = [
    {
        "name": "极氪 7X", "kind": "car", "color": "黑色", "seats": 5,
        "range_km": 500, "energy": "纯电",
        "use_for": "市内/近郊", "max_trip_km": 300, "daily_cost": 60,
        "notes": "★ IMA 规则：市内/近郊用这台。纯电续航 500km，5 座 SUV。"
                "停车位在老城区要找，建议提前查。",
        "source": "ima",
    },
    {
        "name": "问界 M9", "kind": "car", "color": "橙色", "seats": 6,
        "range_km": 1200, "energy": "混动",
        "use_for": "长途", "max_trip_km": 800, "daily_cost": 180,
        "notes": "★ IMA 规则：长途首选。混动续航 1200km，6 座 SUV，"
                "5 人以上出行直接上这台。",
        "source": "ima",
    },
    {
        "name": "台铃电动车", "kind": "ebike", "color": "", "seats": 1,
        "range_km": 40, "energy": "电动",
        "use_for": "短程代步", "max_trip_km": 20, "daily_cost": 3,
        "notes": "★ IMA 规则：短程代步用。商场、菜市场这种近距离。",
        "source": "ima",
    },
]

# ================================================================
# 地点种子（来自 crawler.LocalSource.SEED）
# ================================================================


def seed(reset: bool = False) -> dict[str, int]:
    db.migrate()
    if reset:
        for t in ("travel_wishlist", "travel_plan_items", "travel_plans",
                  "travel_crawl_log", "travel_places", "travel_goals",
                  "travel_vehicles", "travel_companions"):
            try:
                db.execute(f"DELETE FROM {t}")
            except Exception:       # noqa: BLE001
                pass

    n_c = 0
    existing = {c["name"] for c in store.list_companions(active_only=False)}
    for c in COMPANIONS:
        if c["name"] in existing:
            continue
        store.upsert_companion(c)
        n_c += 1

    n_v = 0
    existing_v = {v["name"] for v in store.list_vehicles()}
    for v in VEHICLES:
        if v["name"] in existing_v:
            continue
        store.upsert_vehicle(v)
        n_v += 1

    n_g = 0
    existing_g = {g["name"] for g in store.list_goals(active_only=False)}
    for tpl in K.GOAL_TEMPLATES:
        if tpl["name"] in existing_g:
            continue
        # ★ 品类顺序 = 模板给的顺序（就是行程先后），
        #   不能用 set —— set 会打乱顺序，导致「先吃饭再玩」变「先玩再吃饭」。
        cats = ",".join(tpl["cats"])
        store.upsert_goal({
            "name": tpl["name"], "code": tpl["code"],
            "duration_hours": tpl["duration_hours"], "days": tpl["days"],
            "start_hour": tpl["start_hour"], "end_hour": tpl["end_hour"],
            "categories": cats,
            "needs_car": tpl["needs_car"], "needs_hotel": tpl["needs_hotel"],
            "pace": tpl["pace"], "budget_level": tpl["budget"],
            "desc": tpl["desc"], "icon": tpl["icon"],
            "template": "[]", "status": "active",
        })
        n_g += 1

    r = crawler.seed_places()
    n_p = r.get("saved", 0)

    return {"companions": n_c, "vehicles": n_v, "goals": n_g, "places": n_p}


if __name__ == "__main__":
    reset = "--reset" in sys.argv
    r = seed(reset=reset)
    print(f"✅ 出行游玩初始化完成：{r}")
    print(f"   同行人 {len(store.list_companions())} 位 | "
          f"车辆 {len(store.list_vehicles())} 台 | "
          f"目标 {len(store.list_goals())} 个")
    counts = store.places_count()
    print(f"   地点库 {sum(counts.values())} 个：" +
          " ".join(f"{k}{v}" for k, v in counts.items()))
