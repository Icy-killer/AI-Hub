#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""★ 雪宝在图书馆学习（不专心）· 完整分镜脚本

用户需求（2026-12-06）：
> 「做一个"雪宝在图书馆学习的视频，其中雪宝抓耳挠腮，玩东玩西，就是不好好学习，
>   雪宝穿的是灰色的半截袖和蓝色的背带裤，配一双黑色的洞洞鞋和一个丸子头发型"，
>   整体生成的视频不低于 1 分钟，一定要足够的精准和顺畅！
>   提示词要根据镜头场景，事无巨细的进行描述。」

★★★ 设计要点
  · **≥1 分钟** = 16 镜 × 4 秒 = 64 秒（+ 头尾各 4 秒 = 72 秒）
  · ★ **角色一致性**：每镜都带 `costume_lock`（同一套服装短语）
    + `continuity_mode`（chain 接上一镜尾帧 → 无缝）
  · ★ **按秒切割的多镜脚本**：每个 4 秒片段只做一个动作（★ H3 对单动作响应最好）
  · ★ **场景不变**（同一间图书馆），只换景别/机位/动作
  · ★ 情绪线：**试图学习 → 走神 → 玩东西 → 被抓包 → 收敛**
  · ★ 提示词全部**事无巨细**（景别/镜头/光位/质感/动作/约束）
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, "/Users/jiahu/AI-Hub")

# ★★★ 角色锁定短语（每一镜都要有，保证跨镜不换衣服/不换发型）
COSTUME_LOCK = ("a plain grey short-sleeve t-shirt tucked into blue denim bib overalls, "
                "with black perforated clog-style shoes, black hair in a high messy bun")

# ★★★ 身份锁定短语
IDENTITY = ("a 26 year old Chinese woman with a broad square face, full round cheeks, "
            "a broad soft jaw, a wide nose with wide nostrils and a rounded chin")

# ★★★ 场景锁定短语
LIBRARY = ("a quiet university library reading hall with tall dark-wood bookshelves, "
           "long reading desks with green-shaded brass lamps, tall arched windows, "
           "late-afternoon sunlight in warm shafts across the tables")

# ★★★ 质感锁定（每镜都带，保证画风统一）
TEXTURE = ("natural skin texture with fine visible pores, soft warm afternoon light, "
           "shallow depth of field, 35mm lens, fine 35mm film grain")


def shot(sid: str, dur: int, size: str, angle: str, move: str, action: str,
         video_prompt: str, continuity: str = "chain", key: bool = False,
         extra: str = "") -> dict:
    """构造一个分镜。"""
    return {
        "id": sid,
        "duration_seconds": dur,
        "shot_size": size,
        "camera_angle": angle,
        "camera_move": move,
        "action": action,
        "dialogue": [],
        "characters": ["雪宝"],
        "scene_id": "library",
        "costume_lock": COSTUME_LOCK,
        "props": [],
        "image_prompt": "",
        "video_prompt": video_prompt,
        "negative_prompt": "",
        "continuity_from": "" if sid == "S01" else f"S{int(sid[1:]) - 1:02d}",
        "is_key_moment": key,
        "continuity_mode": continuity,
        "extra": extra,
    }


# ★★ 16 个镜头（4 秒/镜 = 64 秒 + 首尾留白 = 72 秒）
SHOTS: list[dict] = [
    shot("S01", 4, "全景", "平视", "推",
         "雪宝坐在图书馆长阅览桌前，面前摊开一本厚书和一本笔记本，手握一支黑色签字笔，"
         "摆出一副要认真学习的架势，但眼神已经有点飘。",
         "camera slowly pushes in from a wide establishing view, she fidgets with the pen and "
         "glances sideways at a bookshelf",
         continuity="cut"),
    shot("S02", 4, "中景", "平视", "固定",
         "雪宝低头假装看书，笔尖落在纸上，但眼睛往上翻，盯着书架的方向发呆。",
         "static medium shot, she rolls her eyes upward while her pen rests motionless on the page",
         continuity="chain"),
    shot("S03", 4, "近景", "平视", "推",
         "雪宝用笔尖戳着笔记本的边角，无意识地在页边画圈圈，明显心不在焉。",
         "camera pushes in slowly, she absently draws small circles in the margin of her notebook",
         continuity="chain"),
    shot("S04", 4, "近景", "平视", "固定",
         "雪宝抓耳挠腮：一手托着下巴，另一只手在头发里挠，丸子头被弄得更乱。",
         "she scratches the side of her head with one hand while propping her chin with the other, "
         "her messy bun shifting slightly",
         continuity="chain"),
    shot("S05", 4, "特写", "平视", "固定",
         "特写雪宝的手：指尖把一支笔转来转去，笔在指间打转。",
         "tight insert on her hands, she rolls the pen back and forth between her fingers",
         continuity="chain"),
    shot("S06", 4, "近景", "平视", "固定",
         "雪宝百无聊赖地用手指弹弄桌上的回形针，一枚一枚弹开又拢回来。",
         "she fidgets with a paperclip, flicking it away and gathering it back with one fingertip",
         continuity="chain"),
    shot("S07", 4, "中景", "平视", "固定",
         "雪宝整个人瘫在椅背上，脑袋往后仰，双手抱在脑后，彻底放弃学习的姿势。",
         "she leans back in the leather chair, lolls her head back and puts both hands behind her head",
         continuity="chain"),
    shot("S08", 4, "近景", "平视", "横移",
         "雪宝坐直身体，两眼放光地盯着书架的方向，像发现了什么有趣的东西。",
         "camera pans slowly to the right, her eyes widen and light up as she spots something "
         "on the shelf",
         continuity="chain"),
    shot("S09", 4, "近景", "平视", "固定",
         "雪宝伸长手臂，越过桌面去够书架上的一本漫画，动作夸张、够得很吃力。",
         "she stretches her arm across the desk trying to reach a comic book on the shelf, "
         "straining with exaggerated effort",
         continuity="chain"),
    shot("S10", 4, "近景", "平视", "固定",
         "雪宝把那本漫画偷偷抽出来，迅速塞进自己的笔记本下面，动作麻利、心虚。",
         "she quickly slides the comic under her notebook, glancing sideways guiltily",
         continuity="chain", key=True),
    shot("S11", 4, "特写", "俯视", "固定",
         "俯拍特写：笔记本下面露出漫画的一角，雪宝的手指按在漫画封面上把它压得更深。",
         "top-down insert on the notebook corner with the comic peeking out, her finger presses "
         "the comic flatter against the page",
         continuity="chain"),
    shot("S12", 4, "近景", "平视", "固定",
         "雪宝装作在看书，眼睛却往左下方偷瞄（瞄漫画），表情做作、心虚又好笑。",
         "she pretends to read while her eyes dart down to the left, an exaggerated guilty half-smile",
         continuity="chain"),
    shot("S13", 4, "中景", "平视", "固定",
         "远处一位管理员的身影从书架后面走过来，雪宝余光瞥见，立刻坐直。",
         "in the deep background a librarian walks out from between the shelves, and she "
         "immediately straightens up in her seat",
         continuity="chain", key=True),
    shot("S14", 4, "近景", "平视", "固定",
         "雪宝飞速把漫画塞进书里，一本正经地抓起笔，眼睛死死盯着书本不敢动。",
         "she quickly slides the comic into the book, grabs her pen and stares rigidly at the "
         "open page without moving",
         continuity="chain"),
    shot("S15", 4, "近景", "平视", "推",
         "管理员走近，雪宝用手指悄悄把漫画往书本深处又推了推，头埋得更低。",
         "camera pushes in slowly, she pushes the comic deeper into the book with one finger "
         "and lowers her head further",
         continuity="chain"),
    shot("S16", 4, "中景", "平视", "拉",
         "管理员走开了。雪宝长长地呼出一口气，肩膀塌下来，又偷偷把漫画抽出一角。",
         "camera pulls back slowly, she exhales with relief, her shoulders drop, and she "
         "slides the comic back out a little",
         continuity="chain"),
]


def build_storyboard() -> dict:
    """组装完整分镜。"""
    return {
        "project": "xuebao_library",
        "title": "雪宝在图书馆学习（抓耳挠腮、玩东玩西，就是不好好学习）",
        "logline": "雪宝在图书馆假装学习，实则抓耳挠腮、玩笔玩回形针，最后偷看漫画被管理员发现又乖乖收敛。",
        "aspect": "vertical",
        "duration_seconds": sum(s["duration_seconds"] for s in SHOTS),
        "shots": SHOTS,
        "character": {
            "name": "雪宝",
            "identity": IDENTITY,
            "costume_lock": COSTUME_LOCK,
            "hairstyle": "black hair in a high messy bun",
        },
        "setting": LIBRARY,
        "texture_lock": TEXTURE,
        "style": "warm_daily",
    }


def build_script() -> dict:
    """组装剧本（供 AI 提炼与界面展示）。"""
    return {
        "title": "雪宝在图书馆学习",
        "genre": "生活轻喜剧",
        "tone": "轻松、生活化、有点可爱的偷懒",
        "logline": "雪宝在图书馆假装学习，实则抓耳挠腮、玩笔玩回形针，最后偷看漫画被管理员发现又乖乖收敛。",
        "characters": [
            {"name": "雪宝", "desc": IDENTITY + ", " + COSTUME_LOCK,
             "voice": "young female, light and slightly husky"},
            {"name": "管理员", "desc": "a quiet middle-aged librarian in a dark cardigan",
             "voice": "low, calm, middle-aged female"},
        ],
        "scenes": [
            {"id": "library", "name": "图书馆阅览室",
             "desc": LIBRARY},
        ],
        "beats": [
            {"id": "B1", "scene": "library", "summary": "摆出学习架势却立刻走神",
             "shots": ["S01", "S02", "S03"]},
            {"id": "B2", "scene": "library", "summary": "抓耳挠腮、玩笔玩回形针",
             "shots": ["S04", "S05", "S06", "S07"]},
            {"id": "B3", "scene": "library", "summary": "发现漫画，偷拿被抓包",
             "shots": ["S08", "S09", "S10", "S11", "S12"]},
            {"id": "B4", "scene": "library", "summary": "管理员走过，乖乖收敛又复发",
             "shots": ["S13", "S14", "S15", "S16"]},
        ],
    }


def main() -> int:
    root = Path.home() / ".manju" / "projects" / "xuebao_library"
    for sub in ("script", "storyboard", "keyframes", "clips", "output"):
        (root / sub).mkdir(parents=True, exist_ok=True)
    (root / "script" / "script.json").write_text(
        json.dumps(build_script(), ensure_ascii=False, indent=2), encoding="utf-8")
    (root / "storyboard" / "storyboard.json").write_text(
        json.dumps(build_storyboard(), ensure_ascii=False, indent=2), encoding="utf-8")
    sb = build_storyboard()
    print(f"  ✅ 项目已建：{root}")
    print(f"     {len(SHOTS)} 镜 · {sb['duration_seconds']} 秒 · {sb['aspect']}")
    print(f"     镜头: {' '.join(s['id'] for s in SHOTS)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
