#!/usr/bin/env python3
"""★ 打包：★ 把 API key 注入（★ 2026-12-08 · ★ v2）。

★★ 用户要求
------------
★ 「★ ★ **在线模型 minimax 的 API key 没有写进去这不行**」★★

★★ ★★ 关键：★ ★ ★ 注入到**后端真的读得到**的地方 ★ ★ ★
----------------------------------------------
★★ 后端取 key 的顺序（★ ★ ``hub/ai.py::ProviderConfig.api_key``）★★：
★★   1. ★ ★ ``os.environ[api_key_env]`` ★ ★
★★   2. ★ ★ ``~/.clawpilot/<name>`` 或 ``~/.clawpilot/<name>_api_key`` ★ ★
★★ ⇒ ★ ★ **配置里的 ``api_key`` 字段后端根本不读** ★ ★（★ ★ 我一开始想错了）★★
★★ ⇒ ★ ★ 所以必须：★ ★
★★   · ★ ★ A. ★ ★ 把 key 写进 ``config/settings.json``（★ ★ 给人看、★ ★ 也能被设置页读到）★★
★★   · ★ ★ B. ★ ★ **首次启动时**（★ ★ 由 Electron 主进程做）★ ★ 把 key 写到
★★     ★ ★ ``~/Library/Application Support/AI-Hub/keys/<ENV_NAME>`` ★ ★
★★     ★ ★ 并设置进程环境变量 ★ ★ ★

★★ ★ ★ 安全 ★ ★ ★
--------------
★ · key **不进 git**（★ ★ ``config/`` 已在 .gitignore）★★
★ · key 只落在**用户自己的机器**上
★ · 日志里**绝不打印 key 本身**（★ ★ 只打印 provider 名与变量名）★★
"""
from __future__ import annotations

import json
import os
from pathlib import Path

ROOT = Path("/Users/jiahu/AI-Hub")
STAGE_CONFIG = ROOT / "dist" / "_stage" / "app" / "config"

#: ★ ★ 密钥文件候选（★ ★ 按优先级）★★
KEY_FILES = {
    "MINIMAX_CN_API_KEY": [
        Path.home() / ".clawpilot" / "minimax_api_key",
        Path.home() / ".clawpilot" / "minimax_cn_api_key",
        Path.home() / ".config" / "minimax" / "api_key",
    ],
    "MINIMAX_API_KEY": [
        Path.home() / ".clawpilot" / "minimax_api_key",
    ],
    "BAILIAN_API_KEY": [
        Path.home() / ".clawpilot" / "bailian_api_key",
    ],
}


def read_key(env_name: str) -> str:
    """★ ★ 按优先级取一个 key（★ ★ 空字符串表示没有）★★"""
    v = os.environ.get(env_name, "").strip()
    if v:
        return v
    for f in KEY_FILES.get(env_name, []):
        try:
            if not f.exists():
                continue
            t = f.read_text(encoding="utf-8").strip()
            if t.startswith("{"):
                try:
                    d = json.loads(t)
                    t = str(d.get("api_key") or d.get("key") or "").strip()
                except Exception:      # noqa: BLE001
                    pass
            if t:
                return t
        except OSError:
            continue
    return ""


def inject() -> dict:
    """★ ★ 把 key 写进 staged 的 settings.json ★ ★"""
    STAGE_CONFIG.mkdir(parents=True, exist_ok=True)
    settings_path = STAGE_CONFIG / "settings.json"
    if not settings_path.exists():
        return {"ok": False,
                "error": "settings.json 不存在（★ 先跑 build_desktop.py --stage-only）"}

    data = json.loads(settings_path.read_text(encoding="utf-8"))
    settings = data.get("settings") or {}
    raw = settings.get("ai")
    ai = raw
    if isinstance(raw, str):
        try:
            ai = json.loads(raw)
        except Exception:      # noqa: BLE001
            ai = None
    if not isinstance(ai, dict):
        return {"ok": False, "error": "settings.ai 不是对象"}

    injected: dict[str, str] = {}
    for p in ai.get("providers") or []:
        env_name = p.get("api_key_env")
        if not env_name:
            continue
        key = read_key(env_name)
        if not key:
            continue
        p["api_key"] = key
        injected[env_name] = key

    settings["ai"] = json.dumps(ai, ensure_ascii=False) if isinstance(raw, str) else ai
    data["settings"] = settings
    settings_path.write_text(json.dumps(data, ensure_ascii=False, indent=2),
                             encoding="utf-8")

    # ★ ★ ★ 写一份**给 Electron 首次启动用**的 key 文件 ★ ★ ★
    # ★ ★ 它会被拷到用户目录，★ ★ 然后设成进程环境变量 ★ ★
    key_dir = STAGE_CONFIG / "keys"
    key_dir.mkdir(parents=True, exist_ok=True)
    for env_name, key in injected.items():
        (key_dir / env_name).write_text(key, encoding="utf-8")

    (STAGE_CONFIG / "required_env.txt").write_text(
        "\n".join(sorted(injected.keys())) + ("\n" if injected else ""),
        encoding="utf-8")

    detail = []
    for p in ai.get("providers") or []:
        e = p.get("api_key_env")
        if not e:
            continue
        detail.append({"provider": p.get("id"), "env": e,
                       "has_key": bool(injected.get(e))})

    return {"ok": True, "injected": sorted(injected.keys()), "providers": detail}


if __name__ == "__main__":
    print(json.dumps(inject(), ensure_ascii=False, indent=2))
