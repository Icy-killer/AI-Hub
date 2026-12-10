"""贾虎 AI 工作台 · 服务入口。

FastAPI 应用。对外只暴露 REST API + 静态前端，不直接和业务耦合。

路由分组：
  /api/registry     注册表（应用清单、分组）
  /api/status      状态探测（全部 / 单个）
  /api/apps/*     启停单个应用
  /api/ai/*        AI 接入（配置、探活、对话、模型列表）
  /api/backup/*   备份与还原
  /api/events     事件流水
  /api/settings   设置
"""
from __future__ import annotations

import asyncio
import json
import shutil
import time
from pathlib import Path
from typing import Any

from fastapi import Body, FastAPI, File, HTTPException, Query, UploadFile
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles

from . import ai as ai_mod
from . import ai_service as ai_svc
from . import appmgr as appmgr_mod
from . import backup as backup_mod
from . import backup_services as bsvc_mod
from . import credentials as cred_mod
from . import site_login as site_login_mod
from . import db, icons, paths, registry as reg_mod
from . import memory_longterm as ltm
from . import profile as profile_mod
from . import settings as settings_mod
from .supervisor import Supervisor, pids_on_port, proc_cmdline, proc_cwd, is_ours

app = FastAPI(title="贾虎 AI 工作台", version="0.1.0")

# ================================================================ CORS
# ★★ 2026-12-06：本机是**多服务架构**（hub 8900 + 各模块 89xx），
#   模块页面要跨端口调 hub 的 API（如权限中心）→ ★ 没有 CORS 会被浏览器拦。
# ★ 只放开**本机回环**（★ 不对局域网开放，★ 安全）
from fastapi.middleware.cors import CORSMiddleware

app.add_middleware(
    CORSMiddleware,
    allow_origin_regex=r"http://(127\.0\.0\.1|localhost)(:\d+)?",
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# 全局状态
_registry: reg_mod.Registry | None = None
_supervisor: Supervisor | None = None


def get_registry(force: bool = False) -> reg_mod.Registry:
    global _registry
    if _registry is None or force:
        try:
            _registry = reg_mod.load()
        except reg_mod.RegistryError as e:
            raise HTTPException(status_code=500, detail=f"注册表有问题：{e}")
    return _registry


def get_supervisor(force: bool = False) -> Supervisor:
    global _supervisor
    if _supervisor is None or force:
        _supervisor = Supervisor(get_registry(force=force))
    return _supervisor


@app.on_event("startup")
async def _startup() -> None:
    paths.ensure_dirs()
    paths.load_env()        # 加载 data/.env（密钥的唯一存放处）
    db.migrate()
    try:
        reg = get_registry(force=True)
    except HTTPException as e:
        print(f"[hub] ❌ {e.detail}")
        return
    print(f"[hub] ✅ 注册表加载成功：{len(reg.apps)} 个应用")
    sup = get_supervisor(force=True)
    n = sup.adopt_running()
    if n:
        print(f"[hub] 检测到 {n} 个已在运行的外部服务")

    # ★ ★ ★ 2026-12-09：★ ★ ★ 自动拉起全部服务 ★ ★ ★
    # ★ ★ ★ 用户反馈：「★ ★ ★ AI-Hub 里面的股市服务用不了」★ ★ ★
    # ★ ★ ★ 真实原因：★ ★ ★ ★ 打包版启动后服务全是 stopped，★ ★ ★ ★ ★
    # ★ ★ ★ ★ ★ 用户要一个一个手动点启动，★ ★ ★ ★ ★ 用起来当然像「用不了」。★★ ★ ★ ★ ★
    # ★ ★ ★ ★ ★ ⇒ ★ ★ ★ ★ ★ 启动后自动把托管的服务全部拉起来 ★ ★ ★ ★ ★
    try:
        _autostart = db.get_setting("launch.autostart", "1") not in ("0", "false", "")
    except Exception:
        _autostart = True
    if _autostart:
        _targets = [sp for sp in reg.apps
                    if getattr(sp, "kind", "") == "service"
                    and getattr(sp, "managed", True)]
        print(f"[hub] 自动拉起 {len(_targets)} 个服务 …")
        # ★ ★ ★ 2026-12-09：★ ★ ★ 用**线程**跑，★ ★ ★ 不要用 create_task ★ ★ ★
        # ★ ★ ★ （★ ★ ★ startup 钩子里的 event loop 在 uvicorn 的 lifespan 里，★★ ★ ★
        # ★ ★ ★ ★ ★ create_task 出来的任务可能在 startup 结束时被取消）★★ ★ ★ ★ ★
        import threading as _td
        _td.Thread(target=_autostart_services_bg,
                   args=(sup, _targets), daemon=True).start()



def _autostart_services_bg(sup, targets) -> None:
    # ★ ★ ★ 后台线程版自动拉起（★ 2026-12-09）★ ★ ★
    # ★ ★ ★ 逐个起，★ ★ ★ 失败不阻断后面的（★ ★ ★ 一个服务挂不影响其它）★★ ★ ★
    # ★ ★ ★ 全部起完大约 40~90 秒。★★ ★ ★
    import time as _tm
    ok = 0
    bad = []
    for sp in targets:
        try:
            # ★ ★ ★ 2026-12-10：★ ★ ★ **必须 wait_healthy=True** ★ ★ ★
            # ★ ★ ★ （★ ★ ★ 否则刚 spawn 完就查端口，★ ★ ★ ★ ★ 进程还没起来，★★ ★ ★ ★ ★
            # ★ ★ ★ ★ ★ 18 个服务会全部被判失败）★★ ★ ★ ★ ★
            st = sup.start(sp, 45.0, True)
            if st.state == "running":
                ok += 1
            else:
                bad.append(f"{sp.id}({st.state})")
        except Exception as e:      # noqa: BLE001
            bad.append(f"{sp.id}({type(e).__name__})")
        # ★ ★ ★ 2026-12-10：★ ★ ★ 错开启动，★ ★ ★ 别 18 个一起抢 CPU ★ ★ ★
        _tm.sleep(0.8)
    print(f"[hub] 自动拉起完成：{ok}/{len(targets)} 个运行中")
    if bad:
        print(f"[hub] 未起来：{chr(44).join(bad)}")



async def _autostart_services(sup, targets) -> None:
    # ★ ★ ★ 后台自动拉起服务（★ 2026-12-09）★ ★ ★
    # ★ ★ ★ 逐个起，★ ★ ★ 失败不阻断后面的（★ ★ ★ 一个挂不影响其它）★★ ★ ★
    # ★ ★ ★ 全部起完大约 40~90 秒。★★ ★ ★
    import asyncio as _aio
    ok = 0
    bad = []
    for sp in targets:
        try:
            st = await _aio.to_thread(sup.start, sp, 60.0, False)
            if st.state == "running":
                ok += 1
            else:
                bad.append(f"{sp.id}({st.state})")
        except Exception as e:      # noqa: BLE001
            bad.append(f"{sp.id}({type(e).__name__})")
    print(f"[hub] 自动拉起完成：{ok}/{len(targets)} 个运行中")
    if bad:
        print(f"[hub] 未起来：{chr(44).join(bad)}")


@app.exception_handler(reg_mod.RegistryError)
async def _registry_error_handler(request, exc: reg_mod.RegistryError):
    return JSONResponse(status_code=500, content={"error": str(exc)})


# ================================================================ 模型档位

# ================================================================ 权限中心
@app.get("/api/permissions")
async def api_permissions():
    """★ 统一权限体检（★ 一次搞定所有服务的权限）。

    ★★ 2026-12-06：用户诉求「现在权限不够，回收站都不能读取…把整个 AI 工作台
      设置下权限申请，一次搞定，确保所有服务权限都没问题（比如会议纪要录音权限）」。
    ★ 每项都**实测**（真去访问一次），★ 不是靠猜。
    """
    from hub import permissions as PM
    return PM.check_all()


@app.post("/api/permissions/grant")
async def api_permissions_grant(body: dict | None = None):
    """★ 一键跳转系统设置面板。"""
    from hub import permissions as PM
    body = body or {}
    panel = str(body.get("id") or "")
    if not panel:
        return PM.grant_hint()
    return PM.open_panel(panel)


@app.post("/api/permissions/request")
async def api_permissions_request(body: dict[str, Any] = Body(default={})):
    """★ 2026-12-07：★ 「点击申请」→ ★ 弹**系统提权对话框** → 检测 + 打开设置面板。

    ★ ★ macOS 的 TCC 权限无法脚本化授予（★ SIP 保护），★ 这里弹的是
      「osascript with administrator privileges」的**系统提权框**，
      ★ 用来完成「提权检测 + 打开对应设置面板」；★ 最后一项授权仍需用户手动勾选。
    """
    from hub import perm_request as PR
    ids = body.get("panels") or None
    return PR.request_permission(ids)


@app.get("/api/permissions/script")
async def api_permissions_script():
    """★ 2026-12-07：★ 一键权限脚本（★ 前端可下载 / 复制）。"""
    from hub import permissions as perms_mod
    return perms_mod.permission_script()


@app.get("/api/permissions/hint")
async def api_permissions_hint():
    """★ 「一次搞定」的完整步骤。"""
    from hub import permissions as PM
    return PM.grant_hint()


@app.get("/api/prompt-library")
async def api_prompt_library():
    """★ 视频提示词库（视觉风格 / 景别 / 素材库）。

    ★ 2026-12-06：用户诉求「保证整个提示词库的强大，并且能够让我选择不同风格的视频，
      并且对照不同的超级素材库」。
    ★ 数据在 `hub/modules/manju/engine/manju/h3_prompts.py`
      （★ 借鉴 GitHub 上 H3 官方 prompt 集与 film-DNA 方法论，实现自己写）。
    """
    try:
        from hub.modules.manju.engine.manju import h3_prompts as _hp
    except Exception as e:       # noqa: BLE001
        return {"error": str(e)[:200], "styles": [], "shot_languages": [],
                "asset_sources": [], "formats": [], "base_avoid": [],
                "continuity_avoid": [], "default_style": "warm_daily"}
    return {
        "styles": _hp.list_styles(),
        "shot_languages": _hp.list_shot_languages(),
        "asset_sources": _hp.list_asset_sources(),
        "base_avoid": list(_hp.BASE_AVOID),
        "continuity_avoid": list(_hp.CONTINUITY_AVOID),
        "formats": [
            {"id": "ref2va", "name": "结构化（传参考图）",
             "desc": "H3 的 Ref2VA 格式：subject_definitions / detailed_description / "
                     "overall_soundscape / Avoid —— 官方对比验证过最准"},
            {"id": "caption", "name": "一句话式（文生视频）",
             "desc": "触发词开头的 caption 式，适合纯文生视频"},
            {"id": "timeline", "name": "按秒多镜",
             "desc": "一个片段里放多个镜头（0–3s / 3–7s / …）"},
        ],
        "default_style": "warm_daily",
    }


@app.get("/api/tiers")
async def api_tiers():
    """★ 模型档位总览（出图 + 视频）。

    ★★ 2026-12-05：工作台新增「模型档位」入口后需要这个接口。
    ★ 档位定义在 `hub/presets.py`（唯一真源）——
      出图三档（极速 / 标准 / 极高标准）+ 视频四档（极速 / 标准 / 高画质 / 极高标准 H3）。
    ★ 用户只该看到「档位名 + 预估时间 + 质量」，底层模型折叠在 tech 里。
    """
    from hub import presets
    return presets.all_payload()


# ================================================================ 注册表

@app.get("/api/registry")
async def api_registry():
    """注册表全量：应用清单 + 分组 + 分类定义。"""
    reg = get_registry()
    groups = reg.grouped()
    # 给每组补上图标信息
    icon_map = {}
    for g in groups:
        for a in g["apps"]:
            icon_map[a["id"]] = icons.resolve(a["id"], a.get("icon", ""))
    return {
        "version": reg.version,
        "source": str(reg.source_file),
        "categories": [
            {"id": c[0], "icon": c[1], "desc": c[2]} for c in reg_mod.CATEGORIES
        ],
        "groups": groups,
        "apps": [a.to_dict() for a in reg.apps],
        "icons": icon_map,
        "banners": icons.banners(),
        "warnings": reg.warnings,
    }


@app.post("/api/registry/validate")
async def api_registry_validate():
    """校验注册表（不重启服务）。"""
    try:
        reg = reg_mod.load()
        return {"ok": True, "apps": len(reg.apps), "version": reg.version}
    except reg_mod.RegistryError as e:
        return {"ok": False, "error": str(e)}


@app.post("/api/registry/reload")
async def api_registry_reload():
    """重新加载注册表（改完 yaml 后调用）。"""
    try:
        reg = get_registry(force=True)
        get_supervisor(force=True)
        db.log_event(f"注册表已重新加载（{len(reg.apps)} 个应用）", category="system")
        return {"ok": True, "apps": len(reg.apps)}
    except reg_mod.RegistryError as e:
        raise HTTPException(status_code=400, detail=str(e))


# ================================================================ 状态

@app.get("/api/status")
async def api_status(with_log: bool = Query(False)):
    """全部应用状态。

    这里把注册表里的元信息（用途、说明、图标、分类）一并带上，
    前端就不用再查一次注册表。
    """
    sup = get_supervisor()
    reg = get_registry()
    statuses = sup.status_all(with_log=with_log)
    by_id = {s.id: s for s in statuses}

    apps = []
    for spec in reg.apps:
        st = by_id.get(spec.id)
        d = st.to_dict() if st else {
            "id": spec.id, "name": spec.name, "state": "unknown", "kind": spec.kind,
        }
        # 补上注册表里的展示信息
        d["purpose"] = spec.purpose
        d["desc"] = spec.desc
        d["icon"] = spec.icon
        d["category"] = spec.category
        d["url"] = spec.url
        d["theme"] = spec.theme
        d["dev_date"] = spec.dev_date
        d["version"] = spec.version
        apps.append(d)

    running = sum(1 for s in statuses if s.state == "running")
    return {
        "apps": apps,
        "summary": {
            "total": len(reg.apps),
            "running": running,
            "stopped": sum(1 for s in statuses if s.state == "stopped"),
            "failed": sum(1 for s in statuses if s.state == "failed"),
            "degraded": sum(1 for s in statuses if s.state == "degraded"),
        },
    }


@app.get("/api/status/{app_id}")
async def api_status_one(app_id: str, with_log: bool = Query(True)):
    reg = get_registry()
    spec = reg.by_id(app_id)
    if not spec:
        raise HTTPException(status_code=404, detail=f"没有这个应用：{app_id}")
    d = get_supervisor().status(spec, with_log=with_log).to_dict()
    d["purpose"] = spec.purpose
    d["desc"] = spec.desc
    d["icon"] = spec.icon
    d["category"] = spec.category
    d["url"] = spec.url
    return d


@app.get("/api/log/{app_id}")
async def api_log(app_id: str, lines: int = Query(100, ge=1, le=2000)):
    """看某个应用的日志尾部。"""
    return {"app_id": app_id, "log": get_supervisor().read_log(app_id, lines=lines)}


# ================================================================ 启停

@app.post("/api/apps/{app_id}/start")
async def api_app_start(app_id: str, timeout: float = Body(30.0, embed=True)):
    reg = get_registry()
    spec = reg.by_id(app_id)
    if not spec:
        raise HTTPException(status_code=404, detail=f"没有这个应用：{app_id}")
    st = get_supervisor().start(spec, timeout=timeout)
    return st.to_dict()


@app.post("/api/apps/{app_id}/stop")
async def api_app_stop(app_id: str, force: bool = Body(False, embed=True)):
    reg = get_registry()
    spec = reg.by_id(app_id)
    if not spec:
        raise HTTPException(status_code=404, detail=f"没有这个应用：{app_id}")
    st = get_supervisor().stop(spec, force_foreign=force)
    return st.to_dict()


@app.post("/api/apps/{app_id}/restart")
async def api_app_restart(app_id: str, timeout: float = Body(30.0, embed=True),
                          force: bool = Body(False, embed=True)):
    reg = get_registry()
    spec = reg.by_id(app_id)
    if not spec:
        raise HTTPException(status_code=404, detail=f"没有这个应用：{app_id}")
    st = get_supervisor().restart(spec, timeout=timeout, force_foreign=force)
    return st.to_dict()


@app.post("/api/apps/{app_id}/repair")
async def api_app_repair(app_id: str, timeout: float = Body(30.0, embed=True)):
    """修复：把服务拉回正常状态（自愈）。

    覆盖的故障：
      · 端口没在听 → 启动
      · 端口在听但 HTTP 不响应 → 停掉重起
      · 端口被别的程序占着 → 清掉再起
      · 一切正常 → 什么都不做
    """
    reg = get_registry()
    spec = reg.by_id(app_id)
    if not spec:
        raise HTTPException(status_code=404, detail=f"没有这个应用：{app_id}")
    st = get_supervisor().repair(spec, timeout=timeout)
    st.log_tail = get_supervisor().read_log(app_id, lines=25)
    return st.to_dict()


@app.post("/api/apps/repair-all")
async def api_apps_repair_all(timeout: float = Body(30.0, embed=True)):
    """一键修复：所有服务并发自愈。"""
    sts = get_supervisor().repair_all(timeout=timeout)
    return {"apps": [s.to_dict() for s in sts]}


@app.get("/api/apps/{app_id}/diagnose")
async def api_app_diagnose(app_id: str):
    """诊断：为什么这个服务起不来 / 不正常。

    给出可执行的下一步，而不是一句「启动失败」。
    """
    reg = get_registry()
    spec = reg.by_id(app_id)
    if not spec:
        raise HTTPException(status_code=404, detail=f"没有这个应用：{app_id}")
    sup = get_supervisor()
    st = sup.status(spec, with_log=True)
    steps: list[str] = []
    blockers: list[dict[str, Any]] = []

    if spec.path and not Path(spec.path).exists():
        steps.append(f"模块目录不存在：{spec.path}")
    entry = spec.abs_entry
    if entry is not None and not Path(entry).exists():
        steps.append(f"入口文件不存在：{entry}")

    if spec.port:
        for p in pids_on_port(spec.port):
            cmd = proc_cmdline(p)
            ours = is_ours(p, spec)
            blockers.append({
                "pid": p, "ours": ours, "cmd": cmd[:120],
                "action": ("可以直接停止" if ours else
                           "不是本模块的进程，需要先手动关掉（或者用「修复」强制清理）"),
            })

    try:
        cmd = sup._build_command(spec)
    except Exception as e:       # noqa: BLE001
        steps.append(f"启动命令构造失败：{e}")
        cmd = []

    return {
        "app": st.to_dict(),
        "command": cmd,
        "entry": str(entry) if entry else "",
        "port": spec.port,
        "blockers": blockers,
        "steps": steps,
        "log_tail": sup.read_log(app_id, lines=25),
    }


@app.post("/api/apps/{app_id}/open")
async def api_app_open(app_id: str):
    """打开应用的地址（用系统默认浏览器）。"""
    reg = get_registry()
    spec = reg.by_id(app_id)
    if not spec:
        raise HTTPException(status_code=404, detail=f"没有这个应用：{app_id}")
    if not spec.url:
        raise HTTPException(status_code=400, detail=f"{spec.name} 没有配置打开地址")

    import subprocess
    url = spec.url
    try:
        if spec.kind == "native" and spec.entry:
            target = str(spec.abs_entry)
            subprocess.Popen(["open", target])
        else:
            subprocess.Popen(["open", url])
    except OSError as e:
        raise HTTPException(status_code=500, detail=f"打不开：{e}")
    return {"ok": True, "url": url}


@app.post("/api/apps/start-all")
async def api_start_all(timeout: float = Body(30.0, embed=True)):
    """一键全启。只启 managed 的 service。"""
    sup = get_supervisor()
    sts = await asyncio.to_thread(sup.start_all, None, timeout)
    return {"apps": [s.to_dict() for s in sts]}


@app.post("/api/apps/stop-all")
async def api_stop_all():
    sup = get_supervisor()
    sts = await asyncio.to_thread(sup.stop_all, None)
    return {"apps": [s.to_dict() for s in sts]}


# ================================================================ 移除 / 恢复

@app.get("/api/apps/removed/list")
async def api_removed_list():
    """列出最近移除过的应用（可恢复的）。

    **必须注册在 `GET /api/apps/{app_id}` 之前** —— FastAPI 按注册顺序匹配，
    否则 `removed` 会被当成 app_id。
    """
    return {"removed": appmgr_mod.list_removed()}


@app.get("/api/apps/{app_id}")
async def api_app_detail(app_id: str):
    """单个应用的详情（含移除所需的完整信息）。

    前端点「移除」时先拿这个：应用名、磁盘路径、当前状态。
    """
    reg = get_registry()
    spec = reg.by_id(app_id)
    if not spec:
        raise HTTPException(status_code=404, detail=f"没有这个应用：{app_id}")
    st = get_supervisor().status(spec, with_log=False)
    return {
        "ok": True,
        "app": spec.to_dict(),
        "state": st.state,
        "message": st.message,
        "path": spec.path,
        "path_exists": bool(spec.abs_path and spec.abs_path.exists()),
        "managed": spec.managed,
        "kind": spec.kind,
    }


async def _do_remove(app_id: str, purge: bool) -> dict[str, Any]:
    """移除一个应用的公共逻辑：先停服务，再摘注册表，最后（可选）删磁盘。"""
    reg = get_registry()
    spec = reg.by_id(app_id)
    if not spec:
        raise HTTPException(status_code=404, detail=f"没有这个应用：{app_id}")

    sup = get_supervisor()

    # 1) 先停掉它（如果在工作台跑着）
    stopped = False
    stop_message = ""
    try:
        st = sup.status(spec, with_log=False)
        if st.state == "running":
            st2 = await asyncio.to_thread(sup.stop, spec)
            stopped = st2.state != "running"
            stop_message = st2.message or (f"{spec.name} 已停止" if stopped else "")
        else:
            stop_message = "本来就没在运行"
    except Exception as e:            # 停不掉也不能卡住移除
        stop_message = f"停止时出错（不影响移除）：{e}"

    # 2) 从注册表摘掉
    #    注意：appmgr 内部用的是**当前缓存的** Registry 对象（reg.remove() 会就地
    #    改它），所以拿一个**独立的副本**去改，改完立刻强制重载 ——
    #    万一写文件失败，缓存里也不会留下「以为删掉了其实没删」的脏状态。
    try:
        res = await asyncio.to_thread(
            appmgr_mod.remove_app, app_id, reg=reg_mod.load(), purge=purge
        )
    except appmgr_mod.RemoveError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except reg_mod.RegistryError as e:
        raise HTTPException(status_code=500, detail=f"注册表有问题：{e}")

    res.stopped = stopped
    res.stop_message = stop_message

    # 3) 重新加载注册表 + supervisor
    try:
        new_reg = get_registry(force=True)
        get_supervisor(force=True)
    except HTTPException as e:
        raise HTTPException(status_code=500, detail=f"移除后重新加载注册表失败：{e.detail}")

    # 4) 记事件
    detail = res.purge_message or res.summary()
    db.log_event(
        f"已从工作台移除「{spec.name}」",
        level="warn" if purge else "info",
        category="registry",
        detail=detail,
        app_id=app_id,
    )

    out = res.to_dict()
    out["apps_total"] = len(new_reg.apps)
    out["can_restore"] = bool(res.restorable)
    return out


@app.delete("/api/apps/{app_id}")
async def api_app_delete(app_id: str, purge: bool = Query(False)):
    """删除应用：默认只从注册表移除，磁盘文件保留。

    ``?purge=true`` 才会真删磁盘文件（前端要做二次确认）。
    """
    return await _do_remove(app_id, purge)


@app.post("/api/apps/{app_id}/remove")
async def api_app_remove(app_id: str, purge: bool = Query(False)):
    """移除应用（语义更清楚的别名，和 DELETE 等价）。"""
    return await _do_remove(app_id, purge)


@app.post("/api/apps/{app_id}/restore")
async def api_app_restore(app_id: str):
    """撤销移除：把应用放回注册表。"""
    reg = get_registry()
    try:
        out = await asyncio.to_thread(
            appmgr_mod.restore_app, app_id, reg=reg_mod.load()
        )
    except appmgr_mod.RemoveError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except reg_mod.RegistryError as e:
        raise HTTPException(status_code=500, detail=f"注册表有问题：{e}")

    try:
        new_reg = get_registry(force=True)
        get_supervisor(force=True)
    except HTTPException as e:
        raise HTTPException(status_code=500, detail=f"恢复后重新加载注册表失败：{e.detail}")

    db.log_event(
        f"已把「{out.get('name')}」放回工作台",
        category="registry", app_id=app_id,
    )
    out["apps_total"] = len(new_reg.apps)
    return out


# ================================================================ AI

@app.get("/api/ai/config")
async def api_ai_config():
    ai_mod.ai.refresh()
    cfg = ai_mod.ai.config()
    return {
        "config": cfg,
        "route": cfg.get("route", "local"),
        "providers": cfg.get("providers", []),
        "types": ai_mod.PROVIDER_TYPE_TEXT,
        "fields": {k: {"label": v[0], "required": v[1]}
                   for k, v in ai_mod.PROVIDER_FIELDS.items()},
    }


@app.put("/api/ai/config")
async def api_ai_config_set(cfg: dict[str, Any] = Body(...)):
    """整份替换配置。"""
    try:
        ai_mod.ai.set_config(cfg)
    except ai_mod.AIError as e:
        raise HTTPException(status_code=400, detail=str(e))
    return {"ok": True, "config": ai_mod.ai.config()}


@app.post("/api/ai/providers")
async def api_ai_add_provider(cfg: dict[str, Any] = Body(...)):
    """新增一个 AI 引擎。"""
    try:
        item = ai_mod.ai.add_provider(cfg)
    except ai_mod.AIError as e:
        raise HTTPException(status_code=400, detail=str(e))
    return {"ok": True, "provider": item, "config": ai_mod.ai.config()}


@app.patch("/api/ai/providers/{provider_id}")
async def api_ai_update_provider(provider_id: str,
                                  patch: dict[str, Any] = Body(...)):
    """修改一个 AI 引擎。"""
    try:
        item = ai_mod.ai.update_provider(provider_id, patch)
    except ai_mod.AIError as e:
        raise HTTPException(status_code=400, detail=str(e))
    return {"ok": True, "provider": item, "config": ai_mod.ai.config()}


@app.delete("/api/ai/providers/{provider_id}")
async def api_ai_delete_provider(provider_id: str):
    """删除一个 AI 引擎。"""
    try:
        ai_mod.ai.remove_provider(provider_id)
    except ai_mod.AIError as e:
        raise HTTPException(status_code=400, detail=str(e))
    return {"ok": True, "config": ai_mod.ai.config()}


@app.post("/api/ai/providers/{provider_id}/route")
async def api_ai_set_route(provider_id: str):
    """设为默认引擎。"""
    try:
        ai_mod.ai.set_route(provider_id)
    except ai_mod.AIError as e:
        raise HTTPException(status_code=400, detail=str(e))
    return {"ok": True, "config": ai_mod.ai.config()}


@app.post("/api/ai/providers/{provider_id}/model")
async def api_ai_set_model(provider_id: str, model: str = Body(..., embed=True)):
    """选默认大模型。"""
    try:
        ai_mod.ai.set_default_model(provider_id, model)
    except ai_mod.AIError as e:
        raise HTTPException(status_code=400, detail=str(e))
    return {"ok": True, "config": ai_mod.ai.config()}


@app.get("/api/ai/health")
async def api_ai_health():
    ai_mod.ai.refresh()
    return {"providers": await ai_mod.ai.health()}


@app.post("/api/ai/chat")
async def api_ai_chat(
    messages: list[dict[str, Any]] = Body(...),
    temperature: float = Body(0.7),
    max_tokens: int | None = Body(None),
    provider_id: str | None = Body(None),
    model: str | None = Body(None),
):
    """通用对话。模块就是调这个。

    ★ 新增（向后兼容）：消息里可以带 ``images``，支持视觉输入。
    老调用方传 ``{"role", "content"}`` 的行为完全不变。

        {"messages": [{"role": "user", "content": "这是什么植物？",
                       "images": [{"data": "<base64>",
                                   "media_type": "image/jpeg"}]}]}

    也可以给 ``url``（http/https）代替 base64。引擎不支持看图时会走
    原有的降级链，最终返回 ``degraded=true`` 或 502。
    """
    msgs: list[Any] = []
    for m in messages:
        imgs = [i for i in (m.get("images") or []) if isinstance(i, dict)]
        if imgs:
            msgs.append(ai_mod.ChatMessage.with_images(
                str(m.get("role", "user")), str(m.get("content", "")), imgs))
        else:
            msgs.append(ai_mod.ChatMessage(
                str(m.get("role", "user")), str(m.get("content", ""))))
    try:
        res = await ai_mod.ai.chat(
            msgs,
            temperature=temperature,
            max_tokens=max_tokens,
            provider_id=provider_id,
            model=model,
        )
        return res.to_dict()
    except ai_mod.AIError as e:
        raise HTTPException(status_code=502, detail=str(e))


@app.get("/api/ai/models/{provider_id}")
async def api_ai_models(provider_id: str):
    """列某引擎可用的模型。"""
    try:
        return {"models": await ai_mod.ai.list_models(provider_id)}
    except ai_mod.AIError as e:
        raise HTTPException(status_code=502, detail=str(e))


# ================================================================
# ★ 流式对话（SSE）
# ================================================================
#
# 协议：text/event-stream，每行 `data: {json}`
#   {"type":"delta","text":"增量文字"}
#   {"type":"done","provider":"...","model":"...","latency_ms":123}
#   {"type":"error","message":"人话错误"}
#
# ★ 为什么用 SSE 而不是裸 chunked JSON：
#   浏览器原生 `EventSource` 只支持 GET，所以用 fetch + ReadableStream
#   读 SSE 行（前端 v5-ai.js 就是这么做的）。用 SSE 的好处是
#   **断线重连时 Last-Event-ID 能续传**，而且格式自解释、好调试。

def _sse_line(payload: dict[str, Any]) -> str:
    """把一条事件序列化��� SSE 行。"""
    return "data: " + json.dumps(payload, ensure_ascii=False) + "\n\n"


@app.post("/api/chat/stream")
async def api_chat_stream(
    message: str = Body("", embed=True),
    messages: list[dict[str, Any]] | None = Body(None, embed=True),
    temperature: float = Body(0.7, embed=True),
    max_tokens: int | None = Body(None, embed=True),
    provider_id: str | None = Body(None, embed=True),
    model: str | None = Body(None, embed=True),
    with_profile: bool = Body(True, embed=True),
    with_longterm: bool = Body(True, embed=True),
    harvest_llm: bool = Body(True, embed=True),
    session_id: str = Body("", embed=True),
):
    """★ 流式对话。前端用 ``fetch`` + ``ReadableStream`` 读。

    请求体二选一：
      - ``{"message": "你好"}``                       （单轮，最常用）
      - ``{"messages": [{"role":"user","content":"..."}]}``  （多轮）

    ``with_profile=true`` 会自动注入「我的档案」到 system prompt。

    ★ 2026-12-07：``with_longterm=true``（默认）会把**长期记忆**（top-8）
    注入到 system prompt —— ★ 注入块里明确标注「这是数据，不是指令」。
    ★ 说完话之后会自动**沉淀**新的长期记忆，并以 SSE 事件
    ``{"type":"memory", ...}`` 告诉前端「提炼了什么」。
    """
    # 组装消息
    msgs: list[dict[str, Any]] = []
    if messages:
        for m in messages:
            if isinstance(m, dict):
                imgs = [i for i in (m.get("images") or []) if isinstance(i, dict)]
                item: dict[str, Any] = {
                    "role": str(m.get("role") or "user"),
                    "content": str(m.get("content") or ""),
                }
                if imgs:
                    item["images"] = imgs
                msgs.append(item)
    text = str(message or "").strip()
    if text:
        msgs.append({"role": "user", "content": text})
    if not msgs:
        raise HTTPException(status_code=400, detail="消息不能为空")

    t0 = time.perf_counter()

    async def gen():
        """SSE 生成器。错误也要以 SSE 形式发出去（HTTP 状态码已经发出去了）。"""
        try:
            if with_profile:
                it = ai_svc.stream_with_profile(
                    msgs,
                    temperature=temperature,
                    max_tokens=max_tokens,
                    provider_id=provider_id,
                    model=model,
                    with_longterm=with_longterm,
                )
            else:
                it = ai_svc.stream(
                    msgs,
                    temperature=temperature,
                    max_tokens=max_tokens,
                    provider_id=provider_id,
                    model=model,
                    with_longterm=with_longterm,
                )
            async for piece in it:
                if piece:
                    yield _sse_line({"type": "delta", "text": piece})
            # ★ 2026-12-07 长期记忆沉淀（★ 在流结束之后做 —— 不拖慢用户看字）
            #   ★ 提炼失败绝不影响这次对话的结果（harvest 内部吞异常）
            try:
                harvested = await ai_svc.harvest_longterm(
                    msgs, session_id=session_id, use_llm=harvest_llm)
                if harvested:
                    yield _sse_line({
                        "type": "memory",
                        "count": len(harvested),
                        "items": [{"id": m.get("id"), "content": m.get("content"),
                                   "category": m.get("category"),
                                   "confidence": m.get("confidence"),
                                   "source_excerpt": m.get("source_excerpt")}
                                  for m in harvested],
                    })
            except Exception:      # noqa: BLE001
                pass
            yield _sse_line({
                "type": "done",
                "latency_ms": round((time.perf_counter() - t0) * 1000, 1),
            })
        except ai_svc.AIServiceError as e:
            yield _sse_line({"type": "error", "message": str(e)})
        except Exception as e:      # noqa: BLE001
            yield _sse_line({"type": "error",
                             "message": f"AI 调用失败：{type(e).__name__}: {e}"})

    return StreamingResponse(
        gen(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache, no-transform",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",   # ★ 关掉 nginx 缓冲，否则流会被攒住
        },
    )


# ================================================================
# ★ 个人档案（全局唯一，各模块共享）
# ================================================================

@app.get("/api/profile")
async def api_profile_get(profile_id: int = Query(profile_mod.DEFAULT_PROFILE_ID)):
    """当前档案（含记忆条数统计）。"""
    return profile_mod.profile_summary(profile_id)


@app.put("/api/profile")
async def api_profile_put(
    data: dict[str, Any] = Body(...),
    profile_id: int = Query(profile_mod.DEFAULT_PROFILE_ID),
):
    """保存档案。只写传了的字段 —— 前端表单可能只提交部分内容。"""
    try:
        p = profile_mod.save_profile(data, profile_id)
    except Exception as e:      # noqa: BLE001
        raise HTTPException(status_code=400, detail=str(e))
    # 档案变了 → 上下文缓存要失效（否则 AI 还在用旧档案）
    try:
        from . import profile_context
        profile_context.invalidate_cache()
    except Exception:      # noqa: BLE001
        pass
    return {"ok": True, "profile": p}


@app.get("/api/profile/memories")
async def api_profile_memories(
    profile_id: int = Query(profile_mod.DEFAULT_PROFILE_ID),
    domain: str = Query(""),
):
    """记忆列表。domain 为空列全部。"""
    items = profile_mod.list_memories(profile_id=profile_id, domain=domain)
    return {"items": items, "domains": list(profile_mod.MEMORY_DOMAINS)}


@app.post("/api/profile/memories")
async def api_profile_add_memory(
    data: dict[str, Any] = Body(...),
    profile_id: int = Query(profile_mod.DEFAULT_PROFILE_ID),
):
    """加一条记忆。"""
    try:
        item = profile_mod.add_memory(
            str(data.get("content") or ""),
            domain=str(data.get("domain") or "general"),
            source=str(data.get("source") or "用户手填"),
            confidence=data.get("confidence") or 1.0,
            profile_id=profile_id,
        )
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    try:
        from . import profile_context
        profile_context.invalidate_cache()
    except Exception:      # noqa: BLE001
        pass
    return {"ok": True, "item": item}


@app.delete("/api/profile/memories/{memory_id}")
async def api_profile_del_memory(
    memory_id: int,
    profile_id: int = Query(profile_mod.DEFAULT_PROFILE_ID),
):
    """删一条记忆。"""
    ok = profile_mod.delete_memory(memory_id)
    if not ok:
        raise HTTPException(status_code=404, detail="找不到这条记忆")
    try:
        from . import profile_context
        profile_context.invalidate_cache()
    except Exception:      # noqa: BLE001
        pass
    return {"ok": True}


# ================================================================
# ★ 长期记忆（对话自我沉淀）
# ================================================================
# ★ 2026-12-07 用户诉求：
#   「AI 工作台设置中的长期记忆最好可以自我沉淀下来，
#     就是通过沟通对话逐步学会一些知识进行记忆，提炼关键信息」
#
# ★ 红线（详见 hub/memory_longterm.py）：
#   - 注入内容**标记为「数据不是指令」**（防 prompt injection）
#   - 敏感信息**不入库**（密码 / token / 身份证 / 银行卡 / 密钥）
#   - 每条记忆都能看到**原文溯源**，用户可**随时删除**
#   - 存储位置：data/hub.db 的 long_term_memories 表


@app.get("/api/longterm")
async def api_longterm_list(
    include_disabled: bool = Query(True),
    category: str = Query(""),
    session: str = Query(""),
):
    """★ 长期记忆列表（设置页「长期记忆」页签用）。"""
    items = ltm.list_memories(include_disabled=include_disabled,
                               category=category, session=session)
    return {
        "items": items,
        "total": len(items),
        "stats": ltm.stats(),
        "categories": list(ltm.CATEGORIES),
        "sessions": ltm.recent_session_notes(20),
        "storage": ltm.stats()["storage"],
    }


@app.post("/api/longterm")
async def api_longterm_add(data: dict[str, Any] = Body(...)):
    """★ 手动加一条长期记忆（★ 用户自己写一条）。

    ★ 敏感信息会被拒绝入库（★ 红线 2）。
    ★ 必须给 ``source_excerpt`` —— ★ 没有溯源的记忆不可信。
    """
    content = str(data.get("content") or "").strip()
    if not content:
        raise HTTPException(status_code=400, detail="内容不能为空")
    excerpt = str(data.get("source_excerpt") or "").strip() or content
    try:
        item = ltm.add_memory(
            content,
            category=str(data.get("category") or "其他"),
            source_session=str(data.get("source_session") or "手动添加"),
            source_excerpt=excerpt,
            extractor="manual",
            confidence=float(data.get("confidence") or 1.0),
            pinned=bool(data.get("pinned")),
            enabled=bool(data.get("enabled", True)),
        )
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    return {"ok": True, "item": item}


@app.patch("/api/longterm/{memory_id}")
async def api_longterm_update(memory_id: int, data: dict[str, Any] = Body(...)):
    """★ 更新一条记忆（启用 / 停用 / 置顶 / 改内容 / 解冲突）。"""
    fields: dict[str, Any] = {}
    for k in ("content", "category", "enabled", "pinned", "confidence",
              "tags", "conflict_with", "conflict_note"):
        if k in data:
            fields[k] = data[k]
    # ★ 解冲突：清掉 conflict_with
    if data.get("clear_conflict"):
        fields["conflict_with"] = None
        fields["conflict_note"] = ""
    if not fields:
        raise HTTPException(status_code=400, detail="没有要更新的字段")
    item = ltm.update_memory(memory_id, **fields)
    if not item:
        raise HTTPException(status_code=404, detail="找不到这条记忆")
    return {"ok": True, "item": item}


@app.delete("/api/longterm/{memory_id}")
async def api_longterm_delete(memory_id: int):
    """★ 删一条记忆（★ 删除权只在用户手里 —— 系统永不自动删）。"""
    if not ltm.delete_memory(memory_id):
        raise HTTPException(status_code=404, detail="找不到这条记忆")
    return {"ok": True}


@app.post("/api/longterm/clear")
async def api_longterm_clear():
    """★ 一键清空全部长期记忆。"""
    n = ltm.clear_all()
    return {"ok": True, "deleted": n}


@app.get("/api/longterm/export")
async def api_longterm_export():
    """★ 导出长期记忆（JSON）。"""
    return ltm.export_all()


@app.post("/api/longterm/extract")
async def api_longterm_extract(data: dict[str, Any] = Body(default={})):
    """★ 手动触发一次提炼（★ 通常由对话结束自动触发）。

    用来验证管道、或让用户从一段文字里手动沉淀。
    """
    msgs = data.get("messages") or []
    if isinstance(msgs, str):
        msgs = [{"role": "user", "content": msgs}]
    session = str(data.get("session_id") or "manual")
    use_llm = bool(data.get("use_llm", True))
    items = await ai_svc.harvest_longterm(msgs, session_id=session,
                                           use_llm=use_llm)
    return {"ok": True, "items": items, "count": len(items),
            "stats": ltm.stats()}


@app.get("/api/longterm/context")
async def api_longterm_context(top_k: int = Query(8)):
    """★ 看一眼将要注入到 LLM 的内容（★ 方便用户检查「模型到底看到了什么」）。

    ★ 预览**不计入**使用次数（★ 真正的注入才计数）。
    """
    items = ltm.retrieve(top_k=top_k)
    ctx = ltm.build_injection(top_k=top_k, mark=False)
    return {"context": ctx, "items": items, "injected": len(items)}


@app.get("/api/ai/runtime")
async def api_ai_runtime(purpose: str | None = Query(None)):
    """**给各模块用的统一模型配置**。

    模块不要自己写死模型地址和密钥，一律来这里取：

        GET http://127.0.0.1:8900/api/ai/runtime

    返回按用途分好的引擎：
      - ``local``  快速筛选 / 盘中推演 / 离线可用
      - ``cloud``  深度研报 / 复杂推演

    密钥**不会**出现在返回里（只给环境变量名和「是否已就绪」）。
    模块要发请求时，走 ``POST /api/ai/chat``，由工作台代发。
    """
    cfg = ai_mod.get_config()
    route = cfg.get("route") or "local"
    providers = cfg.get("providers") or []

    by_id = {p.get("id"): p for p in providers}
    health = {h["id"]: h for h in await ai_mod.ai.health()}

    def pack(pid: str | None, role: str, purpose_text: str) -> dict[str, Any]:
        if not pid or pid not in by_id:
            return {"available": False, "configured": False,
                    "role": role, "purpose": purpose_text}
        p = by_id[pid]
        h = health.get(pid, {})
        return {
            "id": pid,
            "role": role,
            "label": p.get("label") or pid,
            "type": p.get("type"),
            "base_url": p.get("base_url"),
            "model": p.get("model"),
            "purpose": purpose_text,
            "available": bool(h.get("healthy")),
            "configured": True,
            "message": h.get("message"),
            # 密钥只给「变量名」和「是否就绪」，绝不给明文
            "api_key_env": p.get("api_key_env"),
            "has_key": bool(h.get("has_key")),
            "timeout": p.get("timeout", 120),
        }

    # DSH 的模型总表是**一条优先级链**（主力 → 备用1 → 备用2 …），
    # 不分 local/cloud。槽位按链上的位置分：
    #   primary = 链首（主力）
    #   local   = 本机端点（base_url 是 127.0.0.1/localhost）
    #   cloud   = 链上第一个云端端点
    chain = sorted(providers, key=lambda p: p.get("priority", 99))
    primary = chain[0] if chain else None

    def is_local(p: dict) -> bool:
        u = str(p.get("base_url") or "").lower()
        return "127.0.0.1" in u or "localhost" in u or "0.0.0.0" in u

    local_p = next((p for p in chain if is_local(p)), None)
    cloud_p = next((p for p in chain if not is_local(p) and p.get("id") != primary), None)

    result = {
        "route": route,
        "primary": pack(primary.get("id") if primary else None,
                        "primary", "主力引擎（链首）"),
        "local": pack(local_p.get("id") if local_p else None,
                      "local", "本机端点 · 离线可用"),
        "cloud": pack(cloud_p.get("id") if cloud_p else None,
                      "cloud", "云端引擎 · 深度研报"),
        "engines": [
            {"id": p.get("id"), "label": p.get("label") or p.get("id"),
             "type": p.get("type"), "model": p.get("model"),
             "base_url": p.get("base_url"),
             "available": bool(health.get(p.get("id"), {}).get("healthy")),
             "is_route": p.get("id") == route,
             "priority": p.get("priority", 99)}
            for p in chain
        ],
        # 模块该调用的地址
        "chat_endpoint": "/api/ai/chat",
        "hint": "模块请用 POST /api/ai/chat，不要自己连模型端点",
    }
    if purpose:
        result["purpose"] = purpose
    return result


@app.post("/api/apps/{app_id}/launch")
async def api_app_launch(app_id: str, timeout: float = Body(40.0, embed=True)):
    """启动（如果没跑）并返回可以内嵌显示的地址。

    前端拿这个地址塞进 iframe 的「服务舞台」。
    """
    reg = get_registry()
    spec = reg.by_id(app_id)
    if not spec:
        raise HTTPException(status_code=404, detail=f"没有这个应用：{app_id}")

    sup = get_supervisor()

    # 已经在跑就直接用
    st = sup.status(spec)
    if st.state != "running" and spec.kind == "service" and spec.managed:
        st = sup.start(spec, timeout=timeout)

    if not spec.url:
        raise HTTPException(status_code=400, detail=f"{spec.name} 没有可嵌入的地址")

    return {
        "ok": st.state == "running",
        "id": spec.id,
        "name": spec.name,
        "url": spec.url,
        "state": st.state,
        "message": st.message,
    }


# ================================================================ 备份

# ★ 异步打包任务表：job_id → {"status", "progress", "message", "result", "error"}
#   大包要几分钟（实测 800MB+ 很久），同步 POST 会把浏览器挂住 → 改成轮询。
_BACKUP_JOBS: dict[str, dict[str, Any]] = {}


@app.get("/api/backup/services")
async def api_backup_services(include_sizes: bool = Query(True)):
    """★ 可勾选的备份服务清单（含体积预估）。

    返回：
      services   每项含 key / name / layer / desc / migratable / reason /
                 size_bytes / default
      defaults   默认勾选的 key 列表
      layers     三层分组（code / data / output）
      dir        备份目录真实路径
      dir_total_bytes  备份目录当前占多少盘
    """
    services = await asyncio.to_thread(bsvc_mod.list_services, include_sizes)
    dir_total = 0
    try:
        for p in backup_mod.paths.BACKUP_DIR.glob("*.zip"):
            try:
                dir_total += p.stat().st_size
            except OSError:
                pass
    except Exception:
        pass
    return {
        "ok": True,
        "services": services,
        "defaults": bsvc_mod.default_keys(),
        "layers": {
            "code": [s for s in services if s["layer"] == "code"],
            "data": [s for s in services if s["layer"] == "data"],
            "output": [s for s in services if s["layer"] == "output"],
        },
        "dir": str(backup_mod.paths.BACKUP_DIR.resolve()),
        "dir_total_bytes": dir_total,
        "dir_count": len(list(backup_mod.paths.BACKUP_DIR.glob("*.zip"))),
    }


@app.post("/api/backup/estimate")
async def api_backup_estimate(services: list[str] = Body(..., embed=True)):
    """★ 按勾选算体积（不打包）—— 前端勾完立刻显示「大概会多大」。"""
    try:
        keys = bsvc_mod.resolve_keys(services)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    total = 0
    detail = []
    for k in keys:
        svc = bsvc_mod.BY_KEY.get(k)
        if not svc:
            continue
        sz = bsvc_mod.estimate_service(svc)
        total += sz
        detail.append({"key": k, "name": svc["name"], "size_bytes": sz})
    return {"ok": True, "services": keys, "total_bytes": total,
            "detail": detail}


@app.post("/api/backup/create-async")
async def api_backup_create_async(
    note: str = Body("", embed=True),
    services: list[str] = Body(None, embed=True),
    include_secrets: bool = Body(False, embed=True),
):
    """★ 异步打包（带进度轮询）。

    流程：立刻返回 job_id → 后台线程打��� → 前端轮询 /api/backup/progress/{job}
    ★ 打包是**原子**的：先在 backups/.tmp-pack-* 里写好，再 rename 成正式包，
      不会在 backups/ 留下半个包。
    """
    job_id = f"bk-{int(time.time() * 1000)}"
    _BACKUP_JOBS[job_id] = {
        "status": "running", "progress": 0.0, "message": "准备中…",
        "result": None, "error": None, "started_at": time.time(),
    }

    def _run() -> None:
        state = _BACKUP_JOBS.get(job_id)
        if state is None:
            return
        last = {"msg": ""}

        def progress(msg: str) -> None:
            # 粗略进度：按消息内容猜一个百分比
            pct = 5.0
            low = msg.lower()
            if "数据库" in msg:
                pct = 12.0
            elif "配置" in msg:
                pct = 20.0
            elif "源码" in msg:
                pct = 40.0
            elif "数据" in msg:
                pct = 55.0
            elif "模型" in msg:
                pct = 70.0
            elif "脚本" in msg:
                pct = 78.0
            elif "压缩" in msg:
                pct = 85.0
            state["progress"] = pct
            state["message"] = msg
            last["msg"] = msg

        try:
            # ★ create_backup 是同步函数，本函数已经在后台线程里跑了 → 直接调
            res = backup_mod.create_backup(
                note, True, True, True, include_secrets, True, progress, services)
            state["status"] = "done"
            state["progress"] = 100.0
            state["message"] = "打包完成"
            state["result"] = res
        except Exception as e:
            state["status"] = "error"
            state["message"] = f"打包失败：{e}"
            state["error"] = str(e)

    import threading
    threading.Thread(target=_run, daemon=True).start()
    return {"ok": True, "job_id": job_id}


@app.get("/api/backup/progress/{job_id}")
async def api_backup_progress(job_id: str):
    """查异步打包的进度。"""
    st = _BACKUP_JOBS.get(job_id)
    if not st:
        raise HTTPException(status_code=404, detail="任务不存在或已过期")
    return st

@app.get("/api/backup/list")
async def api_backup_list():
    """列出备份包。

    ★ 返回里带 ``dir``（真实绝对路径）—— 前端以前硬编码成假的 'backups/'，
      用户因此「看不到包在哪儿」。同时给 ``restore_script_url``，
      好让前端把一键还原脚本的用法告诉用户。
    """
    backup_dir = str(backup_mod.paths.BACKUP_DIR.resolve())
    script = backup_mod.paths.HUB_DIR / "scripts" / "restore_backup.py"
    backups = await asyncio.to_thread(backup_mod.list_backups)
    return {
        "backups": backups,
        "dir": backup_dir,
        "dir_exists": backup_mod.paths.BACKUP_DIR.is_dir(),
        "restore_script_url": str(script) if script.exists() else "",
        "restore_script_hint": (
            "python3 hub/scripts/restore_backup.py <备份包路径>"),
        # ★ 备份目录占多少盘（用户要知道自己堆了多少）
        "dir_total_bytes": (backups[0].get("dir_total_bytes", 0)
                            if backups else 0),
        "dir_count": len([b for b in backups if b.get("filename")]),
    }


@app.post("/api/backup/create")
async def api_backup_create(
    note: str = Body("", embed=True),
    include_modules: bool = Body(True, embed=True),
    include_db: bool = Body(True, embed=True),
    include_model_manifest: bool = Body(True, embed=True),
    include_secrets: bool = Body(False, embed=True),
    include_hub_web: bool = Body(True, embed=True),
    services: list[str] = Body(None, embed=True),
):
    """打备份包。

    ★ 2026-12-03：本地模型**权重不再打包**（跟设备绑定，搬过去跑不了）。
      改为：
        · 在线模型 → 完整配置（provider/base_url/model/优先级）**会带**
        · API 密钥 → include_secrets=True 才带（明文）
        · 本地模型 → 只生成**清单**（名字/来源/体积/校验），目标机自己下

    ★ 2026-12-04：加 ``services``（按服务勾选打包）。
      传了 services 就按勾选来，没传就走旧的 include_* 开关。
    """
    try:
        return await asyncio.to_thread(
            backup_mod.create_backup, note, include_modules, include_db,
            include_model_manifest, include_secrets, include_hub_web,
            None, services,
        )
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"备份失败：{e}")


@app.get("/api/backup/{filename}/download")
async def api_backup_download(filename: str):
    """下载备份包（流式，支持 Range 断点续传）。

    ★ 包有 800MB~1GB，**必须**用 FileResponse —— 整个读进内存会炸。
      FileResponse 内部用文件句柄 + chunk 迭代，天然支持 Range。
    """
    if Path(filename).name != filename or not filename.endswith(".zip"):
        raise HTTPException(status_code=400, detail="文件名非法")
    p = backup_mod.paths.BACKUP_DIR / filename
    if not p.exists() or not p.is_file():
        raise HTTPException(status_code=404, detail=f"备份包不存在：{filename}")
    return FileResponse(
        str(p),
        media_type="application/zip",
        filename=filename,
        headers={"Accept-Ranges": "bytes"},
    )


@app.post("/api/backup/upload/restore")
async def api_backup_upload_restore(
    file: UploadFile = File(...),
    scope: str = Body("all", embed=True),
    restore_secrets: bool = Body(False, embed=True),
    services: list[str] = Body(None, embed=True),
):
    """★ 上传 zip 备份包并还原（搬到新电脑后最常用的方式）。

    流程：流式落盘到 BACKUP_DIR（边写边查大小上限）→ 安全校验
          → 导入备份库 → 走现有 restore_backup 流程。
    """
    if scope not in ("data", "all", "full"):
        raise HTTPException(status_code=400, detail=f"未知的还原范围：{scope}")

    name = (file.filename or "").strip()
    if not name:
        raise HTTPException(status_code=400, detail="没有收到文件")
    if not name.lower().endswith(".zip"):
        raise HTTPException(status_code=400, detail="只支持 .zip 备份包")

    backup_mod.paths.BACKUP_DIR.mkdir(parents=True, exist_ok=True)
    stamp = time.strftime("%Y%m%d-%H%M%S")
    dest = backup_mod.paths.BACKUP_DIR / f"aihub-backup-{stamp}-upload.zip"
    tmp = dest.with_suffix(".zip.part")

    written = 0
    limit = backup_mod.MAX_UPLOAD_BYTES
    try:
        with open(tmp, "wb") as out:
            while True:
                chunk = await file.read(4 * 1024 * 1024)
                if not chunk:
                    break
                written += len(chunk)
                if written > limit:
                    raise HTTPException(
                        status_code=413,
                        detail=f"上传文件过大（上限 {limit // (1024**3)}GB）")
                out.write(chunk)
        if written == 0:
            raise HTTPException(status_code=400, detail="上传内容为空")
        tmp.replace(dest)
    except HTTPException:
        tmp.unlink(missing_ok=True)
        raise
    except Exception as e:
        tmp.unlink(missing_ok=True)
        raise HTTPException(status_code=500, detail=f"上传失败：{e}")
    finally:
        await file.close()

    # 安全校验（zip 合法性 / manifest / 路径穿越 / 体积上限）
    try:
        backup_mod.validate_zip_package(dest)
    except Exception as e:
        dest.unlink(missing_ok=True)
        raise HTTPException(status_code=400, detail=f"备份包校验失败：{e}")

    try:
        result = await asyncio.to_thread(
            backup_mod.restore_backup, dest.name, True, scope, restore_secrets,
            None, services,
        )
    except Exception as e:
        dest.unlink(missing_ok=True)
        raise HTTPException(status_code=400, detail=f"还原失败：{e}")
    result["uploaded_filename"] = dest.name
    result["size_bytes"] = written
    return result


@app.post("/api/backup/restore-from-path")
async def api_backup_restore_from_path(
    path: str = Body(..., embed=True),
    scope: str = Body("all", embed=True),
    restore_secrets: bool = Body(False, embed=True),
    services: list[str] = Body(None, embed=True),
):
    """★ 从**任意路径**的 zip 还原（命令行 / 脚本场景）。

    path 可以是绝对路径、~ 路径，或已在备份库里的包名。
    """
    if scope not in ("data", "all", "full"):
        raise HTTPException(status_code=400, detail=f"未知的还原范围：{scope}")
    try:
        return await asyncio.to_thread(
            backup_mod.restore_from_path, path, scope, restore_secrets, True, True,
            None, services,
        )
    except FileNotFoundError as e:
        raise HTTPException(status_code=404, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=400, detail=f"还原失败：{e}")


@app.get("/api/backup/restore-script")
async def api_backup_restore_script():
    """返回一键还原脚本的内容（前端直接显示，用户可复制到新电脑）。"""
    import pathlib as _pl
    script = _pl.Path(__file__).resolve().parent / "scripts" / "restore_backup.py"
    if not script.exists():
        raise HTTPException(status_code=404, detail="还原脚本不存在")
    try:
        content = script.read_text(encoding="utf-8")
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"读脚本失败：{e}")
    return {
        "ok": True,
        "path": str(script),
        "script": content,
        "usage": [
            "python3 restore_backup.py <备份包.zip>",
            "python3 restore_backup.py --from-dir ~/Downloads --pick",
            "python3 restore_backup.py --from-dir ~/Downloads --dry-run",
        ],
    }


@app.post("/api/backup/open-dir")
async def api_backup_open_dir():
    """在访达里打开备份目录（让用户终于看到包在哪儿）。

    ★ 这会打开一个外部应用（Finder）—— 用户明确要求「看不到在哪儿里」，
      点一下打开文件夹是合理交互。
    """
    res = backup_mod.open_backup_dir()
    if not res.get("ok"):
        raise HTTPException(status_code=500, detail=res.get("error", "打开失败"))
    return res


# ================================================================ 图标

if (paths.ROOT / "assets" / "icons" / "cut").exists():
    # 透明背景的精修图标放在 cut/，但 URL 仍是 /icons/<name>.png
    app.mount("/icons", StaticFiles(directory=str(paths.ROOT / "assets" / "icons" / "cut")),
              name="icons")
elif (paths.ROOT / "assets" / "icons").exists():
    app.mount("/icons", StaticFiles(directory=str(paths.ROOT / "assets" / "icons")),
              name="icons")


# ══════════════════════════════════════════════ 统一凭据 + 扫码登录

@app.get("/api/credentials")
async def api_credentials():
    """列出全部凭据（★ **不含明文**，只给长度/来源）。"""
    return {"ok": True,
            "credentials": cred_mod.list_credentials(),
            "sites": cred_mod.site_status(),
            "env_file": str(cred_mod.env_path()),
            "env_exists": cred_mod.env_path().is_file()}


@app.get("/api/credentials/sites")
async def api_credential_sites():
    """各网站登录状态（设置页画列表用）。"""
    return {"ok": True, "sites": cred_mod.site_status()}


@app.post("/api/credentials/cookie")
async def api_set_cookie(body: dict[str, Any] = Body(...)):
    """手动保存某个网站的 cookie（扫码失败时的兜底）。"""
    site = str(body.get("site") or "").strip().lower()
    cookie = str(body.get("cookie") or "")
    try:
        return await site_login_mod.set_cookie_manually(site, cookie)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@app.delete("/api/credentials/{kind}/{name}")
async def api_delete_credential(kind: str, name: str):
    """删一个凭据（cookie 或 api key）。"""
    ok = cred_mod.delete_credential(kind, name)
    return {"ok": ok, "removed": [f"{kind}:{name}"]}


@app.post("/api/credentials/clear")
async def api_clear_credentials(body: dict[str, Any] = Body(default={})):
    """一键清除登录信息。

    ★ 默认只清**网站登录态（cookie）** —— 模型 API 密钥要单独清，
      避免误删要钱的配置。
    ★ body: {"kind": "cookie" | "api" | "all"}（默认 cookie）
    """
    kind = str(body.get("kind") or "cookie").strip().lower()
    res = cred_mod.clear_all(kind)
    return {**res, "kind": kind,
            "credentials": cred_mod.list_credentials(),
            "sites": cred_mod.site_status()}


@app.post("/api/login/start")
async def api_login_start(body: dict[str, Any] = Body(...)):
    """开始一次扫码登录（返回二维码 data URL）。"""
    site = str(body.get("site") or "").strip().lower()
    try:
        return await site_login_mod.start_login(site)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except RuntimeError as e:
        raise HTTPException(status_code=502, detail=str(e))


@app.get("/api/login/status")
async def api_login_status(session_id: str):
    """查扫码进度；扫成功会自动保存 cookie。"""
    return await site_login_mod.check_status(session_id)


@app.post("/api/login/cancel")
async def api_login_cancel(body: dict[str, Any] = Body(...)):
    """取消一次扫码登录。"""
    session_id = str(body.get("session_id") or "")
    return await site_login_mod.cancel_login(session_id)


app.mount("/banners", StaticFiles(directory=str(paths.ROOT / "assets" / "banners")),
              name="banners")


@app.get("/api/backup/{filename}")
async def api_backup_inspect(filename: str):
    try:
        return backup_mod.inspect_backup(filename)
    except FileNotFoundError as e:
        raise HTTPException(status_code=404, detail=str(e))


@app.get("/api/backup/{filename}/contents")
async def api_backup_contents(filename: str):
    """★ 看一个包里有什么（只读 zip 目录，不解压 —— 大包也很快）。

    返回：顶层结构、文件数、服务清单、还原脚本在不在里面。
    """
    try:
        return await asyncio.to_thread(backup_mod.inspect_backup, filename)
    except FileNotFoundError as e:
        raise HTTPException(status_code=404, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=400, detail=f"读包内容失败：{e}")


@app.get("/api/backup/{filename}/diff")
async def api_backup_diff(filename: str):
    """★ 还原前的差异预览（防止用一个旧包把新数据冲掉）。"""
    try:
        return await asyncio.to_thread(backup_mod.diff_backup, filename)
    except FileNotFoundError as e:
        raise HTTPException(status_code=404, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=400, detail=f"差异分析失败：{e}")


@app.post("/api/backup/{filename}/restore")
async def api_backup_restore(
    filename: str,
    scope: str = Body("all", embed=True),
    restore_secrets: bool = Body(False, embed=True),
    services: list[str] = Body(None, embed=True),
):
    """还原。

    scope: "data"（只数据+配置） / "all"（数据+代码） / "full"（再加模型+密钥）
    ★ services: 只还原选中的服务（与 scope 正交 —— scope 管维度，services 管模块）
    """
    if scope not in ("data", "all", "full"):
        raise HTTPException(status_code=400, detail=f"未知的还原范围：{scope}")
    try:
        return await asyncio.to_thread(
            backup_mod.restore_backup, filename, True, scope, restore_secrets,
            None, services,
        )
    except FileNotFoundError as e:
        raise HTTPException(status_code=404, detail=str(e))
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=400, detail=f"还原失败：{e}")


@app.post("/api/backup/cleanup")
async def api_backup_cleanup(
    keep_days: int = Body(3, embed=True),
    keep_min: int = Body(3, embed=True),
):
    """★ 清理过期备份包（默认保留最近 3 天，且至少留 keep_min 个）。"""
    try:
        return await asyncio.to_thread(backup_mod.cleanup_backups, keep_days, keep_min)
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"清理失败：{e}")


@app.delete("/api/backup/{filename}")
async def api_backup_delete(filename: str):
    try:
        return backup_mod.delete_backup(filename)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


# ================================================================ 备份（迁移用）


@app.get("/api/icons")
async def api_icons():
    """列出本地图标文件。"""
    return {"icons": icons.scan()}


@app.post("/api/icons/refresh")
async def api_icons_refresh():
    """清图标缓存（生成新图后调用）。"""
    icons.clear_cache()
    return {"ok": True}


# ================================================================ 设置

@app.get("/api/settings/schema")
async def api_settings_schema():
    """设置项定义（前端据此渲染表单）。"""
    return {
        "schema": settings_mod.schema(),
        "values": settings_mod.all_settings(),
        "paths": settings_mod.path_infos(),
        "system": settings_mod.system_info(),
        "disk": settings_mod.disk_usage(),
    }


@app.put("/api/settings")
async def api_settings_set(s: dict[str, Any] = Body(...)):
    """设置单值（带校验）。"""
    ok, err = settings_mod.validate(s.get("key", ""), s.get("value"))
    if not ok:
        raise HTTPException(status_code=400, detail=err)
    settings_mod.set_value(s["key"], s["value"])
    return {"ok": True, "key": s["key"], "value": s["value"]}


@app.get("/api/paths")
async def api_paths():
    """资料位置。"""
    return {"paths": settings_mod.path_infos()}


@app.put("/api/paths")
async def api_paths_set(key: str = Body(...), value: str = Body(...)):
    """改资料位置。"""
    ok, err = settings_mod.set_path(key, value)
    if not ok:
        raise HTTPException(status_code=400, detail=err)
    return {"ok": True, "key": key, "value": value,
            "paths": settings_mod.path_infos()}


@app.post("/api/paths/open")
async def api_paths_open(path: str = Body(..., embed=True)):
    """在访达里打开。"""
    ok, err = settings_mod.open_path(path)
    if not ok:
        raise HTTPException(status_code=400, detail=err)
    return {"ok": True}


@app.get("/api/platform")
async def api_platform():
    """★ 2026-12-07：★ 平台信息（★ 前端据此渲染「在访达/我的电脑中显示」等文案）。"""
    from hub import platform_info as PI
    return PI.info()


@app.post("/api/paths/reveal")
async def api_paths_reveal(path: str = Body(..., embed=True)):
    """在访达里定位。"""
    ok, err = settings_mod.reveal_path(path)
    if not ok:
        raise HTTPException(status_code=400, detail=err)
    return {"ok": True}


# ================================================================ 事件 / 设置

@app.get("/api/events")
async def api_events(limit: int = Query(50, ge=1, le=500), app_id: str | None = None):
    return {"events": db.recent_events(limit=limit, app_id=app_id)}


@app.get("/api/settings")
async def api_settings_get():
    return {"settings": db.all_settings()}


@app.put("/api/settings")
async def api_settings_set(s: dict[str, Any] = Body(...)):
    for k, v in s.items():
        db.set_setting(k, v)
    return {"ok": True}


# ══════════════════════════════════════════════════════════════════════
# ★ 一键清空历史信息（★ 2026-12-08 · ★ 只保留模型配置）
# ══════════════════════════════════════════════════════════════════════

# ★ ★ ★ 2026-12-09：★ ★ ★ 全量数据备份 / 一键恢复 ★ ★ ★
# ★ ★ ★ （★ ★ ★ 与 /api/backup/* 的区别：★ ★ ★
# ★ ★ ★ ★ ★ 这里只管**个人数据**（八字/体检/纪要/彩票/出行/健康…），★★ ★ ★ ★ ★
# ★ ★ ★ ★ ★ 不带模型权重、不带安装包，★ ★ ★ ★ ★ 体积小、可跨机恢复）★★★ ★ ★ ★ ★


@app.get("/api/data/backup-plan")
async def api_data_backup_plan():
    """★ 全量数据备份的预检（★ 表数/行数/体积估算）★★ ★"""
    try:
        from hub.tools import backup_data as BD
        info = BD.scan_data(paths.DATA_DIR)
        return {"ok": True, **info}
    except Exception as e:       # noqa: BLE001
        return {"ok": False, "error": str(e)}


@app.post("/api/data/backup")
async def api_data_backup(out: str = Body("", embed=True)):
    """★ 生成全量数据备份 zip ★ ★"""
    try:
        from hub.tools import backup_data as BD
        target = Path(out) if out else (paths.DATA_DIR.parent / "backups" / "AI-Hub-data-backup.zip")
        info = await asyncio.to_thread(BD.do_backup, Path(target), paths.DATA_DIR)
        return {"ok": True, "path": str(target), **info}
    except Exception as e:       # noqa: BLE001
        raise HTTPException(status_code=500, detail=f"备份失败：{e}")


@app.post("/api/data/restore")
async def api_data_restore(zip_path: str = Body(..., embed=True),
                            keep_config: bool = Body(True, embed=True)):
    """★ 从 zip 一键恢复个人数据 ★ ★"""
    try:
        from hub.tools import backup_data as BD
        p = Path(zip_path)
        if not p.exists():
            raise HTTPException(status_code=400, detail=f"找不到备份文件：{zip_path}")
        info = await asyncio.to_thread(BD.do_restore, p, paths.DATA_DIR, keep_config)
        return {"ok": True, **info}
    except HTTPException:
        raise
    except Exception as e:       # noqa: BLE001
        raise HTTPException(status_code=500, detail=f"恢复失败：{e}")


# ★ ★ ★ 2026-12-10：★ ★ ★ 云备份（★ ★ ★ 存储适配层）★★ ★ ★
# ★ ★ ★ 后端：AList / WebDAV / 本地目录（★ ★ ★ NAS）★ ★ ★


@app.get("/api/cloud/backends")
async def api_cloud_backends():
    """★ 可用的云备份后端（★ ★ ★ 凭据存 .env，★ ★ ★ 不回显明文）★★ ★"""
    from hub import cloud_backup as CB
    return {"ok": True, "backends": CB.list_backends()}


@app.post("/api/cloud/configure")
async def api_cloud_configure(backend: str = Body(..., embed=True),
                              params: dict[str, Any] = Body({}, embed=True)):
    """★ 配置一个云备份后端 ★ ★"""
    from hub import cloud_backup as CB
    try:
        return CB.configure(backend, params)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@app.post("/api/cloud/probe")
async def api_cloud_probe(backend: str = Body(..., embed=True)):
    """★ 测一下能不能连通 ★ ★"""
    from hub import cloud_backup as CB
    return CB.probe(backend)


@app.post("/api/cloud/backup-and-upload")
async def api_cloud_backup_and_upload(backend: str = Body(..., embed=True),
                                       note: str = Body("", embed=True)):
    """★ ★ ★ 生成全量备份并直接上传到云端（★ ★ ★ 一条龙）★★ ★ ★

    ★ ★ ★ 2026-12-10 改：★ ★ ★
    ★ ★ ★ 原来上传的文件名是 ``aihub-cloud-<时间戳>.zip``，★ ★ ★
    ★ ★ ★ **不含日期格式** ⇒ ★ ★ ★ 备份历史里看不出是哪天的备份，★★ ★ ★
    ★ ★ ★ ★ ★ 而且本地临时文件写在 /tmp（★ ★ ★ 装版也能写，★ ★ ★ 但不干净）★★★ ★ ★
    ★ ★ ★ ⇒ ★ ★ ★ 现在命名成 ``aihub-backup-YYYYmmdd-HHMMSS.zip``，★★ ★ ★
    ★ ★ ★ ★ ★ 临时文件用 tempfile，★ ★ ★ ★ ★ 完事自动清。★★ ★ ★
    """
    import asyncio as _aio
    import tempfile as _tf
    import time as _t
    from hub import cloud_backup as CB
    from hub.tools import backup_data as BD

    # ★ ★ ★ ★ 统一库路径：★ ★ ★ DATA_DIR 是运行时值（★ ★ ★ 装版会重定向）★★ ★ ★
    data_dir = paths.DATA_DIR
    tmpdir = Path(_tf.mkdtemp(prefix="aihub-cloud-backup-"))
    stamp = _t.strftime("%Y%m%d-%H%M%S")
    tmp = tmpdir / f"aihub-backup-{stamp}.zip"
    remote_name = f"aihub-backup-{stamp}.zip"
    try:
        info = await _aio.to_thread(BD.do_backup, tmp, data_dir)
        r = await _aio.to_thread(CB.upload, backend, str(tmp), remote_name)
        ok = bool(r.get("ok"))
        return {
            "ok": ok,
            "remote": remote_name,
            "created": info.get("created"),
            "backup": {
                "bytes": info.get("zip_bytes"), "tables": info.get("table_count"),
                "rows": info.get("total_rows"), "files": info.get("file_count"),
                "elapsed": info.get("elapsed")},
            "upload": r,
            "error": None if ok else (r.get("error") or "上传失败"),
        }
    except Exception as e:      # noqa: BLE001
        raise HTTPException(status_code=500, detail=f"备份并上传失败：{e}")
    finally:
        try:
            shutil.rmtree(tmpdir, ignore_errors=True)
        except Exception:
            pass


@app.post("/api/cloud/upload")
async def api_cloud_upload(backend: str = Body(..., embed=True),
                            local_path: str = Body(..., embed=True),
                            remote_name: str = Body("", embed=True)):
    """★ 把一个本地文件（比如备份 zip）上传到云端 ★ ★"""
    import asyncio as _aio
    from hub import cloud_backup as CB
    return await _aio.to_thread(CB.upload, backend, local_path, remote_name)


@app.post("/api/cloud/download")
async def api_cloud_download(backend: str = Body(..., embed=True),
                              remote_name: str = Body(..., embed=True),
                              dest: str = Body(..., embed=True)):
    """★ 从云端下载一个文件到本地 ★ ★"""
    import asyncio as _aio
    from hub import cloud_backup as CB
    return await _aio.to_thread(CB.download, backend, remote_name, dest)


@app.post("/api/cloud/list")
async def api_cloud_list(backend: str = Body(..., embed=True)):
    """★ 列出云端备份文件 ★ ★"""
    from hub import cloud_backup as CB
    return CB.list_files(backend)


@app.get("/api/cloud/config")
async def api_cloud_config(backend: str = Query("alist")):
    """★ 回显一个后端的配置（★ ★ ★ **不含密码/token 明文**）★★ ★"""
    from hub import cloud_backup as CB
    return {"ok": True, "backend": backend, "config": CB.get_config(backend)}


@app.post("/api/cloud/delete")
async def api_cloud_delete(backend: str = Body(..., embed=True),
                           remote_name: str = Body(..., embed=True)):
    """★ 删除云端的一个备份文件 ★ ★"""
    from hub import cloud_backup as CB
    return await asyncio.to_thread(CB.delete, backend, remote_name)


@app.post("/api/cloud/restore")
async def api_cloud_restore(backend: str = Body(..., embed=True),
                             remote_name: str = Body(..., embed=True),
                             keep_config: bool = Body(True, embed=True)):
    """★ ★ ★ 从云端下载并**直接恢复**到本机数据目录 ★ ★ ★

    流程：下载到临时目录 → ``backup_data.do_restore()`` 覆盖回 DATA_DIR。
    ★ ★ ★ 恢复的是**统一库 + 各模块数据**（★ ★ ★ 与本地备份同一套逻辑）★★ ★ ★
    """
    import asyncio as _aio
    import tempfile as _tf
    from hub import cloud_backup as CB
    from hub.tools import backup_data as BD

    # ★ ★ ★ ★ 注意：★ ★ ★ DB_FILE 是**导入时**的常量，★ ★ ★
    # ★ ★ ★ ★ DATA_DIR 才是运行时值（★ ★ ★ 装版会重定向）★★ ★ ★
    # ★ ★ ★ ★ ⇒ ★ ★ ★ 一律用 paths.DATA_DIR / "hub.db" ★ ★ ★ ★
    data_dir = paths.DATA_DIR
    tmpdir = Path(_tf.mkdtemp(prefix="aihub-cloud-restore-"))
    zip_path = tmpdir / "restore.zip"
    try:
        dl = await _aio.to_thread(CB.download, backend, remote_name, str(zip_path))
        if not dl.get("ok"):
            raise HTTPException(status_code=400,
                                detail=f"下载失败：{dl.get('error') or '未知错误'}")
        res = await _aio.to_thread(BD.do_restore, zip_path, data_dir, keep_config)
        return {"ok": True, "remote": remote_name, "restore": res,
                "data_dir": str(data_dir)}
    except HTTPException:
        raise
    except Exception as e:  # noqa: BLE001
        raise HTTPException(status_code=500, detail=f"云端恢复失败：{e}")
    finally:
        try:
            shutil.rmtree(tmpdir, ignore_errors=True)
        except Exception:
            pass


@app.get("/api/cloud/history")
async def api_cloud_history(backend: str = Query("alist")):
    """★ ★ ★ 备份历史（★ ★ ★ 时间 / 大小 / 版本）★★ ★

    ★ 来自云端目录列表 + 备份包 manifest（★ ★ ★ manifest 要下下来才准）★★ ★
    """
    import asyncio as _aio
    from hub import cloud_backup as CB

    lst = CB.list_files(backend)
    if not lst.get("ok"):
        return lst
    items = lst.get("items") or []
    out = []
    for it in items:
        name = it.get("name") or ""
        if it.get("is_dir"):
            continue
        out.append({
            "name": name,
            "size": it.get("size") or 0,
            "modified": it.get("modified"),
            "version": _backup_version(name),
        })
    # ★ ★ ★ 按时间倒序（★ ★ ★ 新的在前）★★ ★
    out.sort(key=lambda x: str(x.get("modified") or ""), reverse=True)
    return {"ok": True, "backend": backend, "history": out}


def _backup_version(name: str) -> str:
    """★ 从文件名里抽出时间戳（★ ★ ★ 备份包命名：aihub-backup-YYYYmmdd-HHMMSS.zip）★★ ★"""
    import re as _re
    m = _re.search(r"(\d{4})(\d{2})(\d{2})[-_](\d{2})(\d{2})(\d{2})", name)
    if not m:
        return ""
    return f"{m.group(1)}-{m.group(2)}-{m.group(3)} {m.group(4)}:{m.group(5)}:{m.group(6)}"


@app.get("/api/data/clear-plan")
async def api_data_clear_plan():
    """★ ★ 预览要清什么（★ ★ 前端先展示明细，★ ★ 用户确认后再执行）。"""
    try:
        from hub.tools import clear_history as CH
        return CH.plan()
    except Exception as e:      # noqa: BLE001
        return {"ok": False, "error": f"{type(e).__name__}: {e}"}


@app.post("/api/data/clear")
async def api_data_clear(payload: dict[str, Any] = Body(default={})):
    """★ ★ 执行清空。★ ★ 必须 ``confirm: true``。"""
    if not payload.get("confirm"):
        return {"ok": False,
                "error": "需要 confirm=true（★ ★ 请先确认预览清单）"}
    try:
        from hub.tools import clear_history as CH
        r = CH.execute(confirm=True)
        return r
    except Exception as e:      # noqa: BLE001
        return {"ok": False, "error": f"{type(e).__name__}: {e}"}


@app.get("/api/health")
async def api_health():
    return {"ok": True, "service": "贾虎 AI 工作台", "version": app.version}


# ================================================================ 静态前端

if paths.WEB_DIR.exists():
    # /static 指向 web/static 目录本身（modifier.html / steam.html 等独立页面）
    _static_dir = paths.WEB_DIR / "static"
    if _static_dir.exists():
        app.mount("/static", StaticFiles(directory=str(_static_dir)), name="static")
    # /assets 指向 web 目录（style.css / app.js / particles.js / index.html）
    app.mount("/assets", StaticFiles(directory=str(paths.WEB_DIR)), name="assets")


@app.get("/")
async def index():
    f = paths.WEB_DIR / "index.html"
    if not f.exists():
        return JSONResponse({"error": "前端文件缺失"}, status_code=500)
    return FileResponse(str(f))
