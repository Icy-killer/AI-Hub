#!/usr/bin/env python3
"""给 hub/server.py 加备份相关的新路由（2026-12-04 选择式备份）。

★ 只在备份段落里加路由，不改其它路由的签名。
★ ★ app.mount("/", StaticFiles(...)) 保持在最后 —— 不动它。

新增路由：
  GET  /api/backup/services         → 可勾选的服务清单 + 体积预估
  POST /api/backup/create           → 加 services 字段（按勾选打包）
  POST /api/backup/estimate         → 按勾选算体积（不打包）
  POST /api/backup/create-async     → 异步打包（带进度轮询）
  GET  /api/backup/progress/{job}   → 查打包进度
  GET  /api/backup/{f}/contents     → 包内清单（只列不取）
  POST /api/backup/{f}/restore      → 加 services 字段（按服务还原）
  POST /api/backup/upload/restore   → 加 services 字段
  POST /api/backup/restore-from-path→ 加 services 字段
"""
from __future__ import annotations

import pathlib

P = pathlib.Path("/Users/jiahu/AI-Hub/hub/server.py")
s = P.read_text(encoding="utf-8")
orig_len = len(s)

# ═══════════════════════════════════════════════════════════════
# 一、导入 backup_services
# ═══════════════════════════════════════════════════════════════
old = "from . import backup as backup_mod\n"
new = "from . import backup as backup_mod\nfrom . import backup_services as bsvc_mod\n"
assert old in s, "backup import 没找到"
s = s.replace(old, new, 1)

# ═══════════════════════════════════════════════════════════════
# 二、异步打包任务表（放在备份段落之前）
# ═══════════════════════════════════════════════════════════════
old = "# ================================================================ 备份\n"
new = '''# ================================================================ 备份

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
            res = await asyncio.to_thread(
                backup_mod.create_backup, note, True, True, True,
                include_secrets, True, progress, services)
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
'''
assert old in s, "备份段落锚点没找到"
s = s.replace(old, new, 1)

# ═══════════════════════════════════════════════════════════════
# 三、/api/backup/create 加 services
# ═══════════════════════════════════════════════════════════════
old = '''@app.post("/api/backup/create")
async def api_backup_create(
    note: str = Body("", embed=True),
    include_modules: bool = Body(True, embed=True),
    include_db: bool = Body(True, embed=True),
    include_model_manifest: bool = Body(True, embed=True),
    include_secrets: bool = Body(False, embed=True),
    include_hub_web: bool = Body(True, embed=True),
):
    """打备份包。

    ★ 2026-12-03：本地模型**权重不再打包**（跟设备绑定，搬过去跑不了）。
      改为：
        · 在线模型 → 完整配置（provider/base_url/model/优先级）**会带**
        · API 密钥 → include_secrets=True 才带（明文）
        · 本地模型 → 只生成**清单**（名字/来源/体积/校验），目标机自己下
    """
    try:
        return await asyncio.to_thread(
            backup_mod.create_backup, note, include_modules, include_db,
            include_model_manifest, include_secrets, include_hub_web,
        )
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"备份失败：{e}")'''
new = '''@app.post("/api/backup/create")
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
        raise HTTPException(status_code=500, detail=f"备份失败：{e}")'''
assert old in s, "create 路由没找到"
s = s.replace(old, new, 1)

# ═══════════════════════════════════════════════════════════════
# 四、上传还原：加 services
# ═══════════════════════════════════════════════════════════════
old = '''@app.post("/api/backup/upload/restore")
async def api_backup_upload_restore(
    file: UploadFile = File(...),
    scope: str = Body("all", embed=True),
    restore_secrets: bool = Body(False, embed=True),
):'''
new = '''@app.post("/api/backup/upload/restore")
async def api_backup_upload_restore(
    file: UploadFile = File(...),
    scope: str = Body("all", embed=True),
    restore_secrets: bool = Body(False, embed=True),
    services: list[str] = Body(None, embed=True),
):'''
assert old in s, "upload 路由签名没找到"
s = s.replace(old, new, 1)

old = '''    try:
        result = await asyncio.to_thread(
            backup_mod.restore_backup, dest.name, True, scope, restore_secrets,
        )
    except Exception as e:
        dest.unlink(missing_ok=True)
        raise HTTPException(status_code=400, detail=f"还原失败：{e}")'''
new = '''    try:
        result = await asyncio.to_thread(
            backup_mod.restore_backup, dest.name, True, scope, restore_secrets,
            None, services,
        )
    except Exception as e:
        dest.unlink(missing_ok=True)
        raise HTTPException(status_code=400, detail=f"还原失败：{e}")'''
assert old in s, "upload 调用段没找到"
s = s.replace(old, new, 1)

# ═══════════════════════════════════════════════════════════════
# 五、restore-from-path：加 services
# ═══════════════════════════════════════════════════════════════
old = '''@app.post("/api/backup/restore-from-path")
async def api_backup_restore_from_path(
    path: str = Body(..., embed=True),
    scope: str = Body("all", embed=True),
    restore_secrets: bool = Body(False, embed=True),
):'''
new = '''@app.post("/api/backup/restore-from-path")
async def api_backup_restore_from_path(
    path: str = Body(..., embed=True),
    scope: str = Body("all", embed=True),
    restore_secrets: bool = Body(False, embed=True),
    services: list[str] = Body(None, embed=True),
):'''
assert old in s, "restore-from-path 签名没找到"
s = s.replace(old, new, 1)

old = '''        return await asyncio.to_thread(
            backup_mod.restore_from_path, path, scope, restore_secrets, True, True,
        )'''
new = '''        return await asyncio.to_thread(
            backup_mod.restore_from_path, path, scope, restore_secrets, True, True,
            None, services,
        )'''
assert old in s, "restore-from-path 调用段没找到"
s = s.replace(old, new, 1)

# ═══════════════════════════════════════════════════════════════
# 六、/{filename}/restore：加 services
# ═══════════════════════════════════════════════════════════════
old = '''@app.post("/api/backup/{filename}/restore")
async def api_backup_restore(
    filename: str,
    scope: str = Body("all", embed=True),
    restore_secrets: bool = Body(False, embed=True),
):
    """还原。

    scope: "data"（只数据+配置） / "all"（数据+代码） / "full"（再加模型+密钥）
    """
    if scope not in ("data", "all", "full"):
        raise HTTPException(status_code=400, detail=f"未知的还原范围：{scope}")
    try:
        return await asyncio.to_thread(
            backup_mod.restore_backup, filename, True, scope, restore_secrets,
        )
    except FileNotFoundError as e:
        raise HTTPException(status_code=404, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=400, detail=f"还原失败：{e}")'''
new = '''@app.post("/api/backup/{filename}/restore")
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
        raise HTTPException(status_code=400, detail=f"还原失败：{e}")'''
assert old in s, "restore 路由没找到"
s = s.replace(old, new, 1)

# ═══════════════════════════════════════════════════════════════
# 七、包内清单接口（只列不取）+ list 里带 restore_script_url
# ═══════════════════════════════════════════════════════════════
old = '''@app.get("/api/backup/{filename}/diff")
async def api_backup_diff(filename: str):'''
new = '''@app.get("/api/backup/{filename}/contents")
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
async def api_backup_diff(filename: str):'''
assert old in s, "diff 路由锚点没找到"
s = s.replace(old, new, 1)

# list 里补 dir_total_bytes / services
old = '''    return {
        "backups": backup_mod.list_backups(),
        "dir": backup_dir,
        "dir_exists": backup_mod.paths.BACKUP_DIR.is_dir(),
        "restore_script_url": str(script) if script.exists() else "",
        "restore_script_hint": (
            "python3 hub/scripts/restore_backup.py <备份包路径>"),
    }'''
new = '''    backups = await asyncio.to_thread(backup_mod.list_backups)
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
    }'''
assert old in s, "list 返回段没找到"
s = s.replace(old, new, 1)

P.write_text(s, encoding="utf-8")
print(f"OK  server.py: {orig_len} -> {len(s)} chars (+{len(s)-orig_len})")
