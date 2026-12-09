"""家庭理财系统 · 服务入口。

端口 8920。

**四块内容**
----------
1. **预算** —— 收入 → 成员自由额度 → 分类预算 → 超支体检
2. **资产** —— 六大类存量 + 与炒股策略模块联动
3. **配置** —— 反推目标配比（目标年化是约束）→ 再平衡建议
4. **沉淀** —— 每月结余怎么分

**信任边界**：AI 只给建议，不直接改数字。
"""
from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

from fastapi import Body, FastAPI, HTTPException, Query
from fastapi.responses import StreamingResponse
from fastapi.staticfiles import StaticFiles

from hub import ai_service
from hub.modules.finance import ai_helper, engine, knowledge as K, store
from hub.modules.finance import paths as fin_paths  # noqa: F401

APP_NAME = "家庭理财系统"
VERSION = "v1.0"

HERE = Path(__file__).resolve().parent
WEB_DIR = HERE / "web"

app = FastAPI(title=APP_NAME, version=VERSION)


@app.get("/health")
def health() -> dict[str, Any]:
    try:
        s = engine.month_summary()
        return {"status": "healthy", "app": APP_NAME, "version": VERSION,
                "stats": {"income": s["income"]["total"],
                          "expense": s["expense"]["total"],
                          "assets": store.total_assets(),
                          "members": len(s["members"])}}
    except Exception as e:       # noqa: BLE001
        return {"status": "degraded", "app": APP_NAME, "version": VERSION,
                "error": str(e)}


# ================================================================
# 元信息
# ================================================================
@app.get("/api/meta")
def api_meta() -> dict[str, Any]:
    return {
        "asset_classes": K.asset_summary(),
        "asset_order": K.ASSET_ORDER,
        "budget_categories": [
            {"category": c, **K.BUDGET_CATEGORIES[c]} for c in K.BUDGET_ORDER],
        "budget_order": K.BUDGET_ORDER,
        "budget_rules": [
            {"key": k, "name": v["name"], "desc": v["desc"],
             "buckets": v["buckets"], "saving_pct": v["saving_pct"]}
            for k, v in K.BUDGET_RULES.items()],
        "income_sources": K.INCOME_SOURCES,
        "risk_profiles": [
            {"key": k, **v} for k, v in K.RISK_PROFILES.items()],
        "target_return": K.TARGET_ANNUAL_RETURN,
    }


# ================================================================
# 家庭成员
# ================================================================
@app.get("/api/members")
def api_members() -> dict[str, Any]:
    return {"items": store.list_members(active_only=False)}


@app.post("/api/members")
def api_upsert_member(data: dict[str, Any] = Body(...)) -> dict[str, Any]:
    try:
        mid = store.upsert_member(data)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    return {"ok": True, "id": mid, "items": store.list_members(active_only=False)}


@app.delete("/api/members/{mid}")
def api_delete_member(mid: int) -> dict[str, Any]:
    store.delete_member(mid)
    return {"ok": True}


# ================================================================
# 收支
# ================================================================
@app.get("/api/income")
def api_income(month: str = "") -> dict[str, Any]:
    return {"items": store.list_income(month)}


@app.post("/api/income")
def api_add_income(data: dict[str, Any] = Body(...)) -> dict[str, Any]:
    iid = store.add_income(data)
    return {"ok": True, "id": iid}


@app.delete("/api/income/{iid}")
def api_del_income(iid: int) -> dict[str, Any]:
    store.delete_income(iid)
    return {"ok": True}


@app.get("/api/expense")
def api_expense(month: str = "", category: str = "") -> dict[str, Any]:
    return {"items": store.list_expense(month, category)}


@app.post("/api/expense")
def api_add_expense(data: dict[str, Any] = Body(...)) -> dict[str, Any]:
    eid = store.add_expense(data)
    return {"ok": True, "id": eid}


@app.delete("/api/expense/{eid}")
def api_del_expense(eid: int) -> dict[str, Any]:
    store.delete_expense(eid)
    return {"ok": True}


@app.get("/api/summary")
def api_summary(month: str = "") -> dict[str, Any]:
    return engine.month_summary(month)


# ================================================================
# 预算
# ================================================================
@app.get("/api/budget")
def api_budget(month: str = "", rule: str = "50/30/20") -> dict[str, Any]:
    return engine.build_budget(month, rule)


@app.post("/api/budget/apply")
def api_apply_budget(data: dict[str, Any] = Body(...)) -> dict[str, Any]:
    r = engine.apply_budget(str(data.get("month") or ""),
                             str(data.get("rule") or "50/30/20"))
    return {"ok": True, "count": r["count"], "budget": r["budget"]}


@app.get("/api/budget/stored")
def api_stored_budget(month: str = "") -> dict[str, Any]:
    return {"items": store.list_budget(month)}


# ================================================================
# 资产
# ================================================================
@app.get("/api/assets")
def api_assets() -> dict[str, Any]:
    items = store.list_assets()
    by_cat: dict[str, float] = {}
    for a in items:
        by_cat[str(a.get("category"))] = by_cat.get(str(a.get("category")), 0.0) \
            + float(a["amount"]) * float(a.get("fx_rate") or 1.0)
    total = sum(by_cat.values())
    pnl = sum((float(a["amount"]) * float(a.get("fx_rate") or 1.0)
               - float(a.get("cost_basis") or 0)) for a in items)
    return {"items": items, "by_category": by_cat, "total": total,
            "pnl": round(pnl, 2),
            "pnl_pct": round(pnl / sum(float(a.get("cost_basis") or 0)
                                      for a in items) * 100, 2)
            if sum(float(a.get("cost_basis") or 0) for a in items) > 0 else 0.0}


@app.post("/api/assets")
def api_upsert_asset(data: dict[str, Any] = Body(...)) -> dict[str, Any]:
    aid = store.upsert_asset(data)
    return {"ok": True, "id": aid}


@app.delete("/api/assets/{aid}")
def api_delete_asset(aid: int) -> dict[str, Any]:
    store.delete_asset(aid)
    return {"ok": True}


@app.post("/api/assets/import-trading")
def api_import_trading() -> dict[str, Any]:
    """把炒股策略模块的持仓同步成「股市」类资产。"""
    from hub import db
    try:
        rows = db.query("SELECT stock_code, quantity, avg_cost, current_price, "
                        "market_value, account_type, extra_info "
                        "FROM trading_trade_positions WHERE account_type='real'")
    except Exception as e:       # noqa: BLE001
        raise HTTPException(status_code=500, detail=f"读不到持仓：{e}")
    n = 0
    for r in rows:
        d = dict(r)
        try:
            extra = json.loads(d.get("extra_info") or "{}")
        except (ValueError, TypeError):
            extra = {}
        name = str(extra.get("stock_name") or d.get("stock_code"))
        mv = float(d.get("market_value") or 0)
        cost = float(d.get("quantity") or 0) * float(d.get("avg_cost") or 0)
        store.upsert_asset({
            "category": "股市", "name": f"{name} {d.get('stock_code')}",
            "amount": mv, "currency": "CNY", "fx_rate": 1.0,
            "cost_basis": cost, "daily_change": 0.0,
            "note": f"来自炒股策略 · {d.get('stock_code')}",
            "source": "trading",
        })
        n += 1
    return {"ok": True, "count": n}


# ================================================================
# 配置
# ================================================================
@app.get("/api/allocation")
def api_allocation(profile: str = "balanced",
                    target_return: float = Query(K.TARGET_ANNUAL_RETURN)) -> dict[str, Any]:
    return engine.solve_allocation(store.total_assets(), profile, target_return)


@app.post("/api/allocation/apply")
def api_apply_allocation(data: dict[str, Any] = Body(...)) -> dict[str, Any]:
    r = engine.apply_allocation(str(data.get("month") or ""),
                                str(data.get("profile") or "balanced"),
                                float(data.get("target_return")
                                      or K.TARGET_ANNUAL_RETURN))
    return {"ok": True, "solution": r["solution"]}


@app.get("/api/allocation/stored")
def api_stored_allocation(month: str = "") -> dict[str, Any]:
    return {"items": store.list_allocation(month)}


# ================================================================
# 沉淀 / 绩效 / 目标 / 体检
# ================================================================
@app.get("/api/savings")
def api_savings(month: str = "") -> dict[str, Any]:
    return engine.monthly_savings_plan(month)


@app.post("/api/snapshot")
def api_snapshot(data: dict[str, Any] = Body(...)) -> dict[str, Any]:
    return engine.snapshot_month(str(data.get("month") or ""))


@app.get("/api/performance")
def api_performance() -> dict[str, Any]:
    return engine.compute_performance()


@app.get("/api/goals")
def api_goals() -> dict[str, Any]:
    return {"items": store.list_goals()}


@app.post("/api/goals")
def api_upsert_goal(data: dict[str, Any] = Body(...)) -> dict[str, Any]:
    try:
        gid = store.upsert_goal(data)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    return {"ok": True, "id": gid, "items": store.list_goals()}


@app.delete("/api/goals/{gid}")
def api_del_goal(gid: int) -> dict[str, Any]:
    store.delete_goal(gid)
    return {"ok": True}


@app.get("/api/health-check")
def api_health_check() -> dict[str, Any]:
    return engine.health_check()


# ================================================================
# ★ 搜索
# ================================================================
@app.get("/api/search")
def api_search(q: str = Query("", max_length=200),
               limit: int = Query(40, ge=1, le=120)) -> dict[str, Any]:
    """★ 真实搜索：在家庭财务的全量数据上找东西。

    范围：资产条目（名称/类别/备注）、收入与支出流水（项目/分类/成员）、
    目标（名称/备注）、预算分类、保存的建议。

    不是从素材库的固定选项里挑 —— 是真的把账翻一遍。
    支持空格分隔多关键词（AND 关系），大小写不敏感。
    """
    query = (q or "").strip()
    if not query:
        return {"items": [], "query": query, "total": 0, "scopes": {}}

    keywords = [k for k in query.lower().split() if k]
    if not keywords:
        return {"items": [], "query": query, "total": 0, "scopes": {}}

    items: list[dict[str, Any]] = []

    def add(scope: str, icon: str, title: str, meta: str, extra: dict[str, Any] | None = None):
        hay = f"{title} {meta}".lower()
        if all(k in hay for k in keywords):
            items.append({
                "scope": scope, "icon": icon, "title": title,
                "meta": meta, "extra": extra or {},
            })

    # ---- 资产 ----
    for a in store.list_assets():
        amt = float(a.get("amount") or 0) * float(a.get("fx_rate") or 1.0)
        add("asset", {"现金": "💵", "债券": "📜", "基金": "🧺",
                      "股市": "📈", "黄金": "🥇", "外汇": "💱"}.get(str(a.get("category")), "•"),
            str(a.get("name") or ""),
            f"{a.get('category')} · {amt:,.0f} 元"
            + (f" · {a.get('note')}" if a.get("note") else ""),
            {"id": a.get("id"), "category": a.get("category"), "amount": amt})

    # ---- 收支流水 ----
    summary = engine.month_summary()
    for inc in (summary.get("income") or {}).get("items") or []:
        add("income", "⬆️", str(inc.get("item") or inc.get("source") or "收入"),
            f"{inc.get('month', '')} · {float(inc.get('amount') or 0):,.0f} 元"
            + (f" · {inc.get('note')}" if inc.get("note") else ""),
            {"id": inc.get("id"), "amount": inc.get("amount")})
    for exp in (summary.get("expense") or {}).get("items") or []:
        add("expense", "⬇️", str(exp.get("item") or exp.get("category") or "支出"),
            f"{exp.get('category')} · {float(exp.get('amount') or 0):,.0f} 元"
            + (f" · {exp.get('note')}" if exp.get("note") else ""),
            {"id": exp.get("id"), "amount": exp.get("amount"),
             "category": exp.get("category")})

    # ---- 目标 ----
    for g in (store.list_goals() or []):
        add("goal", "◎", str(g.get("name") or ""),
            f"目标 {float(g.get('target_amount') or 0):,.0f} 元"
            f" · 已存 {float(g.get('current_amount') or 0):,.0f} 元"
            + (f" · {g.get('note')}" if g.get("note") else ""),
            {"id": g.get("id"), "kind": g.get("kind")})

    # ---- 预算分类 ----
    budget = engine.build_budget(summary.get("month", ""), "50/30/20")
    for r in budget.get("rows") or []:
        add("budget", str(r.get("icon") or "•"), str(r.get("category") or ""),
            f"预算 {float(r.get('budget') or 0):,.0f} 元"
            f" · 实际 {float(r.get('actual') or 0):,.0f} 元 · {r.get('desc', '')}",
            {"category": r.get("category")})

    # ---- 已有建议 ----
    for ad in (store.list_advice(summary.get("month", ""), 50) or []):
        add("advice", "🧠", str(ad.get("title") or ""),
            str(ad.get("content") or "")[:90],
            {"id": ad.get("id")})

    scopes: dict[str, int] = {}
    for it in items:
        scopes[it["scope"]] = scopes.get(it["scope"], 0) + 1

    return {"items": items[:limit], "query": query,
            "total": len(items), "scopes": scopes}


# ================================================================
# AI
# ================================================================
@app.post("/api/ai/diagnose")
async def api_diagnose(data: dict[str, Any] = Body(...)) -> dict[str, Any]:
    month = str(data.get("month") or "")
    rule = str(data.get("rule") or "50/30/20")
    summary = engine.month_summary(month)
    budget = engine.build_budget(month, rule)
    health = engine.health_check()
    try:
        r = await ai_helper.diagnose(summary, budget, health)
    except ai_helper.FinanceAIError as e:
        raise HTTPException(status_code=502, detail=str(e))
    store.add_advice(summary["month"], "diagnose", "家庭财务诊断",
                     r["text"], {"score": health.get("score")},
                     r.get("provider", ""), r.get("model", ""))
    return r


@app.post("/api/ai/allocation")
async def api_allocation_advice(data: dict[str, Any] = Body(...)) -> dict[str, Any]:
    profile = str(data.get("profile") or "balanced")
    sol = engine.solve_allocation(store.total_assets(), profile)
    summary = engine.month_summary()
    try:
        r = await ai_helper.allocation_advice(sol, summary)
    except ai_helper.FinanceAIError as e:
        raise HTTPException(status_code=502, detail=str(e))
    store.add_advice(summary["month"], "allocation", "资产配置建议",
                     r["text"], sol.get("current_pct", {}),
                     r.get("provider", ""), r.get("model", ""))
    return r


@app.post("/api/ai/ask/stream")
async def api_ask_stream(data: dict[str, Any] = Body(...)):
    """★ 流式问答（SSE）。"""
    q = str(data.get("question") or "").strip()
    if not q:
        raise HTTPException(status_code=400, detail="问题不能为空")
    summary = engine.month_summary()
    budget = engine.build_budget()
    sol = engine.solve_allocation(store.total_assets())
    perf = engine.compute_performance()
    ctx = {
        "月份": summary["month"],
        "家庭成员": [{"姓名": m["name"], "关系": m.get("relation", ""),
                    "月可支配": m.get("monthly_free", 0)} for m in summary["members"]],
        "收入": summary["income"]["total"],
        "支出": summary["expense"]["total"],
        "本月沉淀": summary["net_saved"],
        "储蓄率%": round(summary["saving_rate"], 2),
        "总资产": summary["total_assets"],
        "预算明细": [{"分类": r["category"], "预算": r["budget"],
                    "实际": r["actual"], "超支": r["over"]}
                   for r in budget["rows"]],
        "当前配置%": sol["current_pct"],
        "目标配置%": {r["category"]: r["target_pct"] for r in sol["rows"]},
        "预期年化": sol["expected_return"],
        "目标年化": K.TARGET_ANNUAL_RETURN,
        "实际年化": perf.get("annualized", 0),
    }

    async def gen():
        try:
            async for piece in ai_helper.ask_stream(q, ctx):
                if piece:
                    yield ai_service.sse_line({"type": "delta", "text": piece})
            yield ai_service.sse_line({"type": "done"})
        except ai_helper.FinanceAIError as e:
            yield ai_service.sse_line({"type": "error", "message": str(e)})
        except Exception as e:      # noqa: BLE001
            yield ai_service.sse_line(
                {"type": "error", "message": f"{type(e).__name__}: {e}"})

    return StreamingResponse(gen(), media_type="text/event-stream",
                              headers=ai_service.sse_headers())


@app.post("/api/ai/ask")
async def api_ask(data: dict[str, Any] = Body(...)) -> dict[str, Any]:
    q = str(data.get("question") or "").strip()
    if not q:
        raise HTTPException(status_code=400, detail="问题不能为空")
    summary = engine.month_summary()
    budget = engine.build_budget()
    sol = engine.solve_allocation(store.total_assets())
    perf = engine.compute_performance()
    ctx = {
        "月份": summary["month"],
        "家庭成员": [{"姓名": m["name"], "关系": m.get("relation", ""),
                    "月可支配": m.get("monthly_free", 0)} for m in summary["members"]],
        "收入": summary["income"]["total"],
        "支出": summary["expense"]["total"],
        "本月沉淀": summary["net_saved"],
        "储蓄率%": round(summary["saving_rate"], 2),
        "总资产": summary["total_assets"],
        "预算明细": [{"分类": r["category"], "预算": r["budget"],
                    "实际": r["actual"], "超支": r["over"]}
                   for r in budget["rows"]],
        "当前配置%": sol["current_pct"],
        "目标配置%": {r["category"]: r["target_pct"] for r in sol["rows"]},
        "预期年化": sol["expected_return"],
        "目标年化": K.TARGET_ANNUAL_RETURN,
        "实际年化": perf.get("annualized", 0),
    }
    try:
        r = await ai_helper.ask(q, ctx)
    except ai_helper.FinanceAIError as e:
        raise HTTPException(status_code=502, detail=str(e))
    return r


@app.get("/api/advice")
def api_advice(month: str = "", limit: int = 20) -> dict[str, Any]:
    return {"items": store.list_advice(month, limit)}


@app.post("/api/advice/{aid}/accept")
def api_accept_advice(aid: int) -> dict[str, Any]:
    store.accept_advice(aid, True)
    return {"ok": True}


# ================================================================
# 静态
# ================================================================
if WEB_DIR.exists():
    app.mount("/", StaticFiles(directory=str(WEB_DIR), html=True), name="web")


def _resolve_port(default: int) -> int:
    """★ ★ 决定本模块用哪个端口（★ ★ 2026-12-08）★★ ★

    ★ ★ ★ 优先级：★ ★ ★
    ★ ★ ★ · argv 里的 ``--port N``（★ ★ ★ supervisor 传进来的）★★★ ★ ★
    ★ ★ ★ · ``AIHUB_PORT_OFFSET``（★ ★ ★ 桌面版整体偏移，★ ★ ★ 避免和开发版撞）★★★ ★ ★
    ★ ★ ★ · 模块默认端口 ★ ★ ★
    """
    import os
    import sys as _sys
    argv = list(_sys.argv)
    for i, a in enumerate(argv):
        if a == "--port" and i + 1 < len(argv):
            try:
                return int(argv[i + 1])
            except ValueError:
                break
        if a.startswith("--port="):
            try:
                return int(a.split("=", 1)[1])
            except ValueError:
                break
    try:
        off = int(os.environ.get("AIHUB_PORT_OFFSET", "0") or 0)
    except ValueError:
        off = 0
    if off:
        return default + off
    return default


def main() -> None:
    import uvicorn
    uvicorn.run(app, host="127.0.0.1", port=_resolve_port(8920),
                   log_level="warning")


if __name__ == "__main__":
    main()
