#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""贾虎 AI 工作台 · 本地漫剧 · 阶段检查（doctor）。

对应原 DSH 插件的 ``manju_doctor`` 工具：
检查 ComfyUI 是否在运行、本地 LLM 是否可用、ffmpeg 是否就绪、
swap 占用、已有项目列表。

**在此之上**再加一层：把「每个阶段实现了没有」如实列出来
（来自 ``manju_stage_status`` 台账），这是本次迁移的核心诉求。

实现方式：调引擎的 ``python -m manju.cli doctor --json``，
这样检查逻辑与原引擎**保持一致**，不重写一遍。
"""
from __future__ import annotations

import json
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

from . import paths, store

TIMEOUT = 120


def _run_engine_doctor() -> dict[str, Any]:
    """调引擎的 doctor 子命令。"""
    py = paths.python_exe()
    engine = str(paths.ENGINE_DIR)
    t0 = time.perf_counter()
    try:
        proc = subprocess.run(
            [py, "-m", "manju.cli", "doctor", "--json"],
            cwd=engine, capture_output=True, text=True, timeout=TIMEOUT,
            env={**__import__("os").environ,
                 "MANJU_ROOT": str(paths.RUNTIME_ROOT),
                 "PYTHONUNBUFFERED": "1"},
        )
    except subprocess.TimeoutExpired:
        return {"ok": False, "error": f"引擎自检超时（>{TIMEOUT}s）",
                "elapsed": TIMEOUT}
    except OSError as e:
        return {"ok": False, "error": f"无法启动引擎：{e}"}

    elapsed = round(time.perf_counter() - t0, 2)
    raw = proc.stdout or ""
    # 引擎可能先打印别的行，取最后一个完整 JSON 块
    start = raw.find("{")
    end = raw.rfind("}")
    data: Any = None
    if start >= 0 and end > start:
        try:
            data = json.loads(raw[start:end + 1])
        except json.JSONDecodeError:
            data = None
    if data is None:
        return {
            "ok": False,
            "error": "引擎自检没有返回可解析的结果",
            "stdout_tail": raw[-1500:],
            "stderr_tail": (proc.stderr or "")[-1500:],
            "elapsed": elapsed,
        }
    data["_elapsed"] = elapsed
    data["_returncode"] = proc.returncode
    return data


def check() -> dict[str, Any]:
    """完整阶段检查。

    返回：
      - ``env``      引擎自检原始结果（ComfyUI / LLM / ffmpeg / swap）
      - ``stages``   阶段能力台账（已完成 vs 未完成）
      - ``data``     数据入库情况
      - ``paths``    模块路径与外部依赖
    """
    env = _run_engine_doctor()
    summary = store.stage_summary()

    # 环境侧的逐项判定
    comfy = env.get("comfyui") or {}
    llm = env.get("llm") or {}
    ff = env.get("ffmpeg") or {}

    checks = [
        {"key": "comfyui", "name": "ComfyUI（出图/视频引擎）",
         "ok": bool(comfy.get("ok")),
         "detail": (f"v{comfy.get('comfyui_version')}" if comfy.get("ok")
                    else str(comfy.get("error") or "未连接"))},
        {"key": "llm", "name": "LLM（剧本/分镜生成）",
         "ok": bool(llm.get("ok")),
         "detail": (f"走工作台模型层 · 引擎 {llm.get('route')}"
                    if llm.get("ok") and llm.get("source") == "hub"
                    else (f"直连 {llm.get('models')}" if llm.get("ok")
                          else str(llm.get("error") or "未连接")))},
        {"key": "ffmpeg", "name": "ffmpeg（拼接/转码）",
         "ok": bool(ff.get("ok")),
         "detail": str(ff.get("path") or "未找到")},
        {"key": "models", "name": "模型权重（MLX 视频引擎）",
         "ok": paths.MODELS_DIR.exists(),
         "detail": (f"{paths.MODELS_DIR}（27G 未下完，加速未生效）"
                    if paths.MODELS_DIR.exists() else "未安装")},
    ]

    return {
        "ok": all(c["ok"] for c in checks if c["key"] != "models"),
        "checked_at": time.strftime("%Y-%m-%d %H:%M:%S"),
        "checks": checks,
        "env": env,
        "stages": summary,
        "data": store.stats(),
        "paths": store.module_meta(),
        "projects": [p["slug"] for p in store.list_projects()],
    }
