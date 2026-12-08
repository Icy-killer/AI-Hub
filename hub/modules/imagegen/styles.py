"""贾虎 AI 工作台 · 本地生图 · 风格库。

风格库来源：原「AI 生成控制台」的 ``风格中文名对照表.py``（51 种风格已中文化）。
风格 = LoRA 文件名，中文名 + 一句话说明。

风格 LoRA 的实际目录：``<MODEL_ROOT>/loras/flux-styles/``。
ComfyUI 枚举里的名字带 ``flux-styles/`` 前缀。
"""
from __future__ import annotations

import importlib.util
from pathlib import Path
from typing import Any

from . import paths, store

# 从迁入的 scripts/style_cn.py 读中文名对照表
_STYLE_CN: dict[str, tuple[str, str]] = {}


def _load_cn() -> dict[str, tuple[str, str]]:
    global _STYLE_CN
    if _STYLE_CN:
        return _STYLE_CN
    p = paths.SCRIPTS_DIR / "style_cn.py"
    if p.exists():
        spec = importlib.util.spec_from_file_location("imagegen_style_cn", p)
        if spec and spec.loader:
            mod = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(mod)
            _STYLE_CN = dict(getattr(mod, "STYLE_CN", {}))
    return _STYLE_CN


def scan_style_files() -> dict[str, Path]:
    """扫风格 LoRA 目录，返回 {key: 文件路径}。"""
    out: dict[str, Path] = {}
    d = paths.STYLE_DIR
    if not d.exists():
        return out
    for p in sorted(d.glob("*.safetensors")):
        if p.stat().st_size == 0:
            continue
        out[p.stem] = p
    return out


def collect_styles() -> list[dict[str, Any]]:
    """收集风格清单（含磁盘可用性）。"""
    cn = _load_cn()
    files = scan_style_files()
    keys = sorted(set(cn.keys()) | set(files.keys()))
    out: list[dict[str, Any]] = []
    for i, key in enumerate(keys):
        name, note = cn.get(key, (key, ""))
        p = files.get(key)
        out.append({
            "id": key,
            "name": name,
            "en_name": key,
            "note": note,
            "lora_file": f"flux-styles/{key}.safetensors" if p else "",
            "available": 1 if p else 0,
            "sort_order": i,
        })
    return out


def sync_styles() -> int:
    """把风格清单写进数据库。"""
    return store.save_styles(collect_styles())


def style_lora_file(style_id: str) -> str | None:
    """风格 id → ComfyUI 用的 LoRA 名。"""
    if not style_id:
        return None
    st = store.get_style(style_id)
    if st and st.get("lora_file"):
        return st["lora_file"]
    return f"flux-styles/{style_id}.safetensors"
