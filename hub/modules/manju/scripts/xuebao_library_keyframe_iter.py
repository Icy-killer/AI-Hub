#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""★ 关键帧多 seed 迭代（★ 挑最像的一张）

★★★ 为什么需要（2026-12-06 实测）
  · 同一提示词只换 seed，SFace 感知相似度能差 **9 倍**（0.0237 vs 0.2084）
  · → ★ **单次出图分数是噪声** → 必须 **多 seed 迭代 + 按分数挑最好的**
  · ★ 这正是用户要的「出图和标准人物一致，★ 至少迭代 10 次」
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
sys.path.insert(0, "/Users/jiahu/AI-Hub/hub/scripts")

ROOT = Path.home() / ".manju" / "projects" / "xuebao_library"
KF_DIR = ROOT / "keyframes"
TMP_DIR = KF_DIR / "_candidates"
API = "http://127.0.0.1:8916/api/generate"
REF = Path("/Users/jiahu/AI-Hub/data/outputs/imagegen/characters/xuebao/"
           "REAL_XUEBAO_19_简约_20261023.jpg")

LIBRARY_BASE_PROMPT = (
    "A quiet university library reading hall, tall dark-wood bookshelves, long reading desks "
    "with green-shaded brass lamps, tall arched windows, late-afternoon sunlight in warm "
    "shafts across the tables, blurred students far behind, open books and loose papers on the desk. "
    "Medium close-up from the chest up, her face large and clearly visible in the upper third "
    "of the frame, 50mm lens at eye level, sharp focus on her eyes, subject centred slightly left, "
    "bookshelves receding behind her. "
    "Natural skin texture with fine pores, sharp focus on the eyes, soft warm afternoon light. "
)

POSES = {
    "close": ("She sits upright at the library reading desk, head and shoulders filling the "
              "upper third of the frame, chin slightly propped on one hand, looking down at "
              "an open book with a mildly bored, distracted expression, a black pen loosely in "
              "her other hand just above the notebook."),
    "medium": ("She sits at the library reading desk seen from the chest up, her face large "
               "and centred in the upper third of the frame and looking straight ahead at the "
               "camera, a spiral notebook and a black pen lying on the desk in front of her, "
               "softly out of focus bookshelves behind her."),
    "insert": ("A tight insert shot of her hands on the library desk: her fingers rolling a "
               "black pen back and forth, a small stack of paper clips beside her wrist, the "
               "edge of an open notebook visible at the bottom of the frame."),
    "lounge": ("She leans back in the leather library chair, her face large and centred in the "
               "upper third of the frame, both arms folded behind her head, elbows wide, the "
               "messy bun on top of her head clearly visible, softly out of focus bookshelves "
               "behind her."),
}

IP_SCALE = {"close": 0.75, "medium": 0.85, "insert": 0.75, "lounge": 0.85}


def set_scene(name: str) -> None:
    """把场景 prompt 重置为「基线 + 该景别的摆姿」（★ 绝不累加）。"""
    from hub.modules.imagegen import store
    ch = store.get_character("xuebao")
    ec = dict(ch.get("extra") or {})
    scenes = dict(ec.get("scenes") or {})
    scenes["library"] = {
        "prompt": LIBRARY_BASE_PROMPT + " " + POSES[name],
        "hair": "bun",
        "size": "832x1216",
    }
    ec["scenes"] = scenes
    ch["extra"] = ec
    store.save_character(ch)


def gen_one(name: str, seed: int, tier: str):
    """出一个候选并返回路径。"""
    body = {
        "mode": "character", "character_id": "xuebao", "scene": "library",
        "outfit": "library", "expression": "restless",
        "use_ref": True, "use_uso": False,
        "ip_scale": IP_SCALE.get(name, 0.75), "tier": tier,
        "seed": seed, "steps": 25,
        "layered_prompt": True, "width": 832, "height": 1216,
    }
    result: dict = {}

    def _submit():
        try:
            req = urllib.request.Request(API, data=json.dumps(body).encode(),
                                         headers={"Content-Type": "application/json"})
            with urllib.request.urlopen(req, timeout=3600) as resp:
                result["resp"] = json.loads(resp.read().decode())
        except Exception as e:      # noqa: BLE001
            result["err"] = "%s: %s" % (type(e).__name__, str(e)[:100])

    t0 = time.time()
    th = threading.Thread(target=_submit, daemon=True)
    th.start()
    outdir = Path("/Users/jiahu/AI-Hub/data/outputs/imagegen/character")
    for _ in range(200):
        time.sleep(15)
        cands = sorted(outdir.glob("*.png"), key=lambda q: q.stat().st_mtime, reverse=True)[:3]
        for c in cands:
            if c.stat().st_mtime > t0 - 5:
                TMP_DIR.mkdir(parents=True, exist_ok=True)
                dst = TMP_DIR / ("%s_s%d.png" % (name, seed))
                os.replace(c, dst)
                print("    ✅ 候选 seed=%d → %s（%ds）" % (seed, dst.name, time.time() - t0), flush=True)
                return dst
        if "err" in result:
            print("    ❌ seed=%d: %s" % (seed, result["err"]), flush=True)
            return None
    return None


def score(path: Path) -> float:
    """用 SFace 打分。"""
    import face_consistency as FC
    try:
        v = FC.compare(REF, path).get("perceptual_similarity")
        return float(v) if v is not None else -1.0
    except Exception:
        return -1.0


def main() -> int:
    name = sys.argv[1] if len(sys.argv) > 1 else "close"
    rounds = int(sys.argv[2]) if len(sys.argv) > 2 else 6
    tier = os.environ.get("KF_TIER", "standard")
    set_scene(name)
    base_seed = int(os.environ.get("KF_SEED", "20261206"))
    results = []
    for i in range(rounds):
        seed = base_seed + i * 101
        print("  ★ %s 第 %d/%d 个候选（seed=%d）" % (name, i + 1, rounds, seed), flush=True)
        p = gen_one(name, seed, tier)
        if not p:
            continue
        s = score(p)
        results.append((s, p))
        print("    → 相似度 %.4f" % s, flush=True)
    if not results:
        print("  ❌ 没有可用候选")
        return 1
    results.sort(key=lambda x: -x[0])
    best_s, best = results[0]
    dest = KF_DIR / ("%s.png" % name)
    os.replace(best, dest)
    print("\n  ★★ %s 最佳：%.4f → %s" % (name, best_s, dest.name))
    for s, p in results:
        mark = "  ← 选中" if p == best else ""
        print("     %.4f  %s%s" % (s, p.name, mark))
    return 0


if __name__ == "__main__":
    sys.exit(main())
