#!/usr/bin/env python3
"""贾虎 AI 工作台 · 应用启动图（横幅）生成器。

图标已经有了，但用户要的是「各个软件的启动图片」——
所以再生成一套 16:9 的横幅图，用在工作台卡片的大图区 / 全屏舞台的背景。

用法：
    python3 tools/gen_banners.py              # 全部
    python3 tools/gen_banners.py trader       # 指定
"""
from __future__ import annotations

import json
import sys
import time
import urllib.error
import urllib.request
import uuid
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from tools.gen_icons import (  # noqa: E402
    COMFY, ICONS, MODELS, build_workflow, get_json, post_json, wait_for,
)

ROOT = Path(__file__).resolve().parent.parent
BANNER_DIR = ROOT / "assets" / "banners"

# 横幅文案（中文）+ 英文提示词
BANNERS: dict[str, dict] = {
    "trader": {
        "title": "虎量化",
        "sub": "AI 选股 · 行情分析 · 策略回测",
        "prompt": (
            "wide banner hero image for a stock trading AI app, dark navy blue "
            "abstract background with glowing green candlestick chart lines and "
            "subtle data grid, cinematic depth, premium fintech aesthetic, "
            "clean empty center area for text overlay, no text, no letters"
        ),
    },
    "meeting": {
        "title": "会议纪要",
        "sub": "录音 · 转写 · 待办 · 洞察",
        "prompt": (
            "wide banner hero image for a meeting recorder app, dark charcoal "
            "background with soft teal glowing audio waveform bars and subtle "
            "circular recording indicator, cinematic, clean empty center area "
            "for text overlay, no text, no letters"
        ),
    },
    "news": {
        "title": "新闻日报",
        "sub": "每日热榜 · 报纸版式",
        "prompt": (
            "wide banner hero image for a daily news report app, cream white "
            "paper texture background with subtle deep red accent lines and "
            "faint newspaper column layout, editorial elegant, clean empty "
            "center area, no text, no letters"
        ),
    },
    "fortune": {
        "title": "玄枢运势",
        "sub": "日 · 周 · 月 · 年 四周期",
        "prompt": (
            "wide banner hero image for a celestial fortune app, deep purple "
            "navy background with golden constellation lines and a faint "
            "astrolabe ring, mystical elegant, cinematic, clean empty center "
            "area for text overlay, no text, no letters"
        ),
    },
    "handwriting": {
        "title": "手写字迹",
        "sub": "把印刷体变成你的笔迹",
        "prompt": (
            "wide banner hero image for a handwriting app, warm cream paper "
            "background with faint blue ink handwriting strokes and subtle "
            "grid lines, refined stationery, clean empty center area for text "
            "overlay, no text, no letters"
        ),
    },
    "console": {
        "title": "AI 生成控制台",
        "sub": "出图 · 出视频 · 修图 · 剪辑",
        "prompt": (
            "wide banner hero image for an AI creation console, dark background "
            "with vibrant prismatic gradient light streaks in cyan magenta and "
            "violet, abstract geometric forms, cinematic, clean empty center "
            "area for text overlay, no text, no letters"
        ),
    },
    "comfyui": {
        "title": "ComfyUI 引擎",
        "sub": "本机图像与视频生成底座",
        "prompt": (
            "wide banner hero image for a node based AI engine, near black "
            "background with electric blue glowing network nodes and "
            "connecting lines, technological depth, cinematic, clean empty "
            "center area for text overlay, no text, no letters"
        ),
    },
    "xuebao": {
        "title": "雪宝出图",
        "sub": "真人照片级虚拟人物",
        "prompt": (
            "wide banner hero image for a character portrait app, deep navy "
            "background with pale ice blue snowflake particles and soft "
            "silhouette lighting, cold elegant, cinematic, clean empty center "
            "area for text overlay, no text, no letters"
        ),
    },
    "manju": {
        "title": "AI 漫剧",
        "sub": "剧本 · 分镜 · 关键帧 · 成片",
        "prompt": (
            "wide banner hero image for a film production pipeline, dark "
            "charcoal background with warm orange cinematic light beams and "
            "floating film strip frames, dramatic, pure abstract imagery, "
            "completely empty background, no writing, no typography, no words, "
            "no letters, no signage, blank canvas"
        ),
    },
    "lmstudio": {
        "title": "本地模型",
        "sub": "离线可用的对话引擎",
        "prompt": (
            "wide banner hero image for a local AI model engine, dark "
            "background with violet and cyan glowing neural network brain "
            "silhouette made of circuit traces, technological, clean empty "
            "center area for text overlay, no text, no letters"
        ),
    },
    "plant": {
        "title": "植物养护",
        "sub": "八模块档案与养护管理",
        "prompt": (
            "wide banner hero image for a plant care app, warm light beige "
            "background with soft sage green monstera leaves and gentle "
            "morning light shadows, fresh calm botanical, clean empty center "
            "area for text overlay, no text, no letters"
        ),
    },
    "games": {
        "title": "老游戏工程",
        "sub": "CrossOver 装机与调试",
        "prompt": (
            "wide banner hero image for a retro gaming project, dark navy "
            "background with neon magenta and cyan pixel art game elements and "
            "a faint arcade grid, nostalgic, clean empty center area for text "
            "overlay, no text, no letters"
        ),
    },
    "sku": {
        "title": "SKU 调研",
        "sub": "行业调研与图表生成",
        "prompt": (
            "wide banner hero image for a market research tool, light neutral "
            "background with deep blue and copper orange elegant data "
            "visualization lines and bar chart forms, business professional, "
            "clean empty center area for text overlay, no text, no letters"
        ),
    },
}


def overlay_text(src: Path, dest: Path, title: str, sub: str) -> bool:
    """给横幅叠上中文标题。

    做法：左侧压一块深色渐变面板（把模型自己写的英文遮掉），
    再在面板上排中文标题 + 副标题 + 绿色竖条。
    """
    try:
        from PIL import Image, ImageDraw, ImageFont, ImageFilter
    except ImportError:
        return False

    try:
        im = Image.open(src).convert("RGB")
    except OSError:
        return False

    w, h = im.size

    # 左侧 62% 压**不透明**深色面板，彻底盖住模型自己写的字
    panel_w = int(w * 0.62)
    grad = Image.new("L", (panel_w, 1))
    for x in range(panel_w):
        t = x / max(1, panel_w - 1)
        # 前 78% 完全不透明，末 22% 渐隐成透明
        if t < 0.78:
            grad.putpixel((x, 0), 255)
        else:
            grad.putpixel((x, 0), int(255 * (1 - (t - 0.78) / 0.22)))
    grad = grad.resize((panel_w, h))

    dark = Image.new("RGB", (panel_w, h), (8, 12, 18))
    im.paste(dark, (0, 0), grad)

    # 右侧也压一层纵向渐变，保证底部暗、边缘不抢
    vgrad = Image.new("L", (1, h))
    for y in range(h):
        t = y / max(1, h - 1)
        vgrad.putpixel((0, y), int(40 + 120 * (t ** 1.4)))
    vgrad = vgrad.resize((w, h))
    im = Image.composite(Image.new("RGB", (w, h), (8, 12, 18)), im, vgrad)

    # 找一个能显示中文的字体
    font_path = None
    for c in [
        "/System/Library/Fonts/PingFang.ttc",
        "/System/Library/Fonts/Hiragino Sans GB.ttc",
        "/System/Library/Fonts/STHeiti Light.ttc",
        "/System/Library/Fonts/STHeiti Medium.ttc",
    ]:
        if Path(c).exists():
            font_path = c
            break
    if not font_path:
        return False

    try:
        f_title = ImageFont.truetype(font_path, int(h * 0.135))
        f_sub = ImageFont.truetype(font_path, int(h * 0.055))
    except OSError:
        return False

    d = ImageDraw.Draw(im, "RGBA")
    bar_x = int(w * 0.062)
    bar_y = int(h * 0.30)
    bar_h = int(h * 0.40)
    bar_w = max(4, int(w * 0.0042))
    d.rounded_rectangle([bar_x, bar_y, bar_x + bar_w, bar_y + bar_h],
                        radius=bar_w // 2, fill=(7, 193, 96, 255))

    tx = bar_x + bar_w + int(w * 0.022)
    # 标题带一点阴影，保证在浅色背景上也看得清
    d.text((tx + 2, int(h * 0.395) + 2), title, font=f_title, fill=(0, 0, 0, 120))
    d.text((tx, int(h * 0.395)), title, font=f_title, fill=(255, 255, 255, 250))
    d.text((tx + 1, int(h * 0.615) + 1), sub, font=f_sub, fill=(0, 0, 0, 110))
    d.text((tx, int(h * 0.615)), sub, font=f_sub, fill=(178, 196, 214, 235))

    im.save(dest, "PNG", optimize=True)
    return True


def main() -> int:
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    reoverlay_only = "--reoverlay" in sys.argv
    BANNER_DIR.mkdir(parents=True, exist_ok=True)

    targets = {k: v for k, v in BANNERS.items() if not args or k in args}
    if not targets:
        print("没有匹配的目标")
        return 1

    # 只重排文字：复用已有的 _raw.png，不重新出图
    if reoverlay_only:
        done = 0
        for key, spec in targets.items():
            raw = BANNER_DIR / f"{key}_raw.png"
            if not raw.exists():
                print(f"   ⚠️  {key}: 没有 _raw.png，跳过")
                continue
            out = BANNER_DIR / f"{key}.png"
            if overlay_text(raw, out, spec["title"], spec["sub"]):
                print(f"   ✅ {key}.png 重排完成")
                done += 1
        print(f"\n共 {done} 张")
        return 0

    try:
        get_json(f"{COMFY}/system_stats")
    except Exception as e:
        print(f"❌ ComfyUI 连不上：{e}")
        return 1

    client_id = str(uuid.uuid4())
    print(f"横幅 {len(targets)} 张 · 1600×900\n")

    for i, (key, spec) in enumerate(targets.items()):
        print(f"[{i+1}/{len(targets)}] {key} ({spec['title']}) …", flush=True)
        prefix = f"aihub_banner/{key}"
        seed = 77001 + i * 211
        try:
            r = post_json(f"{COMFY}/prompt",
                          {"prompt": build_workflow(spec["prompt"], seed, prefix,
                                                    width=1600, height=900,
                                                    steps=8, fast=True),
                           "client_id": client_id})
        except urllib.error.HTTPError as e:
            print(f"   ❌ 提交失败：{e.read().decode('utf-8','replace')[:200]}")
            continue

        pid = r.get("prompt_id")
        if not pid:
            print(f"   ❌ {r}")
            continue

        t0 = time.time()
        img = wait_for(pid, timeout=600)
        if not img:
            print("   ❌ 超时")
            continue

        url = (f"{COMFY}/view?filename={img['filename']}"
               f"&subfolder={img.get('subfolder','')}&type=output")
        with urllib.request.urlopen(url, timeout=60) as resp:
            data = resp.read()

        raw = BANNER_DIR / f"{key}_raw.png"
        raw.write_bytes(data)

        out = BANNER_DIR / f"{key}.png"
        if overlay_text(raw, out, spec["title"], spec["sub"]):
            print(f"   ✅ {out.name} ({int(time.time()-t0)}s)", flush=True)
        else:
            out.write_bytes(data)
            print(f"   ✅ {out.name}（无字体，跳过叠字）", flush=True)

    return 0


if __name__ == "__main__":
    sys.exit(main())
