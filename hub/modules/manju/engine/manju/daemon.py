"""后台守护与模型资产状态。

macOS 上让长任务活过会话/工具调用的唯一可靠方式是 launchd：
- `nohup` 起的进程会被会话回收（本项目实测踩过）
- launchd 进程访问 `~/Documents` 会被 TCC 拒绝（"Operation not permitted"）
- 所以运行数据放 `~/.manju`，`~/Documents/AI 漫剧` 只作交付归档
"""
from __future__ import annotations

import json
import os
import plistlib
import shutil
import subprocess
import time
from pathlib import Path
from typing import Any

from . import config

LAUNCH_AGENTS = Path.home() / "Library" / "LaunchAgents"


def _resolve_runtime_root() -> Path:
    """运行数据根目录。

    macOS TCC 会阻止 launchd 进程读写 `~/Documents`，所以守护进程必须用
    `~/.manju`。但用户直接在终端跑时 `~/Documents/AI 漫剧` 更顺手——
    这里按"能否被 launchd 写入"来选：优先 ~/.manju（两边都可）。
    """
    env = os.environ.get("MANJU_ROOT")
    if env:
        return Path(env).expanduser()
    return Path.home() / ".manju"


RUNTIME_ROOT = _resolve_runtime_root()

DAEMON_LABEL = "com.manju.pipeline"
DOWNLOAD_LABEL = "com.manju.download"


# ---------------------------------------------------------------- launchd

def _plist_path(label: str) -> Path:
    return LAUNCH_AGENTS / f"{label}.plist"


def _write_plist(label: str, args: list[str], stdout: Path, stderr: Path,
                 env: dict[str, str] | None = None) -> Path:
    LAUNCH_AGENTS.mkdir(parents=True, exist_ok=True)
    payload = {
        "Label": label,
        "ProgramArguments": args,
        "EnvironmentVariables": {
            "MANJU_ROOT": str(RUNTIME_ROOT),
            "PATH": f"{Path.home()}/.local/bin:/usr/local/bin:/usr/bin:/bin",
            **(env or {}),
        },
        "RunAtLoad": True,
        "KeepAlive": {"SuccessfulExit": False},
        "StandardOutPath": str(stdout),
        "StandardErrorPath": str(stderr),
        "ProcessType": "Background",
        "LowPriorityIO": True,
    }
    path = _plist_path(label)
    path.write_bytes(plistlib.dumps(payload))
    return path


def _load(label: str) -> tuple[bool, str]:
    p = _plist_path(label)
    if not p.exists():
        return False, "未安装"
    subprocess.run(["launchctl", "unload", str(p)], capture_output=True)
    time.sleep(1)
    r = subprocess.run(["launchctl", "load", str(p)], capture_output=True, text=True)
    return r.returncode == 0, (r.stderr or r.stdout).strip()


def _unload(label: str) -> bool:
    p = _plist_path(label)
    if not p.exists():
        return False
    subprocess.run(["launchctl", "unload", str(p)], capture_output=True)
    return True


def _status(label: str) -> dict[str, Any]:
    r = subprocess.run(["launchctl", "list"], capture_output=True, text=True)
    for line in r.stdout.splitlines():
        if line.split()[-1:] == [label]:
            parts = line.split()
            pid = parts[0]
            last = parts[1] if len(parts) > 1 else "?"
            return {"label": label, "running": pid != "-",
                    "pid": int(pid) if pid.isdigit() else None,
                    "last_exit": last}
    return {"label": label, "running": False, "pid": None}


# ---------------------------------------------------------------- 守护

def daemon_action(action: str, project: str = "试播集01",
                  aspect: str = "vertical") -> dict[str, Any]:
    script = RUNTIME_ROOT / "pipeline.sh"
    if action == "status":
        return {
            "state": "running" if _status(DAEMON_LABEL)["running"] else "stopped",
            "detail": {
                "pipeline": _status(DAEMON_LABEL),
                "download": _status(DOWNLOAD_LABEL),
                "runtime_root": str(RUNTIME_ROOT),
                "log": str(RUNTIME_ROOT / "logs" / "pipeline.log"),
            },
        }

    if action == "stop":
        ok = _unload(DAEMON_LABEL)
        return {"state": "stopped" if ok else "not_installed",
                "detail": {"pipeline": _status(DAEMON_LABEL)}}

    # start
    if not script.exists():
        return {"state": "error",
                "detail": {"reason": f"守护脚本不存在：{script}",
                           "hint": "从 ~/Documents/AI 漫剧/engine/pipeline.sh 复制到 ~/.manju/"}}
    logs = RUNTIME_ROOT / "logs"
    logs.mkdir(parents=True, exist_ok=True)
    _write_plist(DAEMON_LABEL,
                 ["/bin/bash", str(script), project, aspect, "200"],
                 logs / "pipeline_launchd.log",
                 logs / "pipeline_launchd.err.log")
    ok, msg = _load(DAEMON_LABEL)
    return {"state": "running" if ok else "failed",
            "detail": {"message": msg, "project": project, "aspect": aspect,
                       "status": _status(DAEMON_LABEL)}}


def daemon_status() -> dict[str, Any]:
    return {"pipeline": _status(DAEMON_LABEL), "download": _status(DOWNLOAD_LABEL)}


# ---------------------------------------------------------------- 模型资产

def model_inventory() -> dict[str, Any]:
    """盘点本地模型资产与下载进度。"""
    comfy = config.COMFY_ROOT / "models"
    # ComfyUI 实际读的模型库（extra_model_paths.yaml 指向它），权重只有这一份。
    # 2026-11-25：$COMFY_ROOT/models/ 下只剩 xlabs 目录，盘点以模型库为准。
    lib = config.MODEL_LIBRARY
    runtime_models = RUNTIME_ROOT / "models"
    # ComfyUI 侧的 MLX 权重也可能放在 runtime_root

    def files(root: Path, pattern: str = "*") -> list[dict[str, Any]]:
        out = []
        if not root.exists():
            return out
        for f in sorted(root.rglob(pattern)):
            if not f.is_file():
                continue
            if ".cache" in f.parts or f.name.startswith("."):
                continue
            out.append({"name": f.name, "size_gb": round(f.stat().st_size / 1e9, 3),
                        "path": str(f)})
        return out

    def incomplete(root: Path) -> dict[str, int]:
        out = {}
        if not root.exists():
            return out
        for f in root.rglob("*.incomplete"):
            if ".cache" in f.parts:
                continue
            key = f.parent.parent.name
            out[key] = out.get(key, 0) + f.stat().st_size
        return out

    return {
        "runtime_root": str(RUNTIME_ROOT),
        "comfy_models": {
            "diffusion_models": files(lib / "diffusion_models", "*.safetensors") + files(lib / "diffusion_models", "*.gguf"),
            "loras": files(lib / "loras", "*.safetensors"),
            "ipadapter": files(lib / "ipadapter", "*.safetensors"),
            "clip_vision": files(lib / "clip_vision", "*.safetensors"),
            "vae": files(lib / "vae", "*.safetensors"),
            "text_encoders": files(lib / "text_encoders", "*.safetensors"),
        },
        "ltx_models": files(runtime_models / "ltx-2.3-mlx-q4", "*.safetensors"),
        "downloading": incomplete(runtime_models) | incomplete(lib),
        "daemon": daemon_status(),
    }


def model_progress_pct() -> dict[str, Any]:
    """按目标体积算下载百分比。"""
    targets = {
        "ltx-2.3-mlx-q4": (RUNTIME_ROOT / "models" / "ltx-2.3-mlx-q4", 27.0),
        "ip_adapter": (config.COMFY_ROOT / "models" / "ipadapter", 0.98),
        "sigclip_vision": (config.COMFY_ROOT / "models" / "clip_vision", 0.86),
    }
    out: dict[str, Any] = {}
    for name, (path, target_gb) in targets.items():
        have = 0.0
        if path.exists():
            for f in path.rglob("*"):
                if f.is_file() and ".cache" not in f.parts:
                    have += f.stat().st_size
        have_gb = have / 1e9
        out[name] = {
            "have_gb": round(have_gb, 2),
            "target_gb": target_gb,
            "pct": round(min(100.0, have_gb / target_gb * 100), 1) if target_gb else 0.0,
            "complete": have_gb >= target_gb * 0.98,
        }
    return out
