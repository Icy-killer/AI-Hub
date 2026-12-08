#!/usr/bin/env python3
"""★ 身份 LoRA 训练集构建器（第二阶段）：**逐图身份 caption 改写**。

为什么必须改写 caption
──────────────────────
上一轮 LoRA 的 77 张图**共用同一段身份描述**：
    "a 26 year old chinese woman, with a broad square face, a short middle
     third between her eyes and her nose and a long lower third from her nose
     to her chin, with full round cheeks and a broad soft jaw …"
★ 问题：这段描述对**每一张**图都成立 → 模型无法把它和**任何一张具体图**绑定
  → 训练时「xuebao」这个触发词只需要激活「宽脸亚洲女性」这个**类别**，
    不需要激活**这个人的脸**。
★ 实证：训出来的 LoRA 纯 LoRA 分数只有 0.1541（真人基准 0.41~0.44），
  只能产出「符合描述的宽脸亚洲女性」，产不出「这个人」。

本脚本的做法：**逐图实测 + 逐图微调**
  1. 用 YuNet 5 点关键点**实测**每张图的脸型比例、眼中距、鼻嘴关系
  2. 把这些**实测值**量化成形容词（宽/窄、长/短），写进该图的 caption
     → 每张图的 identity 段落**互不相同**（有 ±1 档的差异）
     → 模型必须记住「这一组描述 ↔ 这一张脸」的映射
  3. 同时把**段首身份锚**放在触发词**紧后面**（第一句就说清是谁）

判据口径
────────
  以**锚点母版质心**的几何为参照系，而不是硬编码阈值：
  实测母版 face_aspect 中位数 ≈ 0.70（宽脸），mouth_nose_ratio ≈ 6.3。
  每张训练图按它自己实测值相对母版中位数的偏移，落成 3 档形容词。

用法：
  .venv/bin/python hub/scripts/build_identity_dataset.py \
      --kept /tmp/idfilter3/kept \
      --anchors "/Users/jiahu/AI-Hub/data/outputs/imagegen/characters/xuebao" \
      --out /tmp/iddataset
"""
from __future__ import annotations

import argparse
import json
import re
import shutil
import sys
from pathlib import Path

ROOT = Path("/Users/jiahu/AI-Hub")
sys.path.insert(0, str(ROOT / "hub" / "scripts"))

import face_consistency as fc  # noqa: E402

TRIGGER = "xuebao"

# ★ 逐图身份措辞的**三档**形容词。
#   ★ 关键：分档是**相对母版中位数**的偏移量（不是绝对阈值），
#     否则所有样本都会落进同一档，caption 就没有区分度（上一轮的病根）。
#   脸型长宽比 face_aspect：越小越宽
FACE_ASPECT = [("broad", -0.10, 0.999), ("square", -0.02, 0.10),
               ("rounded", -0.999, -0.02)]
#   三庭比 midface_ratio（眼鼻距 / 鼻下巴距）：越大上庭越短、下庭越长
MIDFACE = [("short middle third and a long lower third", -0.15, 0.999),
           ("short middle third and a level lower third", -0.05, 0.15),
           ("level middle third", -0.999, -0.05)]
#   嘴宽鼻宽比 mouth_nose_ratio：越大嘴越宽
MOUTH = [("wide", -0.15, 0.999), ("moderately wide", -0.05, 0.15),
         ("narrow", -0.999, -0.05)]


def _pick(table, value, ref_value):
    """按**相对母版中位数**的偏移挑措辞档位。"""
    if value is None or ref_value is None:
        return table[0][0]
    delta = float(value) - float(ref_value)
    for word, lo, hi in table:
        if lo <= delta < hi:
            return word
    return table[-1][0]


def _geom_stats(path: Path) -> dict:
    """实测这张图的几何比例。"""
    m = fc.morphology(path)
    if not m.get("ok"):
        return {}
    return m


def _anchor_reference(anchors: list[Path]) -> dict:
    """母版几何中位数 —— 参照系。"""
    vals = []
    for a in anchors:
        g = _geom_stats(a)
        if g:
            vals.append(g)
    if not vals:
        return {}
    out = {}
    for k in ("face_aspect", "midface_ratio", "mouth_nose_ratio"):
        xs = sorted(v[k] for v in vals if k in v)
        if xs:
            out[k] = xs[len(xs) // 2]
    return out


def _describe(g: dict, ref: dict) -> str:
    """把一张图的实测几何写成**身份描述句**。

    ★ 相对母版中位数分三档 → 每张图的措辞**互不相同**。
    """
    if not g or not ref:
        # 没有几何（检不到脸）→ 只给最小身份描述
        return ("a 26 year old chinese woman, a broad face, dark brown-black "
                "hair, a calm neutral expression")
    fa = g.get("face_aspect")
    mr = g.get("midface_ratio")
    mn = g.get("mouth_nose_ratio")

    face_word = _pick(FACE_ASPECT, fa, ref.get("face_aspect"))
    mid_word = _pick(MIDFACE, mr, ref.get("midface_ratio"))
    mouth_word = _pick(MOUTH, mn, ref.get("mouth_nose_ratio"))

    # ★ 脸宽高比的具体数值（写进 caption 的量化描述，可被监督）
    fa_txt = f"{fa:.2f}" if fa is not None else "?"
    mr_txt = f"{mr:.2f}" if mr is not None else "?"
    mn_txt = f"{mn:.2f}" if mn is not None else "?"

    return (
        f"a 26 year old chinese woman, her face is {face_word} with a "
        f"face width to height ratio of {fa_txt}, {mid_word} with an eye to "
        f"nose to chin spacing ratio of {mr_txt}, her mouth is {mouth_word} "
        f"relative to her nose with a mouth to nose width ratio of {mn_txt}, "
        f"with full round cheeks and a broad soft jaw so that her lower face "
        f"is as wide as her upper face, with a visible double eyelid crease "
        f"and a broad nose with wide nostrils, her chin broad and rounded "
        f"rather than pointed, dark brown-black hair, a calm neutral "
        f"expression, lips gently closed"
    )


# ★ 原 caption 里的**场景/服饰/动作**部分要保留 —— 那正是「多场景泛化」的来源。
#   但要**去掉**原 caption 里的身份描述块（否则逐图措辞会被覆盖）。
#
# ★ 剥除策略（不靠脆弱的大正则）：
#   身份块里的**特征词**清单 —— 只要某个分句命中其中任一特征词，
#   整个分句就丢掉；剩下的分句就是「场景 / 服饰 / 动作 / 光线」。
_IDENTITY_MARKERS = (
    "26 year old", "year old chinese", "chinese woman",
    "broad square face", "square face", "broad face", "round face",
    "short middle third", "middle third", "lower third",
    "full round cheeks", "broad soft jaw", "lower face is as wide",
    "double eyelid", "wide nostrils", "broad nose", "thin upper lip",
    "slender lower lip", "broad and rounded", "rather than pointed",
    "features of her face", "face is broad", "space between her eyes",
    "distance from her nose", "bare face",
)
# ★ 描述**穿戴物**的分句要保留（耳罩/帽子是可分离的特征，不是身份）
_KEEP_MARKERS = (
    "wearing", "her dark brown-black hair", "her hair", "hair ",
    "the waves", "her ears covered",
)


def _split_clauses(caption: str) -> list[str]:
    """按逗号切成分句（保留非空）。"""
    parts = [p.strip() for p in caption.split(",")]
    return [p for p in parts if p]


def _strip_identity(caption: str) -> str:
    """把原 caption 里的身份块剥掉，只留场景/服饰/动作。"""
    c = caption.strip()
    # 去掉开头 "a photo of xuebao" / "a close-up photo of xuebao" 之类的引导语
    c = re.sub(
        r"^\s*a\s+(?:close[- ]up\s+|full[- ]body\s+|half[- ]body\s+)?"
        r"photo of\s+xuebao\s*,?\s*",
        "", c, flags=re.IGNORECASE)

    kept: list[str] = []
    for cl in _split_clauses(c):
        low = cl.lower()
        # ★ 穿戴物相关：即使含身份特征词也保留（例如 "wearing a fluffy earmuff hat"）
        if any(k in low for k in _KEEP_MARKERS):
            kept.append(cl)
            continue
        # ★ 命中身份特征词 → 丢掉
        if any(m in low for m in _IDENTITY_MARKERS):
            continue
        kept.append(cl)
    out = ", ".join(kept)
    out = re.sub(r"\s*,\s*,+", ", ", out)
    return out.strip(" ,")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--kept", required=True, help="筛选后保留集目录")
    ap.add_argument("--anchors", default=str(
        ROOT / "data/outputs/imagegen/characters/xuebao"))
    ap.add_argument("--anchor-glob", default="REAL_XUEBAO_*.jpg")
    ap.add_argument("--out", default="/tmp/iddataset")
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args()

    kept = Path(a.kept)
    anchors = sorted(Path(a.anchors).glob(a.anchor_glob))
    ref = _anchor_reference(anchors)
    print(f"母版几何参照系: {json.dumps(ref, ensure_ascii=False)}")

    out_dir = Path(a.out)
    if not a.dry_run:
        if out_dir.exists():
            shutil.rmtree(out_dir)
        out_dir.mkdir(parents=True)

    imgs = sorted([p for p in kept.iterdir()
                   if p.suffix.lower() in (".jpg", ".jpeg", ".png", ".webp")])
    rows = []
    for p in imgs:
        g = _geom_stats(p)
        ident = _describe(g, ref)
        src_cap = p.with_suffix(".txt")
        orig = src_cap.read_text(encoding="utf-8").strip() if src_cap.exists() else ""
        scene = _strip_identity(orig)
        # ★ 触发词 + 紧跟身份句 → 第一句就说清「谁」
        new_cap = f"a photo of {TRIGGER}, {ident}"
        if scene:
            new_cap += f", {scene}"
        rows.append({
            "file": p.name,
            "geom": {k: (round(float(v), 4) if v is not None else None)
                     for k, v in g.items() if k in
                     ("face_aspect", "midface_ratio", "mouth_nose_ratio")},
            "orig_caption": orig,
            "new_caption": new_cap,
        })
        if not a.dry_run:
            shutil.copy2(p, out_dir / p.name)
            (out_dir / (p.stem + ".txt")).write_text(new_cap, encoding="utf-8")

    if not a.dry_run:
        (out_dir / "captions_report.json").write_text(
            json.dumps(rows, ensure_ascii=False, indent=2), encoding="utf-8")

    print(f"\n共 {len(rows)} 张\n" + "=" * 70)
    for r in rows:
        print(f"--- {r['file']}")
        print(f"    geom: {json.dumps(r['geom'], ensure_ascii=False)}")
        print(f"    新: {r['new_caption'][:260]}")
    print("=" * 70)
    if not a.dry_run:
        print(f"训练集: {out_dir}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
