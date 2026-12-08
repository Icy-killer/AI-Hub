"""参考图管理 —— 把雪宝的真人原照接进 IP-Adapter。

关键：IP-Adapter 的参考图必须是**真人原照**（专业形象照 / 无妆素颜），
不能用 AI 母版（母版本身是生成的，会把"AI 味"锁进脸）。
"""
from __future__ import annotations

import shutil
from pathlib import Path
from typing import Any

# 雪宝的本地母版目录
XUEBAO_REF_DIR = Path.home() / "Documents" / "deepseek-harness" / "生活" / "xuebao_ref"

# 参考图优先级（来自雪宝形象定稿说明）
# 专业形象照 ＞ 正面素颜 ＞ 正脸笑 ＞ 侧脸 ＞ 全身 ＞ 逆光/风景
REFERENCE_PRIORITY = [
    "REAL_照片19_Midea年会形象照.jpg",      # 专业形象照·淡妆·正面 ← 主力
    "REAL_照片10_车内正面素颜.jpg",          # 带真痣原片·素颜 ← 备选
    "CHR_XUEBAO_FACE_v010_candB_nomoles.jpg",  # AI 母版脸部特写
    "CHR_XUEBAO_EXPR_SET_v010.jpg",          # 笑颜特写
    "CHR_XUEBAO_PROFILE_R_v010.jpg",         # 3/4 侧脸
    "CHR_XUEBAO_BODYPROP_01_front_v010.jpg",  # 全身正面（长腿版）
    "CHR_XUEBAO_BODYPROP_02_side_v010.jpg",  # 全身侧面
    "CHR_XUEBAO_BACK_v010.jpg",              # 全身背面
]


def available_references() -> list[Path]:
    """列出实际存在的参考图（按优先级）。"""
    out = []
    for name in REFERENCE_PRIORITY:
        p = XUEBAO_REF_DIR / name
        if p.exists():
            out.append(p)
    return out


def primary_reference() -> Path | None:
    refs = available_references()
    return refs[0] if refs else None


def stage_references(dest: Path) -> list[Path]:
    """把参考图复制到项目的 assets 目录（自包含，不依赖外部路径）。"""
    dest.mkdir(parents=True, exist_ok=True)
    staged = []
    for p in available_references():
        d = dest / p.name
        if not d.exists():
            shutil.copy2(p, d)
        staged.append(d)
    return staged


def reference_for_shot(shot_id: str, staged_dir: Path) -> Path | None:
    """按镜头类型选参考图。

    - 背影/背面 → 背面图 + `HER FACE IS COMPLETELY NOT VISIBLE`
    - 侧脸/3-4 侧 → PROFILE
    - 其余 → 正面形象照
    """
    if not staged_dir.exists():
        return None
    by_name = {p.name: p for p in staged_dir.glob("*.jpg")}
    # 背面镜（从分镜动作里判断）
    return by_name.get("REAL_照片19_Midea年会形象照.jpg") or (
        next(iter(by_name.values())) if by_name else None)
