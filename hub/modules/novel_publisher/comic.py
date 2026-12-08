"""小说发布工具 · 摘要漫画分镜方案。

★ 用户原话：「摘要图片（比如全篇小说的关键信息，生成若干个漫画形式的图片进行解答）」

设计：
  1. **先把全书压缩成 N 张漫画分镜**（LLM，秒级）——
     每张包含：画面提示词（英文，给扩散模型吃）+ 中文台词 + 要点说明。
  2. 用户**先看方案**再决定跑不跑生图（省 5-12 分钟/张的时间）。
  → 所以「出方案」和「出图」是**两个独立步骤**。

★ 分镜的取景原则：
  - 竖版单格漫画（不是多格拼贴）—— 摘要图要能在小红书/知乎里独立成立。
  - 每张承载**一个**关键信息，不要一张图塞三个点。
  - 台词是中文口语（读者看的是中文），画面提示词是英文（模型吃英文）。
"""
from __future__ import annotations

import json
import re
from typing import Any

from hub import ai_service

#: 画面风格后缀（所有分镜共用，保证一套图看起来是同一部作品的）
STYLE_SUFFIX = (
    "vertical manga panel, single panel composition, clean line art with "
    "soft cel shading, expressive faces, cinematic lighting, "
    "consistent character design, no text, no watermark, no speech bubble"
)

#: 默认分镜数
DEFAULT_PANELS = 6
MIN_PANELS = 3
MAX_PANELS = 10


def _clean(s: Any, limit: int = 400) -> str:
    s = re.sub(r"\s+", " ", str(s or "")).strip()
    return s[:limit]


SYSTEM_PROMPT = (
    "你是漫画编剧。你的任务：把一部小说的关键信息压成一系列**竖版单格漫画分镜**，"
    "用漫画讲清这本书讲了什么。\n"
    "规则：\n"
    "1. 每张图只承载**一个**关键信息点，不要一张图塞多件事。\n"
    "2. `image_prompt` 用**英文**写画面（供扩散模型使用），"
    "包含：主体 + 动作 + 环境 + 镜头 + 光线。\n"
    "3. `caption` 是**中文**台词（读者看的），短句，一到两行。\n"
    "4. `point` 是这张图要传达的**关键信息**（中文，一句话）。\n"
    "5. 顺序要有叙事性：从开篇钩子 → 冲突/转折 → 情绪落点 → 悬念或余味。\n"
    "6. 不要出现具体人名以外的真实地名、真实品牌；不要出现任何真实公众人物。\n"
    "7. 输出**严格 JSON**，不要任何多余文字。"
)


def build_prompt(book: dict[str, Any], chapters: list[dict[str, Any]],
                 panel_count: int) -> str:
    """组装给 LLM 的用户消息。"""
    title = _clean(book.get("title"), 80)
    genre = _clean(book.get("genre"), 40)
    logline = _clean(book.get("logline"), 300)
    theme = _clean(book.get("theme"), 200)
    protagonist = _clean(book.get("protagonist"), 300)

    lines = [
        f"书名：{title}",
        f"类型：{genre or '未标注'}",
        f"一句话梗概：{logline or '（无）'}",
        f"主题：{theme or '（无）'}",
        f"主人公：{protagonist or '（无）'}",
        "",
        f"章节数：{len(chapters)}",
        "各章梗概：",
    ]
    for ch in chapters[:40]:
        idx = ch.get("chapter_index")
        ctitle = _clean(ch.get("title"), 40) or f"第{idx}章"
        summ = _clean(ch.get("summary"), 220)
        if not summ:
            content = _clean(ch.get("content"), 220)
            summ = content or "（本章正文无摘要）"
        lines.append(f"- 第{idx}章 {ctitle}：{summ}")

    lines += [
        "",
        f"请输出 {panel_count} 个分镜，严格按下面 JSON 格式：",
        '{"panels": ['
        '{"index": 1, "image_prompt": "英文画面提示词", '
        '"caption": "中文台词", "point": "中文关键信息"}, ...]}',
    ]
    return "\n".join(lines)


def _parse_panels(raw: str) -> list[dict[str, Any]]:
    """从 LLM 回复里抠出 panels 数组（容忍 ```json 包裹和前后废话）。"""
    text = str(raw or "").strip()
    # 去掉 markdown 代码围栏
    text = re.sub(r"^```(?:json)?\s*", "", text)
    text = re.sub(r"\s*```$", "", text).strip()

    data: Any = None
    try:
        data = json.loads(text)
    except (TypeError, ValueError):
        m = re.search(r"\{.*\}", text, re.S)
        if m:
            try:
                data = json.loads(m.group(0))
            except (TypeError, ValueError):
                data = None
    if data is None:
        return []
    panels = data.get("panels") if isinstance(data, dict) else data
    if not isinstance(panels, list):
        return []

    out: list[dict[str, Any]] = []
    for i, p in enumerate(panels[:MAX_PANELS], 1):
        if not isinstance(p, dict):
            continue
        img = _clean(p.get("image_prompt") or p.get("prompt"), 600)
        cap = _clean(p.get("caption") or p.get("text"), 160)
        point = _clean(p.get("point") or p.get("key_point"), 200)
        if not img and not cap:
            continue
        out.append({
            "index": int(p.get("index") or i),
            "image_prompt": img,
            "caption": cap,
            "point": point,
        })
    return out


def normalize_prompt(img: str) -> str:
    """给画面提示词补上统一的漫画风格尾巴（去重）。"""
    img = _clean(img, 600)
    if not img:
        return STYLE_SUFFIX
    low = img.lower()
    if "manga panel" in low or "comic panel" in low:
        return img
    return f"{img}, {STYLE_SUFFIX}"


async def generate_plan(*, book: dict[str, Any],
                        chapters: list[dict[str, Any]],
                        panel_count: int = DEFAULT_PANELS) -> dict[str, Any]:
    """★ 生成漫画分镜方案（LLM，秒级）。

    返回 ``{"panels": [...], "raw": str}``。
    """
    panel_count = max(MIN_PANELS, min(int(panel_count or DEFAULT_PANELS),
                                      MAX_PANELS))
    prompt = build_prompt(book, chapters, panel_count)
    res = await ai_service.chat(
        [{"role": "system", "content": SYSTEM_PROMPT},
         {"role": "user", "content": prompt}],
        temperature=0.75,
        max_tokens=3000,
        timeout=120,
    )
    raw = ""
    if isinstance(res, dict):
        raw = str(res.get("text") or "")
    else:
        raw = str(getattr(res, "text", "") or "")

    panels = _parse_panels(raw)
    if not panels:
        raise RuntimeError(
            "模型没有返回可解析的分镜方案。原始返回：\n" + raw[:600])
    for p in panels:
        p["image_prompt"] = normalize_prompt(p.get("image_prompt", ""))
        p["index"] = int(p.get("index") or len(p) + 1)
    return {"panels": panels, "raw": raw, "panel_count": len(panels)}


def digest(book: dict[str, Any], chapters: list[dict[str, Any]]) -> str:
    """正文指纹（防脏读：书改了方案该失效）。"""
    import hashlib
    h = hashlib.sha256()
    h.update(_clean(book.get("title"), 80).encode())
    h.update(_clean(book.get("logline"), 200).encode())
    for ch in chapters[:60]:
        h.update(str(ch.get("chapter_index") or "").encode())
        h.update(_clean(ch.get("summary"), 200).encode())
    return h.hexdigest()[:16]
