"""家庭理财系统 · 初始化（从 IMA 家庭档案灌数据）。

**数据来源**：IMA「过往使用」知识库里的家庭档案
- ``20261013_aihu_KB-10-家庭/人员档案-贾虎.md``
- ``10-家庭/人员档案-雪宝（王如雪）.md``
- ``10-家庭/人员档案-星宝（贾煜辰）.md``
- ``05-家庭-母亲-赵月平.md``
- ``10-家庭_家庭关系网-2026-10-10-完整版.md``
- ``20261022-213000_02-资料_习惯偏好节日与车辆.md``

**原则**：IMA 里记的**人员与关系**直接落库；**钱和资产**没有可靠来源，
一律留 0 并标注「待填」—— 不猜数字。
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

from hub import db                                # noqa: E402
from hub.modules.finance import knowledge as K   # noqa: E402
from hub.modules.finance import store            # noqa: E402

# ================================================================
# 家庭成员（来自 IMA 家庭档案）
# ================================================================
MEMBERS = [
    {
        "name": "贾虎", "relation": "本人", "birthday": "01-03",
        "phone": "185 6557 5757",
        "note": "美的集团家用空调事业部 GTM 部长（兼柜机经营体负责人）｜"
                "北大汇丰 EMBA 24 班｜1992-01-03 生｜星座摩羯",
        "monthly_free": 8000, "savings_ratio": 0.6, "is_primary": 1,
    },
    {
        "name": "王如雪", "relation": "妻子", "birthday": "11-14",
        "phone": "188 0407 6178",
        "note": "昵称雪宝 / Sherry｜2000-11-14 未时生，辽宁东港孤山镇｜"
                "天蝎座，生肖龙｜八字庚辰丁亥丙子乙未，日主丙火，喜木火忌金水",
        "monthly_free": 6000, "savings_ratio": 0.6, "is_primary": 0,
    },
    {
        "name": "贾煜辰", "relation": "女儿", "birthday": "12-29",
        "phone": "",
        "note": "昵称星宝｜2024-12-29 生（甲辰年十一月廿九）｜摩羯座，生肖龙｜"
                "母亲为前妻解丹丹｜母亲节/生日提前 7 天提醒",
        "monthly_free": 1000, "savings_ratio": 1.0, "is_primary": 0,
    },
    {
        "name": "赵月平", "relation": "母亲", "birthday": "",
        "phone": "135 0762 6379",
        "note": "河南平顶山，现居独居｜老家许昌｜母亲节为 5 月第二个周日｜"
                "探视频率与健康档案待补",
        "monthly_free": 2000, "savings_ratio": 0.9, "is_primary": 0,
    },
]

# ================================================================
# 收入（额度是「按 GTM 部长收入估的待确认值」，标注清楚）
# ================================================================
INCOME = [
    {"source": "工资", "amount": 0, "is_stable": 1,
     "note": "美的集团年度薪酬包（待按实际发放额填写）"},
    {"source": "奖金", "amount": 0, "is_stable": 0,
     "note": "年终奖 / 绩效包（按年计算，摊到月）"},
    {"source": "分红", "amount": 0, "is_stable": 0,
     "note": "股息分红"},
    {"source": "理财收益", "amount": 0, "is_stable": 0,
     "note": "基金/股票/黄金浮盈（由资产模块自动结转）"},
    {"source": "副业", "amount": 0, "is_stable": 0,
     "note": "写作 / 咨询"},
]

# ================================================================
# 支出分类初始额度（按 50/30/20 规则 + 家庭实际结构微调）
# ================================================================
#: 分类 → 月额度（元）。**这是建议值，不是真实支出。**
EXPENSE_BUDGET = {
    "吃饭": 6000,     # 三餐 + 星宝辅食 + 偶尔外食
    "房租": 0,        # 有房（顺德绿城杨柳郡二期）→ 房贷/物业费，金额待填
    "交通": 2000,     # 两台车（极氪 7X / 问界 M9）电费油费保养
    "外出": 2000,     # 探亲 / 出差
    "游玩": 2000,     # 周末自驾 / 亲子
    "医疗": 1500,     # 体检 + 星宝疫苗 + 母亲健康
    "教育": 3000,     # 星宝托育 + 贾虎 EMBA 学费摊销
    "人情": 2000,     # 节日礼金 + 亲戚往来
    "通讯": 500,      # 话费宽带
    "保险": 3000,     # 重疾/医疗/意外/定寿年缴摊销
    "其他": 1500,
}

# ================================================================
# 资产（六大类留空，等用户填）
# ================================================================
ASSET_HINTS = [
    ("现金", "活期 + 货币基金", "家庭应急金，建议覆盖 3-6 个月开支"),
    ("债券", "国债 / 纯债基金", "压舱石"),
    ("基金", "宽基 / 红利 / QDII", "长期定投主力"),
    ("股市", "A 股 / 港股（可从炒股策略同步）", "收益引擎"),
    ("黄金", "黄金 ETF", "对冲仓"),
    ("外汇", "美元 / 港币", "货币分散"),
]

# ================================================================
# 目标
# ================================================================
GOALS = [
    {"name": "年度收益 5%", "kind": "annual_return",
     "target_amount": 0, "annual_rate": 5.0,
     "note": "家庭资产池的年化目标，系统按这个反推配置比例"},
    {"name": "家庭应急金", "kind": "savings",
     "target_amount": 300000,
     "note": "3-6 个月家庭开支的现金垫"},
    {"name": "星宝教育金", "kind": "education",
     "target_amount": 1000000, "target_date": "2038-12-29",
     "note": "女儿 2024 年生，2038 年上大学"},
]


def seed(reset: bool = False) -> dict[str, int]:
    """灌数据。``reset=True`` 会先清空 finance_* 表。"""
    db.migrate()
    if reset:
        for t in ("finance_advice", "finance_savings", "finance_performance",
                  "finance_allocation", "finance_asset", "finance_budget",
                  "finance_expense", "finance_income", "finance_goals",
                  "finance_members"):
            try:
                db.execute(f"DELETE FROM {t}")
            except Exception:       # noqa: BLE001
                pass

    n_mem = 0
    existing = {m["name"] for m in store.list_members(active_only=False)}
    for m in MEMBERS:
        if m["name"] in existing:
            continue
        store.upsert_member(m)
        n_mem += 1

    month = store.this_month()
    n_inc = 0
    for i in INCOME:
        rows = store.list_income(month)
        if any(r.get("source") == i["source"] and not r.get("member_id")
               for r in rows):
            continue
        store.add_income({**i, "month": month})
        n_inc += 1

    n_bud = 0
    for cat, amt in EXPENSE_BUDGET.items():
        rows = store.list_budget(month)
        if any(r.get("category") == cat and not r.get("member_id")
               for r in rows):
            continue
        store.upsert_budget({"month": month, "category": cat, "member_id": 0,
                             "amount": amt, "is_auto": 0,
                             "rule_name": "手工初始", "note": "初始化建议值"})
        n_bud += 1

    n_ast = 0
    for cat, name, note in ASSET_HINTS:
        rows = store.list_assets()
        if any(r.get("category") == cat and r.get("name") == name for r in rows):
            continue
        store.upsert_asset({"category": cat, "name": name, "amount": 0,
                            "currency": "CNY", "fx_rate": 1.0,
                            "cost_basis": 0, "note": note, "source": "manual"})
        n_ast += 1

    n_goal = 0
    for g in GOALS:
        if any(x.get("name") == g["name"] for x in store.list_goals()):
            continue
        store.upsert_goal(g)
        n_goal += 1

    return {"members": n_mem, "income": n_inc, "budget": n_bud,
            "assets": n_ast, "goals": n_goal}


if __name__ == "__main__":
    reset = "--reset" in sys.argv
    r = seed(reset=reset)
    print(f"✅ 家庭理财系统初始化完成：{r}")
    print(f"   家庭成员 {len(store.list_members())} 位 | "
          f"资产条目 {len(store.list_assets())} 条 | "
          f"目标 {len(store.list_goals())} 个")
    from hub.modules.finance import engine
    s = engine.month_summary()
    print(f"   本月收入 {s['income']['total']:,.0f} | "
          f"支出 {s['expense']['total']:,.0f} | "
          f"成员自由额度 {s['free_allocated']:,.0f}")
