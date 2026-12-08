"""家庭理财系统 · 核心引擎。

**三条主线**
--------
1. **预算引擎** ``build_budget()``
   收入 → 成员自由额度 → 家庭共同预算（分类）→ 检查实际支出是否超支
2. **配置引擎** ``solve_allocation()``
   给定总资产、风险画像、目标年化 → 反推六大类的目标配比
   ★ 关键：**目标年化是约束，不是结果**。系统解一个带约束的优化问题，
   让「预期年化 ≥ 目标」和「各类都在建议区间内」同时成立。
3. **绩效引擎** ``compute_performance()``
   月度净值序列 → 累计收益 / 年化 / 对比基准

**为什么用规则不用 AI**
---------------------
预算和配比都是**可验证的算术** —— 规则能给出确定答案、可复算、能解释。
AI 用在「解读」层：为什么超支了、这个配置适合我家吗、下一步该做什么。
"""
from __future__ import annotations

import math
from datetime import date, datetime
from typing import Any

from hub.modules.finance import knowledge as K
from hub.modules.finance import store

# ================================================================
# 1. 预算引擎
# ================================================================


def month_summary(month: str = "") -> dict[str, Any]:
    """一个月的收支全景。"""
    m = month or store.this_month()
    incomes = store.list_income(m)
    expenses = store.list_expense(m)
    members = store.list_members()

    total_income = sum(float(i["amount"]) for i in incomes)
    stable_income = sum(float(i["amount"]) for i in incomes if i.get("is_stable"))
    total_expense = sum(float(e["amount"]) for e in expenses)

    # 分类汇总
    by_cat: dict[str, dict[str, Any]] = {}
    for e in expenses:
        c = str(e.get("category") or "其他")
        slot = by_cat.setdefault(c, {"amount": 0.0, "count": 0, "necessary": 0.0,
                                    "optional": 0.0})
        amt = float(e["amount"])
        slot["amount"] += amt
        slot["count"] += 1
        if e.get("is_necessary"):
            slot["necessary"] += amt
        else:
            slot["optional"] += amt

    # 成员自由额度
    free_total = sum(float(x.get("monthly_free") or 0) for x in members)
    per_member_free = [
        {"id": x["id"], "name": x["name"], "relation": x.get("relation", ""),
         "monthly_free": float(x.get("monthly_free") or 0),
         "savings_ratio": float(x.get("savings_ratio") or 0)}
        for x in members
    ]

    net_saved = total_income - total_expense
    return {
        "month": m,
        "income": {
            "total": total_income,
            "stable": stable_income,
            "variable": total_income - stable_income,
            "items": incomes,
            "count": len(incomes),
        },
        "expense": {
            "total": total_expense,
            "by_category": by_cat,
            "items": expenses,
            "count": len(expenses),
        },
        "members": members,
        "free_allocated": free_total,
        "per_member_free": per_member_free,
        "net_saved": net_saved,
        "saving_rate": (net_saved / total_income * 100) if total_income > 0 else 0.0,
        "total_assets": store.total_assets(),
    }


def build_budget(month: str = "", rule: str = "50/30/20") -> dict[str, Any]:
    """生成/更新月度预算。

    流程：
      1. 取稳定收入做基数（波动收入不参与预算，避免寅吃卯粮）
      2. 先切成员自由额度（这是承诺，不能动）
      3. 剩下的按规则给各分类
      4. 对照实际支出，标出超支
    """
    m = month or store.this_month()
    s = month_summary(m)
    base = s["income"]["stable"] or s["income"]["total"]
    free = s["free_allocated"]

    # 规则储蓄率 → 可用于开支的总额
    r = K.BUDGET_RULES.get(rule) or K.BUDGET_RULES["50/30/20"]
    saving_pct = float(r.get("saving_pct", 20.0))

    # 成员自由额度也算支出（钱花出去就是支出）
    pct_map = K.default_budget_pct(rule)

    rows = []
    # 归一化到「可支配 = 收入 - 成员自由额度 - 储蓄目标」
    # ★ 2026-11-30 修正：之前各分类按 base * pct 直接算，
    #   加总会超过收入（预算总额 86,400 > 收入 80,000）—— 逻辑不成立。
    #   正确做法：先把储蓄和自由额度切走，剩下的按规则比例分给各分类。
    spendable = max(base - free - base * saving_pct / 100, 0.0)
    pct_sum = sum(pct_map.values()) or 1.0
    for cat in K.BUDGET_ORDER:
        meta = K.BUDGET_CATEGORIES[cat]
        pct = pct_map.get(cat, 0.0)
        amount = round(spendable * pct / pct_sum, 2)
        actual = float(s["expense"]["by_category"].get(cat, {}).get("amount", 0))
        over = actual - amount
        rows.append({
            "category": cat,
            "icon": meta["icon"],
            "kind": meta["kind"],
            "desc": meta["desc"],
            "budget": amount,
            "actual": actual,
            "over": round(over, 2),
            "over_pct": round(over / amount * 100, 1) if amount > 0 else 0.0,
            "used_pct": round(actual / amount * 100, 1) if amount > 0 else 0.0,
            "status": ("超支" if over > amount * 0.05 else
                       ("紧张" if actual > amount * 0.85 else "正常")),
        })

    # 家庭总览
    budget_total = sum(float(x["budget"]) for x in rows)
    actual_total = sum(float(x["actual"]) for x in rows)
    saving_target = round(base * saving_pct / 100, 2)

    return {
        "month": m,
        "rule": rule,
        "rule_name": r["name"],
        "rule_desc": r["desc"],
        "base_income": base,
        "free_allocated": free,
        "saving_pct": saving_pct,
        "saving_target": saving_target,
        "budget_total": budget_total,
        "actual_total": actual_total,
        "actual_plus_free": actual_total + free,
        "remain": round(base - actual_total - free, 2),
        "rows": rows,
        "over_categories": [x for x in rows if float(x["over"]) > 0],
        "members_free": s["per_member_free"],
    }


def apply_budget(month: str = "", rule: str = "50/30/20",
                 categories: list[str] | None = None) -> dict[str, Any]:
    """把算出来的预算写进库。"""
    m = month or store.this_month()
    b = build_budget(m, rule)
    cats = categories or [c for c in K.BUDGET_ORDER]
    n = 0
    for row in b["rows"]:
        if row["category"] not in cats:
            continue
        store.upsert_budget({
            "month": m, "category": row["category"], "member_id": 0,
            "amount": row["budget"], "is_auto": 1, "rule_name": rule,
            "note": f"{rule} 规则自动生成",
        })
        n += 1
    return {"ok": True, "count": n, "budget": b}


# ================================================================
# 2. 资产配置引擎
# ================================================================


def _exp_return(category: str) -> float:
    return float(K.ASSET_CLASSES.get(category, {}).get("exp_return", 0.0))


def _volatility(category: str) -> float:
    return float(K.ASSET_CLASSES.get(category, {}).get("volatility", 0.0))


def solve_allocation(total: float = 0.0,
                     profile: str = "balanced",
                     target_return: float = K.TARGET_ANNUAL_RETURN,
                     drift_tolerance: float = 3.0) -> dict[str, Any]:
    """反推目标配置比例。

    **解法**：把「预期年化 ≥ 目标」和「每类在建议区间内」两个约束，
    用带惩罚项的评分函数做坐标下降 —— 简单、可复算、结果可解释。

    评分 = 收益分（达成目标的程度） - 区间惩罚 - 集中度惩罚 + 流动性分

    ★ 结果不保证一定 5% —— 如果全部类别按上限配也达不到，
      系统会直说「按当前资产类别和你的画像，5% 需要什么条件」，
      而不是硬凑一个比例。
    """
    total = float(total or 0.0)
    p = K.RISK_PROFILES.get(profile) or K.RISK_PROFILES["balanced"]
    cats = K.ASSET_ORDER

    def score(w: dict[str, float]) -> tuple[float, float]:
        """返回 (总分, 预期年化)。"""
        er = sum(w[c] / 100 * _exp_return(c) for c in cats)
        vol = math.sqrt(sum((w[c] / 100) ** 2 * (_volatility(c) ** 2) for c in cats))
        s = 0.0
        # ① 达成目标年化的程度（不足时重罚，超出时小幅奖励）
        if er >= target_return:
            s += 40 + min(20, (er - target_return) * 3)
        else:
            s -= (target_return - er) * 12
        # ② 区间惩罚（超出建议区间越远罚越重）
        for c in cats:
            meta = K.ASSET_CLASSES[c]
            lo, hi = float(meta["min_pct"]), float(meta["max_pct"])
            if w[c] < lo:
                s -= (lo - w[c]) * 1.2
            elif w[c] > hi:
                s -= (w[c] - hi) * 1.2
        # ③ 权益上限（风险画像）
        if w["股市"] > p["equity_cap"]:
            s -= (w["股市"] - p["equity_cap"]) * 2.0
        if w["黄金"] < p["gold_min"]:
            s -= (p["gold_min"] - w["黄金"]) * 1.0
        if w["债券"] < p["bond_min"]:
            s -= (p["bond_min"] - w["债券"]) * 1.0
        # ④ 流动性：现金不低于 5%
        if w["现金"] < 5.0:
            s -= (5.0 - w["现金"]) * 2.0
        # ⑤ 集中度惩罚：任何单类不超过 45%
        for c in cats:
            if w[c] > 45:
                s -= (w[c] - 45) * 1.5
        # ⑥ 轻微偏好：债券和现金是压舱石，不要低于合计 15%
        if w["债券"] + w["现金"] < 15:
            s -= (15 - w["债券"] - w["现金"]) * 1.0
        return s, er

    # 初始：等权，再按画像微调
    w = {c: 100.0 / len(cats) for c in cats}
    if profile == "conservative":
        w = {"现金": 15, "债券": 35, "基金": 20, "股市": 15, "黄金": 10, "外汇": 5}
    elif profile == "growth":
        w = {"现金": 8, "债券": 15, "基金": 25, "股市": 40, "黄金": 7, "外汇": 5}
    else:
        w = {"现金": 10, "债券": 25, "基金": 25, "股市": 30, "黄金": 7, "外汇": 3}

    best = score(w)
    step = 8.0
    for _ in range(400):
        improved = False
        for a in cats:
            for b in cats:
                if a == b:
                    continue
                cand = dict(w)
                cand[a] += step
                cand[b] -= step
                if cand[a] < 0 or cand[b] < 0:
                    continue
                sc = score(cand)
                if sc[0] > best[0] + 1e-9:
                    w, best, improved = cand, sc, True
        if not improved:
            step *= 0.6
            if step < 0.05:
                break

    # 归一化到 100
    tot = sum(w.values()) or 1.0
    w = {c: round(w[c] / tot * 100, 2) for c in cats}
    # 修正舍入误差
    diff = round(100.0 - sum(w.values()), 2)
    w["现金"] = round(w["现金"] + diff, 2)

    er, vol = best[1], math.sqrt(
        sum((w[c] / 100) ** 2 * (_volatility(c) ** 2) for c in cats))

    # 当前实际配置
    assets = store.list_assets()
    cur_amt: dict[str, float] = {c: 0.0 for c in cats}
    for a in assets:
        cat = str(a.get("category") or "现金")
        if cat in cur_amt:
            cur_amt[cat] += float(a["amount"]) * float(a.get("fx_rate") or 1.0)
    cur_total = sum(cur_amt.values()) or 1.0
    cur_pct = {c: round(cur_amt[c] / cur_total * 100, 2) for c in cats}

    # 再平衡建议
    rows = []
    for c in cats:
        meta = K.ASSET_CLASSES[c]
        tgt = w[c]
        cur = cur_pct[c]
        drift = round(cur - tgt, 2)
        tgt_amt = round(total * tgt / 100, 2)
        if drift > drift_tolerance:
            action = "减持"
        elif drift < -drift_tolerance:
            action = "增持"
        else:
            action = "保持"
        rows.append({
            "category": c,
            "label": meta["label"],
            "icon": meta["icon"],
            "color": meta["color"],
            "target_pct": tgt,
            "current_pct": cur,
            "current_amount": round(cur_amt[c], 2),
            "target_amount": tgt_amt,
            "drift": drift,
            "action": action,
            "gap_amount": round(tgt_amt - cur_amt[c], 2),
            "exp_return": meta["exp_return"],
            "volatility": meta["volatility"],
            "desc": meta["desc"],
            "reason": _reason_for(c, tgt, cur, drift, action, profile),
        })

    achievable = er >= target_return
    return {
        "total": total,
        "profile": profile,
        "profile_label": p["label"],
        "profile_desc": p["desc"],
        "target_return": target_return,
        "expected_return": round(er, 2),
        "expected_volatility": round(vol, 2),
        "achievable": achievable,
        "rows": rows,
        "current_total": round(cur_total, 2),
        "current_pct": cur_pct,
        "verdict": _verdict(er, target_return, achievable, profile),
    }


def _reason_for(cat: str, tgt: float, cur: float, drift: float,
                action: str, profile: str) -> str:
    meta = K.ASSET_CLASSES[cat]
    base = {
        "现金": f"流动性垫。按 {profile} 画像留 {tgt:.1f}%，急用钱当天可取。",
        "债券": f"压舱石。票息 {meta['exp_return']}%，波动只有 {meta['volatility']}%，"
                f"是收益的底。",
        "基金": f"长期主力。预期年化 {meta['exp_return']}%，宽基定投摊平成本。",
        "股市": f"收益引擎。预期年化 {meta['exp_return']}%，但波动 {meta['volatility']}%，"
                f"仓位按风险画像封顶。",
        "黄金": f"对冲仓。预期 {meta['exp_return']}%，经济走弱时最抗跌，占比不用多。",
        "外汇": f"货币分散。预期 {meta['exp_return']}%，作用是降低单一货币风险。",
    }.get(cat, "")
    if action == "增持":
        return f"{base} 当前 {cur:.1f}%，低于目标 {tgt:.1f}%，建议补 {abs(drift):.1f} 个百分点。"
    if action == "减持":
        return f"{base} 当前 {cur:.1f}%，高于目标 {tgt:.1f}%，建议减 {abs(drift):.1f} 个百分点。"
    return f"{base} 当前 {cur:.1f}%，与目标基本一致，不动。"


def _verdict(er: float, target: float, ok: bool, profile: str) -> str:
    if ok:
        return (f"按这套装配，预期年化 {er:.2f}%，"
                f"高于 {target:.1f}% 目标（{profile} 画像）。"
                f"注意：这是基于历史区间的预期，不是承诺。")
    return (f"⚠️ 在「{profile}」风险画像下，按各资产类别的建议上限配，"
            f"预期年化最多 {er:.2f}%，达不到 {target:.1f}%。"
            f"要么接受更低目标，要么把画像调到「进取型」并接受更大波动。")


def apply_allocation(month: str = "", profile: str = "balanced",
                     target_return: float = K.TARGET_ANNUAL_RETURN) -> dict[str, Any]:
    """把解出来的配置写进库。"""
    m = month or store.this_month()
    total = store.total_assets()
    sol = solve_allocation(total, profile, target_return)
    store.upsert_allocation(m, [{
        "category": r["category"],
        "target_pct": r["target_pct"],
        "current_pct": r["current_pct"],
        "target_amount": r["target_amount"],
        "current_amount": r["current_amount"],
        "drift": r["drift"],
        "action": r["action"],
        "reason": r["reason"],
    } for r in sol["rows"]])
    return {"ok": True, "solution": sol}


# ================================================================
# 3. 绩效引擎
# ================================================================


def compute_performance() -> dict[str, Any]:
    """从月度净值算累计收益和年化。"""
    perf = store.list_performance()
    if not perf:
        return {"months": [], "annualized": 0.0, "cumulative": 0.0,
                "target": K.TARGET_ANNUAL_RETURN, "on_track": False}

    # 重建净值曲线（用 total_value - invested 累计投入）
    base = 0.0
    curve: list[float] = []
    for p in perf:
        base += float(p.get("invested") or 0)
        curve.append(float(p.get("total_value") or 0))

    # 月收益率
    rets: list[float] = []
    prev_val = 0.0
    prev_inv = 0.0
    for p in perf:
        inv = prev_inv + float(p.get("invested") or 0)
        val = float(p.get("total_value") or 0)
        if prev_val > 0:
            rets.append((val - prev_val) / prev_val * 100)
        prev_val, prev_inv = val, inv

    n = len(curve)
    total_ret = 0.0
    if curve:
        total_ret = (curve[-1] / curve[0] - 1) * 100 if curve[0] else 0.0

    # 年化：几何平均
    annualized = 0.0
    if n >= 2 and curve[0] > 0 and curve[-1] > 0:
        years = (n - 1) / 12.0
        if years > 0:
            annualized = ((curve[-1] / curve[0]) ** (1 / years) - 1) * 100
    elif n == 1 and curve[0] > 0 and rets:
        annualized = rets[0] * 12

    # 基准：现金 1.8%
    benchmark = 1.8
    rows = []
    for i, p in enumerate(perf):
        rows.append({
            "month": p["month"],
            "total_value": float(p.get("total_value") or 0),
            "invested": float(p.get("invested") or 0),
            "pnl": float(p.get("pnl") or 0),
            "return_pct": float(p.get("return_pct") or 0),
            "annualized": round(annualized, 2),
        })

    return {
        "months": rows,
        "annualized": round(annualized, 2),
        "cumulative": round(total_ret, 2),
        "target": K.TARGET_ANNUAL_RETURN,
        "benchmark": benchmark,
        "on_track": annualized >= K.TARGET_ANNUAL_RETURN,
        "verdict": (f"年化 {annualized:.2f}%，已超过 {K.TARGET_ANNUAL_RETURN}% 目标。"
                    if annualized >= K.TARGET_ANNUAL_RETURN else
                    f"年化 {annualized:.2f}%，距 {K.TARGET_ANNUAL_RETURN}% 目标还差 "
                    f"{K.TARGET_ANNUAL_RETURN - annualized:.2f} 个百分点。"),
    }


def snapshot_month(month: str = "") -> dict[str, Any]:
    """给某个月拍一张净值快照（写进 performance 表）。"""
    m = month or store.this_month()
    total = store.total_assets()
    s = month_summary(m)
    sav = store.list_savings(m)
    invested = float(sav[0]["invested"]) if sav else 0.0
    prev = store.list_performance()
    prev_total = float(prev[-1]["total_value"]) if prev else 0.0
    prev_month = prev[-1]["month"] if prev else ""

    pnl = total - prev_total if prev_total else 0.0
    ret = (pnl / prev_total * 100) if prev_total else 0.0
    store.upsert_performance(m, {
        "total_value": total, "invested": invested, "pnl": pnl,
        "return_pct": round(ret, 3),
    })
    return {"month": m, "total_value": total, "invested": invested,
            "pnl": round(pnl, 2), "return_pct": round(ret, 3)}


# ================================================================
# 4. 沉淀 → 资产池
# ================================================================


def monthly_savings_plan(month: str = "") -> dict[str, Any]:
    """本月能沉淀多少，够买什么。"""
    m = month or store.this_month()
    s = month_summary(m)
    b = build_budget(m)
    net = s["net_saved"]
    total = store.total_assets()
    sol = solve_allocation(total)

    # 按目标配比，把沉淀的钱分到各资产类
    plan = []
    for r in sol["rows"]:
        gap = max(float(r["gap_amount"]), 0.0)
        share = net * float(r["target_pct"]) / 100
        plan.append({
            "category": r["category"],
            "icon": r["icon"],
            "label": r["label"],
            "share": round(share, 2),
            "gap": round(gap, 2),
            "action": r["action"],
            "reason": r["reason"],
        })

    store.upsert_savings(m, {
        "income": s["income"]["total"],
        "expense": s["expense"]["total"],
        "free_allocated": s["free_allocated"],
        "net_saved": net,
        "invested": net,
    })

    return {
        "month": m,
        "net_saved": round(net, 2),
        "saving_rate": round(s["saving_rate"], 2),
        "saving_target": b["saving_target"],
        "on_target": net >= b["saving_target"],
        "plan": plan,
        "total_assets": total,
        "note": ("沉淀 = 收入 - 支出。扣掉成员自由额度后的净额，"
                 "按目标配比分到六大类。"),
    }


# ================================================================
# 5. 健康度体检
# ================================================================


def health_check() -> dict[str, Any]:
    """给整个家庭财务状况打个分，并指出最该改的地方。"""
    s = month_summary()
    b = build_budget()
    total = s["total_assets"]
    sol = solve_allocation(total)
    perf = compute_performance()

    issues: list[dict[str, Any]] = []
    score = 100

    # ① 储蓄率
    if b["saving_target"] > 0:
        gap = s["net_saved"] - b["saving_target"]
        if gap < 0:
            issues.append({
                "level": "high", "icon": "📉",
                "title": f"本月储蓄率 {s['saving_rate']:.1f}%，低于目标 {b['saving_pct']:.0f}%",
                "detail": f"少沉淀 {abs(gap):,.0f} 元。优先砍「可选」类支出。",
                "fix": "把超支最大的分类压回预算，或把一笔奖金指定为「不消费」。",
            })
            score -= 25
        elif s["saving_rate"] > 35:
            issues.append({
                "level": "low", "icon": "📈",
                "title": f"储蓄率 {s['saving_rate']:.1f}%，很高",
                "detail": "结余较多，可以把超出部分提前投入资产配置。",
                "fix": "把多出来的钱按目标配比投进股市/基金，别全躺现金。",
            })

    # ② 超支分类
    over = b.get("over_categories") or []
    if over:
        worst = max(over, key=lambda x: float(x["over"]))
        issues.append({
            "level": "high" if float(worst["over"]) > 500 else "medium",
            "icon": "💸",
            "title": f"「{worst['category']}」超支 {float(worst['over']):,.0f} 元",
            "detail": f"预算 {float(worst['budget']):,.0f}，实际 {float(worst['actual']):,.0f}",
            "fix": worst["desc"],
        })
        score -= min(20, len(over) * 6)

    # ③ 安全垫（现金占比）
    cash_pct = float(sol["current_pct"].get("现金", 0))
    if cash_pct < 6:
        issues.append({
            "level": "medium", "icon": "🛟",
            "title": f"现金只占 {cash_pct:.1f}%，安全垫偏薄",
            "detail": "建议留 3-6 个月的家庭开支在活期/货基。",
            "fix": "把配置里现金调到 10% 左右，先补这块再谈收益。",
        })
        score -= 12
    elif cash_pct > 25:
        issues.append({
            "level": "low", "icon": "💤",
            "title": f"现金占 {cash_pct:.1f}%，偏保守",
            "detail": "现金跑不赢通胀，闲置成本不低。",
            "fix": "把超出的现金分批投进债券/基金，拉长期化收益。",
        })
        score -= 5

    # ④ 保险与教育
    cat_amt = s["expense"]["by_category"]
    ins = float(cat_amt.get("保险", {}).get("amount", 0))
    edu = float(cat_amt.get("教育", {}).get("amount", 0))
    if ins <= 0:
        issues.append({
            "level": "high", "icon": "🛡️",
            "title": "本月没有保险支出",
            "detail": "家庭财务的防火墙不能只靠现金。",
            "fix": "确认重疾/医疗/意外/定寿都齐了，年缴保费纳入预算。",
        })
        score -= 10

    # ⑤ 目标达成
    if not perf.get("on_track") and perf.get("months"):
        issues.append({
            "level": "medium", "icon": "🎯",
            "title": f"年化 {perf['annualized']:.2f}%，未达 {perf['target']}% 目标",
            "detail": perf.get("verdict", ""),
            "fix": "看配置页的再平衡建议，把偏离目标的部分调回来。",
        })
        score -= 8

    # ⑥ 负债提示
    fixed = sum(float(e["amount"]) for e in s["expense"]["items"] if e.get("is_fixed"))
    if s["income"]["total"] > 0:
        debt_ratio = fixed / s["income"]["total"] * 100
        if debt_ratio > 50:
            issues.append({
                "level": "medium", "icon": "🏦",
                "title": f"固定支出占收入 {debt_ratio:.0f}%，偏重",
                "detail": f"每月 {fixed:,.0f} 元是刚性的。",
                "fix": "压缩非刚性固定项，或提高收入端。",
            })
            score -= 10

    score = max(0, min(100, score))
    if score >= 85:
        grade = "优秀"
    elif score >= 70:
        grade = "良好"
    elif score >= 55:
        grade = "及格"
    else:
        grade = "需改善"

    return {
        "score": score,
        "grade": grade,
        "issues": issues,
        "summary": {
            "month": s["month"],
            "income": s["income"]["total"],
            "expense": s["expense"]["total"],
            "net_saved": s["net_saved"],
            "saving_rate": round(s["saving_rate"], 2),
            "total_assets": total,
            "annualized": perf.get("annualized", 0),
            "on_track": perf.get("on_track", False),
            "cash_pct": round(cash_pct, 2),
            "member_count": len(s["members"]),
            "free_allocated": s["free_allocated"],
        },
    }
