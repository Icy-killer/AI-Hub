#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""贾虎 AI 工作台 · 本地漫剧 · **修复 / 断点续跑 / 批量重试**。

用户原话：「最重要还有**修复、截断状态**啥的」。

这里的「修复」有两层意思，本模块都做：

1. **重跑修复（repair）** —— 某个环节失败了/中断了，
   点「修复并重跑」**只重跑那一环节**，不从头来。
   关键帧出了 8/15 张，第 8 张失败 → 只出第 8 张，其余 7 张不动。

2. **自动修复（auto_fix）** —— 截断项的**可操作处理**：
   拆台词、拆镜头、改短时长、改总时长、补提示词……

## 续跑的三个层次

    阶段级   只重跑某个 stage（keyframes / video / ...）
    单元级   只重跑某个单元（S08 这一镜的关键帧 / 这一镜的片段）
    元素级   只补**缺的那些**（已有 8 张 → 只出剩下 7 张）

## 批量重试

失败的单元自动重试 N 次（``MAX_RETRY``），每次换一个 seed。
重试次数与最终错误都写进 ``manju_tasks`` 表，界面能看到。
"""
from __future__ import annotations

import json
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

_HUB_ROOT = Path(__file__).resolve().parent.parent.parent.parent
if str(_HUB_ROOT) not in sys.path:
    sys.path.insert(0, str(_HUB_ROOT))

from hub import db  # noqa: E402

from . import paths, store  # noqa: E402

#: 阶段顺序（与引擎流水线一致）
#: ★ 2026-11-30 加入 audio —— 配音/音轨阶段实现了（manju.voice）
STAGES = ("script", "storyboard", "assets", "keyframes", "video", "audio",
          "assemble")

STAGE_NAMES = {
    "script": "生成剧本",
    "storyboard": "生成分镜表",
    "assets": "生成资产层",
    "keyframes": "关键帧出图",
    "video": "视频生成",
    "audio": "配音 / 音轨",
    "assemble": "成片装配",
}

#: 单元级阶段的产出物扩展名
UNIT_EXT = {
    "keyframes": ".png",
    "video": ".mp4",
}

#: 自动重试次数
MAX_RETRY = 3

#: ★★ 引擎 CLI 各 stage 的**参数能力矩阵**（实测 `manju <stage> --help` 得出）。
#:   stage      --aspect  --force  --only  --backend  --tier
#:   script       ✗        ✗       ✗        ✗         ✗
#:   storyboard   ✓        ✗       ✗        ✗         ✗
#:   assets       ✗        ✗       ✗        ✓         ✗
#:   keyframes    ✓        ✓       ✓        ✓         ✗
#:   video        ✓        ✓       ✗        ✗         ✓
#:   audio        ✗        ✗       ✗        ✗         ✗
#:   assemble     ✓        ✗       ✗        ✗         ✗
#:
#: ★ 给不支持的 stage 传这些参数，argparse 会**直接拒绝整个命令**：
#:     "manju: error: unrecognized arguments: --aspect"
#:   → 所以下面三个集合是**硬约束**，不是优化。
ASPECT_STAGES = frozenset({"storyboard", "keyframes", "video", "assemble"})
FORCE_STAGES = frozenset({"keyframes", "video"})
ONLY_STAGES = frozenset({"keyframes"})

#: 单次阶段超时（秒）
STAGE_TIMEOUT = {
    "script": 900,
    "storyboard": 1200,
    "assets": 1800,
    "keyframes": 3600 * 3,
    "video": 3600 * 6,
    "audio": 900,
    "assemble": 3600,
}


# ---------------------------------------------------------------- 单元索引

def unit_paths(project_slug: str, stage: str) -> list[Path]:
    """某阶段的产出目录。"""
    root = paths.PROJECTS_DIR / project_slug
    sub = {
        "script": "01_script",
        "storyboard": "02_storyboard",
        "assets": "03_assets",
        "keyframes": "04_keyframes",
        "video": "05_clips",
        "audio": "06_audio",
        "assemble": "07_assembly",
    }.get(stage, "")
    if not sub:
        return []
    d = root / sub
    return [d] if d.exists() else []


def unit_ids_for_stage(project_slug: str, stage: str,
                       storyboard: dict[str, Any] | None = None
                       ) -> list[str]:
    """一个阶段要产出哪些「单元」（镜号列表）。"""
    if stage in ("keyframes", "video"):
        shots = (storyboard or {}).get("shots") or []
        return [str(s.get("id")) for s in shots if s.get("id")]
    if stage == "assets":
        chars = (storyboard or {}).get("characters") or []
        return [str(c.get("id")) for c in chars if c.get("id")]
    return []


def existing_units(project_slug: str, stage: str) -> dict[str, Path]:
    """已产出的单元 → 路径。"""
    out: dict[str, Path] = {}
    ext = UNIT_EXT.get(stage)
    if not ext:
        return out
    for d in unit_paths(project_slug, stage):
        for f in d.glob(f"*{ext}"):
            if f.name.endswith(f"_last.png"):
                continue
            out[f.stem] = f
    return out


def missing_units(project_slug: str, stage: str,
                  storyboard: dict[str, Any] | None = None) -> list[str]:
    """缺哪些单元（断点续跑要补的那些）。"""
    ids = unit_ids_for_stage(project_slug, stage, storyboard)
    if not ids:
        return []
    have = existing_units(project_slug, stage)
    return [i for i in ids if i not in have]


# ---------------------------------------------------------------- 任务记录

def start_task(project_slug: str, stage: str, unit: str = "",
               mode: str = "stage", attempts: int = 0,
               detail: dict[str, Any] | None = None) -> int:
    """开一条任务记录（running）。"""
    pid = _project_id(project_slug)
    return db.execute(
        "INSERT INTO manju_tasks "
        "(project_id, stage, unit, mode, status, attempts, detail, "
        " started_at) VALUES (?,?,?,?,'running',?,?,datetime('now','localtime'))",
        (pid, stage, unit, mode, attempts,
         json.dumps(detail or {}, ensure_ascii=False)),
    )


def finish_task(task_id: int, status: str, detail: dict[str, Any] | None = None,
                note: str = "", elapsed: float | None = None) -> None:
    db.execute(
        "UPDATE manju_tasks SET status=?, finished_at=datetime('now','localtime'), "
        " elapsed_seconds=?, detail=?, note=? WHERE id=?",
        (status, elapsed,
         json.dumps(detail or {}, ensure_ascii=False), note, task_id),
    )


def list_tasks(project_slug: str | None = None, limit: int = 60) -> list[dict[str, Any]]:
    sql = ("SELECT t.*, p.slug FROM manju_tasks t "
           "LEFT JOIN manju_projects p ON p.id=t.project_id ")
    params: list[Any] = []
    if project_slug:
        sql += "WHERE t.project_id=(SELECT id FROM manju_projects WHERE slug=?) "
        params.append(project_slug)
    sql += "ORDER BY t.id DESC LIMIT ?"
    params.append(limit)
    out = []
    for r in db.query(sql, params):
        d = dict(r)
        try:
            d["detail"] = json.loads(d.get("detail") or "{}")
        except json.JSONDecodeError:
            d["detail"] = {}
        out.append(d)
    return out


def _project_id(slug: str) -> int | None:
    r = db.query_one("SELECT id FROM manju_projects WHERE slug=?", (slug,))
    return int(r["id"]) if r else None


# ---------------------------------------------------------------- 执行引擎

def _run_engine(args: list[str], timeout: int,
                on_proc: Any = None) -> dict[str, Any]:
    """调引擎 CLI，拿 JSON 结果。

    ``on_proc``：把 Popen 对象交给调用方（任务队列要能杀它实现「取消」）。
    """
    py = paths.python_exe()
    engine = str(paths.ENGINE_DIR)
    env = {**__import__("os").environ,
           "MANJU_ROOT": str(paths.RUNTIME_ROOT),
           "PYTHONUNBUFFERED": "1"}
    t0 = time.perf_counter()
    try:
        proc = subprocess.Popen(
            [py, "-m", "manju.cli", *args, "--json"],
            cwd=engine, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            text=True, env=env)
    except OSError as e:
        return {"ok": False, "error": f"无法启动引擎：{e}",
                "elapsed": 0, "stdout": "", "stderr": ""}
    if on_proc is not None:
        try:
            on_proc(proc)
        except Exception:  # noqa: BLE001
            pass
    try:
        stdout, stderr = proc.communicate(timeout=timeout)
    except subprocess.TimeoutExpired:
        proc.kill()
        try:
            proc.communicate(timeout=10)
        except Exception:  # noqa: BLE001
            pass
        return {"ok": False, "error": f"阶段超时（>{timeout}s）",
                "elapsed": timeout, "stdout": "", "stderr": ""}

    elapsed = round(time.perf_counter() - t0, 2)
    raw = stdout or ""
    start, end = raw.find("{"), raw.rfind("}")
    data: Any = None
    if start >= 0 and end > start:
        try:
            data = json.loads(raw[start:end + 1])
        except json.JSONDecodeError:
            data = None
    if data is None:
        killed = proc.returncode in (-9, -15, 137, 143)
        return {
            "ok": False,
            "error": ("进程被终止（任务已取消）" if killed else
                      (stderr or raw or "引擎没有返回可解析的结果")[-1500:]),
            "elapsed": elapsed,
            "returncode": proc.returncode,
            "stdout": raw[-2500:],
            "stderr": (stderr or "")[-2500:],
        }
    data.setdefault("elapsed", elapsed)
    data.setdefault("returncode", proc.returncode)
    return data


def run_stage(project_slug: str, stage: str, *,
              only: list[str] | None = None,
              force: bool = False,
              tier: str = "",
              aspect: str = "",
              max_retry: int = MAX_RETRY,
              on_proc: Any = None,
              should_cancel: Any = None) -> dict[str, Any]:
    """跑一个阶段（可指定只跑某几个单元），**自动重试**。

    这是「修复并重跑」的底层实现：
      - ``only=["S08"]`` → 只跑 S08 这一单元
      - ``only=None`` + 产出已存在 → 只补缺失的（断点续跑）
      - ``force=True``   → 全部重跑

    任务队列（jobs.py）额外传：
      - ``on_proc``       拿到 Popen，取消时直接杀
      - ``should_cancel`` 每次尝试前问一句「取消了吗」
    """
    if stage not in STAGES:
        return {"ok": False, "error": f"未知阶段：{stage}"}

    def _cancelled() -> bool:
        try:
            return bool(should_cancel and should_cancel())
        except Exception:  # noqa: BLE001
            return False

    if _cancelled():
        return {"ok": False, "cancelled": True, "stage": stage,
                "error": "任务已取消"}

    detail = store.project_detail(project_slug)
    if detail is None:
        return {"ok": False, "error": f"找不到项目：{project_slug}"}
    sb = detail.get("storyboard_raw") or {}

    task_id = start_task(project_slug, stage, unit=(",".join(only) if only else ""),
                          mode="unit" if only else "stage",
                          detail={"only": only, "tier": tier, "force": force})

    args = [stage, "--project", project_slug]
    # ★★ 2026-12-04 真 bug 修复：
    #   `manju script` 的主题是**位置参数**（`manju script --project X <theme>`），
    #   原来只传了 `--project` → argparse 直接拒绝：
    #     "manju: error: the following arguments are required: theme"
    #   → script 阶段必须补上 theme（从项目记录取）。
    #   同时把项目里的题材/基调/时长/角色/冲突一并带上，
    #   否则引擎会用硬编码默认值（都市悬疑/60秒/2-3人），和用户建的项目对不上。
    if stage == "script":
        theme = str(detail.get("theme") or detail.get("title") or "").strip()
        if not theme:
            return {"ok": False, "stage": stage,
                    "error": "项目没有主题，无法生成剧本"}
        args += [theme]
        if detail.get("genre"):
            args += ["--genre", str(detail["genre"])]
        if detail.get("tone"):
            args += ["--tone", str(detail["tone"])]
        if detail.get("total_seconds"):
            args += ["--seconds", str(int(detail["total_seconds"]))]
        if detail.get("characters"):
            args += ["--characters", str(detail["characters"])]
        if detail.get("conflict"):
            args += ["--conflict", str(detail["conflict"])]
    if only and stage in ONLY_STAGES:
        args += ["--only", *only]
    if force and stage in FORCE_STAGES:
        args += ["--force"]
    if stage == "keyframes" and tier:
        args += ["--backend", _backend_for_tier(tier)]
    if stage == "video" and tier:
        args += ["--tier", _video_tier_for(tier)]
    # ★★ 2026-12-04 真 bug 修复：
    #   引擎 CLI **只有部分 stage 支持 `--aspect`**（实测）：
    #     支持：storyboard / keyframes / video / assemble
    #     不支持：script / assets / audio
    #   原来**无条件**传 → `manju script --aspect vertical` 直接被 argparse 拒绝：
    #     "unrecognized arguments: --aspect" → 阶段 100% 失败。
    #   → 只给支持的 stage 传。
    if aspect and stage in ASPECT_STAGES:
        args += ["--aspect", aspect]
    if stage in ("keyframes", "video") and not only and not force:
        # 断点续跑：只补缺失单元
        missing = missing_units(project_slug, stage, sb)
        if not missing:
            finish_task(task_id, "ok", {"skipped": "无缺失单元"},
                        note="全部已产出，无需重跑")
            return {"ok": True, "stage": stage, "skipped": True,
                    "message": "该阶段已全部产出，无需重跑",
                    "tasks": list_tasks(project_slug, 5)}
        only = missing
        args = [stage, "--project", project_slug]
        # ★ 只有 keyframes / video 支持 `--only`（这两个 stage 都在 ONLY_STAGES 里）
        if stage in ONLY_STAGES:
            args += ["--only", *missing]
        if tier:
            args += (["--backend", _backend_for_tier(tier)] if stage == "keyframes"
                     else ["--tier", _video_tier_for(tier)])
        if aspect and stage in ASPECT_STAGES:
            args += ["--aspect", aspect]

    timeout = STAGE_TIMEOUT.get(stage, 1800)
    last: dict[str, Any] = {}
    for attempt in range(1, max_retry + 1):
        if _cancelled():
            finish_task(task_id, "cancelled", {"cancelled": True},
                        note="用户取消")
            return {"ok": False, "cancelled": True, "stage": stage,
                    "error": "任务已取消", "tasks": list_tasks(project_slug, 5)}
        last = _run_engine(args, timeout, on_proc=on_proc)
        if last.get("ok"):
            # ★★ 2026-12-04 真 bug 修复：
            #   引擎 CLI 只写**文件系统**（~/.manju/projects/<slug>/01_script/script.json），
            #   **不写数据库**。而前端 `store.project_detail()` 读的是数据库
            #   → 阶段明明成功（status=ok），UI 上却**看不到剧本**。
            #   → 阶段成功后统一把产物同步进库。
            _sync_stage_outputs(project_slug, stage)
            finish_task(task_id, "ok", {**last, "attempts": attempt},
                        elapsed=last.get("elapsed"))
            store.log_run(stage, project_slug, status="ok",
                          elapsed=last.get("elapsed"),
                          detail={"unit": only, "attempts": attempt, "tier": tier})
            return {"ok": True, "stage": stage, "attempts": attempt,
                    "result": last, "tasks": list_tasks(project_slug, 5)}
        # 被取消 → 不再重试、不判失败
        if _cancelled():
            finish_task(task_id, "cancelled", {**last, "cancelled": True},
                        note="用户取消", elapsed=last.get("elapsed"))
            store.log_run(stage, project_slug, status="cancelled",
                          elapsed=last.get("elapsed"),
                          detail={"unit": only, "cancelled": True})
            return {"ok": False, "cancelled": True, "stage": stage,
                    "error": "任务已取消", "result": last,
                    "tasks": list_tasks(project_slug, 5)}
        # 引擎报错但可能已经产出了一部分 → 看产出目录有没有新增
        if _has_any_output(project_slug, stage, only):
            finish_task(task_id, "degraded", {**last, "attempts": attempt},
                        note="部分产出，已保留可续跑状态",
                        elapsed=last.get("elapsed"))
            store.log_run(stage, project_slug, status="degraded",
                          elapsed=last.get("elapsed"),
                          detail={"unit": only, "attempts": attempt,
                                  "error": last.get("error")})
            return {"ok": False, "degraded": True, "stage": stage,
                    "attempts": attempt, "result": last,
                    "message": "部分产出已保留，可点「继续」补齐剩余",
                    "tasks": list_tasks(project_slug, 5)}
        if attempt < max_retry:
            time.sleep(min(5 * attempt, 15))

    finish_task(task_id, "failed", {**last, "attempts": max_retry},
                note=str(last.get("error") or "")[:500],
                elapsed=last.get("elapsed"))
    store.log_run(stage, project_slug, status="failed",
                  elapsed=last.get("elapsed"),
                  detail={"unit": only, "attempts": max_retry,
                          "error": last.get("error")})
    return {"ok": False, "stage": stage, "attempts": max_retry,
            "result": last, "error": last.get("error"),
            "message": f"重试 {max_retry} 次仍失败",
            "tasks": list_tasks(project_slug, 5)}


def _has_any_output(project_slug: str, stage: str,
                    only: list[str] | None) -> bool:
    """该阶段是否已经有产出（用于判断「部分成功」）。

    ★★ 2026-12-06 真 bug 修复：
      原来只看 ``existing_units()``，而它只认 keyframes(.png) / video(.mp4)
      两个「按镜头出单元」的阶段。script / storyboard / assets / assemble
      是**整阶段出文件**的阶段 → ``existing_units`` 永远返回空
      → ``_has_any_output`` 恒为 False
      → 即使引擎**已经写出了 storyboard.json**，阶段仍被判成「失败」，
        还白白重试 3 次（每一次都要跑一遍 LLM 分镜，非常慢）。
      典型症状：分镜 17 镜全出来了，界面却显示「重试 3 次仍失败」。

      现在改成：单元阶段按单元判断；整阶段阶段直接看产出目录里有没有文件。
    """
    if only:
        have = existing_units(project_slug, stage)
        if any(u in have for u in only):
            return True
        # 单元没全出来，但阶段主文件可能已经写好（storyboard.json 等）
        return _has_stage_file(project_slug, stage)
    if existing_units(project_slug, stage):
        return True
    return _has_stage_file(project_slug, stage)


#: 各阶段「主产物」文件名（用于判断整阶段是否已经产出）
STAGE_MAIN_FILES = {
    "script": ["script.json"],
    "storyboard": ["storyboard.json"],
    "assets": ["assets.json", "style_guide.json"],
    "assemble": [],
    "audio": [],
}


def _has_stage_file(project_slug: str, stage: str) -> bool:
    """整阶段的主产物文件是否已经落盘。"""
    names = STAGE_MAIN_FILES.get(stage)
    if not names:
        return False
    for d in unit_paths(project_slug, stage):
        for n in names:
            if (d / n).exists() and (d / n).stat().st_size > 0:
                return True
    return False


def _backend_for_tier(tier: str) -> str:
    """档位 → 引擎 backend（zimage / flux）。"""
    try:
        from hub import presets
        t = presets.get_tier(tier, "image")
        return (t or {}).get("engine", "flux")
    except Exception:  # noqa: BLE001
        return "flux"


def _video_tier_for(tier: str) -> str:
    """共享档位 → 引擎视频档位名。

    ★★ 2026-12-05 档位统一（用户诉求：快速视频 + **MiniMax H3 极高标准视频**）：
      swift    → fast     （Wan2.2 Turbo 4 步，832x480）
      standard → quality  （Wan2.2 Turbo 4 步，720p）
      high     → long     （Wan2.2 8 步原始，832x480，25 分钟/镜）
      ★ ultra  → h3       （**MiniMax H3 云端**，2K + 原生音轨，约 1.5 分钟/镜）
    ★ 注意：原来的映射是 ``ultra → long``（25 分钟/镜的低分辨率本地档），
      ★ 与用户要的「H3 极高标准」完全不是一回事 → 已改。
    """
    mapping = {"swift": "fast", "standard": "quality",
               "high": "long", "ultra": "h3"}
    return mapping.get(tier, "fast")


# ---------------------------------------------------------------- 修复动作

def auto_fix(project_slug: str, action_id: str, target: str = "",
             arg: Any = None, stage: str = "",
             storyboard: dict[str, Any] | None = None,
             script: dict[str, Any] | None = None) -> dict[str, Any]:
    """执行一个**自动修复动作**（截断项的「可操作处理」）。

    支持：
      - 剧本层：shorten_line / extend_beat / split_beat / trim_beats /
                auto_continuity_lock / auto_appearance / auto_scene_lock
      - 分镜层：split_shot / shorten_shot / extend_shot / fix_chain /
                shorten_image_prompt / rewrite_video_prompt /
                auto_image_prompt / auto_video_prompt / fix_total_seconds
    """
    handler = _FIXERS.get(action_id)
    if handler is None:
        return {"ok": False, "error": f"没有这个修复动作：{action_id}"}

    target_stage = stage or ("script" if action_id in _SCRIPT_FIXERS else "storyboard")
    detail = store.project_detail(project_slug)
    if detail is None:
        return {"ok": False, "error": f"找不到项目：{project_slug}"}

    sb = detail.get("storyboard_raw") or storyboard or {}
    sc = detail.get("script_raw") or script or {}

    try:
        result = handler(project_slug, target_stage, sb, sc, target, arg)
    except Exception as e:  # noqa: BLE001
        return {"ok": False, "error": str(e)}

    store.log_run(f"autofix:{action_id}", project_slug, status="ok",
                  detail={"target": target, "arg": arg, **result})
    return {"ok": True, "action": action_id, "target": target,
            "stage": target_stage, **result}


# ---- 具体修复器 -------------------------------------------------------

def _fix_shorten_line(slug: str, stage: str, sb: dict[str, Any],
                      sc: dict[str, Any], target: str, arg: Any) -> dict[str, Any]:
    """改短台词 —— 按镜头时长上限裁字。"""
    shots = sb.get("shots") or []
    changed = []
    for s in shots:
        sid = str(s.get("id"))
        if target and sid != target:
            continue
        dur = float(s.get("duration_seconds") or 0)
        budget = max(4, int(dur * 4.1 * 0.9))
        for d in s.get("dialogue") or []:
            line = str(d.get("line") or "")
            if len(line) > budget:
                d["line"] = line[:budget] + "…"
                changed.append(f"{sid}: {line[:18]}… → {d['line']}")
    _save_storyboard(slug, sb)
    return {"changed": changed, "count": len(changed)}


def _fix_extend_shot(slug: str, stage: str, sb: dict[str, Any],
                     sc: dict[str, Any], target: str, arg: Any) -> dict[str, Any]:
    """加长镜头时长（默认加到台词需要的长度）。"""
    from . import truncation
    shots = sb.get("shots") or []
    limit = float(arg or truncation.MAX_SHOT_SECONDS)
    changed = []
    for s in shots:
        sid = str(s.get("id"))
        if target and sid != target:
            continue
        cur = float(s.get("duration_seconds") or 0)
        need = 0.0
        for d in s.get("dialogue") or []:
            need = max(need, truncation._cjk_len(str(d.get("line") or ""))
                       / truncation.CHARS_PER_SECOND)
        want = max(cur, min(limit, round(need + 0.4, 1)))
        if want > cur:
            s["duration_seconds"] = want
            changed.append(f"{sid}: {cur}s → {want}s")
    _save_storyboard(slug, sb)
    return {"changed": changed, "count": len(changed)}


def _fix_shorten_shot(slug: str, stage: str, sb: dict[str, Any],
                      sc: dict[str, Any], target: str, arg: Any) -> dict[str, Any]:
    """把镜头改短到指定上限。"""
    from . import truncation
    limit = float(arg or truncation.MAX_SHOT_SECONDS)
    shots = sb.get("shots") or []
    changed = []
    for s in shots:
        sid = str(s.get("id"))
        if target and sid != target:
            continue
        cur = float(s.get("duration_seconds") or 0)
        if cur > limit:
            s["duration_seconds"] = limit
            changed.append(f"{sid}: {cur}s → {limit}s")
    _save_storyboard(slug, sb)
    return {"changed": changed, "count": len(changed)}


def _fix_split_shot(slug: str, stage: str, sb: dict[str, Any],
                    sc: dict[str, Any], target: str, arg: Any) -> dict[str, Any]:
    """把过长的镜头拆成两镜。"""
    from . import truncation
    shots = sb.get("shots") or []
    out: list[dict[str, Any]] = []
    changed = []
    for s in shots:
        sid = str(s.get("id"))
        if target and sid != target:
            out.append(s)
            continue
        dur = float(s.get("duration_seconds") or 0)
        if dur <= truncation.MAX_SHOT_SECONDS:
            out.append(s)
            continue
        half = round(dur / 2, 1)
        a = dict(s)
        a["duration_seconds"] = half
        b = dict(s)
        b["id"] = f"{sid}B"
        b["duration_seconds"] = round(dur - half, 1)
        b["continuity_from"] = sid
        b["continuity_mode"] = "chain"
        b["is_key_moment"] = False
        # 台词分一半给第一镜
        dlg = list(s.get("dialogue") or [])
        if dlg:
            a["dialogue"] = dlg[:1]
            b["dialogue"] = dlg[1:]
        out.append(a)
        out.append(b)
        changed.append(f"{sid} → {sid} + {sid}B（各 {half}s）")
    sb["shots"] = out
    _save_storyboard(slug, sb)
    return {"changed": changed, "count": len(changed)}


def _fix_fix_chain(slug: str, stage: str, sb: dict[str, Any],
                   sc: dict[str, Any], target: str, arg: Any) -> dict[str, Any]:
    """接上衔接链。"""
    shots = sb.get("shots") or []
    changed = []
    prev = ""
    for s in shots:
        if str(s.get("continuity_from") or "") != prev:
            s["continuity_from"] = prev
            changed.append(f"{s.get('id')}: continuity_from → 「{prev}」")
        prev = str(s.get("id"))
    _save_storyboard(slug, sb)
    return {"changed": changed, "count": len(changed)}


def _fix_total(slug: str, stage: str, sb: dict[str, Any],
               sc: dict[str, Any], target: str, arg: Any) -> dict[str, Any]:
    """按各镜实际时长重算总时长。"""
    shots = sb.get("shots") or []
    total = round(sum(float(s.get("duration_seconds") or 0) for s in shots), 2)
    old = sb.get("total_seconds")
    sb["total_seconds"] = total
    _save_storyboard(slug, sb)
    return {"changed": [f"总时长 {old}s → {total}s"], "count": 1}


def _fix_shorten_prompt(slug: str, stage: str, sb: dict[str, Any],
                        sc: dict[str, Any], target: str, arg: Any) -> dict[str, Any]:
    """精简过长的画面提示词 —— 保留前 N 个逗号片段。"""
    from . import truncation
    shots = sb.get("shots") or []
    changed = []
    # ★★ 2026-12-04 修复：原来只截到 PROMPT_MAX_CHARS(300)，
    #   但校验器还有一个 PROMPT_WARN_CHARS(220) 的「偏长」软阈值 →
    #   截到 287 还是 > 220 → **修完还是 16 条 warn**，死循环。
    #   → 目标直接取 WARN 阈值（更严格），一次修到位。
    target_chars = min(truncation.PROMPT_MAX_CHARS, truncation.PROMPT_WARN_CHARS)
    for s in shots:
        sid = str(s.get("id"))
        if target and sid != target:
            continue
        ip = str(s.get("image_prompt") or "")
        if len(ip) <= target_chars:
            continue
        parts = [p.strip() for p in ip.split(",") if p.strip()]
        keep: list[str] = []
        size = 0
        for p in parts:
            if size + len(p) > target_chars and keep:
                break
            keep.append(p)
            size += len(p) + 2
        s["image_prompt"] = ", ".join(keep)
        changed.append(f"{sid}: {len(ip)} → {len(s['image_prompt'])} 字符")
    _save_storyboard(slug, sb)
    return {"changed": changed, "count": len(changed)}


def _fix_rewrite_video_prompt(slug: str, stage: str, sb: dict[str, Any],
                               sc: dict[str, Any], target: str, arg: Any) -> dict[str, Any]:
    """把重述画面的视频提示词改写成运动描述。"""
    from . import truncation
    shots = sb.get("shots") or []
    changed = []
    for s in shots:
        sid = str(s.get("id"))
        if target and sid != target:
            continue
        vp = str(s.get("video_prompt") or "")
        low = vp.lower()
        if not any(w in low for w in truncation._RESTATE_MARKERS):
            continue
        move = str(s.get("camera_move") or "").strip()
        new = move or "camera slowly pushes in, subject moves slightly"
        s["video_prompt"] = new
        changed.append(f"{sid}: → 「{new}」")
    _save_storyboard(slug, sb)
    return {"changed": changed, "count": len(changed)}


def _fix_auto_prompt(slug: str, stage: str, sb: dict[str, Any],
                     sc: dict[str, Any], target: str, arg: Any) -> dict[str, Any]:
    """补齐空的提示词 —— 从动作描述兜底生成。"""
    shots = sb.get("shots") or []
    changed = []
    for s in shots:
        sid = str(s.get("id"))
        if target and sid != target:
            continue
        if not str(s.get("image_prompt") or "").strip():
            act = str(s.get("action") or "").strip()
            s["image_prompt"] = act or "photorealistic cinematic still frame"
            changed.append(f"{sid}: 补 image_prompt")
        if not str(s.get("video_prompt") or "").strip():
            mv = str(s.get("camera_move") or "").strip()
            s["video_prompt"] = mv or "camera slowly pushes in, subtle natural motion"
            changed.append(f"{sid}: 补 video_prompt")
    _save_storyboard(slug, sb)
    return {"changed": changed, "count": len(changed)}


def _fix_fix_refs(slug: str, stage: str, sb: dict[str, Any],
                  sc: dict[str, Any], target: str, arg: Any) -> dict[str, Any]:
    """修正角色/场景引用 —— 用引擎的归一化逻辑。"""
    sys.path.insert(0, str(paths.ENGINE_DIR))
    try:
        from manju import validate as manju_validate  # type: ignore
    except Exception:  # noqa: BLE001
        return {"changed": [], "count": 0, "note": "引擎校验器不可用"}
    changes = manju_validate.normalize_ids(sb, sc)
    _save_storyboard(slug, sb)
    return {"changed": changes, "count": len(changes)}


def _fix_script_lock(slug: str, stage: str, sb: dict[str, Any],
                     sc: dict[str, Any], target: str, arg: Any) -> dict[str, Any]:
    """给缺连续性锁/外貌/场景锁的角色补上占位锁。"""
    changed = []
    for c in sc.get("characters") or []:
        cid = str(c.get("id") or "?")
        if target and cid != target:
            continue
        if not str(c.get("continuity_lock") or "").strip():
            c["continuity_lock"] = (
                f"{c.get('name','character')}, "
                f"{c.get('appearance','consistent facial features and hairstyle')}"
            )
            changed.append(f"{cid}: 补 continuity_lock")
        if not str(c.get("appearance") or "").strip():
            c["appearance"] = "natural skin texture, consistent facial features"
            changed.append(f"{cid}: 补 appearance")
    for s in sc.get("scenes") or []:
        sid = str(s.get("id") or "?")
        if not str(s.get("scene_lock") or "").strip():
            s["scene_lock"] = (
                f"{s.get('location','location')}, "
                f"{s.get('lighting','natural lighting')}, "
                f"{s.get('time_of_day','daytime')}"
            )
            changed.append(f"{sid}: 补 scene_lock")
    _save_script(slug, sc)
    return {"changed": changed, "count": len(changed)}


def _fix_split_beat(slug: str, stage: str, sb: dict[str, Any],
                    sc: dict[str, Any], target: str, arg: Any) -> dict[str, Any]:
    """把超长节拍拆成两个。"""
    from . import truncation
    beats = sc.get("beats") or []
    out: list[dict[str, Any]] = []
    changed = []
    for b in beats:
        bid = str(b.get("id") or "?")
        if target and bid != target:
            out.append(b)
            continue
        dur = float(b.get("duration_estimate") or 0)
        if dur <= truncation.MAX_SHOT_SECONDS:
            out.append(b)
            continue
        half = round(dur / 2, 1)
        a = dict(b)
        a["duration_estimate"] = half
        c = dict(b)
        c["id"] = f"{bid}B"
        c["duration_estimate"] = round(dur - half, 1)
        dlg = list(b.get("dialogue") or [])
        if dlg:
            a["dialogue"] = dlg[:1]
            c["dialogue"] = dlg[1:]
        out.append(a)
        out.append(c)
        changed.append(f"{bid} → {bid} + {bid}B")
    sc["beats"] = out
    _save_script(slug, sc)
    return {"changed": changed, "count": len(changed)}


def _fix_trim_beats(slug: str, stage: str, sb: dict[str, Any],
                    sc: dict[str, Any], target: str, arg: Any) -> dict[str, Any]:
    """把节拍压到单镜上限。"""
    from . import truncation
    changed = []
    for b in sc.get("beats") or []:
        cur = float(b.get("duration_estimate") or 0)
        if cur > truncation.MAX_SHOT_SECONDS:
            b["duration_estimate"] = truncation.MAX_SHOT_SECONDS
            changed.append(f"{b.get('id')}: {cur}s → {truncation.MAX_SHOT_SECONDS}s")
    _save_script(slug, sc)
    return {"changed": changed, "count": len(changed)}


_FIXERS = {
    "shorten_line": _fix_shorten_line,
    "extend_shot": _fix_extend_shot,
    "extend_beat": _fix_extend_shot,
    "shorten_shot": _fix_shorten_shot,
    "split_shot": _fix_split_shot,
    "split_beat": _fix_split_beat,
    "trim_beats": _fix_trim_beats,
    "fix_chain": _fix_fix_chain,
    "fix_total_seconds": _fix_total,
    "shorten_image_prompt": _fix_shorten_prompt,
    "rewrite_video_prompt": _fix_rewrite_video_prompt,
    "auto_image_prompt": _fix_auto_prompt,
    "auto_video_prompt": _fix_auto_prompt,
    "auto_continuity_lock": _fix_script_lock,
    "auto_appearance": _fix_script_lock,
    "auto_scene_lock": _fix_script_lock,
    "fix_character_ref": _fix_fix_refs,
    "fix_scene_ref": _fix_fix_refs,
}

_SCRIPT_FIXERS = {
    "shorten_line", "extend_beat", "split_beat", "trim_beats",
    "auto_continuity_lock", "auto_appearance", "auto_scene_lock",
}


# ---------------------------------------------------------------- 落库

def _save_storyboard(slug: str, sb: dict[str, Any]) -> None:
    """把分镜改动落回文件 + 数据库。"""
    import json as _json
    p = paths.PROJECTS_DIR / slug / "02_storyboard" / "storyboard.json"
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(_json.dumps(sb, ensure_ascii=False, indent=2), encoding="utf-8")
    store.sync_storyboard(slug, sb)


def _sync_stage_outputs(project_slug: str, stage: str) -> None:
    """把阶段产物从磁盘同步进数据库（引擎只写文件、不写库）。

    ★ 2026-12-04 新增：
      - ``script``     → ``01_script/script.json``  → ``store.sync_script``
      - ``storyboard`` → ``02_storyboard/*.json``   → ``store.sync_storyboard``
      - ``keyframes`` / ``video`` / ``assemble`` → ``store.sync_outputs``
        （产物文件登记，成片列表才看得到）
    任何一步失败都**不抛异常** —— 同步失败不该把已经成功的阶段判成失败。
    """
    import json as _json
    try:
        root = paths.PROJECTS_DIR / project_slug
        if stage == "script":
            f = root / "01_script" / "script.json"
            if f.exists():
                store.sync_script(project_slug, _json.loads(
                    f.read_text(encoding="utf-8")))
        elif stage == "storyboard":
            sb = root / "02_storyboard" / "storyboard.json"
            if not sb.exists():
                cands = sorted((root / "02_storyboard").glob("*.json"))
                sb = cands[0] if cands else sb
            if sb.exists():
                store.sync_storyboard(project_slug, _json.loads(
                    sb.read_text(encoding="utf-8")))
        elif stage in ("keyframes", "video", "assemble", "audio", "assets"):
            store.sync_outputs(project_slug)
    except Exception as exc:  # noqa: BLE001
        # 同步失败只记一笔，不影响阶段结果
        try:
            store.log_run(stage, project_slug, status="sync_warn",
                          detail={"error": str(exc)[:200]})
        except Exception:  # noqa: BLE001
            pass


def _save_script(slug: str, sc: dict[str, Any]) -> None:
    """把剧本改动落回文件 + 数据库。"""
    import json as _json
    p = paths.PROJECTS_DIR / slug / "01_script" / "script.json"
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(_json.dumps(sc, ensure_ascii=False, indent=2), encoding="utf-8")
    store.sync_script(slug, sc)


# ---------------------------------------------------------------- 概览

def repair_plan(project_slug: str) -> dict[str, Any]:
    """给界面：哪些阶段可以「修复并重跑」，每个要跑几个单元。"""
    detail = store.project_detail(project_slug)
    if detail is None:
        return {"ok": False, "error": f"找不到项目：{project_slug}"}
    sb = detail.get("storyboard_raw") or {}
    plan = []
    for stage in ("keyframes", "video"):
        ids = unit_ids_for_stage(project_slug, stage, sb)
        have = existing_units(project_slug, stage)
        missing = [i for i in ids if i not in have]
        plan.append({
            "stage": stage,
            "stage_name": STAGE_NAMES.get(stage, stage),
            "total": len(ids),
            "done": len(ids) - len(missing),
            "missing": missing,
            "can_resume": bool(missing),
        })
    return {"ok": True, "project": project_slug, "plan": plan}
