"""雪宝图书馆 · 分镜生成器（专用）。

为什么不用通用 LLM 分镜：
1. 雪宝的出图铁律极严（不写五官/痣/嘴/胖词）——通用模型一定会违反
2. 这一集 30 镜，景别/机位/运镜需要精确编排（分心行为的递进）
3. 全片只有一个人物、两个场景，不需要 LLM 发挥

所以：**分镜用手工编排（确定性），图像提示词由模板拼装**。
这样既保证质量，又省掉 30 次 LLM 调用的不确定性。
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

# ---------------------------------------------------------------- 常量

CHAR_LOCK = ("the SAME woman as in the reference photos, same face, same age, "
             "same features, long black hair centre parted with soft wispy "
             "strands at the forehead, wearing an oversized off-white knit "
             "sweater with slightly long cuffs, light blue straight-leg jeans "
             "and white canvas sneakers")

SCENE_LOCK = ("A quiet public library reading room in warm late-afternoon "
              "light, tall bookshelves softly blurred in the background, "
              "a long wooden table by the window, soft golden sidelight from "
              "camera left, dust motes floating in the light beam")

PROP_LOCK = ("an open notebook with a few lines of handwriting, a black pen, "
             "a white ceramic mug of hot chocolate, a small plate of "
             "crackers, and a crinkled snack bag")

STYLE = ("photorealistic, hyperrealistic live-action photograph, cinematic "
         "photography, natural skin texture, soft window sidelight, 85mm lens, "
         "shallow depth of field, fine film grain, high detail, 8k, "
         "color graded")

NEGATIVE = ("illustration, anime, cartoon, drawing, painting, sketch, "
            "3d render, cgi, doll, plastic skin, over-smoothed skin, "
            "deformed face, distorted eyes, extra limbs, extra fingers, "
            "mutated hands, bad anatomy, blurry, lowres, oversaturated, "
            "watermark, text, logo, signature")

# ⛔ 雪宝出图铁律：这些词一旦出现，模型就会失控
FORBIDDEN = ("mole", "beauty mark", "lips", "mouth", "plump", "full lips",
             "plump cheeks", "broad jaw", "curvy", "voluptuous", "round fat face",
             "baby-faced", "puffy cheeks", "wide round face", "broad cheeks",
             "round blunt chin", "flat wide nose", "broad fleshy nose",
             "gaunt", "hollow cheeked", "freckles")

import re as _re


def _has_word(text: str, word: str) -> bool:
    """词边界匹配，避免 "drops" 之类误报 "lips"。"""
    return _re.search(rf"\b{_re.escape(word)}\b", text) is not None


# 全身/中景必带身材句；胸像/特写不带（会把头画小）
BODY_SENTENCE = ("about eight heads tall from the top of her head to the "
                  "floor, her legs are noticeably long, her torso is short, "
                  "narrow shoulders, a slim defined waist, slim even hips, "
                  "an elegant symmetrical silhouette")

# ---------------------------------------------------------------- 分镜表
# (id, 时长, 景别, 机位, 运镜, 画面, 运动, 字幕)
SHOTS: list[tuple] = [
    # ── 第一幕：摆出学习的架势 ──────────────────────────────
    ("S01", 5, "全景", "平视", "固定",
     "wide establishing shot of the library reading room, a young woman in an oversized off-white knit sweater sits at a long wooden table by the window, seen from behind, an open thick book in front of her, bookshelves softly blurred in the background",
     "the camera holds steady, warm light shifts very slightly, dust motes drift slowly through the sunbeam",
     None),
    ("S02", 5, "中景", "平视", "移",
     "medium shot from the side, the young woman in the oversized off-white knit sweater folds a jacket over the back of the chair and sits up straight, shoulders squared, taking a deep breath to compose herself",
     "she places the jacket down, straightens her back, inhales and holds the pose",
     None),
    ("S03", 4, "近景", "俯视", "固定",
     "close shot looking down at her hands, she opens a notebook, uncaps a black pen and writes the first line on the blank page, the handwriting slightly crooked",
     "her hand writes slowly, the pen pauses between characters",
     None),
    ("S04", 4, "特写", "平视", "推",
     "extreme close-up of her face, eyes lowered toward the notebook off frame, a small satisfied smile forming, soft golden sidelight on her cheek",
     "the camera pushes in gently, her eyes lift slightly, the smile settles",
     None),
    ("S05", 5, "近景", "平视", "固定",
     "medium close-up, she rests her chin on one hand and reads, eyes travelling down the page, absorbed expression",
     "her eyes move slowly line by line, she blinks once and keeps reading",
     None),
    ("S06", 4, "近景", "过肩", "固定",
     "over-the-shoulder shot from behind the book, her face visible above the page, she turns a page and a faint pleased smile appears",
     "she turns the page, the corner lifts and settles, she glances down",
     None),

    # ── 第二幕：第一轮分心 ────────────────────────────────
    ("S07", 4, "近景", "俯视", "移",
     "close shot of her hand on the table, it reaches sideways and finds a crinkled snack bag at the edge of the desk, fingers closing on it",
     "her hand slides across the table and grips the snack bag",
     None),
    ("S08", 4, "特写", "平视", "固定",
     "extreme close-up of her face in three-quarter view, she pulls a cracker from the bag and bites it, eyes still on the book in front of her, chewing",
     "she bites the cracker and chews slowly, her gaze never leaves the page",
     None),
    ("S09", 5, "中景", "平视", "移",
     "medium shot, she chews while reading, then her gaze drifts off the page toward the window, the tree shadows outside catching her attention",
     "she chews, her eyes slide away from the book toward the window",
     "这一行我已经看了三遍了。"),
    ("S10", 4, "特写", "俯视", "固定",
     "extreme close-up of the notebook page, the pen tip moving in slow absent circles, drawing a small wonky doodle in the margin",
     "the pen traces slow circles and a doodle takes shape",
     None),
    ("S11", 4, "近景", "平视", "固定",
     "medium close-up, she notices the doodle and quickly covers it with her palm, glancing around as if someone might have seen",
     "she spots the doodle, slides her hand over it and looks up sharply",
     None),
    ("S12", 4, "近景", "平视", "固定",
     "medium close-up, she sets the pen down and twirls a strand of hair around her finger, gathering it loosely behind her ear",
     "she twirls the hair strand and tucks it behind her ear",
     None),
    ("S13", 5, "近景", "平视", "推",
     "medium close-up, she lifts the white ceramic mug and takes a sip of hot chocolate, her gaze drifting far past the book, a blank absent look",
     "she raises the mug, sips and stares into the distance, unfocused",
     None),

    # ── 第三幕：假装在学习 ────────────────────────────────
    ("S14", 5, "中景", "平视", "固定",
     "medium shot, she props the thick book upright against a stand, slides a smartphone in as a bookmark, and squares her shoulders with renewed determination",
     "she stands the book upright, inserts the phone as a bookmark, squares her shoulders",
     "这次一定。"),
    ("S15", 5, "特写", "平视", "固定",
     "extreme close-up of her eyes, they rest on the page but the pupils do not move, the same line read over and over",
     "her pupils stay motionless on the text, she blinks slowly without reading",
     None),
    ("S16", 4, "近景", "平视", "固定",
     "medium close-up, she bites her fingernail while her eyes remain glued to the book, a faint crease of frustration between her brows",
     "she nibbles at her fingernail, brow furrowing slightly",
     None),
    ("S17", 5, "近景", "平视", "固定",
     "medium close-up, she rolls the black pen between her fingers, it slips and she catches it just before it falls, eyes widening",
     "the pen twirls between her fingers, drops, and she catches it quickly",
     None),
    ("S18", 4, "近景", "平视", "固定",
     "medium close-up, she scratches her head and tucks the loose strands behind her ear again, another restless gesture",
     "she scratches her head and pushes the hair behind her ear",
     None),
    ("S19", 5, "近景", "平视", "固定",
     "medium close-up, she sighs, picks up her smartphone to check the time, the screen glow lighting her face, eyebrows rising in surprise",
     "she sighs, lifts the phone, the screen glow washes over her face as her eyebrows lift",
     "两个小时？"),

    # ── 第四幕：彻底放弃 ────────────────────────────────
    ("S20", 5, "中景", "平视", "推",
     "medium shot, she slumps forward onto the open book, resting her cheek on her forearm and exhaling a long breath",
     "she slowly folds down onto the book and exhales",
     None),
    ("S21", 4, "特写", "俯视", "固定",
     "extreme close-up of her hand still moving even while she rests, dragging the snack bag closer and quietly pulling out another cracker",
     "her hand drags the snack bag closer and pinches out a cracker",
     None),
    ("S22", 5, "近景", "平视", "固定",
     "medium close-up, she pushes herself upright, her hair flattened and sticking up at odd angles, a faint crease mark on her cheek from the page",
     "she pushes herself up, hair askew, rubbing the mark on her cheek",
     None),
    ("S23", 5, "近景", "过肩", "固定",
     "over-the-shoulder shot toward the window, the light outside has shifted from gold to deep orange, long tree shadows stretching across the desk",
     "the light outside slowly deepens to orange, shadows lengthen across the table",
     None),
    ("S24", 5, "特写", "平视", "固定",
     "extreme close-up of her open palm held up into the sunbeam, dust motes drifting between her fingers",
     "her palm holds steady, dust motes drift slowly through the light between her fingers",
     None),
    ("S25", 5, "近景", "平视", "固定",
     "medium close-up, she stares at the drifting dust for a long moment, then lets out a small quiet laugh at herself",
     "she gazes at the dust, then a small self-amused laugh escapes",
     "看了一下午的灰。"),

    # ── 第五幕：收束 ────────────────────────────────────
    ("S26", 5, "中景", "平视", "固定",
     "medium shot, the reading room lights have come on and the window is dark outside, she closes the thick book and measures its thickness with her palm",
     "she closes the book and pats its thickness with her palm, room lights on",
     None),
    ("S27", 5, "特写", "俯视", "固定",
     "extreme close-up of the open book, the phone bookmark still sitting exactly where it was, and only the first two pages turned",
     "she opens the book, the phone bookmark is unmoved, only two pages have been read",
     "两页。"),
    ("S28", 4, "近景", "平视", "固定",
     "medium close-up, she stares at those two pages for a beat, then laughs helplessly and closes the book again",
     "she stares, then laughs quietly and shuts the book",
     None),
    ("S29", 4, "近景", "平视", "固定",
     "medium close-up, she puts the pen and notebook into her bag and eats the last cracker from the snack bag",
     "she packs the notebook away and eats the last cracker",
     None),
    ("S30", 5, "全景", "平视", "拉",
     "wide shot, she stands up and stretches, glances back once at the unfinished book on the table, then walks out of frame",
     "she stands and stretches, looks back at the book, then walks out of frame",
     None),
]


# ---------------------------------------------------------------- 组装

def build(aspect: str = "vertical") -> dict[str, Any]:
    shots = []
    prev = ""
    for (sid, dur, size, angle, move, image_desc, motion, subtitle) in SHOTS:
        # 人物锁：胸像/特写不写全身身材句（会把头画小）
        full_body = size in ("全景", "中景")
        char = CHAR_LOCK
        if full_body:
            char = f"{CHAR_LOCK}, {BODY_SENTENCE}"

        image_prompt = (f"{image_desc}, {char}, {SCENE_LOCK}, {PROP_LOCK}")
        # 铁律自检
        low = image_prompt.lower()
        for bad in FORBIDDEN:
            if _has_word(low, bad):
                raise ValueError(f"{sid}: 提示词违反雪宝铁律，含有禁用词 {bad!r}")

        shots.append({
            "id": sid,
            "duration_seconds": dur,
            "shot_size": size,
            "camera_angle": angle,
            "camera_move": move,
            "action": image_desc,
            "dialogue": ([{"character": "char_xuebao", "line": subtitle}]
                         if subtitle else []),
            "characters": ["char_xuebao"],
            "scene_id": "scene_library",
            "costume_lock": ("oversized off-white knit sweater with slightly "
                             "long cuffs, light blue straight-leg jeans"),
            "props": ["prop_desk"],
            "image_prompt": image_prompt,
            "video_prompt": motion,
            "negative_prompt": NEGATIVE,
            "continuity_from": prev,
            "is_key_moment": sid in ("S09", "S19", "S25", "S27"),
        })
        prev = sid

    total = sum(s["duration_seconds"] for s in shots)
    return {
        "project": "雪宝图书馆",
        "aspect": aspect,
        "total_seconds": total,
        "style_guide": {
            "visual_style": "photorealistic live-action, natural skin texture",
            "lighting": "warm golden sidelight from camera left, dust motes in the beam",
            "color_palette": "warm amber and muted green-brown",
            "lens": "85mm lens",
            "negative": NEGATIVE,
        },
        "shots": shots,
    }


def write(out_dir: Path) -> tuple[Path, dict[str, Any]]:
    sb = build()
    out_dir.mkdir(parents=True, exist_ok=True)
    p = out_dir / "storyboard.json"
    p.write_text(json.dumps(sb, ensure_ascii=False, indent=2), encoding="utf-8")
    md = ["# 分镜表 · 雪宝图书馆", "",
          f"总时长 {sb['total_seconds']}s · {len(sb['shots'])} 镜 · 竖屏", "",
          "| 镜头 | 时长 | 景别 | 机位 | 运镜 | 画面 |", "|---|---|---|---|---|---|"]
    for s in sb["shots"]:
        desc = s["image_prompt"].split(", the SAME woman")[0][:56]
        md.append(f"| {s['id']} | {s['duration_seconds']}s | {s['shot_size']} | "
                  f"{s['camera_angle']} | {s['camera_move']} | {desc} |")
    md += ["", "## 运动提示词", ""]
    for s in sb["shots"]:
        md.append(f"- **{s['id']}** — `{s['video_prompt']}`")
    (out_dir / "storyboard.md").write_text("\n".join(md), encoding="utf-8")
    return p, sb


if __name__ == "__main__":
    import sys
    root = Path(sys.argv[1]) if len(sys.argv) > 1 else Path.home() / ".manju" / "projects" / "雪宝图书馆"
    p, sb = write(root / "02_storyboard")
    print(f"✅ {p}  {len(sb['shots'])} 镜 / {sb['total_seconds']}s")
