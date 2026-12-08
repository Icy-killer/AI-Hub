"""植物看台 · FastAPI 服务。

    python server.py --port 8918

八模块 API：
    植物花园    GET/POST/PATCH/DELETE /api/specimens
    今日待办    GET  /api/tasks/today   POST /api/tasks   PATCH /api/tasks/{id}
    健康观察    GET/POST/DELETE /api/health
    成长日记    GET/POST/DELETE /api/diaries
    养护日历    GET  /api/calendar?month=YYYY-MM
    问题记录    GET/POST/PATCH/DELETE /api/issues
    知识卡      GET/POST/PATCH/DELETE /api/knowledge
    养花报告    GET  /api/reports       POST /api/reports/generate
    AI 能力     POST /api/ai/consult    POST /api/ai/advice
    照片上传    POST /api/upload

数据在工作台统一库 ``data/hub.db`` 的 ``plant_*`` 表。
模型走工作台统一层 ``hub.ai``（本模块不持密钥）。
"""
from __future__ import annotations

import argparse
import calendar as _calendar
import json
import os
import sys
import time
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

MODULE_DIR = Path(__file__).resolve().parent
HUB_ROOT = MODULE_DIR.parent.parent.parent      # ~/AI-Hub

for _p in (str(HUB_ROOT),):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from fastapi import Body, FastAPI, File, Form, HTTPException, UploadFile  # noqa: E402
from fastapi.middleware.cors import CORSMiddleware  # noqa: E402
from fastapi.responses import (FileResponse, HTMLResponse,  # noqa: E402
                               JSONResponse)
from fastapi.responses import StreamingResponse
from fastapi.staticfiles import StaticFiles  # noqa: E402

import anyio  # noqa: E402

from hub import ai_service  # noqa: E402
from hub import db  # noqa: E402
from hub.modules.plant import (advisor as ADVISOR, ai_helper,  # noqa: E402
                                care, knowledge_data as K,
                                paths, schedule, store, weather)

APP_NAME = "植物看台"
VERSION = "v1.0"


@asynccontextmanager
async def lifespan(_app: FastAPI):
    """启动时准备目录与数据表。"""
    paths.ensure_dirs()
    try:
        db.migrate(verbose=False)
    except Exception as e:      # noqa: BLE001
        print(f"[plant] 迁移执行失败（不影响 API）：{e}")
    print(f"[plant] {APP_NAME} {VERSION} 已启动 · 数据表前缀 plant_ · 上传目录 {paths.UPLOAD_DIR}")
    yield


# ---------------------------------------------------------------- 应用

app = FastAPI(title=APP_NAME, version=VERSION, docs_url="/docs", redoc_url="/redoc",
              lifespan=lifespan)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
)


# ---------------------------------------------------------------- 健康检查

@app.get("/health")
def health() -> dict[str, Any]:
    """工作台 supervisor 的健康探针。"""
    try:
        n = db.query_one("SELECT COUNT(*) AS n FROM plant_specimens")
        count = n["n"] if n else 0
        ok = True
    except Exception as e:      # noqa: BLE001
        count, ok = 0, False
        return {"status": "unhealthy", "app": APP_NAME, "version": VERSION,
                "error": str(e)}
    from hub import paths as hub_paths
    return {
        "status": "healthy",
        "app": APP_NAME,
        "version": VERSION,
        "specimens": count,
        "db": str(hub_paths.DB_FILE),
    }


@app.get("/api/meta")
def meta() -> dict[str, Any]:
    """前端一次性拿到所有枚举，避免前后端各写一份。"""
    return {
        "app": APP_NAME,
        "version": VERSION,
        "health_levels": list(store.HEALTH_LEVELS),
        "statuses": list(store.STATUSES),
        "care_types": list(store.CARE_TYPES),
        "task_kinds": list(store.TASK_KINDS),
        "task_statuses": list(store.TASK_STATUSES),
        "issue_statuses": list(store.ISSUE_STATUSES),
        "knowledge_categories": list(store.KNOWLEDGE_CATEGORIES),
        "periods": list(store.PERIODS),
        "quick_questions": list(ai_helper.QUICK_QUESTIONS),
        "categories": ["观叶", "多肉", "开花", "香草", "水生", "蕨类", "其它"],
        # ★ 2026-11-30 新增：栽培方式 / 生育期 / 病虫害
        "cultivations": [
            {"id": k, "desc": v["desc"], "note": v["note"],
             "water_hint": v["water_hint"]}
            for k, v in K.CULTIVATION.items()
        ],
        "stages": [
            {"id": k, "name": v["name"], "focus": v["focus"], "tip": v["tip"]}
            for k, v in K.STAGES.items()
        ],
        "growth_goals": [
            {"id": "观赏", "name": "观赏（看叶看花）"},
            {"id": "结果", "name": "结果（要吃果子）"},
            {"id": "采收", "name": "采收（香草/蔬菜）"},
            {"id": "复叶", "name": "复叶繁殖"},
        ],
        "theme": {"bg1": "#2A3524", "bg2": "#161D13", "accent": "#9BD77A",
                  "ink": "#F5FFF0"},
    }


# ---------------------------------------------------------------- 栽培方式 / 病虫害

@app.get("/api/care/cultivation")
def api_cultivation() -> dict[str, Any]:
    """栽培方式说明 + 每个品种支持哪些方式（2026-11-30 新增）。"""
    support: dict[str, list[str]] = {}
    for name, t in care.PLANT_TRAITS.items():
        cult = str(t.get("cult") or "")
        if cult == "两者皆可":
            modes = ["土培", "水培"]
        elif cult in K.CULTIVATION:
            modes = [cult]
        else:
            modes = ["土培"]
        if name in K.CAN_HYDROPONIC and "水培" not in modes:
            modes.append("水培")
        if name in K.CAN_SOIL and "土培" not in modes:
            modes.append("土培")
        support[name] = modes
    return {
        "cultivations": [
            {"id": k, "desc": v["desc"], "note": v["note"],
             "water_hint": v["water_hint"], "water_mult": v["water_mult"]}
            for k, v in K.CULTIVATION.items()
        ],
        "support": support,
    }


@app.get("/api/pests")
def api_pests(q: str = "") -> dict[str, Any]:
    """病虫害库（症状 → 病因 → 处理 → 预防 → 用药）。"""
    items = []
    for key, p in K.PESTS.items():
        if q:
            blob = (p["name"] + " " + p["cause"] + " "
                    + " ".join(p["signs"])).lower()
            if q.lower() not in blob:
                continue
        items.append({
            "key": key,
            "name": p["name"],
            "severity": p["severity"],
            "signs": p["signs"],
            "cause": p["cause"],
            "steps": p["steps"],
            "prevent": p["prevent"],
            "medicine": p["medicine"],
        })
    order = {"致命": 0, "高": 1, "中": 2, "低": 3}
    items.sort(key=lambda x: (order.get(x["severity"], 9), x["name"]))
    return {"items": items, "count": len(items)}


@app.post("/api/pests/match")
def api_pests_match(data: dict[str, Any] = Body(...)) -> dict[str, Any]:
    """从一段描述里认出可能相关的病虫害（本地匹配，不调模型）。"""
    text = str(data.get("text") or "")
    hits = K.match_pests(text)
    out = []
    for h in hits:
        detail = K.pest_detail(h["key"]) or {}
        out.append({
            "key": h["key"], "name": h["name"], "severity": h["severity"],
            "score": h["score"],
            "cause": detail.get("cause", ""),
            "steps": detail.get("steps", []),
            "prevent": detail.get("prevent", []),
            "medicine": detail.get("medicine", ""),
            "signs": detail.get("signs", []),
        })
    return {"matches": out, "count": len(out)}


@app.get("/api/pests/stages")
def api_pest_stages() -> dict[str, Any]:
    """品种 → 生育期（结果期/采收期…）。"""
    out: dict[str, list[dict[str, str]]] = {}
    for name, t in care.PLANT_TRAITS.items():
        stages = list(t.get("stages") or K.PLANT_STAGES.get(name, ()))
        if not stages:
            continue
        out[name] = [
            {"id": s, "name": K.STAGES.get(s, {}).get("name", s),
             "focus": K.STAGES.get(s, {}).get("focus", ""),
             "tip": K.STAGES.get(s, {}).get("tip", "")}
            for s in stages
        ]
    return {"stages": out}


# ---------------------------------------------------------------- 养护方案辅助

def _profile_weather() -> dict[str, Any]:
    """用户档案里的住址 → 实时天气（weather.py 内部有 30 分钟缓存）。

    拿不到就返回 {"ok": False}，方案会自动降级成「品种 + 季节」的通用值。
    """
    try:
        prof = store.get_profile() or {}
    except Exception:      # noqa: BLE001
        prof = {}
    addr = str(prof.get("address") or "").strip()
    lat = float(prof.get("latitude") or 0.0)
    lon = float(prof.get("longitude") or 0.0)
    if not addr and not (lat and lon):
        return {"ok": False, "error": "档案里还没填住址"}
    try:
        return weather.fetch_weather(addr, lat or None, lon or None)
    except Exception as e:      # noqa: BLE001
        return {"ok": False, "error": f"天气查询失败：{e}"}


def _with_plans(items: list[dict[str, Any]],
                w: dict[str, Any] | None = None) -> list[dict[str, Any]]:
    """给每株植物挂上「今天怎么养」的方案（算出来的，不是存的）。"""
    weather_obj = w if w is not None else _profile_weather()
    out = []
    for it in items:
        sp = dict(it)
        try:
            sp["plan"] = care.compute_plan(sp, weather_obj)
        except Exception as e:      # noqa: BLE001
            sp["plan"] = {"error": str(e), "one_line": "方案计算失败"}
        out.append(sp)
    return out


@app.get("/api/overview")
def api_overview() -> dict[str, Any]:
    return store.overview()


# ================================================================
# 1. 植物花园
# ================================================================

@app.get("/api/specimens")
def api_list_specimens(status: str = "", q: str = "") -> dict[str, Any]:
    """植物列表。**每株都带上算好的养护方案**（今天浇不浇水 + 依据）。

    方案的输入是：品种习性 + 你住址的实时天气 + 季节 + 这株自己的记录。
    """
    w = _profile_weather()
    items = _with_plans(store.list_specimens(status=status, q=q), w)
    return {
        "items": items,
        "stats": store.specimen_stats(),
        "weather": ({k: w.get(k) for k in
                     ("ok", "location", "temp_c", "humidity", "condition",
                      "today_min_c", "today_max_c", "sun_hours", "source",
                      "precip_mm", "uv_index")} if w else {}),
        "style": care.suggest_style([i["plan"] for i in items if i.get("plan")]),
    }


@app.post("/api/specimens")
def api_create_specimen(data: dict[str, Any] = Body(...)) -> dict[str, Any]:
    if not str(data.get("name") or "").strip():
        raise HTTPException(status_code=400, detail="植物名称不能为空")
    sid = store.create_specimen(data)
    return {"ok": True, "id": sid, "item": store.get_specimen(sid)}


@app.get("/api/specimens/{sid}")
def api_get_specimen(sid: int) -> dict[str, Any]:
    sp = store.get_specimen(sid)
    if not sp:
        raise HTTPException(status_code=404, detail="找不到这株植物")
    recog = None
    if sp.get("ai_recog_id"):
        recog = store.get_recognition(int(sp["ai_recog_id"]))
    sp = _with_plans([sp])[0]      # 挂上今天算出来的养护方案
    return {
        "item": sp,
        "care_logs": store.list_care_logs(sid, 50),
        "health": store.list_health(sid, 50),
        "diaries": store.list_diaries(sid, 50),
        "tasks": [t for t in store.list_tasks() if t["specimen_id"] == sid],
        "issues": [i for i in store.list_issues() if i["specimen_id"] == sid],
        "recognition": recog,
    }


@app.patch("/api/specimens/{sid}")
def api_update_specimen(sid: int, data: dict[str, Any] = Body(...)) -> dict[str, Any]:
    if not store.get_specimen(sid):
        raise HTTPException(status_code=404, detail="找不到这株植物")
    before = store.get_specimen(sid) or {}
    changed = store.update_specimen(sid, data)
    item = store.get_specimen(sid)
    # 变更审计：以后再有「保存没生效」可以直接翻 hub_events 看到底该改没改
    try:
        from hub import db as _db
        _db.log_event(
            f"植物档案 #{sid} 更新：{('、'.join(changed) or '无变化')}",
            category="plant", detail=json.dumps(
                {k: {"from": before.get(k), "to": (item or {}).get(k)}
                 for k in changed}, ensure_ascii=False)[:1800],
        )
    except Exception:      # noqa: BLE001
        pass
    return {"ok": True, "item": item, "changed": changed,
            "received": sorted(data.keys())}


@app.get("/api/selftest/save")
def api_selftest_save() -> dict[str, Any]:
    """★ 保存自检：真的往库里写一遍、再读回来，逐字段告诉你能不能存。

    用来证明（也用来回归）「位置写入无法保存」这个问题已经不存在。
    测试植物会在结束时删掉，不污染数据。
    """
    probe = {
        "name": "__selftest__", "species": "Testus", "category": "观叶",
        "purchase_date": "2026-01-01", "location": "客厅南窗",
        "light": "明亮散射光", "water_freq": 7, "fert_freq": 30,
        "status": "健康", "height_cm": 42.5, "pot_size": "18cm",
        "note": "自检", "last_watered": "2026-11-20",
        "last_fertilized": "2026-11-01",
    }
    sid = store.create_specimen(probe)
    results = []
    try:
        for field, newval in {
            "name": "__selftest2__", "species": "Testus2", "category": "多肉",
            "purchase_date": "2026-02-02", "location": "书房北窗",
            "light": "半阴", "water_freq": 15, "fert_freq": 45,
            "status": "亚健康", "height_cm": 55.5, "pot_size": "26cm",
            "note": "自检2", "last_watered": "2026-11-26",
            "last_fertilized": "2026-11-10",
        }.items():
            store.update_specimen(sid, {field: newval})
            got = (store.get_specimen(sid) or {}).get(field)
            ok = (str(got) == str(newval)) or (
                isinstance(newval, (int, float)) and
                abs(float(got or 0) - float(newval)) < 1e-9)
            results.append({"field": field, "ok": ok,
                            "want": newval, "got": got})
    finally:
        store.delete_specimen_cascade(sid)
    bad = [r["field"] for r in results if not r["ok"]]
    return {"ok": not bad, "fields": len(results), "failed": bad,
            "results": results,
            "note": "test plant removed" if True else ""}


@app.delete("/api/specimens/{sid}")
def api_delete_specimen(sid: int, cascade: bool = True) -> dict[str, Any]:
    """删除一株植物。默认**级联删除**相关记录。

    ``cascade=false`` 时只删档案本身（关联记录会留下孤儿）。
    """
    sp = store.get_specimen(sid)
    if not sp:
        raise HTTPException(status_code=404, detail="找不到这株植物")
    if cascade:
        impact = store.delete_specimen_cascade(sid)
    else:
        impact = store.cascade_impact(sid)
        store.delete_specimen(sid)
    return {"ok": True, "impact": impact, "name": sp.get("name", "")}


@app.get("/api/specimens/{sid}/impact")
def api_specimen_impact(sid: int) -> dict[str, Any]:
    """删除前的影响预览：会连带删掉多少条记录。"""
    if not store.get_specimen(sid):
        raise HTTPException(status_code=404, detail="找不到这株植物")
    return {"impact": store.cascade_impact(sid)}


# ================================================================
# 1.5 养护方案（★ 智能核心：全部算出来，不让用户填）
# ================================================================

@app.post("/api/care/preview")
async def api_care_preview(data: dict[str, Any] = Body(...)) -> dict[str, Any]:
    """**录入向导第 3 步用**：还没保存，先按「品种 + 住址 + 天气」算出方案。

    传什么都不必填全 —— 只要有 plant_name / species / category，
    地址默认用档案里的住址。
    """
    w = None
    addr = str(data.get("address") or "").strip()
    if addr:
        try:
            w = await anyio.to_thread.run_sync(
                lambda: weather.fetch_weather(addr, None, None))
        except Exception:      # noqa: BLE001
            w = {"ok": False, "error": "天气查询失败"}
    if w is None:
        w = await anyio.to_thread.run_sync(_profile_weather)

    title = (str(data.get("name") or data.get("plant_name") or data.get("species") or "")
             or "新植物")
    probe = {
        "id": 0, "name": title,
        "species": str(data.get("species") or ""),
        "category": str(data.get("category") or ""),
        "location": str(data.get("location") or ""),
        # ★ 2026-11-30：栽培方式必须一起传下去，否则土培/水培算出来一样
        "cultivation": str(data.get("cultivation") or ""),
        "growth_goal": str(data.get("growth_goal") or ""),
        "water_freq": data.get("water_freq") or 0,
        "fert_freq": data.get("fert_freq") or 0,
        "pot_size": data.get("pot_size") or "",
        "height_cm": data.get("height_cm") or 0,
        "last_watered": data.get("last_watered") or "",
        "last_fertilized": data.get("last_fertilized") or "",
    }
    plan = care.compute_plan(probe, w)
    return {
        "ok": True,
        "plan": plan,
        "weather": ({k: w.get(k) for k in
                     ("ok", "location", "temp_c", "humidity", "condition",
                      "today_min_c", "today_max_c", "sun_hours", "source")}
                    if w else {}),
        "traits": {k: v for k, v in (care.find_traits(probe)[0].items())
                   if k in ("matched", "base_days", "fert_days", "fert_type",
                            "light_need", "humidity", "drought", "source")},
    }


@app.get("/api/care/plan/{sid}")
def api_care_plan(sid: int, address: str = "") -> dict[str, Any]:
    """重算某株的方案。``address`` 给了就按这个地址的天气算（对比用）。"""
    sp = store.get_specimen(sid)
    if not sp:
        raise HTTPException(status_code=404, detail="找不到这株植物")
    if address.strip():
        w = weather.fetch_weather(address.strip(), None, None)
    else:
        w = _profile_weather()
    return {"ok": True, "plan": care.compute_plan(sp, w)}


# ================================================================
# ★★ 2.0.2 · 养护建议（★ 2026-12-07 · 「建议太机械」的修复）
# ================================================================
# ★ 之前的建议是「浇水 + 8 天」「该施肥了」这种模板，
#   同一句话对所有植物都一样 → 用户说「太机械」。
# ★ 现在 advisor.advise() 按 **物种 / 季节 / 环境** 三轴差异化，
#   每条建议都带「为什么」+「怎么做」。

@app.get("/api/care/advice/{sid}")
def api_care_advice(sid: int) -> dict[str, Any]:
    """★ 给一株植物的**差异化**养护建议。"""
    sp = store.get_specimen(sid)
    if not sp:
        raise HTTPException(status_code=404, detail="找不到这株植物")
    w = _profile_weather()
    try:
        r = ADVISOR.advise(sp, weather=w)
    except Exception as e:      # noqa: BLE001
        raise HTTPException(status_code=500,
                            detail=f"建议生成失败：{type(e).__name__}: {e}") from e
    return {"ok": True, **r}


@app.get("/api/care/advice")
def api_care_advice_all() -> dict[str, Any]:
    """★ 全园建议（★ 首页「今天该做什么」用）。"""
    specs = store.list_specimens()
    w = _profile_weather()
    items = ADVISOR.advise_many(specs, weather=w)
    return {"ok": True, "items": items, "specimens": len(specs),
            "weather_ok": bool(w and w.get("ok"))}


@app.post("/api/care/simulate")
async def api_care_simulate(data: dict[str, Any] = Body(...)) -> dict[str, Any]:
    """**证明「建议真的随天气变」**：同一株植物，用指定天气算一遍。

    请求体：{"specimen_id": 1, "weather": {"temp_c": 33, "humidity": 40,
             "condition": "晴", "uv_index": 9, "today_min_c": 27,
             "today_max_c": 36, "precip_mm": 0}}
    可以同时传 ``variants``: [{"name":"热晴","weather":{...}}, ...] 做对比。
    """
    sid = int(data.get("specimen_id") or 0)
    sp = store.get_specimen(sid)
    if not sp:
        raise HTTPException(status_code=404, detail="找不到这株植物")
    variants = data.get("variants")
    if variants:
        out = []
        for v in variants:
            w = dict(v.get("weather") or {})
            w["ok"] = True
            w.setdefault("source", "simulate")
            out.append({"name": v.get("name") or "场景",
                        "plan": care.compute_plan(sp, w)})
        return {"ok": True, "variants": out}
    w = dict(data.get("weather") or {})
    w["ok"] = True
    w.setdefault("source", "simulate")
    return {"ok": True, "plan": care.compute_plan(sp, w)}


@app.get("/api/care/traits")
def api_care_traits(q: str = "") -> dict[str, Any]:
    """品种习性库（给前端做「手工选品种」的下拉 + 给用户看依据）。"""
    out = []
    for key, t in care.PLANT_TRAITS.items():
        if q and q not in key and not any(q in str(a) for a in t.get("aliases", ())):
            continue
        out.append({
            "name": key, "category": t.get("category"),
            "aliases": list(t.get("aliases", ())),
            "base_days": t.get("base_days"), "fert_days": t.get("fert_days"),
            "light_need": t.get("light_need"), "humidity": t.get("humidity"),
            "drought": t.get("drought"), "soil": t.get("soil"),
            "light_text": care.light_habit_text(t.get("light_need")),
            "risks": list(t.get("risks", ())),
        })
    return {"items": out, "count": len(out)}


# ================================================================
# 2. 今日待办 / 养护日历
# ================================================================

@app.get("/api/tasks")
def api_list_tasks(start: str = "", end: str = "", status: str = "") -> dict[str, Any]:
    return {
        "items": store.list_tasks(start=start, end=end, status=status),
        "today": store.today_tasks(),
        "overdue": store.overdue_tasks(),
    }


@app.post("/api/tasks")
def api_create_task(data: dict[str, Any] = Body(...)) -> dict[str, Any]:
    if not str(data.get("title") or "").strip():
        raise HTTPException(status_code=400, detail="待办标题不能为空")
    tid = store.create_task(data)
    return {"ok": True, "id": tid}


@app.patch("/api/tasks/{tid}")
def api_update_task(tid: int, data: dict[str, Any] = Body(...)) -> dict[str, Any]:
    if data.get("status"):
        st = str(data["status"])
        if st not in store.TASK_STATUSES:
            raise HTTPException(status_code=400, detail=f"状态非法：{st}")
        store.complete_task(tid, st)
        rest = {k: v for k, v in data.items() if k != "status"}
        if rest:
            store.update_task(tid, rest)
    else:
        store.update_task(tid, data)
    return {"ok": True}


@app.delete("/api/tasks/{tid}")
def api_delete_task(tid: int) -> dict[str, Any]:
    store.delete_task(tid)
    return {"ok": True}


# ================================================================
# 2.0.1 ★★ 批量操作：★ 一键完成 / 批量完成同类待办
# ================================================================

@app.post("/api/tasks/batch")
def api_batch_tasks(data: dict[str, Any] = Body(...)) -> dict[str, Any]:
    """★ 批量对待办做一件事。

    ★ 动作：
        complete   → 全部打卡完成（★ 走 check_in_task → 写养护记录 + 回写档案）
        undo       → 撤销打卡
        delete     → 删除
        defer      → 顺延 N 天（★ 默认顺延到明天）
        by_kind    → 全部完成某一种待办（★ 「把所有浇水的都完成」）

    ★ 入参：
        {"action":"complete", "ids":[1,2,3]}
        {"action":"complete", "kind":"浇水"}          ← ★ 只按类型
        {"action":"complete", "ids":[...], "kind":"浇水"}  ← ★ 两者都给 → 取交集
        {"action":"defer", "ids":[...], "days": 3}
    """
    action = str(data.get("action") or "complete").strip().lower()
    ids = data.get("ids")
    kind = str(data.get("kind") or "").strip()
    days = int(data.get("days") or 1)

    # ★ 收集目标任务
    targets: list[int] = []
    if isinstance(ids, list):
        targets = [int(x) for x in ids if str(x).strip().isdigit()]
    if kind:
        # ★ 按类型选：★ 扫今天的 + 逾期的待办
        pool = list(store.today_tasks()) + list(store.overdue_tasks())
        by_kind = [t for t in pool if str(t.get("kind") or "") == kind]
        if targets:
            ts = set(targets)
            by_kind = [t for t in by_kind if int(t.get("id") or 0) in ts]
        targets = [int(t["id"]) for t in by_kind if t.get("id")]
    if not targets:
        return {"ok": True, "count": 0, "message": "没有匹配的待办"}

    done, failed = 0, []
    # ★★★ 「complete」走**批量事务**（★ 2026-12-07 修「一键处理」报错）
    #   原来逐条 check_in_task() → 每条 5 次 db.execute() = 5 个独立事务
    #   → 317 条 = 1585 个事务 → 369 秒 + `database is locked` 报错。
    #   现在 check_in_batch() 共用一个连接、一次 commit → 秒级完成。
    if action == "complete" and targets:
        batch = store.check_in_batch(targets)
        done = int(batch.get("count") or 0)
        failed = list(batch.get("failed") or [])
        return {"ok": True, "count": done, "failed": failed,
                "action": action, "kind": kind,
                "skipped": batch.get("skipped") or [],
                "elapsed": batch.get("elapsed"),
                "message": (f"完成 {done} 项"
                            + (f"，跳过 {len(batch.get('skipped') or [])} 项"
                               if batch.get("skipped") else "")
                            + (f"，失败 {len(failed)} 项" if failed else ""))}

    for tid in targets:
        try:
            if action == "undo":
                store.undo_check_in(tid)
            elif action == "delete":
                store.delete_task(tid)
            elif action == "defer":
                import datetime as _dt
                _d = _dt.date.fromisoformat(store.today()) + _dt.timedelta(days=days)
                store.update_task(tid, {"planned_on": _d.isoformat(),
                                        "status": "待办"})
            else:
                raise HTTPException(status_code=400, detail=f"未知动作：{action}")
            done += 1
        except Exception as e:  # ★ 单条失败不打断整批
            failed.append({"id": tid, "error": str(e)})
    return {"ok": True, "count": done, "failed": failed,
            "action": action, "kind": kind}


@app.post("/api/specimens/batch")
def api_batch_specimens(data: dict[str, Any] = Body(...)) -> dict[str, Any]:
    """★ 批量对植物做一件事（★ 框选植物后的批量操作）。

    ★ 动作：
        water      → 全部浇水（★ 写养护记录 + 回写 last_watered）
        fertilize  → 全部施肥
        check      → 全部生成「检查病虫害」待办
        plan       → 全部生成养护计划
        note       → 批量加备注
    """
    action = str(data.get("action") or "").strip().lower()
    ids = data.get("ids")
    if not isinstance(ids, list) or not ids:
        raise HTTPException(status_code=400, detail="没有选中植物")
    sids = []
    for x in ids:
        try:
            sids.append(int(x))
        except (TypeError, ValueError):
            continue
    if not sids:
        raise HTTPException(status_code=400, detail="没有选中植物")

    done, failed = 0, []
    for sid in sids:
        try:
            spec = store.get_specimen(sid)
            if not spec:
                failed.append({"id": sid, "error": "找不到植物"})
                continue
            name = str(spec.get("name") or spec.get("species") or "植物")
            if action == "water":
                store.create_care_log({"specimen_id": sid, "type": "浇水",
                                       "note": "批量浇水"})
            elif action == "fertilize":
                store.create_care_log({"specimen_id": sid, "type": "施肥",
                                       "note": "批量施肥"})
            elif action == "check":
                store.create_task({
                    "title": f"检查病虫害 · {name}",
                    "kind": "检查",
                    "specimen_id": sid,
                    "planned_on": store.today(),
                    "note": "批量巡检",
                })
            elif action == "plan":
                store.create_task({
                    "title": f"生成养护计划 · {name}",
                    "kind": "其它",
                    "specimen_id": sid,
                    "planned_on": store.today(),
                    "note": "批量生成",
                })
            elif action == "note":
                store.update_specimen(sid, {"note": str(data.get("note") or "")})
            else:
                raise HTTPException(status_code=400, detail=f"未知动作：{action}")
            done += 1
        except Exception as e:
            failed.append({"id": sid, "error": str(e)})
    return {"ok": True, "count": done, "failed": failed, "action": action}


# ================================================================
# 2.1 ★★ 养护日程：把「今天算出来的方案」摊平成未来 N 天的待办
# ================================================================

@app.post("/api/care/schedule")
def api_care_schedule(data: dict[str, Any] = Body(default={})) -> dict[str, Any]:
    """★ 生成养护日程：为某株（或全部）生成未来 N 天的待办并写入 ``plant_tasks``。

    请求体（都可省��：
        {"specimen_id": 3,     # 省掉 = 全部植物
         "days": 30,           # 生成多少天（1~180）
         "dry_run": false,     # true = 只预览不落库
         "replace": false}     # true = 先清掉该株窗口内的旧待办

    返回：
        {"ok": true,
         "dry_run": false,
         "created": 42, "updated": 7, "skipped": 3,
         "by_kind": {"浇水": 20, "施肥": 6, ...},
         "items": [...],          # 计划写入的待办（dry_run 时也返回）
         "specimens": 14}

    ★ **幂等**：幂等键 = (specimen_id, kind, planned_on)。
      已存在的待办只刷新标题/依据，**不新建**；已完成的待办不动。
      所以反复点「生成养护计划」不会把日历刷爆。
    """
    days = int(data.get("days") or 30)
    days = max(1, min(180, days))
    sid = data.get("specimen_id")
    dry_run = bool(data.get("dry_run"))
    replace = bool(data.get("replace"))

    specimens = store.list_specimens()
    if sid:
        sid = int(sid)
        specimens = [s for s in specimens if int(s.get("id") or 0) == sid]
        if not specimens:
            raise HTTPException(status_code=404, detail="找不到这株植物")

    w = _profile_weather()

    created = 0
    updated = 0
    skipped = 0
    all_items: list[dict[str, Any]] = []
    milestones: list[dict[str, Any]] = []

    for sp in specimens:
        try:
            items = schedule.build_schedule(sp, days=days, weather=w)
        except Exception as e:      # noqa: BLE001
            print(f"[plant] {sp.get('name')} 生成日程失败：{e}")
            continue
        for it in items:
            # ★ 分流：窗口内的 → 进日历；窗口外的 → 远期计划
            if it.get("beyond_window"):
                milestones.append(it)
            else:
                all_items.append(it)

    if replace and not dry_run:
        _clear_window(specimens, days)

    for it in all_items:
        if dry_run:
            continue
        _, is_new = store.upsert_task({
            "specimen_id": it["specimen_id"],
            "title": it["title"],
            "kind": it["kind"],
            "planned_on": it["planned_on"],
            "status": "待办",
            "note": it["why"] or it["note"],
        })
        if is_new:
            created += 1
        else:
            updated += 1

    summary = schedule.schedule_summary(all_items)
    ms_summary = schedule.schedule_summary(milestones)
    return {
        "ok": True,
        "dry_run": dry_run,
        "days": days,
        "specimens": len(specimens),
        "created": created,
        "updated": updated,
        "skipped": skipped,
        "by_kind": summary["by_kind"],
        "total": summary["total"],
        "first_on": summary["first_on"],
        "last_on": summary["last_on"],
        "items": all_items[:400],
        # ★ 远期计划（不进日历）：下一个换盆窗口 / 恢复施肥日
        "milestones": milestones[:200],
        "milestone_by_kind": ms_summary["by_kind"],
        "weather_ok": bool(w and w.get("ok")),
    }


def _clear_window(specimens: list[dict[str, Any]], days: int) -> None:
    """清掉这些植物窗口内**还没完成**的自动待办（供 replace 模式用）。"""
    from datetime import date, timedelta
    start = date.today().isoformat()
    end = (date.today() + timedelta(days=days)).isoformat()
    ids = [int(s.get("id") or 0) for s in specimens]
    if not ids:
        return
    marks = ",".join(["?"] * len(ids))
    db.execute(
        f"DELETE FROM plant_tasks WHERE specimen_id IN ({marks}) "
        f"AND status='待办' AND planned_on BETWEEN ? AND ?",
        tuple(ids) + (start, end))


@app.get("/api/care/schedule/preview")
def api_care_schedule_preview(specimen_id: int = 0, days: int = 30) -> dict[str, Any]:
    """预览日程（不落库）—— 前端「生成前先看一眼」用。"""
    days = max(1, min(180, int(days or 30)))
    specimens = store.list_specimens()
    if specimen_id:
        specimens = [s for s in specimens
                      if int(s.get("id") or 0) == int(specimen_id)]
    w = _profile_weather()
    items: list[dict[str, Any]] = []
    milestones: list[dict[str, Any]] = []
    for sp in specimens:
        try:
            built = schedule.build_schedule(sp, days=days, weather=w)
        except Exception:      # noqa: BLE001
            continue
        for it in built:
            (milestones if it.get("beyond_window") else items).append(it)
    summary = schedule.schedule_summary(items)
    ms_summary = schedule.schedule_summary(milestones)
    return {"ok": True, "items": items[:400], "milestones": milestones[:200],
            "milestone_by_kind": ms_summary["by_kind"], **summary}


# ================================================================
# 2.2 ★★ 打卡闭环
# ================================================================

@app.post("/api/tasks/{tid}/checkin")
def api_task_checkin(tid: int, data: dict[str, Any] = Body(default={})) -> dict[str, Any]:
    """★ 打卡：完成任务 + 写养护记录 + 回写 ``last_watered`` / ``last_fertilized``。

    这是「养护计划 → 日历 → 待办 → 打卡」闭环的收口：
        打卡后档案里的「最近一次浇水」变了 → 下次算出来的
        「距上次浇水 N 天 / 下次该浇哪天」也跟着变。

    请求体（都可省）：
        {"amount": "200ml", "note": "浇透了", "happened_on": "2026-12-04"}
    """
    amount = str(data.get("amount") or "")
    note = str(data.get("note") or "")
    happened = str(data.get("happened_on") or "")
    res = store.check_in_task(tid, amount=amount, note=note, happened_on=happened)
    if not res.get("ok"):
        raise HTTPException(status_code=404, detail=str(res.get("error") or "打卡失败"))
    return res


@app.post("/api/tasks/{tid}/undo")
def api_task_undo(tid: int) -> dict[str, Any]:
    """★ 撤销打卡：任务退回「待办」，撤销写下的养护记录，恢复档案的「最近一次」。"""
    res = store.undo_check_in(tid)
    if not res.get("ok"):
        raise HTTPException(status_code=404, detail=str(res.get("error") or "撤销失败"))
    return res


@app.get("/api/care/streak")
def api_care_streak() -> dict[str, Any]:
    """★ 打卡激励：连续打卡天数 / 本周完成率 / 历史最长。"""
    return {"ok": True, **store.checkin_streak()}


# ================================================================
# 2.3 ★★ 病虫害档案：把 CarePlan 的 pest_warnings 落成 plant_issues
# ================================================================

@app.post("/api/care/pest-issues")
def api_care_pest_issues(data: dict[str, Any] = Body(default={})) -> dict[str, Any]:
    """★ 从养护方案里找出病虫害风险，自动建立**病虫害档案**。

    请求体：
        {"specimen_id": 3,     # 省掉 = 全部植物
         "auto": true}         # true = 立刻落库；false = 只返回待建清单

    ★ 幂等：同一株 + 同一病虫害类型已有**未解决**的档案 → 跳过，不重复建。
    """
    sid = data.get("specimen_id")
    auto = bool(data.get("auto"))
    specimens = store.list_specimens()
    if sid:
        sid = int(sid)
        specimens = [s for s in specimens if int(s.get("id") or 0) == sid]

    w = _profile_weather()
    created = 0
    skipped = 0
    candidates: list[dict[str, Any]] = []

    for sp in specimens:
        try:
            plan = care.compute_plan(sp, w)
        except Exception:      # noqa: BLE001
            continue
        warnings = plan.get("pest_warnings") or []
        advice = plan.get("pest_advice") or []
        if not warnings:
            continue
        amap = {str(a.get("key")): a for a in advice}
        for warn in warnings:
            key = str(warn.get("key") or "")
            name = str(warn.get("name") or key)
            a = amap.get(key) or {}
            steps = [str(s) for s in (a.get("steps") or [])]
            prevent = [str(s) for s in (a.get("prevent") or [])]
            plan_text = "；".join(steps[:4]) if steps else str(a.get("medicine") or "")
            symptom = "；".join(prevent[:2]) if prevent else ""

            # 幂等：已有未解决的同类档案 → 跳过
            exists = db.query_one(
                "SELECT id FROM plant_issues WHERE IFNULL(specimen_id,0)=? "
                "AND pest=? AND status!='已解决' LIMIT 1",
                (int(sp.get("id") or 0), name))
            item = {
                "specimen_id": int(sp.get("id") or 0),
                "plant_name": sp.get("name"),
                "pest": name,
                "severity": str(warn.get("severity") or "轻微"),
                "symptom": symptom,
                "plan": plan_text,
                "title": f"{sp.get('name')} · {name} 风险",
                "exists": bool(exists),
            }
            candidates.append(item)
            if exists:
                skipped += 1
                continue
            if auto:
                store.create_issue({
                    "specimen_id": item["specimen_id"],
                    "title": item["title"],
                    "pest": name,
                    "part": "叶片",
                    "severity": item["severity"],
                    "symptom": symptom,
                    "plan": plan_text,
                    "status": "待处理",
                    "photo": "",
                })
                created += 1

    return {"ok": True, "auto": auto, "created": created, "skipped": skipped,
            "candidates": candidates}


@app.get("/api/calendar")
def api_calendar(month: str = "") -> dict[str, Any]:
    """养护日历：返回某月的每一天 + 当天的计划。"""
    if not month:
        month = store.today()[:7]
    try:
        year, mon = (int(x) for x in month.split("-")[:2])
        ndays = _calendar.monthrange(year, mon)[1]
    except (ValueError, TypeError):
        raise HTTPException(status_code=400, detail="月份格式应为 YYYY-MM")

    start = f"{month}-01"
    end = f"{month}-{ndays:02d}"
    tasks = store.list_tasks(start=start, end=end)

    by_day: dict[str, list[dict[str, Any]]] = {}
    for t in tasks:
        by_day.setdefault(t["planned_on"], []).append(t)

    days = []
    for d in range(1, ndays + 1):
        ds = f"{month}-{d:02d}"
        days.append({"date": ds, "day": d, "tasks": by_day.get(ds, [])})

    # 本月尚未完成、但已过期的，挂到今天的格子上
    overdue = store.overdue_tasks()
    return {
        "month": month,
        "days": days,
        "weekday_first": _calendar.monthrange(year, mon)[0],   # 0=周一
        "overdue": overdue,
        "summary": {
            "total": len(tasks),
            "done": sum(1 for t in tasks if t["status"] == "已完成"),
            "pending": sum(1 for t in tasks if t["status"] == "待办"),
            "overdue": len(overdue),
        },
    }


# ================================================================
# 3. 健康观察
# ================================================================

@app.get("/api/health")
def api_list_health(specimen_id: int | None = None) -> dict[str, Any]:
    return {"items": store.list_health(specimen_id)}


@app.post("/api/health")
def api_create_health(data: dict[str, Any] = Body(...)) -> dict[str, Any]:
    sid = data.get("specimen_id")
    if not sid:
        raise HTTPException(status_code=400, detail="请选择要观察的植物")
    hid = store.create_health(data)
    return {"ok": True, "id": hid, "item": store.list_health(sid)[0]
            if store.list_health(sid) else None}


@app.delete("/api/health/{hid}")
def api_delete_health(hid: int) -> dict[str, Any]:
    store.delete_health(hid)
    return {"ok": True}


# ================================================================
# 4. 成长日记
# ================================================================

@app.get("/api/diaries")
def api_list_diaries(specimen_id: int | None = None) -> dict[str, Any]:
    return {"items": store.list_diaries(specimen_id)}


@app.post("/api/diaries")
def api_create_diary(data: dict[str, Any] = Body(...)) -> dict[str, Any]:
    did = store.create_diary(data)
    return {"ok": True, "id": did}


@app.delete("/api/diaries/{did}")
def api_delete_diary(did: int) -> dict[str, Any]:
    store.delete_diary(did)
    return {"ok": True}


# ================================================================
# 5. 养护记录
# ================================================================

@app.get("/api/care-logs")
def api_list_care(specimen_id: int | None = None) -> dict[str, Any]:
    return {"items": store.list_care_logs(specimen_id)}


@app.post("/api/care-logs")
def api_create_care(data: dict[str, Any] = Body(...)) -> dict[str, Any]:
    cid = store.create_care_log(data)
    return {"ok": True, "id": cid}


@app.delete("/api/care-logs/{cid}")
def api_delete_care(cid: int) -> dict[str, Any]:
    store.delete_care_log(cid)
    return {"ok": True}


# ================================================================
# 6. 问题记录
# ================================================================

@app.get("/api/issues")
def api_list_issues(status: str = "") -> dict[str, Any]:
    return {"items": store.list_issues(status)}


@app.post("/api/issues")
def api_create_issue(data: dict[str, Any] = Body(...)) -> dict[str, Any]:
    iid = store.create_issue(data)
    return {"ok": True, "id": iid}


@app.patch("/api/issues/{iid}")
def api_update_issue(iid: int, data: dict[str, Any] = Body(...)) -> dict[str, Any]:
    store.update_issue(iid, data)
    return {"ok": True}


@app.delete("/api/issues/{iid}")
def api_delete_issue(iid: int) -> dict[str, Any]:
    store.delete_issue(iid)
    return {"ok": True}


# ================================================================
# 7. 知识卡
# ================================================================

@app.get("/api/knowledge")
def api_list_knowledge(q: str = "", category: str = "") -> dict[str, Any]:
    return {"items": store.list_knowledge(q=q, category=category)}


@app.post("/api/knowledge")
def api_create_knowledge(data: dict[str, Any] = Body(...)) -> dict[str, Any]:
    kid = store.create_knowledge(data)
    return {"ok": True, "id": kid}


@app.patch("/api/knowledge/{kid}")
def api_update_knowledge(kid: int, data: dict[str, Any] = Body(...)) -> dict[str, Any]:
    store.update_knowledge(kid, data)
    return {"ok": True}


@app.delete("/api/knowledge/{kid}")
def api_delete_knowledge(kid: int) -> dict[str, Any]:
    store.delete_knowledge(kid)
    return {"ok": True}


# ================================================================
# 8. 养花报告
# ================================================================

@app.get("/api/reports")
def api_list_reports() -> dict[str, Any]:
    return {"items": store.list_reports()}


@app.get("/api/reports/{rid}")
def api_get_report(rid: int) -> dict[str, Any]:
    r = store.get_report(rid)
    if not r:
        raise HTTPException(status_code=404, detail="找不到这份报告")
    return r


@app.post("/api/reports/generate")
async def api_generate_report(data: dict[str, Any] = Body(default={})) -> dict[str, Any]:
    """用工作台统一模型层生成一份周期报告。"""
    period = str(data.get("period") or "最近30天")
    if period not in store.PERIODS:
        raise HTTPException(status_code=400, detail=f"未知周期：{period}")
    try:
        report = await ai_helper.generate_report(period)
    except ai_helper.PlantAIError as e:
        raise HTTPException(status_code=502, detail=str(e))
    return report


@app.delete("/api/reports/{rid}")
def api_delete_report(rid: int) -> dict[str, Any]:
    store.delete_report(rid)
    return {"ok": True}


# ================================================================
# AI 能力
# ================================================================

@app.post("/api/ai/consult")
async def api_ai_consult(data: dict[str, Any] = Body(...)) -> dict[str, Any]:
    """养护咨询（知识卡模块用）。"""
    q = str(data.get("question") or "")
    sid = data.get("specimen_id")
    kn = _match_knowledge(q)
    try:
        return await ai_helper.consult(q, sid, kn)
    except ai_helper.PlantAIError as e:
        raise HTTPException(status_code=502, detail=str(e))


@app.post("/api/ai/consult-context")
async def api_ai_consult_context(data: dict[str, Any] = Body(...)) -> dict[str, Any]:
    """★ 首页 AI 养护顾问：带上当前植物档案 + 当地天气，回答更有针对性。"""
    q = str(data.get("question") or "")
    if not q.strip():
        raise HTTPException(status_code=400, detail="问题不能为空")
    sid = data.get("specimen_id")
    address = str(data.get("address") or "").strip()
    if not address:
        prof = store.get_profile()
        if prof:
            address = (prof.get("address") or "").strip()
    try:
        return await ai_helper.consult_with_context(q, sid, address)
    except ai_helper.PlantAIError as e:
        raise HTTPException(status_code=502, detail=str(e))


@app.post("/api/ai/diagnose")
async def api_ai_diagnose(data: dict[str, Any] = Body(...)) -> dict[str, Any]:
    """★ 智能诊断（2026-11-30）。

    本地病虫害库先筛出「确定的部分」，AI 再结合品种/栽培方式/生育期/天气
    给「因地制宜的部分」。返回两段：
        local_matches  本地库命中的病虫害 + 标准处理步骤
        ai_text        AI 的针对性结论
    """
    symptoms = str(data.get("symptoms") or "").strip()
    sid = data.get("specimen_id")
    photo = data.get("photo") or None
    address = str(data.get("address") or "").strip()
    if not address:
        prof = store.get_profile()
        if prof:
            address = (prof.get("address") or "").strip()
    if not symptoms and not photo:
        raise HTTPException(status_code=400, detail="请写症状描述或上传照片")
    try:
        return await ai_helper.smart_diagnose(
            symptoms, sid, photo=photo, address=address)
    except ai_helper.PlantAIError as e:
        raise HTTPException(status_code=502, detail=str(e))


@app.post("/api/ai/ask/stream")
async def api_ask_stream(data: dict[str, Any] = Body(...)):
    """★ 流式养护问答（SSE）。"""
    q = str(data.get("question") or "").strip()
    if not q:
        raise HTTPException(status_code=400, detail="问题不能为空")
    sid = data.get("specimen_id")
    address = str(data.get("address") or "").strip()
    if not address:
        prof = store.get_profile()
        if prof:
            address = (prof.get("address") or "").strip()

    async def gen():
        try:
            async for piece in ai_helper.consult_stream(q, sid):
                if piece:
                    yield ai_service.sse_line({"type": "delta", "text": piece})
            yield ai_service.sse_line({"type": "done"})
        except ai_helper.PlantAIError as e:
            yield ai_service.sse_line({"type": "error", "message": str(e)})
        except Exception as e:      # noqa: BLE001
            yield ai_service.sse_line(
                {"type": "error", "message": f"{type(e).__name__}: {e}"})

    return StreamingResponse(gen(), media_type="text/event-stream",
                              headers=ai_service.sse_headers())


@app.post("/api/ai/ask")
async def api_ai_ask(data: dict[str, Any] = Body(...)) -> dict[str, Any]:
    """★ 智能问答（带完整档案上下文）。

    和 /api/ai/consult 的区别：这里会把
    品种习性 + 栽培方式 + 生育期 + 病虫害 + 天气 一起给模型，
    所以问「我的柠檬树怎么不结果」能得到针对性的回答。
    """
    q = str(data.get("question") or "").strip()
    if not q:
        raise HTTPException(status_code=400, detail="问题不能为空")
    sid = data.get("specimen_id")
    address = str(data.get("address") or "").strip()
    if not address:
        prof = store.get_profile()
        if prof:
            address = (prof.get("address") or "").strip()
    try:
        return await ai_helper.consult_with_context(q, sid, address)
    except ai_helper.PlantAIError as e:
        raise HTTPException(status_code=502, detail=str(e))


def _match_knowledge(question: str) -> list[dict[str, Any]]:
    """按关键词给知识卡排序，把最相关的几条挑出来当上下文。"""
    allk = store.list_knowledge()
    if not allk:
        return []
    q = question.strip()
    if not q:
        return allk[:3]
    # 中文按 2-gram 切，英文/数字按词切
    words = set()
    for ch in q:
        if ch.isalnum() and ch.isascii():
            continue
        words.add(ch)
    for i in range(len(q) - 1):
        words.add(q[i:i + 2])
    scored = []
    for k in allk:
        hay = f"{k['title']} {k['body']} {k['tags']} {k['category']}"
        score = sum(1 for w in words if w and w in hay)
        scored.append((score, k))
    scored.sort(key=lambda x: -x[0])
    hits = [k for s, k in scored if s > 0]
    return hits[:4] or allk[:3]


@app.post("/api/ai/advice")
async def api_ai_advice(data: dict[str, Any] = Body(...)) -> dict[str, Any]:
    """健康观察的 AI 建议。"""
    symptoms = str(data.get("symptoms") or "")
    if not symptoms.strip():
        raise HTTPException(status_code=400, detail="请先填写症状描述")
    try:
        text = await ai_helper.analyze_photo_advice(
            symptoms, str(data.get("level") or "健康"), data.get("specimen_id"))
    except ai_helper.PlantAIError as e:
        raise HTTPException(status_code=502, detail=str(e))
    return {"advice": text}


@app.get("/api/ai/health")
async def api_ai_health() -> dict[str, Any]:
    return {"providers": await ai_helper.health_snapshot()}


# ================================================================
# 照片上传
# ================================================================

_ALLOWED = {".png", ".jpg", ".jpeg", ".webp", ".gif"}


@app.post("/api/upload")
async def api_upload(file: UploadFile = File(...)) -> dict[str, Any]:
    paths.ensure_dirs()
    ext = Path(file.filename or "").suffix.lower()
    if ext not in _ALLOWED:
        raise HTTPException(status_code=400,
                            detail=f"只支持 {'、'.join(sorted(_ALLOWED))} 格式")
    safe = f"{os.getpid()}_{abs(hash(file.filename)) % 100000}{ext}"
    dest = paths.upload_path(safe)
    data = await file.read()
    if len(data) > 8 * 1024 * 1024:
        raise HTTPException(status_code=400, detail="图片不能超过 8MB")
    dest.write_bytes(data)
    return {"ok": True, "name": safe, "url": f"/uploads/{safe}"}


# ================================================================
# ★ 智能录入：上传照片 → 识别植物 + 土壤 → 结合天气给建议
# ================================================================

_MEDIA_TYPES = {
    ".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg",
    ".webp": "image/webp", ".gif": "image/gif",
}


@app.post("/api/ai/recognize")
async def api_ai_recognize(
    file: UploadFile = File(...),
    address: str = Form(""),
    latitude: float = Form(0.0),
    longitude: float = Form(0.0),
) -> dict[str, Any]:
    """★ 智能识别：一张照片 → 植物品种 + 土壤状态 + 针对性养护建议。

    住址可选：给了就查当地天气并注入建议；
    不给也能用（退化成通用建议）。
    """
    ext = Path(file.filename or "").suffix.lower()
    if ext not in _ALLOWED:
        raise HTTPException(status_code=400,
                            detail=f"只支持 {'、'.join(sorted(_ALLOWED))} 格式")
    data = await file.read()
    if not data:
        raise HTTPException(status_code=400, detail="图片是空的")
    if len(data) > 8 * 1024 * 1024:
        raise HTTPException(status_code=400, detail="图片不能超过 8MB")

    # 住址：没填就用档案里的
    addr = (address or "").strip()
    lat = float(latitude or 0.0)
    lon = float(longitude or 0.0)
    if not addr and not (lat and lon):
        prof = store.get_profile()
        if prof:
            addr = (prof.get("address") or "").strip()
            lat = float(prof.get("latitude") or 0.0)
            lon = float(prof.get("longitude") or 0.0)

    # 顺手把照片存下来（识别成功后作为封面照候选）
    paths.ensure_dirs()
    safe = f"ai_{int(time.time())}_{abs(hash(file.filename)) % 100000}{ext}"
    paths.upload_path(safe).write_bytes(data)

    try:
        result = await ai_helper.recognize_plant(
            data,
            media_type=_MEDIA_TYPES.get(ext, "image/png"),
            address=addr,
            latitude=lat or None,
            longitude=lon or None,
            photo_name=safe,
        )
    except ai_helper.PlantAIError as e:
        raise HTTPException(status_code=502, detail=str(e))
    result["photo"] = safe
    return result


@app.get("/api/ai/recognitions")
def api_list_recognitions(specimen_id: int | None = None) -> dict[str, Any]:
    return {"items": store.list_recognitions(specimen_id)}


# ================================================================
# 用户档案（住址等）
# ================================================================

@app.get("/api/profile")
def api_get_profile() -> dict[str, Any]:
    prof = store.get_profile()
    # ★「养护风格」不再是用户选的，而是由这批植物 + 当地天气算出来的系统建议
    try:
        w = _profile_weather()
        items = _with_plans(store.list_specimens(), w)
        style = care.suggest_style([i["plan"] for i in items if i.get("plan")])
        style["plants"] = len(items)
        style["weather_ok"] = bool(w and w.get("ok"))
    except Exception as e:      # noqa: BLE001
        style = {"style": "", "basis": [], "detail": f"暂时算不出来：{e}"}
    return {"profile": prof or {}, "style_suggestion": style}


@app.put("/api/profile")
async def api_save_profile(data: dict[str, Any] = Body(...)) -> dict[str, Any]:
    """保存用户档案。

    给了地址但没给坐标时，顺手做一次地理编码把坐标补上
    （这样以后查天气更快更准）。

    ★ 2026-11-30：只有**请求体里真的带了** address / 坐标才写，
      别的一律保留原值（store.save_profile 现在是合并语义）。
      原来这里无条件写 ``payload["address"] = addr``，地址传空就把
      已有的住址和地理坐标一起冲掉了 —— 用户反馈「位置写入无法保存」。
    """
    payload = dict(data)
    if "address" in payload:
        addr = str(payload.get("address") or "").strip()
        payload["address"] = addr
        lat = float(payload.get("latitude") or 0)
        lon = float(payload.get("longitude") or 0)
        if addr and (not lat or not lon):
            try:
                import anyio
                geo = await anyio.to_thread.run_sync(lambda: weather.geocode(addr))
                if geo.get("ok"):
                    lat = float(geo.get("latitude") or 0)
                    lon = float(geo.get("longitude") or 0)
                    payload["city"] = payload.get("city") or geo.get("name") or ""
            except Exception:      # noqa: BLE001
                pass
        payload["latitude"] = lat
        payload["longitude"] = lon
    pid = store.save_profile(payload)
    return {"ok": True, "id": pid, "profile": store.get_profile()}


# ================================================================
# 天气
# ================================================================

@app.get("/api/weather")
async def api_weather(address: str = "", latitude: float = 0.0,
                      longitude: float = 0.0) -> dict[str, Any]:
    """查当地天气（免密钥公开 API）。"""
    addr = address.strip()
    lat = float(latitude or 0.0)
    lon = float(longitude or 0.0)
    if not addr and not (lat and lon):
        prof = store.get_profile()
        if prof:
            addr = (prof.get("address") or "").strip()
            lat = float(prof.get("latitude") or 0.0)
            lon = float(prof.get("longitude") or 0.0)
    if not addr and not (lat and lon):
        raise HTTPException(status_code=400, detail="没有住址，也没有经纬度")
    try:
        import anyio
        w = await anyio.to_thread.run_sync(
            lambda: weather.fetch_weather(addr, lat or None, lon or None))
    except Exception as e:      # noqa: BLE001
        raise HTTPException(status_code=502, detail=f"天气查询失败：{e}")
    if not w.get("ok"):
        raise HTTPException(status_code=502,
                            detail=w.get("error") or "天气查询失败")
    w["summary"] = weather.weather_summary(w)
    return w


# ================================================================
# 前端静态资源
# ================================================================

def _asset_version() -> str:
    """静态资源版本号 = 各文件 mtime 之和。

    ★ 为什么要有：没有版本号时，浏览器会继续用缓存里的旧 app.js，
    改了代码/修了字段用户看到的还是老表单 —— 表现出来就像「保存不生效」。
    """
    total = 0
    # ★ 共享层也纳入版本号：改了 v5-flat.css 之类也要破缓存，
    #   否则浏览器继续用旧的（曾经表现为「扁平化没生效」）。
    for name in ("app.js", "style.css",
                 "v5-tokens.css", "v5-themes.css", "v5-core.css",
                 "v5-flat.css", "v5-ai.css"):
        f = paths.WEB_DIR / name
        try:
            total += int(f.stat().st_mtime)
        except OSError:
            pass
    return str(total or int(time.time()))


@app.get("/")
def index() -> HTMLResponse:
    html = paths.WEB_DIR / "index.html"
    if not html.exists():
        raise HTTPException(status_code=500, detail="前端页面缺失")
    body = html.read_text(encoding="utf-8")
    body = body.replace("__ASSET_V__", _asset_version())
    return HTMLResponse(body, headers={"Cache-Control": "no-cache"})


if paths.UPLOAD_DIR.exists():
    app.mount("/uploads", StaticFiles(directory=str(paths.UPLOAD_DIR)),
              name="uploads")

if paths.WEB_DIR.exists():
    app.mount("/static", StaticFiles(directory=str(paths.WEB_DIR)), name="static")


# ---------------------------------------------------------------- 启动

def main() -> int:
    ap = argparse.ArgumentParser(description=f"{APP_NAME} · 工作台服务")
    ap.add_argument("--port", type=int,
                    default=int(os.environ.get("PLANT_PORT", str(paths.DEFAULT_PORT))))
    ap.add_argument("--host", default=os.environ.get("PLANT_HOST", "127.0.0.1"))
    ap.add_argument("--reload", action="store_true")
    args = ap.parse_args()

    try:
        from hub import paths as hub_paths
        hub_paths.load_env()
    except Exception:
        pass

    import uvicorn
    print(f"🌿 {APP_NAME} → http://{args.host}:{args.port}")
    uvicorn.run(app, host=args.host, port=args.port,
                log_level="info", reload=args.reload)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
