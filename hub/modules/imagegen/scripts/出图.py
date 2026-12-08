#!/usr/bin/env python3
"""雪宝 · 一键出图（最佳 LoRA + 预设场景）

用法：
  python3 出图.py --scene studio --out output/我的图.png
  python3 出图.py --scene beach --size 1024x1024 --out output/我的图.png
  python3 出图.py --scene custom --prompt "你自己写的提示词" --out output/我的图.png
  python3 出图.py --scene studio --4k --out output/我的图4k.png

场景列表：studio / smile / beach / lake / city / forest / night / home / full / custom
"""
from __future__ import annotations

import argparse
import os
import subprocess
import sys

BASE = os.path.dirname(os.path.abspath(__file__))
LORA = "xuebao_best.safetensors"

HAIR_LONG = (
    # ⭐ 发型：普通直发（2026-11-24 用户要求去掉波浪卷）
    "Her hair is long and dark brown-black, straight and smooth, parted to one side, "
    "falling past her shoulders in a simple natural way, a few soft wispy strands at the forehead "
    "and beside her cheeks, the ends slightly tapered and resting straight down. "
)

# 备用：大波浪（保留但不作为默认）
HAIR_WAVES = (
    "Her hair is long and dark brown-black, parted to one side, not thick but fine, "
    "falling past her shoulders in one or two large loose waves, "
    "the waves beginning from the mid-length and growing wider toward the ends, "
    "the roots lying flat and straight against her head, "
    "the ends curling outward in a broad soft arc. "
)

# ⭐ 备用发型：实测扎发后脸型更自然、嘴唇更薄（下唇 0.060 vs 披发 0.071）
HAIR_BUN = (
    "Her dark brown-black hair is gathered up into a high messy bun on top of her head, "
    "the rest of her hair loose and soft around her face, "
    "a few wispy strands escaping at the temples and the nape of her neck, "
    "her ears fully visible, a plain beige scrunchie holding the bun. "
)
HAIR_LOW = (
    "Her dark brown-black hair is swept back off her face and tied into a low ponytail "
    "at the nape of her neck, a few soft wispy strands left loose around her temples and cheeks, "
    "her ears fully visible, the ponytail hanging down her back with soft loose waves at the ends. "
)
HAIR_TWINT = (
    "Her dark brown-black hair is parted down the middle and tied into two low pigtails, "
    "one on each side of her head, the pigtails hanging down past her shoulders "
    "with soft loose waves and wispy flyaway strands at the ends, "
    "her ears fully visible, two plain black hair ties. "
)

IDENTITY = (
    "Studio portrait photograph of the SAME woman as in the reference photo. "
    "Keep her face exactly as it appears in the reference photo - same features, same nose, "
    "same age, same slim youthful build. Do not change her face, do not make her older, "
    "do not make her fuller. "
    + HAIR_LONG
)

# ⭐ 脸型：实测有效（下巴圆、颊部饱满、嘴稍宽）
FACE_SHAPE = (
    "Her jaw is soft with no sharp angle, "
    "her chin broad and rounded rather than pointed, "
    "her cheeks full so that the lower part of her face is as wide as the upper part, "
    "her mouth notably wide, wider than her nose, her lips relaxed and gently closed, her nose broad with wide nostrils, "
    "her upper lip thin and her lower lip full, the features of her face generous rather than small. "
    "Her face is broad and square rather than long, the space between her eyes and her nose short, "
    "and the distance from her nose to her chin long. "
    # ⛔ 绝不写嘴角/嘴唇形状描述：实测任何 "corners ... level" / "upper lip thin" 描述
    #    都会让 FLUX 把嘴角画得更上扬（mouth_corner_y 从 -0.363 退化到 -0.232）。
    #    嘴角形态只能靠 LoRA 带走，提示词一写就坏。
)

NEUTRAL = "Her expression is calm and neutral, her lips gently closed, no smile. "
SMILE = (
    "She smiles with her teeth showing, a soft closed-lip smile that lifts her cheeks "
    "slightly while her eyes stay narrow and relaxed, the upper lids still low over her eyes. "
)
STUDIO = (
    "A medium shot, she is centred and her head occupies only a small part of the frame, generous empty space above her head and around her shoulders, the camera at a normal distance. "
    "Plain light grey seamless studio background, soft even studio lighting, "
    "85mm portrait lens, natural skin texture with fine pores, sharp focus on the eyes, "
    "wearing a plain white crew-neck top. "
)

SCENES = {
    # ⭐ 默认：双马尾（实测下唇 0.0595，比披发 0.0709 更贴真人 [0.036,0.067]）
    "studio":  (IDENTITY.replace(HAIR_LONG, HAIR_TWINT) + FACE_SHAPE + NEUTRAL + STUDIO, "1024x1024"),
    "smile":   (IDENTITY.replace(HAIR_LONG, HAIR_TWINT) + FACE_SHAPE + SMILE + STUDIO, "1024x1024"),
    "beach":   (IDENTITY + FACE_SHAPE + NEUTRAL
                + "Medium shot, she stands on a seaside balcony in bright daylight, "
                  "wearing a deep navy spaghetti-strap top, looking at the camera, blue sea behind her. "
                  "35mm lens, natural skin texture, sharp focus on the eyes.", "832x1216"),
    "lake":    (IDENTITY + FACE_SHAPE + SMILE
                + "Medium-full shot, she leans on a metal railing by a calm lake holding an iced drink, "
                  "wearing a grey open cardigan over a white square-neck dress that reaches to her ankles, "
                  "bright natural daylight, green trees behind. 35mm lens, natural skin texture.", "832x1216"),
    "city":    (IDENTITY + FACE_SHAPE + NEUTRAL
                + "Full body street style photo, she walks toward the camera wearing a camel "
                  "double-breasted long trench coat over dark clothing, a city lawn behind, "
                  "warm backlight, 85mm lens at f/2.8, cinematic warm grade.", "832x1216"),
    "forest":  (IDENTITY + FACE_SHAPE + SMILE
                + "Full body photo, she stands in a sunlit woodland clearing wearing a white sheer "
                  "dress that reaches to her ankles, dappled light through the trees, "
                  "35mm lens, natural skin texture.", "832x1216"),
    "night":   (IDENTITY + FACE_SHAPE + SMILE
                + "Night outdoor photo, she wears a black technical shell jacket and a white fleece-lined "
                  "trapper hat with ear flaps, warm streetlight and neon signage blurred behind, "
                  "50mm lens at f/1.8, high-ISO grain.", "1024x1024"),
    "home":    (IDENTITY + FACE_SHAPE + NEUTRAL
                + "Casual selfie-style photo, she wears a plain grey t-shirt, hair loosely pulled back, "
                  "soft warm indoor lighting, a simple room background slightly blurred, "
                  "35mm lens, phone camera look.", "1024x1024"),
    "full":    (IDENTITY + FACE_SHAPE + NEUTRAL
                + "Full body photograph, she stands straight facing the camera, arms relaxed at her sides, "
                  "about eight heads tall from the top of her head to the floor, her legs are noticeably long, "
                  "her torso is short, narrow shoulders, a slim defined waist, slim even hips, "
                  "an elegant symmetrical silhouette, wearing a plain white crew-neck t-shirt tucked into "
                  "a light grey pleated midi skirt with simple grey flat shoes, "
                  "plain light grey seamless backdrop, soft even lighting, 35mm lens.", "832x1216"),
    # ⭐ 新增：与真人原照 N02 同款（灰蓝上衣 + 绿植窗边），相似度最高的一版
    "window":  (IDENTITY + FACE_SHAPE + SMILE
                + "Medium close-up portrait, she wears a dark charcoal grey top with visible buttons, "
                  "sitting by a large window with lush green trees and grass outside, "
                  "warm natural daylight from the side, long straight black hair falling over her shoulders, "
                  "natural skin texture, 50mm lens.", "1024x1024"),
    # ⭐ 备用发型：实测扎发后脸型更自然、嘴唇更薄（下唇 0.060 vs 披发 0.071）
    "bun":     (IDENTITY.replace(HAIR_LONG, HAIR_BUN) + FACE_SHAPE + NEUTRAL + STUDIO,
                "1024x1024"),
    "twintails": (IDENTITY.replace(HAIR_LONG, HAIR_TWINT) + FACE_SHAPE + NEUTRAL + STUDIO,
                  "1024x1024"),
    "ponytail":  (IDENTITY.replace(HAIR_LONG, HAIR_LOW) + FACE_SHAPE + NEUTRAL + STUDIO,
                  "1024x1024"),
    # ⭐ 直发披肩（用户 2026-11-24 要求：不要波浪卷）
    "straight":  (IDENTITY + FACE_SHAPE + NEUTRAL
                  + "Casual medium shot, she wears a plain dark grey round-neck t-shirt, "
                    "her straight dark hair hanging naturally down past her shoulders, "
                    "plain light grey wall behind her, soft natural window light from the side, "
                    "35mm lens, natural skin texture with fine pores.", "1024x1024"),
}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--scene", default="studio", choices=list(SCENES.keys()) + ["custom"])
    ap.add_argument("--prompt", default=None, help="scene=custom 时用")
    ap.add_argument("--size", default=None)
    ap.add_argument("--steps", type=int, default=25)
    ap.add_argument("--guidance", type=float, default=3.5)
    ap.add_argument("--lora-strength", type=float, default=1.0)
    ap.add_argument("--seed", type=int, default=0)
    ap.add_argument("--4k", action="store_true", dest="fourk", help="额外做 4K 超分")
    ap.add_argument("--out", required=True)
    args = ap.parse_args()

    if args.scene == "custom":
        if not args.prompt:
            print("scene=custom 必须给 --prompt")
            return 1
        prompt = IDENTITY + args.prompt
        size = args.size or "1024x1024"
    else:
        prompt, size = SCENES[args.scene]
        size = args.size or size

    cmd = [
        sys.executable, os.path.join(BASE, "gen.py"),
        "--prompt", prompt,
        "--lora", LORA,
        "--lora-strength", str(args.lora_strength),
        "--size", size,
        "--steps", str(args.steps),
        "--guidance", str(args.guidance),
        "--out", args.out,
    ]
    if args.seed:
        cmd += ["--seed", str(args.seed)]
    print("[出图]", args.scene, size)
    r = subprocess.run(cmd)
    if r.returncode != 0:
        return r.returncode

    if args.fourk:
        up = os.path.join(BASE, "upscale_face.py")
        out4k = args.out.replace(".png", "_4k.png")
        r2 = subprocess.run([sys.executable, up, "--in", args.out, "--out", out4k,
                             "--model", "RealESRGAN_x2.pth", "--target", "4096"])
        if r2.returncode == 0:
            print("[出图] 4K 成品 ->", out4k)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
