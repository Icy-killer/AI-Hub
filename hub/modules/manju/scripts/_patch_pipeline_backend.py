#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""给 manju/server.py 加「流水线可视化 + 生图联动」需要的路由。

★ 用精确字符串替换，不整文件重写。
★ 风格照抄现有手写路由（``if path == "..."``）。
"""
from __future__ import annotations

import re
from pathlib import Path

TARGET = Path(__file__).resolve().parent.parent / "server.py"
src = TARGET.read_text(encoding="utf-8")
orig = src

# ---------------------------------------------------------------- 1. 工具函数

HELPERS = '''
# ---------------------------------------------------------------- 生图联动

#: 本地生图模块的服务地址（同一个工作台里跑着）
IMAGEGEN_BASE = "http://127.0.0.1:8916"


def _imagegen_get(path: str, timeout: int = 8) -> dict[str, Any]:
    """问生图模块要一个 JSON（风格列表 / 模型列表）。失败返回空 dict。"""
    import urllib.request
    url = IMAGEGEN_BASE + path
    try:
        with urllib.request.urlopen(url, timeout=timeout) as r:
            return json.loads(r.read().decode("utf-8"))
    except Exception as e:      # noqa: BLE001 - 生图模块没起不该拖垮漫剧
        return {"ok": False, "error": str(e)}


def _imagegen_post(path: str, body: dict[str, Any],
                   timeout: int = 20) -> dict[str, Any]:
    """给生图模块提交一个 JSON 任务。"""
    import urllib.request
    url = IMAGEGEN_BASE + path
    data = json.dumps(body or {}, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(
        url, data=data, method="POST",
        headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return json.loads(r.read().decode("utf-8"))
    except Exception as e:      # noqa: BLE001
        return {"ok": False, "error": str(e)}


#: 6 个主流水线阶段（用户可见的主线）
PIPELINE_MAIN = ["script", "storyboard", "assets", "keyframes", "video",
                  "assemble"]

#: 阶段 → 产物目录（引擎约定）
STAGE_SUBDIR = {
    "script": "01_script", "storyboard": "02_storyboard",
    "assets": "03_assets", "keyframes": "04_keyframes",
    "video": "05_clips", "audio": "06_audio", "assemble": "07_assembly",
}


def build_pipeline(slug: str) -> dict[str, Any]:
    """★ 流水线可视化专用视图 —— 一次拿全 6 个阶段的状态与产物。

    与 ``build_workflow`` 的区别：那个偏「截断检测 + 修复」，
    这个偏「让人一眼看懂进度到哪了、每个阶段产出是什么」。
    """
    wf = build_workflow(slug)
    if not wf:
        return {}
    detail = store.project_detail(slug) or {}
    proj = wf.get("project") or {}
    root = Path(str(proj.get("source_root") or (paths.PROJECTS_DIR / slug)))
    shots = detail.get("shots") or []

    stage_by = {s["stage"]: s for s in (wf.get("stages") or [])}
    outputs = detail.get("outputs") or []

    # ---- 每个阶段的产物（从磁盘 + 库两处取）----
    artifacts: dict[str, list[dict[str, Any]]] = {}
    for stage in PIPELINE_MAIN + ["audio"]:
        items: list[dict[str, Any]] = []
        sub = STAGE_SUBDIR.get(stage)
        if sub:
            d = root / sub
            if d.exists():
                for p in sorted(d.iterdir()):
                    if not p.is_file():
                        continue
                    items.append({
                        "name": p.name,
                        "path": str(p),
                        "size": p.stat().st_size,
                        "kind": _artifact_kind(p),
                        "url": "/media/" + urllib.parse.quote(str(p)),
                    })
        # 库里登记的产物（引擎跑完会 register_output）
        for o in outputs:
            if o.get("kind") in (stage, f"{stage}_preview"):
                items.append({
                    "name": Path(str(o.get("path") or "")).name,
                    "path": o.get("path"),
                    "size": o.get("size_bytes") or 0,
                    "kind": o.get("kind"),
                    "url": "/media/" + urllib.parse.quote(str(o.get("path") or "")),
                })
        # 去重（同名只留一条）
        seen: set[str] = set()
        uniq: list[dict[str, Any]] = []
        for it in items:
            if it["name"] in seen:
                continue
            seen.add(it["name"])
            uniq.append(it)
        artifacts[stage] = uniq

    # ---- 每阶段摘要：状态 / 耗时 / 产物数 / 预览 ----
    stages: list[dict[str, Any]] = []
    for stage in PIPELINE_MAIN:
        st = stage_by.get(stage) or {}
        arts = artifacts.get(stage) or []
        total = len(shots) if stage in ("keyframes", "video") else None
        if total:
            done = sum(1 for s in shots
                       if stage == "keyframes" and s.get("id")
                       and any(a["name"].startswith(str(s.get("id")))
                               for a in arts))
        else:
            done = len(arts) or None
        stages.append({
            "stage": stage,
            "stage_name": store.PIPELINE_NAMES.get(stage, stage),
            "status": st.get("status") or "pending",
            "status_name": (store.STAGE_STATUS_META.get(
                st.get("status") or "pending", {}) or {}).get("name", "待办"),
            "tone": (store.STAGE_STATUS_META.get(
                st.get("status") or "pending", {}) or {}).get("tone", "muted"),
            "elapsed": st.get("elapsed_seconds"),
            "artifact_count": len(arts),
            "done": done,
            "total": total,
            "artifacts": arts,
            "preview": _stage_preview(stage, arts, shots),
            "error_count": st.get("error_count") or 0,
            "warning_count": st.get("warning_count") or 0,
            "truncation_count": st.get("truncation_count") or 0,
            "tier": st.get("tier") or "",
        })

    # ---- 角色锚点（assets 阶段产物，供生图当参考图）----
    anchors: list[dict[str, Any]] = []
    adir = root / "03_assets" / "characters"
    if adir.exists():
        for p in sorted(adir.glob("*.png")):
            anchors.append({
                "name": p.stem,
                "path": str(p),
                "url": "/media/" + urllib.parse.quote(str(p)),
            })

    return {
        "project": {
            "id": proj.get("id"), "slug": slug,
            "title": proj.get("title") or slug,
            "theme": proj.get("theme"),
            "aspect": proj.get("aspect") or "vertical",
            "total_seconds": proj.get("total_seconds"),
            "source_root": str(root),
        },
        "stages": stages,
        "progress": wf.get("progress") or {},
        "badges": wf.get("badges") or {},
        "counts": wf.get("counts") or {},
        "anchors": anchors,
        "shots": _shots_payload(slug, detail),
        "script": detail.get("script"),
        "script_raw": detail.get("script_raw"),
        "storyboard_raw": detail.get("storyboard_raw"),
        "jobs": jobs.list_jobs(slug, limit=30),
    }


def _artifact_kind(p: Path) -> str:
    """按扩展名猜产物类型。"""
    ext = p.suffix.lower()
    if ext in (".png", ".jpg", ".jpeg", ".webp"):
        return "image"
    if ext in (".mp4", ".mov", ".mkv", ".webm"):
        return "video"
    if ext in (".json", ".md"):
        return "text"
    if ext in (".wav", ".mp3", ".m4a"):
        return "audio"
    return "file"


def _stage_preview(stage: str, arts: list[dict[str, Any]],
                   shots: list[dict[str, Any]]) -> str:
    """每阶段给一张代表图（界面直接当缩略图）。"""
    if not arts:
        return ""
    if stage == "keyframes":
        for s in shots:
            sid = str(s.get("id") or "")
            for a in arts:
                if a["name"].startswith(sid):
                    return a["url"]
        return arts[0]["url"]
    if stage == "assets":
        for a in arts:
            if a["kind"] == "image":
                return a["url"]
    if stage == "video":
        for a in arts:
            if a["kind"] == "video":
                return a["url"]
    if stage == "assemble":
        for a in arts:
            if a["kind"] == "video":
                return a["url"]
    for a in arts:
        if a["kind"] == "image":
            return a["url"]
    return arts[0]["url"]


'''

anchor = "def build_workflow(slug: str) -> dict[str, Any]:"
assert anchor in src, "找不到 build_workflow 锚点"
src = src.replace(anchor, HELPERS.lstrip("\n") + anchor, 1)

# ---------------------------------------------------------------- 2. GET 路由

GET_ROUTES = '''
            # ---- ★ 流水线可视化（6 阶段状态 + 产物 + 预览） ----
            if path == "/api/pipeline":
                slug = q.get("slug", [""])[0]
                data = build_pipeline(slug)
                if not data:
                    self._json({"error": f"找不到项目：{slug}"}, 404)
                    return
                self._json(data)
                return

            # ---- ★ 生图联动：风格 LoRA 列表（给关键帧阶段选） ----
            if path == "/api/imagegen/styles":
                d = _imagegen_get("/api/styles")
                self._json(d if d.get("ok") is not False else
                           {"ok": False, "styles": [], "error": d.get("error")})
                return

            # ---- ★ 生图联动：模型 / 引擎档位 ----
            if path == "/api/imagegen/models":
                d = _imagegen_get("/api/models")
                self._json(d if d.get("ok") is not False else
                           {"ok": False, "models": [], "error": d.get("error")})
                return

'''

anchor2 = '''            # ---- 一个项目的全部界面数据（新 UI 主力接口） ----'''
assert anchor2 in src, "找不到 /api/workspace 锚点"
src = src.replace(anchor2, GET_ROUTES.lstrip("\n") + anchor2, 1)

# ---------------------------------------------------------------- 3. POST 路由

POST_ROUTES = '''
            # ---- ★ 新建项目（界面入口） ----
            # 已在下方 /api/projects/create 实现，这里只做参数预处理：
            # 允许带 characters / conflict（主角设定），
            # 并把 aspect 规整成 vertical / horizontal。
            if path == "/api/project/create":
                body = self._body()
                title = str(body.get("title") or "").strip()
                theme = str(body.get("theme") or "").strip()
                if not (title or theme):
                    self._json({"error": "至少要填「标题」或「主题」"}, 400)
                    return
                body["title"] = title or theme[:24]
                body["theme"] = theme or title
                if body.get("aspect") not in ("vertical", "horizontal"):
                    body["aspect"] = "vertical"
                # 主角设定 → 引擎的 characters 提示词
                chars = str(body.get("characters") or "").strip()
                if chars:
                    body["characters_hint"] = chars
                proj = store.create_project(body)
                out: dict[str, Any] = {"ok": True, "project": proj}
                auto = bool(body.get("auto_script"))
                if auto:
                    out["job"] = jobs.enqueue(
                        "run", slug=proj["slug"], stage="script",
                        params={"aspect": proj.get("aspect") or "vertical",
                                "characters": chars,
                                "conflict": str(body.get("conflict") or ""),
                                "genre": str(body.get("genre") or ""),
                                "tone": str(body.get("tone") or ""),
                                "total_seconds": proj.get("total_seconds") or 60},
                        title="生成剧本")
                self._json(out)
                return

            # ---- ★ 生图联动：用生图模块出关键帧 ----
            # body: {slug, shot_id, prompt, tier, style_id, ref_path, width, height}
            # → 走生图模块的异步 job（POST /api/generate/job），返回 job_id 供轮询。
            if path == "/api/imagegen/generate":
                body = self._body()
                slug = str(body.get("slug") or "")
                prompt = str(body.get("prompt") or "").strip()
                if not prompt:
                    self._json({"error": "提示词不能为空"}, 400)
                    return
                if slug and store.get_project(slug) is None:
                    self._json({"error": f"找不到项目：{slug}"}, 404)
                    return
                tier = str(body.get("tier") or "swift")
                spec = presets.resolve_tier(tier, "image")
                req: dict[str, Any] = {
                    "mode": "t2i",
                    "prompt": prompt,
                    "negative": str(body.get("negative") or ""),
                    "style_id": str(body.get("style_id") or ""),
                    "steps": int(spec.get("steps") or 8),
                    "cfg": float(spec.get("cfg") or 1.0),
                    "seed": int(body.get("seed") or 0),
                }
                w = int(body.get("width") or 832)
                h = int(body.get("height") or 1200)
                req["width"] = w
                req["height"] = h
                ref = str(body.get("ref_path") or "").strip()
                if ref and Path(ref).exists():
                    req["image_path"] = ref
                    req["use_ref"] = True
                d = _imagegen_post("/api/generate/job", req)
                if not d.get("ok"):
                    self._json({"ok": False,
                                "error": d.get("error") or "生图模块没有响应"},
                               502)
                    return
                self._json({
                    "ok": True,
                    "job_id": d.get("job_id"),
                    "tier": tier,
                    "tier_name": spec.get("name"),
                    "time_label": spec.get("time_label"),
                    "shot_id": str(body.get("shot_id") or ""),
                    "slug": slug,
                })
                return

            # ---- ★ 生图联动：查生图任务状态 ----
            if path == "/api/imagegen/job":
                jid = str((self._body() or {}).get("job_id")
                          or q.get("job_id", [""])[0] or "")
                if not jid:
                    self._json({"error": "缺少 job_id"}, 400)
                    return
                d = _imagegen_get(f"/api/job?id={urllib.parse.quote(jid)}")
                self._json(d)
                return

'''

anchor3 = '''            # ---- 编辑项目信息（重命名 / 改题材基调时长画幅） ----'''
assert anchor3 in src, "找不到 /api/project/update 锚点"
src = src.replace(anchor3, POST_ROUTES.lstrip("\n") + anchor3, 1)

TARGET.write_text(src, encoding="utf-8")
print("OK: server.py 已更新")
print("  行数:", len(src.splitlines()), "(原", len(orig.splitlines()), ")")
