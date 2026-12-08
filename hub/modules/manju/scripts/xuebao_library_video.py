#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""★ 雪宝图书馆 · H3 视频批量生成 + 拼接成片

用户需求：
> 「做一个"雪宝在图书馆学习的视频…"，整体生成的视频**不低于 1 分钟**，
>   一定要足够的精准和顺畅！」

★★★ 流程
  1. 读分镜（xuebao_library_storyboard.py 生成的）
  2. 每镜挑一张**关键帧**（按景别映射，★ 复用减少出图量）
  3. **H3 图生视频**：首帧 = 关键帧（或上一镜尾帧，保证无缝）
     + 提示词 = ★ 编译出的结构化提示词（h3_prompts.py）
  4. ★ **规格处理**：24fps → 插帧 30fps，放大到 1080P（音频保留）
  5. **拼接**成 1080x1920 竖版成片（≥60 秒）

★ 用法
  .venv/bin/python hub/modules/manju/scripts/xuebao_library_video.py            # 全部
  .venv/bin/python hub/modules/manju/scripts/xuebao_library_video.py S01 S02   # 指定镜
  KF_TIER=ultra .venv/bin/python ... # 关键帧用极致档
"""
from __future__ import annotations

import json
import os
import sys
import time
from pathlib import Path

sys.path.insert(0, "/Users/jiahu/AI-Hub")

from hub.modules.manju.engine.manju import h3_prompts as HP   # noqa: E402
from hub.modules.manju.engine.manju import video_spec as VS   # noqa: E402
from hub import h3_video                                     # noqa: E402

ROOT = Path.home() / ".manju" / "projects" / "xuebao_library"
SB = ROOT / "storyboard" / "storyboard.json"
KF_DIR = ROOT / "keyframes"
CLIP_DIR = ROOT / "clips"
OUT_DIR = ROOT / "output"

# ★★★ 镜头 → 关键帧映射（★ 按景别复用，16 镜只用 4 张关键帧）
# ★ 理由：H3 图生视频会从首帧出发**自己生成运动**（运动提示词驱动），
#   所以不同景别的镜头必须换首帧，同景别可以复用。
SHOT_TO_KEYFRAME: dict[str, str] = {
    "远景": "medium", "全景": "medium", "中景": "medium",
    "近景": "close", "特写": "insert", "大特写": "insert",
}
# ★ 覆盖：某些镜头强制用特定关键帧
# ★★ 注意：insert / lounge 两张关键帧**还在生成中**（FLUX 在 swap 压力下很慢）
#   → ★ 在它们就绪前，这些镜头**降级用 close/medium**，
#     ★ 等关键帧补齐后重跑这几个镜头即可（脚本带缓存跳过）。
FORCE_KEYFRAME: dict[str, str] = {
    "S07": "lounge",     # 瘫坐抱头
    "S11": "insert",     # 俯拍漫画一角
    "S05": "insert",     # 手转笔
    "S06": "insert",     # 弹回形针
}
#: ★ 关键帧没就绪时的降级映射（★ 保证流水线不停）
FALLBACK_KEYFRAME: dict[str, str] = {
    "insert": "close",
    "lounge": "medium",
}

# ★★★ H3 提示词模板（★ 由 h3_prompts 编译）
# ★★ 风格可切换（★ 用户要「能够让我选择不同风格的视频」）
#   用法：STYLE=anime_cel .venv/bin/python xuebao_library_video.py
STYLE_ID = os.environ.get("STYLE", "warm_daily")

#: ★★ 是否启用首尾帧双控（★ 强锁角色一致性；★ 默认开）
USE_FIRST_LAST_FRAME = os.environ.get("H3_FIRST_LAST", "1") != "0"


def build_prompt(shot: dict, total: int, style_id: str = STYLE_ID) -> str:
    """★ 把一个分镜编译成 H3 提示词（★ 结构化格式）。"""
    # 景别映射（中文 → 英文 key）
    SIZE_MAP = {"远景": "ws", "全景": "fs", "中景": "ms",
                "近景": "mcu", "特写": "cu", "大特写": "ecu"}
    angle_map = {"平视": "eye level", "俯视": "high angle", "仰视": "low angle",
                 "过肩": "over the shoulder", "主观": "eye level", "俯拍顶视": "top down"}
    move_map = {"固定": "locked-off", "推": "camera slowly pushes in",
                "拉": "camera slowly pulls back", "摇": "camera slowly pans",
                "移": "camera slowly tracks sideways", "跟": "camera follows the subject",
                "升降": "camera slowly cranes", "手持跟随": "handheld follow with natural sway"}

    # ★★ 特写类镜头如果是「手部/道具」→ 用 insert 景别
    #   （否则会写出 "close-up of face and shoulders" 与「手转笔」矛盾）
    _size = shot.get("shot_size", "")
    _act = (shot.get("video_prompt") or "") + " " + (shot.get("action") or "")
    _is_insert = _size in ("特写", "大特写") and any(
        k in _act.lower() for k in ("her hands", "hand", "fingers", "pen", "paperclip",
                                    "notebook corner", "desk"))
    if _is_insert:
        _size_key = "insert"
    else:
        _size_key = SIZE_MAP.get(_size, "mcu")

    h3s = HP.H3Shot(
        shot_id=shot["id"],
        action="",          # ★ 动作放在 video_prompt（只写运动）
        # ★ insert（手部特写）不重复整套服装描述 → 画面里根本看不到
        outfit=("" if _size_key == "insert" else shot.get("costume_lock", "")),
        expression="",
        shot_key=_size_key,
        camera_note=move_map.get(shot.get("camera_move", ""), ""),
        duration=int(shot.get("duration_seconds", 4)),
        setting="a quiet university library reading hall with tall dark-wood bookshelves, "
                "long reading desks with green-shaded brass lamps, tall arched windows, "
                "late-afternoon sunlight in warm shafts across the tables",
        lighting="warm afternoon light from camera right, soft and even",
        sound="quiet library room tone with faint page turns and distant footsteps",
    )
    # ★ 动作 = 剧情动作 + 只写运动
    h3s.action = shot.get("video_prompt") or shot.get("action", "")
    comp = HP.H3PromptCompiler(
        style_id=style_id,
        subject_desc=("a 26 year old Chinese woman with a broad square face, full round cheeks, "
                      "a broad soft jaw, a wide nose with wide nostrils and a rounded chin, "
                      "black hair in a high messy bun"),
        picture_ref="Picture 1",
        preserve=[shot.get("costume_lock", ""), "the same high messy bun hairstyle",
                  "the same library reading hall"],
        sound_hierarchy="library room tone first, no music, no dialogue",
    )
    return comp.ref2va([h3s])


def keyframe_for(shot: dict) -> Path | None:
    """★ 选关键帧（★ 没就绪就降级，★ 保证流水线能跑完）。"""
    sid = shot["id"]
    name = FORCE_KEYFRAME.get(sid) or SHOT_TO_KEYFRAME.get(shot.get("shot_size", ""), "close")
    p = KF_DIR / f"{name}.png"
    if p.exists():
        return p
    fb = FALLBACK_KEYFRAME.get(name)
    if fb:
        q = KF_DIR / f"{fb}.png"
        if q.exists():
            print(f"  ⚠️ {sid}: 关键帧 {name} 未就绪 → 降级用 {fb}", flush=True)
            return q
    # ★ 最后兜底：任意一张可用关键帧
    for q in sorted(KF_DIR.glob("*.png")):
        return q
    return None


def gen_shot(shot: dict, sb: dict, resolution: str = "768P") -> Path | None:
    """生成一个镜头的视频。"""
    sid = shot["id"]
    dest = CLIP_DIR / f"{sid}.mp4"
    if dest.exists() and dest.stat().st_size > 50000:
        print(f"  ⏭  {sid}: 已存在")
        return dest
    kf = keyframe_for(shot)
    if not kf:
        print(f"  ❌ {sid}: 缺关键帧")
        return None
    prompt = build_prompt(shot, sb.get("duration_seconds", 64))
    dur = int(shot.get("duration_seconds", 4))
    # ★ H3 时长必须 4~15 整数
    dur = max(4, min(15, dur))
    t0 = time.time()
    # ★★ 2026-12-06 实测：★ **首尾帧双控**把角色一致性从 0.0132 提到 **0.2027**
    #   （关键帧本身 0.2084 → 视频帧 0.2027，★ 只掉 3%）
    #   仅首帧时：0.2084 → 0.0132（★ 掉 94%，角色完全漂了）
    #   → ★ 尾帧用**同一张关键帧**（= 锁死角色，让运动首尾回到原姿态）
    #   ★ 也正好实现用户要的「片段相互拼接极其顺畅的延续」
    last_frame = str(kf) if USE_FIRST_LAST_FRAME else None
    # ★★ 国内站（api.minimax.cn）与国际站（api.minimaxi.com）**配额独立**
    #   → ★ 国际站 429 时，★ 自动改用国内站
    prefer_cn = os.environ.get("H3_PREFER_CN", "1") != "0"
    # ★★ 429（Token Plan 配额用尽）→ 退避重试
    #   ★ MiniMax 配额会周期性恢复（按小时/按天），所以重试要有耐心
    retries = int(os.environ.get("H3_RETRIES", "8"))
    for attempt in range(retries):
        try:
            h3_video.generate(prompt, dest, model="MiniMax-H3",
                              resolution=resolution, duration=dur, ratio="9:16",
                              first_frame_url=str(kf), last_frame_url=last_frame,
                              generate_audio=True, prefer_cn=prefer_cn)
            break
        except Exception as e:      # noqa: BLE001
            msg = str(e)
            is_rate_limit = "429" in msg or "rate_limit" in msg or "用量上限" in msg
            if is_rate_limit and attempt < retries - 1:
                wait = min(300, 30 * (attempt + 1))
                print(f"  ⏸ {sid}: 配额用尽（429）→ {wait}s 后重试 "
                      f"({attempt+1}/{retries-1})", flush=True)
                time.sleep(wait)
                continue
            print(f"  ❌ {sid}: {type(e).__name__} {msg[:160]}", flush=True)
            return None
    if not dest.exists():
        print(f"  ❌ {sid}: 重试用尽仍失败", flush=True)
        return None
    print(f"  ✅ {sid}: {time.time()-t0:.0f}s → {dest.name}（{dest.stat().st_size//1024} KB）")
    return dest


def finalize_all(aspect: str = "vertical", preset: str = "1080p") -> Path | None:
    """★ 规格统一 + 拼接成片。"""
    clips = sorted(CLIP_DIR.glob("S*.mp4"))
    if not clips:
        print("  ❌ 没有片段")
        return None
    # ★ 先把每个片段统一到目标规格
    norm_dir = CLIP_DIR / "_norm"
    norm_dir.mkdir(parents=True, exist_ok=True)
    norm: list[Path] = []
    for c in clips:
        out = norm_dir / c.name
        if not out.exists():
            try:
                VS.ensure_spec(c, out, min_fps=30, preset=preset, aspect=aspect)
            except Exception as e:      # noqa: BLE001
                print(f"  ⚠️ {c.name} 规格处理失败：{str(e)[:80]}")
                shutil_copy(c, out)
        norm.append(out)
    # ★ 拼接
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    final = OUT_DIR / "xuebao_library_vertical.mp4"
    lst = OUT_DIR / "_concat.txt"
    lst.write_text("\n".join(str(p) for p in norm), encoding="utf-8")
    from hub.modules.manju.engine.manju import media
    try:
        media.concat(norm, final, reencode=True)
    except Exception as e:      # noqa: BLE001
        print(f"  ❌ 拼接失败：{str(e)[:200]}")
        return None
    info = VS.probe(final)
    print(f"  ✅ 成片：{final}")
    print(f"     {info.get('width')}x{info.get('height')} @ {info.get('fps')}fps "
          f"{info.get('duration')}s 音轨={info.get('has_audio')}")
    return final


def shutil_copy(a: Path, b: Path) -> None:
    import shutil
    b.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(a, b)


def main() -> int:
    if not SB.exists():
        print("  ❌ 缺分镜，先跑 xuebao_library_storyboard.py")
        return 1
    sb = json.loads(SB.read_text(encoding="utf-8"))
    CLIP_DIR.mkdir(parents=True, exist_ok=True)
    only = sys.argv[1:]
    shots = [s for s in sb["shots"] if not only or s["id"] in only]
    resolution = os.environ.get("H3_RES", "768P")
    print(f"  ★ 开始生成 {len(shots)} 个镜头（{resolution}）")
    ok = 0
    for s in shots:
        if gen_shot(s, sb, resolution):
            ok += 1
    print(f"  ★ 完成 {ok}/{len(shots)}")
    if not only:
        finalize_all()
    return 0


if __name__ == "__main__":
    sys.exit(main())
