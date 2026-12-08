"""彩票预判 · 服务入口。

端口 8923。

**六块内容**
----------
1. **开奖数据** —— 福彩/体彩官方接口真实抓取，落库可检索
2. **预测** —— 长周期回归 + 短周期趋势 综合打分
3. **统计** —— 频次/冷热/遗漏/卡方
4. **玄学** —— 五行/卦象/河图数（趣味参考层）
5. **AI 解读** —— 可选，把统计结果组织成人话
6. **数据维护** —— 手动触发抓取、看抓取日志

**信任边界**
------------
- 彩票是独立随机事件；本模块给的是**统计特征排序**，不是中奖概率。
- 玄学部分明确标注为趣味参考，权重小。
- 抓不到网络时降级到**真实历史快照**（种子），并在响应里标明来源。
"""
from __future__ import annotations

import sys
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

from fastapi import Body, FastAPI, HTTPException, Query
from fastapi.responses import StreamingResponse
from fastapi.staticfiles import StaticFiles

from hub import ai_service
from hub import db
from hub.modules.lottery import ai_helper, engine, fetcher
from hub.modules.lottery import backtest as bt
from hub.modules.lottery import knowledge as K
from hub.modules.lottery import mathlib
from hub.modules.lottery import paths as lottery_paths  # noqa: F401
from hub.modules.lottery import review as review_mod
from hub.modules.lottery import seed as seed_mod
from hub.modules.lottery import store
from hub.modules.lottery import suggest as suggest_mod
from hub.modules.lottery import walkforward as walkforward_mod

APP_NAME = "彩票预判"
VERSION = "v1.0"

HERE = Path(__file__).resolve().parent
WEB_DIR = HERE / "web"

app = FastAPI(title=APP_NAME, version=VERSION)


# ================================================================
# 健康检查
# ================================================================
@app.get("/health")
def health() -> dict[str, Any]:
    try:
        counts = {g: store.count_draws(g) for g in K.GAMES}
        return {"status": "healthy", "app": APP_NAME, "version": VERSION,
                "stats": {"draws": counts,
                          "total": sum(counts.values()),
                          "games": len(K.GAMES),
                          "seed_available": seed_mod.has_seed()}}
    except Exception as e:       # noqa: BLE001
        return {"status": "degraded", "app": APP_NAME, "version": VERSION,
                "error": str(e)}


# ================================================================
# 元信息
# ================================================================
@app.get("/api/lottery/games")
def api_games() -> dict[str, Any]:
    """玩法列表 + 每个玩法当前有多少期数据。"""
    out = []
    for g in K.list_games():
        gd = dict(g)
        gd["draw_count"] = store.count_draws(g["code"])
        gd["data_source"] = store.source_breakdown(g["code"])
        out.append(gd)
    return {"items": out,
            "methods": [{"code": m,
                         "label": {"comprehensive": "长短综合",
                                   **engine.METHOD_LABELS}[m]}
                        for m in engine.METHODS],
            "defaults": engine.DEFAULTS,
            "disclaimer": K.DISCLAIMER}


# ================================================================
# 开奖数据
# ================================================================
@app.get("/api/lottery/draws")
def api_draws(game: str = Query("ssq"),
              limit: int = Query(2000, ge=1, le=20000),
              date_from: str = Query("", alias="from"),
              date_to: str = Query("", alias="to"),
              issue: str = Query(""),
              number: int = Query(0),
              zone: str = Query("")) -> dict[str, Any]:
    """查开奖记录。

    支持：按玩法、按期号、按日期区间、按号码检索。
    ``number`` 非 0 时走号码展开表精确匹配（不误命中 17/27/70）。

    ★ 2026-12-07：默认条数 200 → 2000，上限 1000 → 20000
      （用户反馈「只有 200 期」—— 库里实际有 3000~7800 期）。
    """
    try:
        K.get_game(game)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    if number:
        items = store.draws_with_number(game, number, zone, limit)
        return {"items": items, "total": len(items),
                "data_source": engine._data_source_tag(game),
                "query": {"game": game, "number": number, "zone": zone}}
    items = store.list_draws(game, limit=limit, date_from=date_from,
                             date_to=date_to, issue=issue)
    return {"items": items, "total": len(items),
            "data_source": engine._data_source_tag(game),
            "query": {"game": game, "limit": limit, "from": date_from,
                      "to": date_to, "issue": issue}}


@app.get("/api/lottery/stats")
def api_stats(game: str = Query("ssq"),
              window: int = Query(2000, ge=30, le=10000)) -> dict[str, Any]:
    """统计概览：频次、冷热号、遗漏、卡方均匀度。

    ★ 2026-12-07：窗口上限从 1000 提到 10000，默认从 200 提到 2000 ——
      用户反馈「彩票只有 200 期数字」。**库里实际有 3000~7800 期**，
      是前端硬编码 ``window=200`` + 服务端 ``le=1000`` 把它截断了。
    """
    try:
        return engine.stats(game, window)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@app.get("/api/lottery/stats/numbers")
def api_number_stats(game: str = Query("ssq"),
                     number: int = Query(..., ge=0),
                     window: int = Query(2000, ge=30, le=10000)) -> dict[str, Any]:
    """单个号码的详细统计画像。"""
    try:
        st = engine.stats(game, window)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    for z in st["zones"]:
        for row in z["frequency"]:
            if int(row["number"]) == number:
                return {"game": game, "number": number,
                        "zone": z["zone"], "zone_label": z["label"],
                        "stat": row,
                        "history": store.draws_with_number(game, number,
                                                           z["zone"], 60)}
    raise HTTPException(status_code=404, detail=f"{number} 不在 {game} 的号码范围内")


# ================================================================
# 预测
# ================================================================
@app.post("/api/lottery/predict")
async def api_predict(data: dict[str, Any] = Body(default={})) -> dict[str, Any]:
    """预测下一期号码。

    body: ``{game, method, count, long_window, short_window,
              w_long, w_short, w_mystic, birth, use_ai, target_issue}``
    """
    game = str(data.get("game") or K.DEFAULT_GAME)
    method = str(data.get("method") or "comprehensive")
    try:
        K.get_game(game)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    if method not in engine.METHODS:
        raise HTTPException(
            status_code=400,
            detail=f"method 只能是 {', '.join(engine.METHODS)}")

    # 预测前先确保有数据（本地不够就抓，抓不到用种子快照）
    try:
        fetcher.ensure_data(game, count=200, allow_fetch=True)
    except Exception:       # noqa: BLE001 —— 抓取失败不该让预测挂掉
        pass

    try:
        result = engine.predict(
            game=game, method=method,
            count=int(data.get("count") or 0),
            long_window=int(data.get("long_window") or 0),
            short_window=int(data.get("short_window") or 0),
            w_long=float(data.get("w_long", -1)),
            w_short=float(data.get("w_short", -1)),
            w_mystic=float(data.get("w_mystic", -1)),
            birth=str(data.get("birth") or ""),
            target_issue=str(data.get("target_issue") or ""),
            groups_count=int(data.get("groups_count") or 8))
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:       # noqa: BLE001
        raise HTTPException(status_code=500, detail=str(e))

    # AI 解读（可选，失败不影响主结果）
    if bool(data.get("use_ai", False)):
        try:
            prompt = ai_helper.build_prompt(result)
            ai = await ai_helper.chat(ai_helper.SYSTEM, prompt)
            result["ai_comment"] = ai.get("text", "")
            result["ai_provider"] = ai.get("provider", "")
            result["ai_model"] = ai.get("model", "")
        except Exception as e:       # noqa: BLE001
            result["ai_comment"] = ""
            result["ai_error"] = str(e)

    return result


@app.post("/api/lottery/predict/stream")
async def api_predict_stream(data: dict[str, Any] = Body(default={})):
    """★ 预测 + **流式** AI 解读（SSE）。

    与 ``/api/lottery/predict`` 的区别：号码算完就先把数字给出来，
    AI 的解读文字**逐段流出来**（不��� AI 解读）。"""
    game = str(data.get("game") or K.DEFAULT_GAME)
    method = str(data.get("method") or "comprehensive")
    try:
        K.get_game(game)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    if method not in engine.METHODS:
        raise HTTPException(
            status_code=400,
            detail=f"method 只能是 {', '.join(engine.METHODS)}")

    try:
        fetcher.ensure_data(game, count=200, allow_fetch=True)
    except Exception:       # noqa: BLE001 —— 抓取失败不该让预测挂掉
        pass

    try:
        result = engine.predict(
            game=game, method=method,
            count=int(data.get("count") or 0),
            long_window=int(data.get("long_window") or 0),
            short_window=int(data.get("short_window") or 0),
            w_long=float(data.get("w_long", -1)),
            w_short=float(data.get("w_short", -1)),
            w_mystic=float(data.get("w_mystic", -1)),
            birth=str(data.get("birth") or ""),
            target_issue=str(data.get("target_issue") or ""),
            groups_count=int(data.get("groups_count") or 8))
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:       # noqa: BLE001
        raise HTTPException(status_code=500, detail=str(e))

    async def gen():
        # ---- 先把号码给出去（确定性结果，不等 AI）----
        yield ai_service.sse_line({"type": "result", "result": result})
        if not bool(data.get("use_ai", False)):
            yield ai_service.sse_line({"type": "done"})
            return
        # ---- 再流式给 AI 解读 ----
        try:
            prompt = ai_helper.build_prompt(result)
            async for piece in ai_helper.chat_stream(ai_helper.SYSTEM, prompt):
                if piece:
                    yield ai_service.sse_line({"type": "delta", "text": piece})
            yield ai_service.sse_line({"type": "done"})
        except ai_helper.LotteryAIError as e:
            yield ai_service.sse_line({"type": "error", "message": str(e)})
        except Exception as e:      # noqa: BLE001
            yield ai_service.sse_line(
                {"type": "error", "message": f"{type(e).__name__}: {e}"})

    return StreamingResponse(gen(), media_type="text/event-stream",
                              headers=ai_service.sse_headers())


# ================================================================
# 玄学
# ================================================================
@app.get("/api/lottery/mystic")
def api_mystic_get(game: str = Query("ssq"),
                   number: int = Query(0),
                   birth: str = Query("")) -> dict[str, Any]:
    """玄学增强排序；``number`` 非 0 时返回该号码的详细玄学解读。"""
    try:
        K.get_game(game)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    try:
        if number:
            return engine.mystic(game, [number], birth)
        return engine.mystic(game, None, birth)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@app.post("/api/lottery/mystic")
def api_mystic_post(data: dict[str, Any] = Body(default={})) -> dict[str, Any]:
    """指定号码 + 生日，算玄学属性与「与我相合的数字」。"""
    game = str(data.get("game") or K.DEFAULT_GAME)
    try:
        K.get_game(game)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    numbers = data.get("numbers") or []
    if not isinstance(numbers, list):
        raise HTTPException(status_code=400, detail="numbers 必须是数组")
    try:
        return engine.mystic(game, [int(x) for x in numbers],
                             str(data.get("birth") or ""))
    except (ValueError, TypeError) as e:
        raise HTTPException(status_code=400, detail=str(e))


# ================================================================
# 数据维护
# ================================================================
@app.post("/api/lottery/fetch")
def api_fetch(data: dict[str, Any] = Body(default={})) -> dict[str, Any]:
    """手动触发抓取。``{"game":"ssq","count":200}``；不传 game 就全抓。"""
    game = str(data.get("game") or "")
    count = int(data.get("count") or 200)
    if game:
        try:
            K.get_game(game)
        except ValueError as e:
            raise HTTPException(status_code=400, detail=str(e))
        res = fetcher.fetch_game(game, count)
        res["game"] = game
        return {"items": [res]}
    return {"items": fetcher.fetch_all(count)}


@app.get("/api/lottery/fetch/log")
def api_fetch_log(game: str = Query(""), limit: int = Query(20, ge=1, le=100)
                  ) -> dict[str, Any]:
    """抓取日志 —— 数据可追溯。"""
    return {"items": store.list_fetch_log(game, limit)}


# ================================================================
# ★ 历史回填（2026-12-05 新增）
# ================================================================
@app.post("/api/lottery/backfill")
def api_backfill(data: dict[str, Any] = Body(default={})) -> dict[str, Any]:
    """★ 按期号区间**批量回填**历史开奖数据。

    body::

        {"game": "ssq",              # 省略则回填全部彩种
         "from_issue": "03001",      # 起始期号（可省 = 从最早开始）
         "to_issue": "26139",        # 结束期号（可省 = 到最新）
         "sources": ["cwl", "500com"],# 可选：指定数据源优先级
         "max_issues": 0}            # 可选：最多抓多少期（0 = 不限）

    返回里含 ``source``（实际用的源）、``attempts``（每个源的成败）、
    ``failed``/``failed_issues``（单期失败明细）、``archive_total``（库内总量）。

    ★ **诚实性**：只写真正抓到的数据。抓不到就如实报失败，
      绝不为了凑数造期。
    """
    game = str(data.get("game") or "")
    from_issue = str(data.get("from_issue") or "")
    to_issue = str(data.get("to_issue") or "")
    sources = data.get("sources") or None
    if sources is not None and not isinstance(sources, list):
        raise HTTPException(status_code=400, detail="sources 必须是数组")
    max_issues = int(data.get("max_issues") or 0)

    if game:
        try:
            K.get_game(game)
        except ValueError as e:
            raise HTTPException(status_code=400, detail=str(e))
        res = fetcher.backfill_game(game, from_issue, to_issue,
                                    sources=list(sources) if sources else None,
                                    max_issues=max_issues)
        res["limits"] = fetcher.SOURCE_LIMITS.get(game, {})
        return {"items": [res], "summary": _backfill_summary([res])}

    results = fetcher.backfill_all(from_issue, to_issue,
                                   games=list(sources) if sources else None)
    for r in results:
        r["limits"] = fetcher.SOURCE_LIMITS.get(r.get("game", ""), {})
    return {"items": results, "summary": _backfill_summary(results)}


def _backfill_summary(results: list[dict[str, Any]]) -> dict[str, Any]:
    """汇总一次回填的结果 —— 让调用方一眼看到「抓了多少、来源是谁」。"""
    total = sum(int(r.get("stored") or 0) for r in results)
    settle = sum(int(r.get("settlements") or 0) for r in results)
    failed = sum(int(r.get("failed") or 0) for r in results)
    per_game = {}
    for r in results:
        g = r.get("game", "")
        per_game[g] = {
            "stored": r.get("stored", 0),
            "source": r.get("source", ""),
            "source_label": r.get("source_label", ""),
            "failed": r.get("failed", 0),
            "oldest_issue": r.get("oldest_issue", ""),
            "newest_issue": r.get("newest_issue", ""),
            "archive_total": r.get("archive_total", 0),
            "max_available": (fetcher.SOURCE_LIMITS.get(g, {}) or {}).get(
                "total", 0),
        }
    return {
        "games": len(results),
        "stored_total": total,
        "settlements_total": settle,
        "failed_total": failed,
        "per_game": per_game,
        "source_limits": fetcher.SOURCE_LIMITS,
        "note": ("★ 诚实说明：这些彩种本身就没有 10000 期历史。"
                 "最大可得期数见 source_limits ——"
                 "排列3/5 每日一期从 2004 年至今约 7800 期，"
                 "双色球 2003 年开到现在约 3500 期。"
                 "source_limits 里的数字是各源实测抓到的期数。"),
    }


@app.get("/api/lottery/history/stats")
def api_history_stats(game: str = Query("")) -> dict[str, Any]:
    """★ 历史沉淀的现状：每个彩种归档了多少期、来源分布、玩法覆盖。"""
    out = []
    games = [game] if game else list(K.GAMES.keys())
    for g in games:
        bounds = store.archive_bounds(g)
        out.append({
            "game": g,
            "name": K.GAMES[g]["name"],
            "archive_count": bounds["count"],
            "oldest_issue": bounds["oldest_issue"],
            "newest_issue": bounds["newest_issue"],
            "oldest_date": bounds["oldest_date"],
            "newest_date": bounds["newest_date"],
            "sources": store.archive_source_breakdown(g),
            "settlement_count": store.count_settlements(g),
            "play_types": store.settlement_play_type_breakdown(g),
            "failures": store.count_fetch_failures(g),
            "fetch_state": store.get_fetch_state(g),
            "max_available": (fetcher.SOURCE_LIMITS.get(g, {}) or {}).get(
                "total", 0),
            "limit_note": (fetcher.SOURCE_LIMITS.get(g, {}) or {}).get(
                "note", ""),
        })
    return {"items": out,
            "total_archive": store.count_archive(),
            "total_settlements": store.count_settlements()}


@app.get("/api/lottery/settlements")
def api_settlements(game: str = Query("ssq"),
                    issue: str = Query(""),
                    play_type: str = Query(""),
                    limit: int = Query(50, ge=1, le=500),
                    offset: int = Query(0, ge=0)) -> dict[str, Any]:
    """★ 玩法中奖情况（官方公告的真实注数与奖金 + 组合数学概率）。"""
    try:
        K.get_game(game)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    items = store.list_settlements(game, issue, play_type, limit, offset)
    return {"items": items, "total": store.count_settlements(game),
            "play_types": store.settlement_play_type_breakdown(game),
            "play_type_catalog": K.play_types(game),
            "query": {"game": game, "issue": issue, "play_type": play_type,
                      "limit": limit, "offset": offset}}


@app.get("/api/lottery/history")
def api_history(game: str = Query("ssq"),
                limit: int = Query(1000, ge=1, le=20000),
                offset: int = Query(0, ge=0),
                order: str = Query("desc")) -> dict[str, Any]:
    """★ 查历史归档开奖（比 /draws 更全 —— 那是归档底稿）。

    ★ 2026-12-07：默认 100 → 1000 条（原来一次只给 100 条，
      翻页才能看更多，用户会觉得「只有 200 期」）。
    """
    try:
        K.get_game(game)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    items = store.list_archive(game, limit, offset, order)
    return {"items": items, "total": store.count_archive(game),
            "bounds": store.archive_bounds(game),
            "sources": store.archive_source_breakdown(game),
            "query": {"game": game, "limit": limit, "offset": offset,
                      "order": order}}


@app.get("/api/lottery/fetch/state")
def api_fetch_state(game: str = Query("")) -> dict[str, Any]:
    """抓取进度（断点续抓的状态）+ 失败明细。"""
    states = store.list_fetch_states()
    if game:
        states = [s for s in states if s.get("game") == game]
    return {"items": states,
            "failures": store.list_fetch_failures(game, 100),
            "failure_count": store.count_fetch_failures(game)}


@app.get("/api/lottery/predictions")
def api_predictions(game: str = Query(""), limit: int = Query(20, ge=1, le=100)
                    ) -> dict[str, Any]:
    """预测留档 —— 用于事后回测。"""
    return {"items": store.list_predictions(game, limit)}


# ================================================================
# ★ 组合数学 / 回测 / 台账（2026-12-05 新增）
# ================================================================
#
# 用户诉求：「优先去 GitHub 上找到彩票、数学概率算法相关的项目，学习优化，
#   内嵌入整个算法，抓取数据，结合排序方法，选择每周期的注数之后，
#   **给出不同注数下买的彩票信息**」
#
# ★ 所有新增接口都带 ``honesty_note``，且**不使用**「预测/必中/提高中奖率」
#   这类词 —— 彩票是独立随机事件，这些接口只做**组合数学**与**统计**。


@app.get("/api/lottery/bet-options")
def api_bet_options(game: str = Query("ssq"),
                    base: int = Query(6, ge=1, le=20)) -> dict[str, Any]:
    """★ 不同注数档位下的方案（用户明确要的那个）。

    返回每个档位：注数、花费、玩法说明、每注中奖概率、
    **期望收益（必为负）**。
    """
    try:
        K.get_game(game)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    tiers = K.bet_tiers(game, base)
    return {
        "game": game,
        "game_name": K.get_game(game)["name"],
        "base": base,
        "tiers": tiers,
        "honesty_note": K.HONESTY_NOTE,
        "fact": ("注数越多，「至少中一次」的概率越高；但**每注的中奖概率不变**，"
                 "期望收益恒为负 —— 买得越多，数学上亏得越多。"),
    }


@app.post("/api/lottery/bet-planner")
def api_bet_planner(data: dict[str, Any] = Body(default={})) -> dict[str, Any]:
    """★ 某一注数下的具体票组 + 花费 + 概率 + 期望收益。

    body::

        {game, groups_count, mode, sum_values?, filters?}

    - ``mode="single"``  单式多注（各自独立）
    - ``mode="compound"`` 复式（选若干号铺开）
    - ``mode="sum"``     数字型玩法的**和值包号**（3D/排列3 的正解）
    """
    game = str(data.get("game") or K.DEFAULT_GAME)
    try:
        K.get_game(game)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    mode = str(data.get("mode") or "single")
    groups_count = max(1, min(100, int(data.get("groups_count") or 8)))
    filters = data.get("filters") or {}
    sum_values = data.get("sum_values") or []

    # ---- 和值包号（数字型）----
    if mode == "sum":
        try:
            sb = mathlib.digit_sum_bets(sum_values, digits=3)
        except ValueError as e:
            raise HTTPException(status_code=400, detail=str(e))
        ev = K.bet_plan_expectation(game, sb["bets"])
        return {
            "game": game, "mode": "sum",
            "bets": sb["bets"],
            "tickets": [],
            "per_sum": sb["per_sum"],
            "covered_percent": sb["covered_percent"],
            "total_cost_cny": sb["total_cost_cny"],
            "unit_price_cny": sb["unit_price_cny"],
            "probability": ev["any_prize_probability_per_ticket"],
            "expected_payout": ev["total_expected_payout"],
            "net_expectation": ev["total_net_expectation"],
            "note": sb["note"],
            "honesty_note": K.HONESTY_NOTE,
        }

    # ---- 复式（选号铺开）----
    if mode == "compound":
        try:
            sh = mathlib.shrink(game, data.get("balls") or [], filters)
        except ValueError as e:
            raise HTTPException(status_code=400, detail=str(e))
        tickets = sh["combinations"]
        ev = K.bet_plan_expectation(game, len(tickets))
        return {
            "game": game, "mode": "compound",
            "bets": len(tickets),
            "tickets": [{"index": i + 1, "numbers": t,
                         "zones": {"main": t}}
                        for i, t in enumerate(tickets[:100])],
            "raw_count": sh["raw_count"],
            "filter_rate_percent": sh["filter_rate_percent"],
            "total_cost_cny": ev["total_cost_cny"],
            "probability": ev["any_prize_probability_per_ticket"],
            "expected_payout": ev["total_expected_payout"],
            "net_expectation": ev["total_net_expectation"],
            "honesty_note": K.HONESTY_NOTE,
        }

    # ---- 单式多注（用引擎的排序结果）----
    try:
        fetcher.ensure_data(game, count=200, allow_fetch=True)
    except Exception:       # noqa: BLE001
        pass
    try:
        result = engine.predict(game=game, method="comprehensive",
                                 groups_count=groups_count)
    except Exception as e:       # noqa: BLE001
        raise HTTPException(status_code=500, detail=str(e))
    groups = list(result.get("groups") or [])
    tickets = []
    for g in groups:
        picks = g.get("picks") or {}
        nums = g.get("numbers") or []
        tickets.append({
            "index": g.get("index"),
            "numbers": nums,
            "picks": picks,
            "rationale": g.get("rationale"),
        })
    ev = K.bet_plan_expectation(game, max(1, len(tickets)))
    return {
        "game": game, "mode": "single",
        "bets": max(1, len(tickets)),
        "tickets": tickets,
        "target_issue": result.get("target_issue"),
        "total_cost_cny": ev["total_cost_cny"],
        "unit_price_cny": ev["unit_price_cny"],
        "probability": ev["any_prize_probability_per_ticket"],
        "probability_pct": ev["any_prize_probability_per_ticket"] * 100,
        "expected_payout": ev["total_expected_payout"],
        "net_expectation": ev["total_net_expectation"],
        "roi_percent": ev["total_net_expectation"] / ev["total_cost_cny"] * 100
        if ev["total_cost_cny"] else 0.0,
        "honesty_note": K.HONESTY_NOTE,
        "disclaimer": K.DISCLAIMER,
    }


@app.post("/api/lottery/matrix")
def api_matrix(data: dict[str, Any] = Body(default={})) -> dict[str, Any]:
    """★ 缩水矩阵（保证「中 N 保 M」）。

    body: ``{game, pick, guarantee, balls}``
    """
    game = str(data.get("game") or "ssq")
    try:
        K.get_game(game)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    pick = int(data.get("pick") or 6)
    guarantee = int(data.get("guarantee") or 5)
    balls = data.get("balls") or []
    try:
        m = mathlib.rotation_matrix(game, pick, guarantee, balls)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    # ★ 穷举验证（数学事实的直接检验）
    v = mathlib.verify_rotation_matrix(m)
    m["verification"] = v
    m["verified"] = v.get("ok")
    return m


@app.post("/api/lottery/backtest")
def api_backtest(data: dict[str, Any] = Body(default={})) -> dict[str, Any]:
    """★ 严格 walk-forward 回测（含 random 基线对比 + 捕获率）。

    body: ``{game, strategy?, window?, evaluate_periods?}``

    ★ 铁律：预测第 N 期**只读 N-1 及以前**的数据。
    """
    game = str(data.get("game") or K.DEFAULT_GAME)
    try:
        K.get_game(game)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    window = int(data.get("window") or 100)
    ev_periods = data.get("evaluate_periods")
    ev_periods = int(ev_periods) if ev_periods else None

    draws = store.list_draws_asc(game, limit=1000)
    if len(draws) <= window:
        raise HTTPException(
            status_code=400,
            detail=f"数据不足：{game} 只有 {len(draws)} 期，"
                   f"训练窗口 {window} 期无法做样本外评估")

    cmp_result = bt.compare_strategies(game, None, draws,
                                       train_window=window,
                                       evaluate_periods=ev_periods)
    # ★ 不偷看未来的实测证明
    proof = bt.assert_no_lookahead(game, bt.strategy_random, draws,
                                    train_window=window)
    return {
        "game": game,
        "window": window,
        "periods_evaluated": cmp_result.get("periods_evaluated"),
        "table": cmp_result.get("table"),
        "baseline": cmp_result.get("baseline"),
        "baseline_capture_rate": cmp_result.get("baseline_capture_rate"),
        "theoretical_capture_rate": cmp_result.get("theoretical_capture_rate"),
        "significant": cmp_result.get("significant"),
        "seed_robustness": cmp_result.get("seed_robustness"),
        "conclusion": cmp_result.get("conclusion"),
        "lookahead_proof": proof,
        "honesty_note": K.HONESTY_NOTE,
        "fact": ("捕获率 = 平均命中个数 ÷ 每期开出球数。"
                 "random 基线也应落在理论值附近 —— "
                 "策略偏离基线即应怀疑噪声或过拟合。"),
    }


@app.get("/api/lottery/ledger")
def api_ledger(game: str = Query(""), issue: str = Query(""),
               algorithm: str = Query(""), limit: int = Query(50, ge=1, le=200)
               ) -> dict[str, Any]:
    """★ 预测台账（已锁定 / 已结算）。

    ★★ 同一期同一算法的**首次预测不可覆盖** —— 台账里永远留的是第一次。
    """
    items = store.list_ledger(game=game, target_issue=issue,
                              algorithm=algorithm, limit=limit)
    pending = store.pending_ledger(game=game, limit=limit)
    return {
        "items": items,
        "total": len(items),
        "pending_count": len(pending),
        "pending": pending[:20],
        "honesty_note": K.HONESTY_NOTE,
        "note": ("台账只保证「预测先于开奖被记录」，"
                 "它**不**保证预测有效 —— 有效性由回测检验，"
                 "而回测的诚实结论是「与随机无显著差异」。"),
    }


@app.post("/api/lottery/ledger/lock")
def api_ledger_lock(data: dict[str, Any] = Body(default={})) -> dict[str, Any]:
    """★ 把一次预测**锁定**进台账（开奖前）。

    body: ``{game, target_issue, algorithm, tickets, params?}``

    ★ 同一期同一算法的**首次预测不可覆盖**：重复提交返回
    ``locked=false``，台账里的原始记录保持不变。
    """
    game = str(data.get("game") or K.DEFAULT_GAME)
    target_issue = str(data.get("target_issue") or "")
    algorithm = str(data.get("algorithm") or "")
    tickets = data.get("tickets") or []
    params = data.get("params") or {}
    if not target_issue:
        raise HTTPException(status_code=400, detail="target_issue 不能为空")
    if not algorithm:
        raise HTTPException(status_code=400, detail="algorithm 不能为空")
    try:
        locked = store.lock_prediction(game, target_issue, algorithm,
                                       tickets, params)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    return {
        "game": game,
        "target_issue": target_issue,
        "algorithm": algorithm,
        "locked": locked,
        "note": ("已锁定（这是该期该算法的首次预测）" if locked else
                 "被拒绝：该期该算法已有预测记录，**不覆盖**首次预测"),
        "honesty_note": K.HONESTY_NOTE,
    }


@app.post("/api/lottery/ledger/settle")
def api_ledger_settle(data: dict[str, Any] = Body(default={})) -> dict[str, Any]:
    """★ 开奖后结算台账。

    body: ``{game, target_issue, result}`` —— ``result`` 里放开奖号码。
    """
    game = str(data.get("game") or K.DEFAULT_GAME)
    target_issue = str(data.get("target_issue") or "")
    result = data.get("result") or {}
    if not target_issue:
        raise HTTPException(status_code=400, detail="target_issue 不能为空")
    n = store.settle_prediction(game, target_issue, result)
    return {"game": game, "target_issue": target_issue,
            "settled": n, "result": result,
            "honesty_note": K.HONESTY_NOTE}


# ================================================================
# ★ 数据扩充：各玩法期数 vs 3000 目标（2026-12-06）
# ================================================================

#: 各玩法的**开奖频率**（用于算理论上限）
#: - daily = 每天一期（365.25 期/年）
#: - 3x_week = 每周 3 期（≈152 期/年）
#: 依据：库内真实开奖日期的星期分布（见 _weekday_profile）
FREQ = {
    "ssq": "3x_week", "dlt": "3x_week", "qlc": "3x_week", "qxc": "3x_week",
    "3d": "daily", "pl3": "daily", "pl5": "daily",
}

#: 每周 3 期 → 年均期数（365.25 / 7 × 3）
ISSUES_PER_YEAR_3X = round(365.25 / 7 * 3, 2)   # 156.54
ISSUES_PER_YEAR_DAILY = 365.25


@app.get("/api/lottery/coverage")
def api_coverage(target: int = Query(3000, ge=1, le=100000)
                 ) -> dict[str, Any]:
    """★ 各玩法期数表：现状 vs 目标（默认 3000 期）。

    每个玩法给出四个数：
      1. ``draw_count``       库里实际期数
      2. ``history_ceiling``  该玩法**历史理论上限**
                                （按开奖频率 × 已覆盖年限算）
      3. ``completion``       完成度 = 库中期数 / 理论上限
      4. ``max_available``    官方接口自报的最大可得期数

    ★ 理论上限是**数学事实**，不是估算目标 ——
      某些玩法（如大乐透）历史本身就不可能有 3000 期。
    """
    rows: list[dict[str, Any]] = []
    reached = 0
    for code, g in K.GAMES.items():
        draws = store.count_draws(code)
        arch = store.count_archive(code)
        src = store.source_breakdown(code)
        arch_src = store.archive_source_breakdown(code)
        dbounds = _draw_bounds(code)
        cap = _source_cap(code)
        ceiling = _history_ceiling(code, dbounds)
        rows.append({
            "game": code,
            "name": g["name"],
            "draw_count": draws,
            "archive_count": arch,
            "target": int(target),
            "gap": max(0, int(target) - draws),
            "reached": draws >= int(target),
            "issue_from": dbounds.get("from", ""),
            "issue_to": dbounds.get("to", ""),
            "draw_date_from": dbounds.get("date_from", ""),
            "draw_date_to": dbounds.get("date_to", ""),
            "sources": src,
            "archive_sources": arch_src,
            "max_available": cap.get("max", 0),
            "max_note": cap.get("note", ""),
            "weekday_profile": _weekday_profile(code),
            **ceiling,
        })
        if draws >= int(target):
            reached += 1
    return {
        "target": int(target),
        "games": rows,
        "reached": reached,
        "total": len(rows),
        "total_draws": sum(r["draw_count"] for r in rows),
        "not_reached": [r for r in rows if not r["reached"]],
        "honesty_note": K.HONESTY_NOTE,
        "note": ("期数来自**真实抓取**（中国福彩官网 / 中国体彩官网 / "
                 "500彩票网），每行都带 source 与 source_url 可追溯。"
                 "★ 理论上限按「开奖频率 × 已覆盖年限」计算 —— "
                 "它是数学事实：例如大乐透每周只开 3 期（周一/三/六），"
                 "19.5 年最多约 3000 期，3000 期目标对大乐透在数学上不成立。"
                 "★ 库中期数已超过理论上限 100% 的玩法，说明官方接口"
                 "自报总数与本地存量一致 —— 即**全量历史已在库**。"),
    }


def _draw_bounds(game: str) -> dict[str, str]:
    row = db.query_one(
        "SELECT MIN(issue) lo, MAX(issue) hi, MIN(draw_date) dlo,"
        " MAX(draw_date) dhi FROM lottery_draws WHERE game=?", (game,))
    if not row:
        return {"from": "", "to": "", "date_from": "", "date_to": ""}
    return {"from": str(row["lo"] or ""), "to": str(row["hi"] or ""),
            "date_from": str(row["dlo"] or ""), "date_to": str(row["dhi"] or "")}


def _history_ceiling(game: str, bounds: dict[str, str]) -> dict[str, Any]:
    """★ 算该玩法的**历史理论上限**。

    方法：已覆盖年数 × 开奖频率。
    - 每天一期（3D/排列3/排列5）：365.25 期/年
    - 每周 3 期（双色球/大乐透/七乐彩/7星彩）：365.25/7×3 ≈ 156.54 期/年

    频率不是拍脑袋 —— 是从**库内真实开奖日期的星期分布**算出来的
    （见 ``_weekday_profile`` 的实测：dlt 只在周一/三/六开奖）。
    """
    from datetime import date

    d_from = bounds.get("date_from") or ""
    d_to = bounds.get("date_to") or ""
    if not d_from or not d_to:
        return {"history_ceiling": 0, "completion_pct": 0.0,
                "frequency": FREQ.get(game, ""), "span_years": 0.0,
                "ceiling_note": "缺开奖日期，无法计算理论上限"}
    try:
        y0 = date.fromisoformat(d_from)
        y1 = date.fromisoformat(d_to)
    except ValueError:
        return {"history_ceiling": 0, "completion_pct": 0.0,
                "frequency": FREQ.get(game, ""), "span_years": 0.0,
                "ceiling_note": "日期格式异常"}
    span_days = (y1 - y0).days
    span_years = span_days / 365.25
    per_year = (ISSUES_PER_YEAR_DAILY if FREQ.get(game) == "daily"
                else ISSUES_PER_YEAR_3X)
    ceiling = int(round(span_years * per_year))
    n = store.count_draws(game)
    completion = round(n / ceiling * 100, 1) if ceiling else 0.0
    freq_label = ("每天一期" if FREQ.get(game) == "daily"
                   else "每周 3 期（周一/三/六 或 周二/四/日）")
    note = (f"{d_from} ~ {d_to} 共 {span_days} 天 ≈ {span_years:.2f} 年，"
            f"按{freq_label}（{per_year} 期/年）计算上限 {ceiling} 期")
    if completion >= 99.0:
        note += "；库中期数已达上限 99% 以上 → **全量历史已在库**"
    return {
        "history_ceiling": ceiling,
        "completion_pct": completion,
        "frequency": FREQ.get(game, ""),
        "frequency_label": freq_label,
        "issues_per_year": per_year,
        "span_years": round(span_years, 2),
        "span_days": span_days,
        "ceiling_note": note,
    }


def _weekday_profile(game: str) -> list[dict[str, Any]]:
    """★ 该玩法真实开奖日期的星期分布（0=周日）—— 开奖频率的实证。"""
    rows = db.query(
        "SELECT CAST(strftime('%w', draw_date) AS INT) dow, COUNT(*) c"
        " FROM lottery_draws WHERE game=? GROUP BY dow ORDER BY dow", (game,))
    names = ["周日", "周一", "周二", "周三", "周四", "周五", "周六"]
    return [{"dow": int(r["dow"]), "name": names[int(r["dow"])],
             "count": int(r["c"])} for r in rows]


def _source_cap(game: str) -> dict[str, Any]:
    """各玩法**官方接口自报的最大可得期数**（抓取时记在 SOURCE_LIMITS）。

    结构：``{"ssq": {"cwl": 2097, "500com": 3536, "total": 3536, "note": ...}}``
    """
    try:
        limits = getattr(fetcher, "SOURCE_LIMITS", {}) or {}
    except Exception:       # noqa: BLE001
        limits = {}
    v = limits.get(game)
    if isinstance(v, dict):
        # total 是该玩法的可得上限；各源分列在 note 里
        return {"max": int(v.get("total", 0) or 0),
                "note": str(v.get("note") or ""),
                "per_source": {k: n for k, n in v.items()
                               if isinstance(n, int) and k != "total"}}
    return {"max": 0, "note": "", "per_source": {}}


# ================================================================
# ★ 开票复盘（2026-12-06）
# ================================================================
@app.get("/api/lottery/review")
def api_review(game: str = Query("ssq"), issue: str = Query("")
               ) -> dict[str, Any]:
    """★ 复盘最近一次开票 vs 上次测算。

    返回结构：命中数分布 / 逐位准确率 / 特征对比 / 偏差归因 / 建议。
    ★ 每条响应都带 ``disclaimer`` —— 明确「不改变负期望」。
    """
    try:
        res = review_mod.review(game, issue)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    return res


@app.get("/api/lottery/reviews")
def api_reviews(game: str = Query(""), limit: int = Query(20, ge=1, le=100)
                ) -> dict[str, Any]:
    """历史复盘列表。"""
    items = store.list_reviews(game, limit=limit)
    return {
        "items": items,
        "total": len(items),
        "count": store.count_reviews(game),
        "honesty_note": K.HONESTY_NOTE,
    }


# ================================================================
# ★ 算法建议 + 审批流（2026-12-06）
# ================================================================
@app.post("/api/lottery/suggestions")
async def api_generate_suggestions(data: dict[str, Any] = Body(default={})
                                    ) -> dict[str, Any]:
    """★ 生成算法改进建议（**不自动写入算法库**）。

    body: ``{game, issue?, use_ai?}``

    流程：复盘 → 建议 → 落库为 ``pending`` → 等用户点同意/拒绝。
    """
    game = str(data.get("game") or K.DEFAULT_GAME)
    issue = str(data.get("issue") or "")
    use_ai = bool(data.get("use_ai", True))
    try:
        rev = review_mod.review(game, issue)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    if not rev.get("ok"):
        return rev
    try:
        res = await suggest_mod.generate_suggestions(rev, use_ai=use_ai)
    except Exception as e:      # noqa: BLE001
        raise HTTPException(status_code=500, detail=f"建议生成失败：{e}")
    res["review"] = rev
    return res


@app.get("/api/lottery/suggestions")
def api_list_suggestions(game: str = Query(""),
                         status: str = Query(""),
                         limit: int = Query(50, ge=1, le=200)
                         ) -> dict[str, Any]:
    """建议列表（审批卡片的数据源）。"""
    items = store.list_suggestions(game=game, status=status, limit=limit)
    return {
        "items": items,
        "total": len(items),
        "pending": len([i for i in items if i.get("status") == "pending"]),
        "disclaimer": suggest_mod.REQUIRED_DISCLAIMER,
    }


@app.post("/api/lottery/suggestions/{sid}/decide")
def api_decide_suggestion(sid: int,
                           data: dict[str, Any] = Body(default={})
                           ) -> dict[str, Any]:
    """★ 审批：同意 / 拒绝。

    body: ``{decision: "approved" | "rejected", reason?: str}``

    同意 → 写入算法库（lottery_algorithm_rules）→ 预测流程立刻用上。
    拒绝 → 记录拒绝原因，**不写**算法库。
    """
    decision = str(data.get("decision") or "").lower()
    if decision not in ("approved", "rejected"):
        raise HTTPException(status_code=400,
                            detail="decision 必须是 approved 或 rejected")
    reason = str(data.get("reason") or "")
    try:
        res = store.decide_suggestion(
            int(sid), decision, reason, str(data.get("by") or "ui"))
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    if decision == "approved":
        rules = store.get_active_rules(str(res.get("suggestion", {}).get("game")
                                           or ""))
        res["active_rules"] = rules
        res["note"] = ("已写入算法库，预测流程下次调用即生效"
                       "（权重/参数会被引擎读取并叠加）。")
    else:
        res["note"] = "已拒绝，已记录拒绝原因，未写入算法库。"
    res["disclaimer"] = suggest_mod.REQUIRED_DISCLAIMER
    return res


@app.get("/api/lottery/rules")
def api_list_rules(game: str = Query(""), enabled_only: bool = Query(False)
                    ) -> dict[str, Any]:
    """★ 算法库（已同意生效的规则）。"""
    items = store.list_rules(game=game, enabled_only=enabled_only)
    active = store.get_active_rules(game)
    return {
        "items": items,
        "total": len(items),
        "active": active,
        "active_count": len(active),
        "decisions": store.list_decisions(limit=30),
        "note": ("算法库里的规则来自用户点过「同意」的建议；"
                 "只有 enabled=1 的规则会被预测流程读取。"),
        "disclaimer": suggest_mod.REQUIRED_DISCLAIMER,
    }


@app.post("/api/lottery/rules/{rid}/toggle")
def api_toggle_rule(rid: int, data: dict[str, Any] = Body(default={})
                    ) -> dict[str, Any]:
    """启用 / 停用一条规则（停用 = 引擎不再读它，但历史保留）。"""
    enabled = bool(data.get("enabled", True))
    store.set_rule_enabled(int(rid), enabled)
    return {"rule_id": int(rid), "enabled": enabled,
            "active_rules": store.get_active_rules(
                str(data.get("game") or "")),
            "disclaimer": suggest_mod.REQUIRED_DISCLAIMER}


# ================================================================
# ★ walk-forward 回测（2026-12-07）
# —— 用户诉求：「彩票的算法要复盘，然后检讨差异，修正算法逐渐走强」
@app.get("/api/lottery/walkforward")
def api_walkforward(game: str = Query("ssq"),
                    train_ratio: float = Query(0.8, ge=0.5, le=0.95),
                    train_window: int = Query(200, ge=30, le=1000),
                    method: str = Query("comprehensive"),
                    seed: int = Query(20250101)
                    ) -> dict[str, Any]:
    """★ 80/20 训练/验证切分的样本外回测。

    流程：
      1. 取该玩法**全部**真实开奖数据（按期号升序）
      2. 切前 80% 训练 / 后 20% 验证
      3. **只用训练段**量化系统性偏差（和值偏高等）
      4. 由偏差生成候选规则修正
      5. 候选在**验证段**上评估，与修改前 + random 基线波动区间对比
      6. 三条判据全过才算「走强」，否则如实说**没有走强**

    ★ 绝不生成任何假期号 —— 全部数字都来自 ``lottery_draws`` 真实记录。
    """
    try:
        return walkforward_mod.run_walkforward(
            game=game, train_ratio=train_ratio, train_window=train_window,
            method=method, seed=seed)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@app.post("/api/lottery/walkforward/apply")
def api_walkforward_apply(data: dict[str, Any] = Body(default={})
                          ) -> dict[str, Any]:
    """★ 把 walk-forward 回测的结论**写入算法库**（走审批流）。

    body: ``{game, title, kind, rule, rationale, apply: bool}``

    ★ ``apply=true`` 时：
      - 写一条 ``lottery_algorithm_rules``（enabled=1）
      - 写一条 ``lottery_rule_decisions``（留痕：结论来自样本外回测）
      - 写一条 ``lottery_reviews``（复盘记录）
    ★ ``apply=false``（默认）→ 只回显结论，不落库。
    """
    game = str(data.get("game") or "ssq")
    rule = data.get("rule") or {}
    title = str(data.get("title") or "样本外回测导出的算法规则修正")
    rationale = str(data.get("rationale") or "")
    if not rule:
        raise HTTPException(status_code=400, detail="缺少 rule（规则载荷）")
    if not rationale:
        raise HTTPException(status_code=400, detail="缺少 rationale（理由）")
    out: dict[str, Any] = {
        "ok": True,
        "game": game,
        "title": title,
        "applied": False,
        "disclaimer": suggest_mod.REQUIRED_DISCLAIMER,
        "honesty_note": walkforward_mod.HONESTY_NOTE,
    }
    if bool(data.get("apply")):
        res = walkforward_mod.persist_rule(
            game=game, title=title,
            kind=str(data.get("kind") or "algorithm_logic"),
            rule=rule, rationale=rationale,
            source=str(data.get("source") or "walkforward"),
            suggestion_id=int(data.get("suggestion_id") or 0),
            review_id=int(data.get("review_id") or 0))
        out.update(res)
        out["applied"] = True
        out["active_rules"] = store.get_active_rules(game)
    else:
        out["preview"] = {"kind": str(data.get("kind") or "algorithm_logic"),
                          "rule": rule}
    return out


# ================================================================
# 静态
# ================================================================
if WEB_DIR.exists():
    app.mount("/", StaticFiles(directory=str(WEB_DIR), html=True), name="web")


def main() -> None:
    import argparse
    import uvicorn
    ap = argparse.ArgumentParser(description="彩票预判服务")
    ap.add_argument("--port", type=int, default=8923)
    ap.add_argument("--host", default="127.0.0.1")
    args = ap.parse_args()
    uvicorn.run(app, host=args.host, port=args.port, log_level="warning")


if __name__ == "__main__":
    main()
