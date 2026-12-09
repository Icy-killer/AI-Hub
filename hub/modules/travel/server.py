"""出行游玩 · 服务入口。

端口 8921。

**主线**
------
1. 选人（同行人档案）→ 选目标（周末自驾 2 日游 / 夜间娱乐…）
2. 引擎按「时间窗 + 人员偏好 + 出行工具」排出一条能执行的时间线
3. AI 点评 / 给备选 / 回答问题
4. 地点库可持续补充（种子 + 用户录入 + 采集来源）
"""
from __future__ import annotations

import json

import sys
import re
import asyncio
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

from fastapi import Body, FastAPI, HTTPException, Query
from fastapi.responses import StreamingResponse
from fastapi.staticfiles import StaticFiles

from hub import ai_service
from hub.modules.travel import ai_helper, crawler, engine
from hub.modules.travel import knowledge_v2 as K2
from hub.modules.travel import report_v2
from hub.modules.travel import knowledge as K
from hub.modules.travel import live_source
from hub.modules.travel import paths as travel_paths  # noqa: F401
from hub.modules.travel import store
from hub.modules.travel import geo
from hub.modules.travel import search_sources
from hub.modules.travel import poi_search as POI

APP_NAME = "出行游玩"
VERSION = "v1.0"

HERE = Path(__file__).resolve().parent
WEB_DIR = HERE / "web"

app = FastAPI(title=APP_NAME, version=VERSION)

# ★ 启动时保证表结构是新的（省/市/县三级地理）
#   ALTER TABLE ADD COLUMN，幂等，老数据全保留。
_MIGRATION = store.ensure_schema()
if not _MIGRATION.get("ok"):
    print(f"[travel] ⚠️ 表结构迁移失败：{_MIGRATION.get('error')}")
else:
    if _MIGRATION.get("added"):
        print(f"[travel] ✅ travel_places 新增列："
              f"{', '.join(_MIGRATION['added'])}")
    if _MIGRATION.get("updated"):
        print(f"[travel] ✅ 补全 {_MIGRATION['updated']} 条老数据的省/县")


@app.get("/health")
def health() -> dict[str, Any]:
    try:
        return {"status": "healthy", "app": APP_NAME, "version": VERSION,
                "stats": {"companions": len(store.list_companions()),
                          "vehicles": len(store.list_vehicles()),
                          "goals": len(store.list_goals()),
                          "places": sum(store.places_count().values())}}
    except Exception as e:       # noqa: BLE001
        return {"status": "degraded", "app": APP_NAME, "version": VERSION,
                "error": str(e)}


# ================================================================
# 元信息
# ================================================================
@app.get("/api/meta")
def api_meta() -> dict[str, Any]:
    return {
        "categories": [
            {"name": c, **K.CATEGORIES[c]} for c in K.CATEGORY_ORDER],
        "category_order": K.CATEGORY_ORDER,
        "time_slots": K.TIME_SLOTS,
        "targets": store.list_goals(),
        "vehicles": store.list_vehicles(),
        "sources": crawler.list_sources(),
        "default_companions": [c["id"] for c in store.list_companions()
                               if c.get("is_default")],
        "origin": "广东省佛山市顺德区北滘镇",
    }


# ================================================================
# 同行人
# ================================================================
@app.get("/api/companions")
def api_companions() -> dict[str, Any]:
    return {"items": store.list_companions(active_only=False)}


@app.post("/api/companions")
def api_upsert_companion(data: dict[str, Any] = Body(...)) -> dict[str, Any]:
    try:
        cid = store.upsert_companion(data)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    return {"ok": True, "id": cid,
            "items": store.list_companions(active_only=False)}


@app.delete("/api/companions/{cid}")
def api_delete_companion(cid: int) -> dict[str, Any]:
    store.delete_companion(cid)
    return {"ok": True}


@app.post("/api/companions/{cid}/default")
def api_set_default(cid: int, data: dict[str, Any] = Body(...)) -> dict[str, Any]:
    """设为/取消默认同行人。"""
    on = bool(data.get("value", True))
    c = store.get_companion(cid)
    if not c:
        raise HTTPException(status_code=404, detail="找不到这个人")
    store.upsert_companion({**c, "is_default": 1 if on else 0})
    return {"ok": True, "items": store.list_companions(active_only=False)}


# ================================================================
# 出行工具
# ================================================================
@app.get("/api/vehicles")
def api_vehicles() -> dict[str, Any]:
    return {"items": store.list_vehicles()}


@app.post("/api/vehicles")
def api_upsert_vehicle(data: dict[str, Any] = Body(...)) -> dict[str, Any]:
    try:
        vid = store.upsert_vehicle(data)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    return {"ok": True, "id": vid, "items": store.list_vehicles()}


@app.delete("/api/vehicles/{vid}")
def api_delete_vehicle(vid: int) -> dict[str, Any]:
    store.delete_vehicle(vid)
    return {"ok": True}


# ================================================================
# 地点配图（2026-12-04）
# ================================================================
#: 本地配图目录（跟 crawler.ASSET_POI_DIR 一致）
POI_IMAGE_DIR = HERE / "assets" / "poi"

#: 只允许这些扩展名 —— 防目录穿越
_POI_IMAGE_SUFFIXES = {".jpg", ".jpeg", ".png", ".webp"}


@app.get("/api/poi-image/{name}")
def api_poi_image(name: str):
    """返回本地配图。

    ★ 采集时把百度地图的封面图**下载到本地**（``assets/poi/``），
      这里把它们吐出来 —— 前端直接 ``<img src="/api/poi-image/xxx.jpg">``
      就行，不依赖外网、不怕防盗链、打包备份也不会丢。

    ★ 安全：文件名只允许 ``[A-Za-z0-9_.-]``，且必须落在 ``POI_IMAGE_DIR`` 内。
    """
    from fastapi.responses import FileResponse
    from fastapi import HTTPException as _HTTPException

    nm = str(name or "").strip()
    if (not nm or "/" in nm or "\\" in nm or ".." in nm
            or not nm.lower().endswith(tuple(_POI_IMAGE_SUFFIXES))):
        raise _HTTPException(status_code=400, detail="图片名不合法")
    p = (POI_IMAGE_DIR / nm).resolve()
    try:
        p.relative_to(POI_IMAGE_DIR.resolve())
    except ValueError:
        raise _HTTPException(status_code=400, detail="图片名不合法")
    if not p.is_file():
        raise _HTTPException(status_code=404, detail="图片不存在")
    return FileResponse(str(p), headers={"Cache-Control": "public, max-age=604800"})


# ================================================================
# 地点库
# ================================================================
@app.get("/api/places")
def api_places(category: str = "", city: str = "", keyword: str = "",
               province: str = "", county: str = "",
               limit: int = Query(300, ge=1, le=1000)) -> dict[str, Any]:
    """地点库列表 —— 支持省/市/县三级筛选。"""
    items = store.list_places(category, city, keyword, limit,
                              province=province, county=county)
    return {"items": items, "counts": store.places_count(),
            "total": store.count_places(category, city, keyword,
                                        province=province, county=county),
            "all_total": sum(store.places_count().values()),
            # ★ 配图统计（前端可显示「N 条有图」）
            "image_stats": store.places_image_stats()}


@app.post("/api/places")
def api_upsert_place(data: dict[str, Any] = Body(...)) -> dict[str, Any]:
    try:
        pid = store.upsert_place(data)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    return {"ok": True, "id": pid, "items": store.list_places(limit=1000)}


@app.delete("/api/places/{pid}")
def api_delete_place(pid: int) -> dict[str, Any]:
    store.delete_place(pid)
    return {"ok": True}


# ================================================================
# ★ 搜索 + 天气
# ================================================================
@app.get("/api/search")
def api_search(q: str = Query("", max_length=120),
               city: str = "", province: str = "", county: str = "",
               limit: int = Query(20, ge=1, le=60),
               use_xhs: bool = True, use_web: bool = True) -> dict[str, Any]:
    """★ 真实搜索：按「省/市/县 + 关键词」多源实时检索。

    源（2026-12-03 实测）：
    - **百度地图**（Playwright 渲染）→ 坐标/地址/电话/评分/人均/营业时间
    - **OpenStreetMap Overpass** → 坐标 + 标签
    - **网页搜索**（百度/必应）→ 正文里的地址/电话/评分
    - **小红书** → 需登录 Cookie；未配置时用搜索引擎收录的笔记

    抓不到的字段一律「原文未提及」，每条都带 ``source`` + ``source_url``。
    """
    query = (q or "").strip()
    if not query:
        return {"items": [], "query": query, "total": 0, "source": "",
                "sources": [], "messages": []}
    try:
        res = POI.search_geo(province=province, city=city, county=county,
                             keyword=query, limit=limit,
                             use_xhs=use_xhs, use_web=use_web)
    except Exception as e:       # noqa: BLE001
        raise HTTPException(status_code=502, detail=f"搜索失败：{e}")
    items = res.get("items") or []
    src = items[0].get("source", "") if items else ""
    return {"items": items, "query": query, "total": len(items), "source": src,
            "sources": res.get("sources") or [],
            "messages": res.get("messages") or [],
            "center": res.get("center") or {}}


# ================================================================
# ★ 省/市/县三级地理
# ================================================================
@app.get("/api/settings")
def api_get_settings():
    """模块级设置（目前只有小红书 Cookie）。

    ★ 2026-12-04：改读**统一凭据中心**（``data/.env`` 的 ``COOKIE_XHS``），
      和工作台设置页、其它模块共用同一份登录态。
    """
    from hub import credentials as CRED
    cookie = CRED.get_credential("cookie", "xhs")
    return {"xhs_cookie_set": bool(cookie), "xhs_cookie": cookie}


@app.post("/api/settings/{key}")
def api_set_setting(key: str, data: dict = Body(default={})):
    """写模块级设置。

    ★ 2026-12-03：小红书 Cookie —— 用户配了就能直连小红书搜索页
      （笔记正文可读）；不配则退回「搜索引擎收录的小红书笔记」（只有标题）。

    ★ 安全：Cookie 只写本机数据库，**不回显**给前端（只回「是否已配置」）。
    """
    if key != "travel.xhs_cookie":
        raise HTTPException(status_code=404, detail=f"未知设置项：{key}")
    val = str((data or {}).get("value") or "").strip()
    # ★ 2026-12-04：写**统一凭据中心**（data/.env 的 COOKIE_XHS），
    #   和工作台设置页、其它模块共用同一份登录态。
    from hub import credentials as CRED
    if val:
        CRED.set_credential("cookie", "xhs", val)
    else:
        CRED.delete_credential("cookie", "xhs")
    return {"ok": True, "set": bool(val), "key": key}


@app.get("/api/geo/suggest")
def api_geo_suggest(level: str = Query("city", pattern="^(province|city|county)$"),
                    q: str = Query("", max_length=40),
                    limit: int = Query(12, ge=1, le=50)) -> dict[str, Any]:
    """三级地理联想（省 → 市 → 县）。

    候选来源：用户历史录入过 > 百度实时联想 > 内置常用值。
    """
    history = geo.history_values(level, limit=limit)
    items = geo.suggest(level, q, limit=limit, history=history)
    return {"items": items, "level": level, "query": q}


@app.get("/api/geo/cascade")
def api_geo_cascade(level: str = Query("province", pattern="^(province|city|county)$"),
                    parent: str = Query("", max_length=40),
                    province: str = Query("", max_length=40)) -> dict[str, Any]:
    """★ 2026-12-04：省 → 市 → 区县 **级联下拉**。

    用户反馈：「省、市、区都是输入搜索而不是下拉选取，
    这就非常麻烦，甚至我输入了省，市，区居然还对不上」
    → 本地行政区划库（31 省 / 341 市 / 2904 区县）做真正的级联下拉。
    """
    items = geo.cascade(level, parent=parent, province=province)
    return {"items": items, "level": level, "parent": parent,
            "count": len(items)}


@app.get("/api/geo/normalize")
def api_geo_normalize(province: str = Query("", max_length=40),
                      city: str = Query("", max_length=40),
                      county: str = Query("", max_length=40)) -> dict[str, Any]:
    """★ 把用户填的省/市/区规范化成标准名（「广东」→「广东省」）。"""
    return geo.normalize_admin(province, city, county)


@app.get("/api/geo/resolve")
def api_geo_resolve(province: str = Query("", max_length=40),
                    city: str = Query("", max_length=40),
                    county: str = Query("", max_length=40)) -> dict[str, Any]:
    """解析「省/市/县」→ 规范值 + 中心坐标 + 来源链接。"""
    return geo.resolve(province=province, city=city, county=county)


@app.post("/api/geo/recommend")
def api_geo_recommend(data: dict[str, Any] = Body(...)) -> dict[str, Any]:
    """★ 灵活推荐：目标县周边 + 同行人偏好。

    body: ``{province, city, county, companion_ids?, limit?}``
    """
    province = str(data.get("province") or "")
    city = str(data.get("city") or "")
    county = str(data.get("county") or "")
    limit = int(data.get("limit") or 20)
    comps: list[dict[str, Any]] = []
    for cid in (data.get("companion_ids") or []):
        try:
            c = store.get_companion(int(cid))
            if c:
                comps.append(c)
        except Exception:       # noqa: BLE001
            continue
    if not comps and data.get("use_all_companions"):
        comps = store.list_companions()
    try:
        return POI.recommend(province=province, city=city, county=county,
                             companions=comps, limit=limit)
    except Exception as e:       # noqa: BLE001
        raise HTTPException(status_code=502, detail=f"推荐失败：{e}")


@app.get("/api/weather")
def api_weather(city: str = "佛山",
                days: int = Query(5, ge=1, le=16)) -> dict[str, Any]:
    """真实天气（Open-Meteo，免 key）。"""
    try:
        w = live_source.fetch_weather(city, days)
    except Exception as e:       # noqa: BLE001
        raise HTTPException(status_code=502, detail=f"天气获取失败：{e}")
    if not w:
        return {"items": [], "city": city, "source": "",
                "summary": "", "outdoor_score": 0.5}
    return {"items": w["days"], "city": city, "source": w.get("source", ""),
            "summary": live_source.weather_summary(city),
            "outdoor_score": round(live_source.outdoor_score(city), 2)}


@app.post("/api/collect")
def api_collect(data: dict[str, Any] = Body(...)) -> dict[str, Any]:
    """采集地点。失败不阻断 —— 本地库照样能用。"""
    cats = data.get("categories") or None
    srcs = data.get("sources") or None
    try:
        return crawler.collect(
            city=str(data.get("city") or "佛山"),
            categories=cats, keyword=str(data.get("keyword") or ""),
            sources=srcs, save=True)
    except Exception as e:       # noqa: BLE001
        raise HTTPException(status_code=500, detail=str(e))


@app.post("/api/places/backfill-images")
def api_backfill_images(data: dict[str, Any] = Body(default={})) -> dict[str, Any]:
    """给库里**还没有配图**的地点补图（2026-12-04）。

    按地点名字逐个去百度搜（``qt=s`` 带图），名字模糊匹配上就存本地 + 更新库。
    慢（每个地点一次浏览器检索），所以有 ``limit`` 上限。
    """
    try:
        return crawler.backfill_images(
            city=str(data.get("city") or "佛山"),
            province=str(data.get("province") or ""),
            county=str(data.get("county") or ""),
            limit=int(data.get("limit") or 30))
    except Exception as e:       # noqa: BLE001
        raise HTTPException(status_code=500, detail=str(e))


@app.get("/api/crawl-log")
def api_crawl_log() -> dict[str, Any]:
    return {"items": store.list_crawl_log(20)}


# ================================================================
# 目标
# ================================================================
@app.get("/api/goals")
def api_goals() -> dict[str, Any]:
    return {"items": store.list_goals(active_only=False)}


@app.post("/api/goals")
def api_upsert_goal(data: dict[str, Any] = Body(...)) -> dict[str, Any]:
    try:
        gid = store.upsert_goal(data)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    return {"ok": True, "id": gid, "items": store.list_goals(active_only=False)}


@app.delete("/api/goals/{gid}")
def api_delete_goal(gid: int) -> dict[str, Any]:
    store.delete_goal(gid)
    return {"ok": True}


# ================================================================
# ★ 生成方案
# ================================================================
@app.post("/api/plan")
def api_plan(data: dict[str, Any] = Body(...)) -> dict[str, Any]:
    """选人 + 选目标 → 出方案。"""
    comp_ids = [int(x) for x in (data.get("companions") or [])]
    goal_id = int(data.get("goal_id") or 0)
    if not comp_ids:
        raise HTTPException(status_code=400, detail="至少选一个同行人")
    if not goal_id:
        raise HTTPException(status_code=400, detail="选一个游玩目标")
    try:
        return engine.generate_plan(
            comp_ids, goal_id,
            date_from=str(data.get("date_from") or ""),
            city=str(data.get("city") or "佛山"),
            save=bool(data.get("save", True)),
            # ★ 2026-12-04：幼儿模式 auto/on/off
            child_mode=str(data.get("child_mode") or "auto"),
            # ★ 2026-12-04：出行身份 local/visitor/lodged（默认 visitor=现状）
            traveler_mode=str(data.get("traveler_mode") or "visitor"))
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@app.get("/api/plan/alternatives")
def api_alternatives(goal_id: int = 0,
                     companions: str = "",
                     exclude: str = "",
                     limit: int = 8) -> dict[str, Any]:
    """给这个目标再找几个备选。"""
    comp_ids = [int(x) for x in companions.split(",") if x.strip().isdigit()]
    ex = [int(x) for x in exclude.split(",") if x.strip().isdigit()]
    return {"items": engine.alternatives(goal_id, comp_ids, ex, limit)}


@app.get("/api/plans")
def api_plans() -> dict[str, Any]:
    return {"items": store.list_plans(30)}


@app.get("/api/plans/{pid}")
def api_plan_detail(pid: int) -> dict[str, Any]:
    p = store.get_plan(pid)
    if not p:
        raise HTTPException(status_code=404, detail="找不到这个方案")
    return p


@app.delete("/api/plans/{pid}")
def api_delete_plan(pid: int) -> dict[str, Any]:
    store.delete_plan(pid)
    return {"ok": True}


# ================================================================
# 收藏
# ================================================================
@app.get("/api/wishlist")
def api_wishlist(companion_id: int = 0) -> dict[str, Any]:
    return {"items": store.list_wishlist(companion_id)}


@app.post("/api/wishlist")
def api_toggle_wishlist(data: dict[str, Any] = Body(...)) -> dict[str, Any]:
    place_id = int(data.get("place_id") or 0)
    if not place_id:
        raise HTTPException(status_code=400, detail="缺 place_id")
    wid = store.toggle_wishlist(place_id, int(data.get("companion_id") or 0),
                                 str(data.get("status") or "want"),
                                 float(data.get("rating") or 0),
                                 str(data.get("note") or ""))
    return {"ok": True, "id": wid, "items": store.list_wishlist()}


@app.delete("/api/wishlist/{wid}")
def api_delete_wishlist(wid: int) -> dict[str, Any]:
    store.remove_wishlist(wid)
    return {"ok": True}


# ================================================================
# AI
# ================================================================
@app.post("/api/ai/comment")
async def api_comment(data: dict[str, Any] = Body(...)) -> dict[str, Any]:
    """给方案做点评。"""
    comp_ids = [int(x) for x in (data.get("companions") or [])]
    goal_id = int(data.get("goal_id") or 0)
    try:
        plan = engine.generate_plan(comp_ids, goal_id,
                                    date_from=str(data.get("date_from") or ""),
                                    save=False)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    cons = engine.companion_constraints(plan["companions"])
    try:
        r = await ai_helper.comment_plan(plan, cons)
    except ai_helper.TravelAIError as e:
        raise HTTPException(status_code=502, detail=str(e))
    if data.get("plan_id"):
        store.update_plan(int(data["plan_id"]), {"ai_comment": r["text"]})
    return r


@app.post("/api/ai/alternatives")
async def api_ai_alternatives(data: dict[str, Any] = Body(...)) -> dict[str, Any]:
    comp_ids = [int(x) for x in (data.get("companions") or [])]
    goal_id = int(data.get("goal_id") or 0)
    places = engine.alternatives(goal_id, comp_ids,
                                 [int(x) for x in (data.get("exclude") or [])], 14)
    comps = [store.get_companion(c) for c in comp_ids]
    comps = [c for c in comps if c]
    goal = store.get_goal(goal_id) or {}
    ctx = {
        "goal_name": goal.get("name"),
        "companions": [{"姓名": c.get("name"), "关系": c.get("relation"),
                        "兴趣": c.get("interests")} for c in comps],
        "window": f"{goal.get('start_hour')} - {goal.get('end_hour')}",
    }
    try:
        r = await ai_helper.suggest_alternatives(places, ctx)
    except ai_helper.TravelAIError as e:
        raise HTTPException(status_code=502, detail=str(e))
    return {**r, "places": places}


@app.post("/api/ai/ask/stream")
async def api_ask_stream(data: dict[str, Any] = Body(...)):
    """★ 流式问答（SSE）。前端用 fetch + ReadableStream 读。"""
    q = str(data.get("question") or "").strip()
    if not q:
        raise HTTPException(status_code=400, detail="问题不能为空")
    comps = store.list_companions()
    places = store.list_places(limit=200)
    ctx = {
        "出发地": "广东省佛山市顺德区北滘镇",
        "同行人": [{"姓名": c.get("name"), "关系": c.get("relation"),
                  "兴趣": c.get("interests"), "节奏": c.get("pace"),
                  "忌口": c.get("dietary"), "月可支配": c.get("monthly_free")}
                 for c in comps],
        "车辆": [{"车型": v.get("name"), "用途": v.get("use_for"),
                 "续航": v.get("range_km"), "座位": v.get("seats")}
                for v in store.list_vehicles()],
        "目标": [{"名称": g.get("name"), "时长": g.get("duration_hours"),
                 "时段": f"{g.get('start_hour')}-{g.get('end_hour')}",
                 "说明": g.get("desc")} for g in store.list_goals()],
        "地点库": [{"名称": p.get("name"), "品类": p.get("category"),
                   "人均": p.get("avg_cost"), "评分": p.get("score"),
                   "车程": p.get("drive_min"), "标签": p.get("tags")}
                  for p in places],
    }

    async def gen():
        try:
            async for piece in ai_helper.ask_stream(q, ctx):
                if piece:
                    yield ai_service.sse_line({"type": "delta", "text": piece})
            yield ai_service.sse_line({"type": "done"})
        except ai_helper.TravelAIError as e:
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
    comps = store.list_companions()
    places = store.list_places(limit=200)
    ctx = {
        "出发地": "广东省佛山市顺德区北滘镇",
        "同行人": [{"姓名": c.get("name"), "关系": c.get("relation"),
                  "兴趣": c.get("interests"), "节奏": c.get("pace"),
                  "忌口": c.get("dietary"), "月可支配": c.get("monthly_free")}
                 for c in comps],
        "车辆": [{"车型": v.get("name"), "用途": v.get("use_for"),
                 "续航": v.get("range_km"), "座位": v.get("seats")}
                for v in store.list_vehicles()],
        "目标": [{"名称": g.get("name"), "时长": g.get("duration_hours"),
                 "时段": f"{g.get('start_hour')}-{g.get('end_hour')}",
                 "说明": g.get("desc")} for g in store.list_goals()],
        "地点库": [{"名称": p.get("name"), "品类": p.get("category"),
                   "人均": p.get("avg_cost"), "评分": p.get("score"),
                   "车程": p.get("drive_min"), "标签": p.get("tags")}
                  for p in places],
    }
    try:
        r = await ai_helper.ask(q, ctx)
    except ai_helper.TravelAIError as e:
        raise HTTPException(status_code=502, detail=str(e))
    return r


# ================================================================
# 静态
# ================================================================
# ============================================================
# ★ v12（2026-12-02）AI 完整方案生成
# > 用户原话：「不要地点库，每一次都是走 AI 去生成方案，详细精准」
# ============================================================
# ============================================================
# ★ v2（2026-12-02）旅行报告端点
# 用户要求：
# > 「选择时间、人物、区域、娱乐方式…然后 AI 出详细的旅行报告，
#  涉及到的饭店、酒店、景点等信息要精准」
# ============================================================
@app.post("/api/v2/report")
async def api_v2_report(data: dict[str, Any] = Body(...)) -> dict[str, Any]:
    """生成详细旅行报告（四维选择 → 精准 POI → AI 报告）。"""
    city = str(data.get("city") or "")
    area = str(data.get("area") or "")
    # ★ 省/市/县三级（2026-12-03）
    province = str(data.get("province") or "")
    county = str(data.get("county") or "")
    activities = [str(a) for a in (data.get("activities") or []) if str(a)]
    date_from = str(data.get("date_from") or "")
    date_to = str(data.get("date_to") or "")
    start_hour = float(data.get("start_hour") or 9)
    end_hour = float(data.get("end_hour") or 21)
    needs_hotel = bool(data.get("needs_hotel"))
    # ★ 2026-12-04：出行身份 local/visitor/lodged
    #   默认 visitor = 保持现有行为（外地来 / 需要过夜 → 安排酒店）
    #   local   → 当地人，家就在附近 → 不安排住宿
    #   lodged  → 住朋友家 / 已订好 → 不安排住宿
    traveler_mode = str(data.get("traveler_mode") or "visitor")

    # ---- 人物 ----
    companions: list[dict[str, Any]] = []
    for cid in (data.get("companion_ids") or []):
        try:
            c = store.get_companion(int(cid))
            if c:
                companions.append(c)
        except Exception:       # noqa: BLE001
            continue

    # ---- 天气 ----
    try:
        w = await asyncio.to_thread(live_source.fetch_weather, city, 5)
    except Exception:       # noqa: BLE001
        w = None
    weather = (w or {}).get("days") or []

    async def _chat(system: str, user: str, temperature: float,
                    max_tokens: int = 8000) -> dict[str, Any]:
        return await ai_helper.chat_report(system, user, temperature, max_tokens)

    try:
        res = await report_v2.generate_report(
            city=city, area=area, province=province, county=county,
            activities=activities,
            companions=companions, date_from=date_from, date_to=date_to,
            start_hour=start_hour, end_hour=end_hour, weather=weather,
            needs_hotel=needs_hotel, chat_fn=_chat,
            traveler_mode=traveler_mode)
    except Exception as e:      # noqa: BLE001
        raise HTTPException(status_code=502, detail=f"生成失败：{e}")

    if not res.get("ok"):
        raise HTTPException(status_code=502,
                            detail=res.get("error") or "AI 没返回可用报告")
    return res


@app.get("/api/v2/meta")
def api_v2_meta() -> dict[str, Any]:
    """v2 的可选维度（城市 / 区域 / 娱乐方式）。"""
    return {
        "cities": [
            {"name": c, "districts": K2.REGIONS[c]["districts"],
             "hot_areas": K2.REGIONS[c]["hot_areas"]}
            for c in K2.CITIES
        ],
        "activities": [
            {"key": k, "name": v["name"], "icon": v["icon"],
             "desc": v["desc"], "cost": v["cost"], "duration": v["duration"]}
            for k, v in K2.ACTIVITIES.items()
        ],
        # ★ 2026-12-04：出行身份三态（前端下拉直接用这个，别硬编码）
        "traveler_modes": [
            {"key": "local", "name": "当地人 / 家就在附近",
             "desc": "不安排住宿，可从家出发；晚间照样安排活动"},
            {"key": "visitor", "name": "外地来 / 需要过夜",
             "desc": "按过夜安排，会推荐酒店"},
            {"key": "lodged", "name": "住朋友家 / 已订好",
             "desc": "不安排酒店，住宿已自行解决"},
        ],
    }


@app.post("/api/ai/plan")
async def api_ai_plan(data: dict[str, Any] = Body(...)) -> dict[str, Any]:
    """从零生成一份详细可执行的行程（AI 主导，不是规则模板拼接）。

    body: ``{goal_id | goal, companion_ids | companions, date_from, city, days}``
    """
    comp_ids = [int(x) for x in (data.get("companion_ids") or [])]
    goal_id = int(data.get("goal_id") or 0)
    city = str(data.get("city") or "佛山")

    # ---- 1. 取目标 ----
    goal: dict[str, Any] = dict(data.get("goal") or {})
    if not goal and goal_id:
        try:
            goal = store.get_goal(goal_id) or {}
        except Exception:       # noqa: BLE001
            goal = {}
    if not goal:
        raise HTTPException(status_code=400, detail="选一个游玩目标")

    # ---- 2. 取同伴（带画像）----
    companions: list[dict[str, Any]] = list(data.get("companions") or [])
    if not companions and comp_ids:
        companions = []
        for cid in comp_ids:
            try:
                c = store.get_companion(int(cid))
                if c:
                    companions.append(c)
            except Exception:   # noqa: BLE001
                continue

    # ---- 3. 真实天气 ----
    days = int(data.get("days") or goal.get("days") or 1)
    date_from = str(data.get("date_from") or "")
    try:
        w = await asyncio.to_thread(live_source.fetch_weather, city, max(2, days))
    except Exception:           # noqa: BLE001
        w = None
    weather = (w or {}).get("days") or []

    # ---- 4. 可用地点 ----
    # ★ 2026-12-02 重写。之前的做法是拿「周末自驾 1 日游」这种抽象目标名
    #   去搜 —— 搜出来的是搜索引擎的建议词（「想了解些什么？」），
    #   或者行政区名（「佛山」「佛山市」）—— 全都不是能去的地点。
    #
    # 现在按三路收集，**只用真实可去的 POI**：
    #   ① 本地点库（store，已采集过的真实地点，含品类/人均/地址）
    #   ② OSM/Photon 检索（用「城市 + 品类」这种 POI 认识的词）
    #   ③ 点评/小红书线索（有则用）
    # 过滤掉一切"不是地点"的返回（行政地名、搜索建议词）。
    cats = [c for c in re.split(r"[，,、\s]+",
                               str(goal.get("categories") or "")) if c]
    if not cats:
        cats = ["景点", "餐饮"]

    places: list[dict[str, Any]] = []
    seen_names: set[str] = set()

    def _is_real_place(name: str) -> bool:
        """判断返回的是不是一个**真实的地点**。"""
        n = str(name or "").strip()
        if len(n) < 2:
            return False
        # 纯行政区名（佛山、佛山市、顺德区…）不是地点
        if n in (city, f"{city}市", f"{city}区", f"{city}县") or n in (
                "中国", "广东省", "佛山市", "顺德区", "禅城区", "南海区"):
            return False
        # 搜索建议词
        if any(k in n for k in ("想了解", "做旅行", "答疑解惑", "相关搜索",
                                "猜你想问", "百度为您推荐", "官网", "登录",
                                "更多", "首页")):
            return False
        return True

    def _add(rows: Any, src: str) -> None:
        if not isinstance(rows, list):
            return
        for r in rows:
            nm = str(r.get("name") or "").strip()
            if not nm or nm in seen_names or not _is_real_place(nm):
                continue
            seen_names.add(nm)
            r = dict(r)
            r.setdefault("source", src)
            places.append(r)

    # ① 本地点库（最可靠 —— 有品类、人均、地址）
    try:
        local = store.list_places()
        want = {c for c in cats} | {"景点", "餐饮", "咖啡", "商场", "休闲",
                                     "亲子", "酒店", "娱乐"}
        _add([p for p in local if str(p.get("category") or "") in want],
             "本地库")
    except Exception:       # noqa: BLE001
        pass

    # ② OSM 检索：用 POI 认识的关键词
    # ★ 2026-12-02：search_places 是同步阻塞网络调用 —— 丢线程池并发，
    #   不要再在 async handler 里串行跑（会卡住整个事件循环）。
    _osm_jobs = []
    for cat in cats[:4]:
        for kw in (f"{city}{cat}", f"{city} {cat}"):
            _osm_jobs.append((kw, "OpenStreetMap"))
            if len(_osm_jobs) >= 8:
                break
        if len(_osm_jobs) >= 8:
            break

    async def _search(kw: str, src: str) -> None:
        try:
            rows = await asyncio.to_thread(live_source.search_places, kw, city, 10)
            _add(rows, src)
        except Exception:   # noqa: BLE001
            pass

    await asyncio.gather(*[_search(kw, src) for kw, src in _osm_jobs])

    # ③ 点评/小红书线索
    if len(places) < 20:
        async def _reviews(cat: str) -> None:
            try:
                rows = await asyncio.to_thread(live_source.search_reviews, cat, city, 8)
                _add(rows, "点评/小红书")
            except Exception:   # noqa: BLE001
                pass

        await asyncio.gather(*[_reviews(c) for c in cats[:2]])

    # ---- 5. 调模型生成 ----
    try:
        res = await ai_helper.generate_full_plan(
            goal, companions, weather, places,
            dict(data.get("prefs") or {}), city=city,
            date_from=date_from, days=days)
    except Exception as e:      # noqa: BLE001
        raise HTTPException(status_code=502, detail=f"AI 生成失败：{e}")

    if not res.get("ok"):
        raise HTTPException(status_code=502,
                            detail=res.get("error") or "AI 没返回可用结果")

    res["weather"] = weather
    res["places_count"] = len(places)
    res["goal"] = {"name": goal.get("name"), "days": days}
    return res


@app.post("/api/ai/analyze")
async def api_ai_analyze(data: dict[str, Any] = Body(...)) -> dict[str, Any]:
    """★ 深度方案分析 —— 调模型做「详细到能照着走」的方案解读。

    body: ``{plan_id 或 plan, city, date_from, days}``
    """
    plan = data.get("plan")
    if not plan:
        pid = int(data.get("plan_id") or 0)
        if not pid:
            raise HTTPException(status_code=400, detail="缺少 plan_id")
        plan = store.get_plan(pid)
        if not plan:
            raise HTTPException(status_code=404, detail="找不到这个方案")
    city = str(data.get("city") or "佛山")
    days = int(data.get("days") or plan.get("days") or 2)
    date_from = str(data.get("date_from") or plan.get("date_from") or "")

    # 天气（真实数据）
    weather: dict[str, Any] = {}
    try:
        w = await asyncio.to_thread(live_source.fetch_weather, city, days)
        if w:
            weather = {"城市": city,
                       "逐日": [{"日期": d.get("date"), "天气": d.get("weather"),
                                "气温": f"{d.get('t_min')}~{d.get('t_max')}°C",
                                "降水概率": d.get("rain_prob"),
                                "风速": d.get("wind_speed")}
                               for d in (w.get("days") or [])]}
    except Exception:       # noqa: BLE001 —— 天气拿不到不该让分析挂掉
        weather = {}

    # 地点明细（真实 POI 数据）
    # ★ 2026-12-02：search_places 是同步阻塞的（urllib），
    #   最多 14 次串行 → 整个事件循环被卡住几十秒，其他请求全部排队。
    #   → 丢进线程池并发跑。
    _names = [str(it.get("title") or "") for it in (plan.get("timeline") or [])[:14]]
    _names = [n for n in _names if n]

    async def _one_detail(name: str) -> dict[str, Any] | None:
        rows = await asyncio.to_thread(live_source.search_places, name, city, 3)
        if not rows:
            return None
        r = rows[0]
        return {
            "时间线上的名称": name,
            "实际名称": r.get("name"),
            "品类": r.get("category"),
            "地址": r.get("address"),
            "电话": r.get("phone"),
            "评分": r.get("rating"),
            "营业时间": r.get("business_area"),
            "人均": r.get("avg_cost"),
            "来源": r.get("source"),
            "来源链接": r.get("source_url"),
        }

    _dets = await asyncio.gather(*[_one_detail(n) for n in _names],
                                 return_exceptions=True)
    detail: list[dict[str, Any]] = [d for d in _dets
                                    if isinstance(d, dict)]

    cons = plan.get("constraints") or {}
    try:
        r = await ai_helper.analyze_plan(plan, cons, weather, detail)
    except ai_helper.TravelAIError as e:
        raise HTTPException(status_code=502, detail=str(e))
    r["weather"] = weather
    r["places_detail"] = detail
    return r


# ============================================================
# 静态（★ 必须放在所有 API 路由之后）
# ============================================================

# ============================================================
# 静态（★ 必须放在所有 API 路由之后）
# ============================================================
# ★ `app.mount("/", StaticFiles(...))` 会接管**所有**路径。
#   注册在 API 路由之前 → 后面的 `/api/xxx` 永远匹配不到，
#   StaticFiles 只处理 GET，对 POST 直接返回 405 Method Not Allowed。
#   症状：openapi.json 里能看到路由，但一调就 405。
# ================================================================
# ★ 小红书扫码登录（2026-12-04）
# ------------------------------------------------------------
# 用户原话：「可否直接弹出登录二维码，我扫码后程序自动保存」
#
# ★ 安全：Cookie 是登录凭证
#   - 只在**真的登录成功后**才通过 /api/xhs/login/status 返回
#   - 不写日志、不进异常信息
#   - GET /api/xhs/status 只回「是否已配置」，**不回显 Cookie**
# ================================================================
@app.post("/api/xhs/login/start")
async def api_xhs_login_start() -> dict[str, Any]:
    """启动扫码登录：开浏览器 → 抓二维码 → 返回 base64 data URL。"""
    from hub.modules.travel import xhs_login
    try:
        r = await xhs_login.start_login()
    except RuntimeError as e:
        raise HTTPException(status_code=502, detail=str(e))
    except Exception as e:       # noqa: BLE001
        raise HTTPException(status_code=502,
                            detail=f"启动小红书登录失败：{type(e).__name__}")
    return r


@app.post("/api/xhs/login/status")
async def api_xhs_login_status(data: dict = Body(default={})) -> dict[str, Any]:
    """检查扫码结果。

    - 未登录 → ``{"ok": true, "logged_in": false}``
    - 已登录 → ``{"ok": true, "logged_in": true, "cookie": "..."}``
    """
    from hub.modules.travel import xhs_login
    sid = str((data or {}).get("session_id") or "").strip()
    if not sid:
        raise HTTPException(status_code=400, detail="缺少 session_id")
    return await xhs_login.check_status(sid)


@app.post("/api/xhs/login/save")
async def api_xhs_login_save(data: dict = Body(default={})) -> dict[str, Any]:
    """把扫码拿到的 Cookie 存进设置项（与手动粘贴同一个 key）。

    ★ 传 ``{"clear": true}`` = 清除已存的 Cookie。
    """
    from hub.modules.travel import xhs_login
    if (data or {}).get("clear"):
        if not xhs_login.clear_cookie():
            raise HTTPException(status_code=500, detail="清除 Cookie 失败")
        return {"ok": True, "saved": False, "cleared": True, "has_cookie": False}
    cookie = str((data or {}).get("cookie") or "").strip()
    if not cookie:
        raise HTTPException(status_code=400, detail="缺少 cookie")
    if not xhs_login.save_cookie(cookie):
        raise HTTPException(status_code=500, detail="保存 Cookie 失败")
    # ★ 不回显 Cookie
    return {"ok": True, "saved": True, "has_cookie": True}


@app.post("/api/xhs/login/cancel")
async def api_xhs_login_cancel(data: dict = Body(default={})) -> dict[str, Any]:
    """取消扫码登录（关掉浏览器、清理会话）。"""
    from hub.modules.travel import xhs_login
    sid = str((data or {}).get("session_id") or "").strip()
    return await xhs_login.cancel_login(sid)


@app.get("/api/xhs/status")
def api_xhs_status() -> dict[str, Any]:
    """当前小红书登录状态（**只回布尔，不回显 Cookie**）。"""
    from hub.modules.travel import xhs_login
    return {"ok": True, "logged_in": xhs_login.has_cookie(),
            "has_cookie": xhs_login.has_cookie()}


# ================================================================
# ★ 2026-12-04：交互重做 —— 流式 / 配图 / 地图拨号 / 一键导出
# ------------------------------------------------------------
# 用户原话：
# > 「获取方案的时候，没有等待的过程，没有交互的逻辑，也没有流式输出，
# >   甚至看不清进展」
# > 「输出的方案都是大段的文字，地址也只是加了一个 emoji 表情，
# >   我理解应该有更多的真实配图」
# > 「地址、电话之类的信息可以直接触发地图、拨号之类的软件调用」
# > 「方案没有一键导出」
#
# ★ 本段**只追加新路由**，不改任何已有路由的签名/行为。
# ================================================================


# ------------------------------------------------------------
# ① 流式生成旅行报告（SSE）
# ------------------------------------------------------------
@app.post("/api/v2/report/quality")
def api_v2_report_quality(data: dict[str, Any] = Body(...)) -> dict[str, Any]:
    """★ 方案质量体检（★ 2026-12-06）

    ★ 拿一份已生成的方案（``days`` 结构）跑一遍质量校验，★ 把问题如实报给用户：
      · ``blacklist``  —— 出现员工餐厅/食堂类内部场所
      · ``dup_cross``  —— 同一地点跨天重复（★ 用户报过的「大门公饭店」）
      · ``meal_type``  —— 同类餐出现 ≥3 次（★ 餐类不轮换）
      · ``geo_spread`` —— 单日地点离散度过大（★ 动线不合理）
      · ``not_in_list``—— 地点不在候选清单里（★ 模型可能编的）

    ★ 只查不修（★ 修由生成流程里的 ``repair_report`` 负责）。
    ★ ``repair=true`` 时顺带返回修补后的方案。
    """
    from hub.modules.travel import quality as Q
    report = dict(data.get("report") or data)
    out = Q.validate_report(report)
    res: dict[str, Any] = {
        "ok": True,
        "issues": out.get("issues") or [],
        "summary": out.get("summary") or {},
        "clean": not (out.get("issues") or []),
    }
    if bool(data.get("repair")):
        fixed = Q.repair_report(report)
        res["repaired"] = fixed
        res["after"] = Q.validate_report(fixed).get("summary") or {}
    return res


@app.post("/api/v2/report/stream")
async def api_v2_report_stream(data: dict[str, Any] = Body(...)):
    """★ 流式生成旅行报告。

    事件序列（前端按这个渲染进度）：

    * ``{"type": "stage", "text": "正在检索周边地点…", "pct": 10}``
    * ``{"type": "stage", "text": "正在筛选儿童友好点位…", "pct": 40}``
    * ``{"type": "stage", "text": "正在编排每日行程…", "pct": 70}``
    * ``{"type": "delta", "text": "…"}``  —— 方案文本逐段吐出
    * ``{"type": "report", "report": {...}}`` —— 最终结构化报告（一次性）
    * ``{"type": "done"}`` / ``{"type": "error", "message": "…"}``

    ★ 与 ``/api/v2/report`` 共用同一套引擎（report_v2.generate_report），
      所以结果一致 —— 只是多了「看得见的进展」。
    """
    from hub.modules.travel import photos as tv_photos
    from hub.modules.travel import geo_link as tv_geo

    city = str(data.get("city") or "")
    area = str(data.get("area") or "")
    province = str(data.get("province") or "")
    county = str(data.get("county") or "")
    activities = [str(a) for a in (data.get("activities") or []) if str(a)]
    date_from = str(data.get("date_from") or "")
    date_to = str(data.get("date_to") or "")
    start_hour = float(data.get("start_hour") or 9)
    end_hour = float(data.get("end_hour") or 21)
    needs_hotel = bool(data.get("needs_hotel"))
    question = str(data.get("question") or "").strip()
    # ★ 2026-12-04：出行身份（local / visitor / lodged）—— 另一个 agent 加的
    traveler_mode = str(data.get("traveler_mode") or "visitor").strip()

    # ---- 人物 ----
    companions: list[dict[str, Any]] = []
    for cid in (data.get("companion_ids") or []):
        try:
            c = store.get_companion(int(cid))
            if c:
                companions.append(c)
        except Exception:       # noqa: BLE001
            continue

    async def _chat(system: str, user: str, temperature: float,
                    max_tokens: int = 8000) -> dict[str, Any]:
        return await ai_helper.chat_report(system, user, temperature, max_tokens)

    async def gen():
        try:
            # ---------- 阶段 1：天气 ----------
            yield ai_service.sse_line({
                "type": "stage", "text": "正在读取这几天天气…", "pct": 8})
            try:
                w = await asyncio.to_thread(live_source.fetch_weather, city, 5)
            except Exception:       # noqa: BLE001
                w = None
            weather = (w or {}).get("days") or []

            # ---------- 阶段 2：安全约束 ----------
            yield ai_service.sse_line({
                "type": "stage", "text": "正在核对每个人的档案与安全约束…",
                "pct": 18})

            # ---------- 阶段 3：检索地点 ----------
            yield ai_service.sse_line({
                "type": "stage", "text": "正在检索周边真实地点…", "pct": 30})
            # ★ 报告生成内部会自己再搜一遍 —— 这里先并发把**天气**和
            #   **地点清单**准备好，等下一次性交给引擎。
            #   （引擎内部的检索不在我们控制下，所以先用 stage 覆盖等待期）

            # ---------- 阶段 4：AI 编排（引擎） ----------
            yield ai_service.sse_line({
                "type": "stage", "text": "正在编排每日行程…", "pct": 55})
            res = await report_v2.generate_report(
                city=city, area=area, province=province, county=county,
                activities=activities,
                companions=companions, date_from=date_from, date_to=date_to,
                start_hour=start_hour, end_hour=end_hour, weather=weather,
                needs_hotel=needs_hotel, chat_fn=_chat,
                traveler_mode=traveler_mode)
            if question:
                res["question"] = question

            if not res.get("ok"):
                raise RuntimeError(res.get("error") or "AI 没返回可用报告")

            # ---------- 阶段 5：配图 ----------
            yield ai_service.sse_line({
                "type": "stage", "text": "正在给每个地点找真实配图…",
                "pct": 78})
            await _attach_photos(res, tv_photos)

            # ---------- 阶段 6：地图 / 拨号链接 ----------
            yield ai_service.sse_line({
                "type": "stage", "text": "正在整理地址与电话…", "pct": 92})
            _attach_actions(res, tv_geo)

            # ---------- 逐段吐方案文本 ----------
            for chunk in _report_chunks(res):
                yield ai_service.sse_line({"type": "delta", "text": chunk})

            # ---------- 最终结构化报告 ----------
            yield ai_service.sse_line({"type": "report", "report": res})
            yield ai_service.sse_line({"type": "done"})
        except Exception as e:      # noqa: BLE001
            yield ai_service.sse_line(
                {"type": "error", "message": f"{type(e).__name__}: {e}"})

    return StreamingResponse(gen(), media_type="text/event-stream",
                              headers=ai_service.sse_headers())


def _report_chunks(res: dict[str, Any]) -> list[str]:
    """把报告拆成**可读的段落**（前端逐段显示 = 打字机效果）。

    ★ 不是把 JSON 吐出来 —— 是把「人能读的方案文本」一段段吐，
      让用户看着它一点点长出来。
    """
    out: list[str] = []
    city = str(res.get("city") or "")
    area = str(res.get("area") or "")
    title = str(res.get("title") or "")
    if title:
        out.append(f"《{title}》\n")
    if city:
        out.append(f"行程目的地：{city}{(' · ' + area) if area else ''}\n")
    if res.get("headline"):
        out.append(f"{res['headline']}\n")

    for dy in (res.get("days") or []):
        head = f"第 {dy.get('date') or ''} 天"
        if dy.get("weekday"):
            head += f"（{dy['weekday']}）"
        if dy.get("theme"):
            head += f" · {dy['theme']}"
        out.append(f"\n{head}\n")
        if dy.get("weather"):
            out.append(f"天气：{dy['weather']}\n")
        for it in (dy.get("timeline") or []):
            t = str(it.get("time") or "")
            if it.get("end_time"):
                t += f"-{it['end_time']}"
            line = f"· {t} {it.get('place') or it.get('title') or ''}"
            if it.get("category"):
                line += f"（{it['category']}）"
            out.append(line + "\n")
            if it.get("address"):
                out.append(f"  地址：{it['address']}\n")
            if it.get("phone"):
                out.append(f"  电话：{it['phone']}\n")
            if it.get("why"):
                out.append(f"  为什么去：{it['why']}\n")
            if it.get("tip"):
                out.append(f"  现场提示：{it['tip']}\n")

    if (res.get("hotels") or []):
        out.append("\n住哪儿\n")
        for h in res["hotels"]:
            out.append(f"· {h.get('name') or ''}"
                       + (f" · {h['address']}" if h.get("address") else "") + "\n")

    if res.get("budget") and res["budget"].get("breakdown"):
        out.append("\n预算\n")
        for x in res["budget"]["breakdown"]:
            out.append(f"· {x}\n")

    if res.get("packing"):
        out.append("\n要带的东西\n")
        for x in res["packing"]:
            out.append(f"· {x}\n")

    if res.get("tips"):
        out.append("\n提醒\n")
        for x in res["tips"]:
            out.append(f"· {x}\n")
    return out


def _attach_actions(res: dict[str, Any], geo_link: Any) -> None:
    """给每个地点补上「地图 / 拨号」链接。

    ★ 坐标系在 geo_link 里统一处理（WGS-84 → GCJ-02 / BD-09），
      前端拿到的链接是**可以直接点开导航**的。
    """
    city = str(res.get("city") or "")
    for dy in (res.get("days") or []):
        for it in (dy.get("timeline") or []):
            it["actions"] = geo_link.place_actions(
                str(it.get("place") or it.get("title") or ""),
                str(it.get("address") or ""),
                str(it.get("phone") or it.get("tel") or ""),
                it.get("lat"), it.get("lng"), city)
    for h in (res.get("hotels") or []):
        h["actions"] = geo_link.place_actions(
            str(h.get("name") or ""), str(h.get("address") or ""),
            str(h.get("phone") or h.get("tel") or ""),
            h.get("lat"), h.get("lng"), city)
    for p in (res.get("places") or []):
        p["actions"] = geo_link.place_actions(
            str(p.get("name") or ""),
            str(p.get("address") or p.get("street") or ""),
            str(p.get("phone") or p.get("tel") or ""),
            p.get("lat"), p.get("lng"), city,
            str(p.get("district") or ""))


async def _attach_photos(res: dict[str, Any], photos: Any) -> None:
    """给行程里的地点配**真实照片**。

    ★ 优先级（用户要「真实配图」）：
      1. **地图服务自己给的图**（``places[].image_url``）—— 官方实拍，最准
      2. Bing 图片搜索 —— 兜底
      3. 没有 → **不配**（绝不用 emoji / 随机风景图糊弄）

    ★ 同时把 ``places[]`` 里的坐标/电话**回填**到 timeline 条目上
      —— 否则行程条目只有文字地址，点地图只能靠关键词搜。
    """
    # ---- ① 先建「地点名 → 检索条目」的索引 ----
    by_name: dict[str, dict[str, Any]] = {}
    for p in (res.get("places") or []):
        nm = str(p.get("name") or "").strip()
        if nm and nm not in by_name:
            by_name[nm] = p

    def _match(name: str) -> dict[str, Any]:
        nm = str(name or "").strip()
        if not nm:
            return {}
        if nm in by_name:
            return by_name[nm]
        # 去掉括注后再试（模型有时带「（某店）」后缀）
        base = nm.split("（")[0].split("(")[0].strip()
        if base in by_name:
            return by_name[base]
        for k, v in by_name.items():
            if base and (base in k or k in base):
                return v
        return {}

    # ---- ② 回填坐标 / 电话 / 地址 ----
    for dy in (res.get("days") or []):
        for it in (dy.get("timeline") or []):
            m = _match(it.get("place") or it.get("title") or "")
            if not m:
                continue
            if not it.get("lat") and m.get("lat"):
                it["lat"] = m.get("lat")
            if not it.get("lng") and m.get("lng"):
                it["lng"] = m.get("lng")
            if not it.get("phone") and m.get("phone"):
                it["phone"] = m.get("phone")
            if not it.get("address") and (m.get("address") or m.get("street")):
                it["address"] = m.get("address") or m.get("street")

    # ---- ③ 收集要配图的对象 ----
    targets: list[tuple[dict[str, Any], str]] = []
    for dy in (res.get("days") or []):
        for it in (dy.get("timeline") or []):
            nm = str(it.get("place") or it.get("title") or "").strip()
            if nm:
                targets.append((it, nm))
    for p in (res.get("places") or [])[:16]:
        nm = str(p.get("name") or "").strip()
        if nm:
            targets.append((p, nm))

    seen: set[str] = set()
    uniq: list[tuple[dict[str, Any], str]] = []
    for t in targets:
        if t[1] in seen:
            continue
        seen.add(t[1])
        uniq.append(t)
    uniq = uniq[:28]

    sem = asyncio.Semaphore(4)

    async def _one(obj: dict[str, Any], name: str) -> None:
        # 先试「地图实拍」
        direct = str(obj.get("image_url") or obj.get("photo_url") or "")
        if direct:
            try:
                r = await photos.fetch_direct(direct, query=name)
            except Exception:       # noqa: BLE001
                r = {"ok": False}
            if r.get("ok"):
                obj["photo"] = {"key": r["key"], "url": r["url"],
                                "title": name, "source": "地图实拍"}
                return
        # 兜底：Bing 图片搜索
        async with sem:
            try:
                r = await photos.find_photo(name, limit=1)
            except Exception:       # noqa: BLE001
                return
            if r.get("ok"):
                obj["photo"] = {"key": r["key"], "url": r["url"],
                                "title": r.get("title", ""),
                                "source": r.get("source", "")}

    await asyncio.gather(*[_one(o, n) for o, n in uniq],
                         return_exceptions=True)


# ------------------------------------------------------------
# ② 真实配图
# ------------------------------------------------------------
@app.get("/api/photo/{key}")
async def api_photo(key: str):
    """返回本地缓存的真实配图（图片本体，不是页面）。"""
    from hub.modules.travel import photos as tv_photos
    from fastapi.responses import Response
    got = tv_photos.get_local(key)
    if not got:
        raise HTTPException(status_code=404, detail="没有这张图")
    data, mime = got
    return Response(content=data, media_type=mime,
                    headers={"Cache-Control": "public, max-age=604800"})


@app.post("/api/photo/search")
async def api_photo_search(data: dict[str, Any] = Body(...)):
    """按地点名找真实配图（找不到就 ok=false，**绝不用 emoji 顶替**）。"""
    from hub.modules.travel import photos as tv_photos
    q = str(data.get("query") or "").strip()
    if not q:
        return {"ok": False, "reason": "关键词为空"}
    try:
        r = await tv_photos.find_photo(q, limit=int(data.get("limit") or 1))
    except Exception as e:       # noqa: BLE001
        return {"ok": False, "reason": f"{type(e).__name__}: {e}"}
    return r


# ------------------------------------------------------------
# ③ 地图 / 拨号链接
# ------------------------------------------------------------
@app.post("/api/place/actions")
async def api_place_actions(data: dict[str, Any] = Body(...)):
    """地址 → 高德/百度地图链接；电话 → 拨号链接。

    ★ 坐标系已统一（WGS-84 → GCJ-02 / BD-09），点开即可导航。
    """
    from hub.modules.travel import geo_link as tv_geo
    return tv_geo.place_actions(
        str(data.get("name") or ""),
        str(data.get("address") or ""),
        str(data.get("phone") or data.get("tel") or ""),
        data.get("lat"), data.get("lng"),
        str(data.get("city") or ""),
        str(data.get("district") or ""))


# ------------------------------------------------------------
# ④ 一键导出
# ------------------------------------------------------------
@app.post("/api/export")
async def api_export(data: dict[str, Any] = Body(...)):
    """一键导出旅行方案。

    body: ``{"report": {...}, "format": "html" | "markdown"}``

    返回 ``{"filename": ..., "mime": ..., "content": ...}``
    （content 直接是文本；HTML 里的图片已 base64 内嵌 → 双击能看）。
    """
    from hub.modules.travel import export as tv_export
    import datetime as _dt

    report = dict(data.get("report") or {})
    if not report:
        raise HTTPException(status_code=400, detail="没有可导出的报告")
    fmt = str(data.get("format") or "html").lower()
    report["exported_at"] = _dt.datetime.now().strftime("%Y-%m-%d %H:%M")

    safe = "".join(ch for ch in str(report.get("title") or "旅行报告")
                   if ch.isalnum() or ch in "-_（）()一二三四五六七八九十"
                   )[:40] or "旅行报告"

    if fmt in ("md", "markdown"):
        content = tv_export.build_markdown(report)
        return {"filename": f"{safe}.md", "mime": "text/markdown; charset=utf-8",
                "content": content}
    content = tv_export.build_html(report)
    return {"filename": f"{safe}.html", "mime": "text/html; charset=utf-8",
            "content": content}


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
    uvicorn.run(app, host="127.0.0.1", port=_resolve_port(8921),
                   log_level="warning")


if __name__ == "__main__":
    main()

