"""贾虎 AI 工作台 · 应用图标。

图标来源：
  1. `assets/icons/<app_id>.png`（本地生成的图标，优先）
  2. `assets/icons/<app_id>_256.png`（多档尺寸）
  3. 注册表里的 `icon_url`（外部地址）
  4. 注册表里的 `icon` 字段（emoji，作为兜底）

提供统一解析：任何 app_id 都能拿到一个可用的图标标识。
"""
from __future__ import annotations

import hashlib
from pathlib import Path
from typing import Any

from . import paths

ICON_DIR = paths.ROOT / "assets" / "icons"
CUT_DIR = ICON_DIR / "cut"          # 透明背景的精修图标（优先）
BANNER_DIR = paths.ROOT / "assets" / "banners"


def banner_path(app_id: str) -> Path | None:
    """找启动图（横幅）。"""
    bases = [app_id]
    base = app_id.split("-")[0]
    if base != app_id:
        bases.append(base)
    for b in bases:
        cand = BANNER_DIR / f"{b}.png"
        if cand.exists():
            return cand
    return None


def banner_url(app_id: str) -> str | None:
    """横幅的访问地址（含内容哈希）。"""
    p = banner_path(app_id)
    if not p:
        return None
    try:
        h = hashlib.sha256(p.read_bytes()).hexdigest()[:8]
    except OSError:
        h = "0"
    return f"/banners/{p.name}?v={h}"


def banners() -> dict[str, str]:
    """所有可用的启动图 → {app_id: url}。"""
    out = {}
    for p in sorted(BANNER_DIR.glob("*.png")):
        if "_raw" in p.stem:
            continue
        app_id = p.stem.split("_")[0]
        out[app_id] = banner_url(app_id) or ""
    return out

# 缓存已解析结果
_cache: dict[str, dict[str, Any]] = {}


def icon_path(app_id: str) -> Path | None:
    """找本地图标文件。

    优先级：
      1. `cut/` 目录下的**透明背景精修版**（tools/make_icons.py 产出）——首选
      2. 原始生成图（带底色的方块）
      3. app_id 去后缀匹配（sku-research ↔ sku）
    """
    bases = [app_id]
    base = app_id.split("-")[0]
    if base != app_id:
        bases.append(base)

    # 1) 透明背景精修版优先
    for b in bases:
        for suffix in ("", "_256", "_512", "_1024", "_128"):
            cand = CUT_DIR / f"{b}{suffix}.png"
            if cand.exists():
                return cand

    # 2) 原始生成图
    for b in bases:
        for suffix in ("_raw", "_raw_256", "_raw_512", "_raw_1024"):
            cand = ICON_DIR / f"{b}{suffix}.png"
            if cand.exists():
                return cand

    return None


def resolve(app_id: str, emoji: str = "", icon_url: str = "") -> dict[str, Any]:
    """解析某个应用的图标描述。

    返回 {"type": "file"|"url"|"emoji", "value": "...", "fallback": "emoji"}

    注意：**不缓存 file 类型的结果**——生成新图标后无需手动清缓存，
    每次都重新看一眼磁盘。只有 emoji/url 这类静态结果才缓存。
    """
    p = icon_path(app_id)
    if p:
        # 带内容哈希，前端可放心长期缓存
        try:
            h = hashlib.sha256(p.read_bytes()).hexdigest()[:8]
        except OSError:
            h = "0"
        return {
            "type": "file",
            "value": f"/icons/{p.name}?v={h}",
            "fallback": emoji or "📦",
        }

    ck = (app_id, emoji, icon_url)
    if ck in _cache:
        return _cache[ck]

    if icon_url:
        res = {"type": "url", "value": icon_url, "fallback": emoji or "📦"}
    else:
        res = {"type": "emoji", "value": emoji or "📦", "fallback": emoji or "📦"}

    _cache[ck] = res
    return res


def clear_cache() -> None:
    """图标文件变了就清缓存。"""
    _cache.clear()


def scan() -> list[dict[str, Any]]:
    """列出所有本地图标文件。"""
    if not ICON_DIR.exists():
        return []
    out = []
    for p in sorted(ICON_DIR.glob("*.png")):
        if "_raw" in p.stem:
            continue
        try:
            size = p.stat().st_size
        except OSError:
            size = 0
        out.append({
            "name": p.name,
            "size_bytes": size,
            "app_id": p.stem.split("_")[0],
        })
    return out
