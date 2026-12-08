#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""★ 雪宝图书馆 · 关键帧批量生成器（★ 带缓存，跳过已存在的）

★ 设计（2026-12-06）：
  · 16 个镜头**共用同一间图书馆**，但**不需要 16 张不同的关键帧**：
    H3 的图生视频会从首帧出发**自己生成运动**（运动提示词驱动）
    → ★ 只需按**景别**准备少量关键帧（远/中/近/特写 + 俯拍）
  · 每个关键帧用**不同的 seed**，避免 16 张一模一样
  · ★ 已存在的直接跳过（断点续跑）
"""
from __future__ import annotations

import json
import os
import sys
import threading
import time
import urllib.request
from pathlib import Path

sys.path.insert(0, "/Users/jiahu/AI-Hub")

# ★★★ 场景基线 prompt（★ 每次出图都从这里重建，★ 绝不累加）
LIBRARY_BASE_PROMPT = (
    "A quiet university library reading hall, tall dark-wood bookshelves, long reading desks "
    "with green-shaded brass lamps, tall arched windows, late-afternoon sunlight in warm "
    "shafts across the tables, blurred students far behind, open books and loose papers on the desk. "
    "Medium close-up from the chest up, her face large and clearly visible in the upper third "
    "of the frame, 50mm lens at eye level, sharp focus on her eyes, subject centred slightly left, "
    "bookshelves receding behind her. "
    "Natural skin texture with fine pores, sharp focus on the eyes, soft warm afternoon light. "
)

ROOT = Path.home() / ".manju" / "projects" / "xuebao_library"
KF_DIR = ROOT / "keyframes"
API = "http://127.0.0.1:8916/api/generate"

# ★★★ 关键帧清单：★ 景别决定构图，动作写在「摆姿」里（★ H3 会自己动）
# key = 景别（复用），value = 摆姿描述 + seed
KEYFRAMES: dict[str, dict] = {
    # ★ 头肩近景（脸最大 → 锁脸最好 → 大部分镜头用这个）
    "close": {
        "seed": 20261206, "size": "832x1216", "ip_scale": 0.75,
        "pose": "She sits upright at the library reading desk, head and shoulders filling the "
                "upper third of the frame, chin slightly propped on one hand, looking down at "
                "an open book with a mildly bored, distracted expression, a black pen loosely in "
                "her other hand just above the notebook.",
        "expr": "restless",
    },
    # ★ 中景（坐姿全貌 + 桌面道具）
    # ★★ 2026-12-06：medium / lounge 的第一版一致性只有 -0.07 / 0.05（★ 不像雪宝）
    #   → 换 seed + 提 ip_scale 权重 + 收窄构图（脸更大更居中）
    "medium": {
        "seed": 31415, "size": "832x1216", "ip_scale": 0.85,
        "pose": "She sits at the library reading desk seen from the chest up, her face large "
                "and centred in the upper third of the frame and looking straight ahead at the "
                "camera, a spiral notebook and a black pen lying on the desk in front of her, "
                "softly out of focus bookshelves behind her.",
        "expr": "restless",
    },
    # ★ 大特写（手部 + 道具）
    "insert": {
        "seed": 20261208, "size": "832x1216", "ip_scale": 0.75,
        "pose": "A tight insert shot of her hands on the library desk: her fingers rolling a "
                "black pen back and forth, a small stack of paper clips beside her wrist, the "
                "edge of an open notebook visible at the bottom of the frame.",
        "expr": "neutral",
    },
    # ★ 仰角/靠椅（瘫坐 + 抱头）
    "lounge": {
        "seed": 27182, "size": "832x1216", "ip_scale": 0.85,
        "pose": "She leans back in the leather library chair, her face large and centred in the "
                "upper third of the frame, both arms folded behind her head, elbows wide, the "
                "messy bun on top of her head clearly visible, softly out of focus bookshelves "
                "behind her.",
        "expr": "restless",
    },
}


def already_done(name: str) -> Path | None:
    p = KF_DIR / f"{name}.png"
    if p.exists() and p.stat().st_size > 10000:
        return p
    return None


def generate(name: str, spec: dict, tier: str = "standard") -> Path | None:
    """出一张关键帧。"""
    done = already_done(name)
    if done:
        print(f"  ⏭  {name}: 已存在（{done.stat().st_size//1024} KB）")
        return done
    # ★★★ 先更新场景 prompt 里的摆姿
    # ★★ 关键：**每次都从「基线 prompt」重建**，不能往上累加！
    #   ★ 否则第 N 张会把前 N-1 张的摆姿都拼上 → 提示词爆长
    #     → 顶破 T5 的 512 token → ★ 尾部身份/服装被截断 → 脸就不像了
    #   （实测：累积到 512 词 / 711 token，SFace 相似度从 0.216 掉到 0.025）
    from hub.modules.imagegen import store, characters
    ch = store.get_character("xuebao")
    ec = dict(ch.get("extra") or {})
    scenes = dict(ec.get("scenes") or {})
    lib = dict(scenes.get("library") or {})
    base = LIBRARY_BASE_PROMPT
    lib["prompt"] = base + " " + spec["pose"]
    lib["hair"] = "bun"
    lib["size"] = spec.get("size", "832x1216")
    scenes["library"] = lib
    ec["scenes"] = scenes
    ch["extra"] = ec
    store.save_character(ch)

    # ★ 校验：提示词不能超 512 token
    from hub.modules.imagegen import characters as _ch
    _r = _ch.build_layered_character_prompt(
        ch, scene="library", outfit="library", expression=spec.get("expr") or "restless")
    _p = _r[0]
    _est = int(len(_p.split()) / 0.72)
    if _est > 512:
        print(f"  ⚠️ {name}: 提示词 {_est} token 超限（{len(_p.split())} 词），"
              f"★ 尾部会被截断 → 脸会不像", flush=True)

    body = {
        "mode": "character", "character_id": "xuebao", "scene": "library",
        "outfit": "library", "expression": spec.get("expr") or "restless",
        "use_ref": True, "use_uso": False,
        "ip_scale": float(spec.get("ip_scale", 0.65)), "tier": tier,
        "seed": spec["seed"], "steps": 25,
        "layered_prompt": True,
    }
    w, h = spec["size"].split("x")
    body["width"], body["height"] = int(w), int(h)

    # ★★★ /api/generate 是**同步阻塞**的（★ 实测：会一直等到出图完成才返回）
    #   → ★ 不能直接 urlopen 等它（会超时）
    #   → ★ 改成**后台线程提交**，主线程扫输出目录
    t0 = time.time()
    result: dict = {}

    def _submit():
        try:
            req = urllib.request.Request(API, data=json.dumps(body).encode(),
                                         headers={"Content-Type": "application/json"})
            with urllib.request.urlopen(req, timeout=3600) as resp:
                result["resp"] = json.loads(resp.read().decode())
        except Exception as e:      # noqa: BLE001
            result["err"] = f"{type(e).__name__}: {str(e)[:120]}"

    th = threading.Thread(target=_submit, daemon=True)
    th.start()
    print(f"  ⏳ {name}: 已提交（后台线程），等待出图…", flush=True)

    # ★★ 扫输出目录找新图（★ /api/generate 是同步的，所以用「文件出现」判定完成）
    outdir = Path("/Users/jiahu/AI-Hub/data/outputs/imagegen/character")
    for _ in range(150):
        time.sleep(15)
        cands = sorted(outdir.glob("*.png"), key=lambda q: q.stat().st_mtime, reverse=True)
        for c in cands[:4]:
            if c.stat().st_mtime > t0 - 5:
                dst = KF_DIR / f"{name}.png"
                dst.parent.mkdir(parents=True, exist_ok=True)
                os.replace(c, dst)
                print(f"  ✅ {name}: {dst.name}（{dst.stat().st_size//1024} KB，"
                      f"{time.time()-t0:.0f}s）", flush=True)
                return dst
        if "err" in result:
            print(f"  ❌ {name}: {result['err']}", flush=True)
            return None
        if not th.is_alive() and "resp" in result:
            # ★ 线程结束但没找到新图 → 说明这次任务出的是别的目录/失败了
            r = result.get("resp") or {}
            print(f"  ❌ {name}: 任务结束但没找到新图 ok={r.get('ok')} "
                  f"{str(r.get('error'))[:100]}", flush=True)
            return None
    print(f"  ❌ {name}: 超时", flush=True)
    return None


def main() -> int:
    KF_DIR.mkdir(parents=True, exist_ok=True)
    only = sys.argv[1:] or list(KEYFRAMES)
    tier = os.environ.get("KF_TIER", "standard")
    for name in only:
        spec = KEYFRAMES.get(name)
        if not spec:
            print(f"  ? 未知关键帧 {name}")
            continue
        generate(name, spec, tier)
    return 0


if __name__ == "__main__":
    sys.exit(main())
