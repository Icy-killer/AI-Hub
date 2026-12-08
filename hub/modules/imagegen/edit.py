"""贾虎 AI 工作台 · 本地生图 · 修图的图像预处理与模式配方。

用户要的不只是「涂一涂重画」，而是**八种活儿**：

| 模式 | sub_mode | 说明 |
|---|---|---|
| 局部重绘 | ``inpaint`` | 涂抹区域按提示词重画（原有能力） |
| 扩图     | ``outpaint`` | 把画面往某个方向扩出画布，新区域由模型补全 |
| 消除     | ``remove``  | 把涂抹的物体拿掉，用周围背景补上 |
| 替换     | ``replace`` | 把涂抹的东西换成提示词里的东西 |
| **换背景** | ``bgreplace`` | 保留主体，换掉整张图的背景（人像/商品） |
| **改细节** | ``detail``  | 只改脸/手/文字这类小局部（推荐高重绘强度） |
| **扩放**   | ``upscale`` | 涂抹区域放大清晰（配合超分模型） |
| **加色**   | ``recolor`` | 只改局部颜色（衣服、墙面、汽车） |

**扩图不引入新的 ComfyUI 节点**：先用 Pillow 把画布放大、边缘用「边缘像素拉伸」
铺底，同时生成一张「新增区域全白、原图区域全黑」的蒙版，然后喂给已经跑通的
inpaint 工作流。这样既不动已经验证过的链路，也能得到干净的扩展结果。
"""
from __future__ import annotations

import time
from pathlib import Path
from typing import Any

from PIL import Image, ImageFilter, ImageOps

# 各模式的提示词配方（中文输入也能出一条像样的英文提示词）
PRESET_PROMPTS: dict[str, str] = {
    "inpaint": "",
    "outpaint": (
        "Continue the scene naturally into the newly extended area, "
        "matching the existing lighting, perspective, colour grading and level of detail, "
        "seamless continuation, photographic, high detail"
    ),
    "remove": (
        "Clean empty background where the object was removed, "
        "seamless continuation of the surrounding surface and lighting, "
        "no subject, no object, nothing added, photographic, high detail"
    ),
    "replace": (
        "Replace the masked area with the described subject, "
        "matching the existing lighting, perspective and colour grading, "
        "seamless blend into the surroundings, photographic, high detail"
    ),
    "bgreplace": (
        "Keep the subject in the foreground completely unchanged - same face, same pose, "
        "same expression, same clothing, same hair. Replace only the background behind "
        "the subject with a clean new environment described in the prompt. "
        "Professional photography, natural light on the subject, matching shadows, "
        "shallow depth of field, high detail"
    ),
    "detail": (
        "Refine only the masked detail area with extreme sharpness and fidelity. "
        "Preserve identity, structure and surrounding context exactly. "
        "Micro-texture, pores, fabric weave, crisp edges, natural detail, photographic"
    ),
    "upscale": (
        "Reconstruct the masked region at very high resolution with fine detail, "
        "sharp focus, clean edges, matching the sharpness and grain of the rest of the image, "
        "no blur, no artefacts, photographic"
    ),
    "recolor": (
        "Change only the colour of the masked area to the described colour, "
        "keeping the exact texture, shading, highlights, shadows and material properties. "
        "Same lighting, same fabric weave, same folds, photorealistic"
    ),
}

MODE_LABELS = {
    "inpaint": "局部重绘",
    "outpaint": "扩图",
    "remove": "消除",
    "replace": "替换",
    "bgreplace": "换背景",
    "detail": "改细节",
    "upscale": "局部清晰",
    "recolor": "改颜色",
}

# 每个模式的说明（界面上显示给用户看，避免「不知道选哪个」）
MODE_HINTS = {
    "inpaint": "涂一块，按提示词把它重画成别的。最通用。",
    "outpaint": "把画布往一边扩，新画出来的地方由模型补全。",
    "remove": "涂掉不想要的东西，用周围背景把它填掉。",
    "replace": "涂掉旧东西，换成提示词里的新东西。",
    "bgreplace": "保留主体不动，只换背后的环境（人像/商品最常用）。",
    "detail": "只修小局部：脸、手、招牌上的字。重绘强度调低一点。",
    "upscale": "把涂抹的那块变清晰（脸、招牌、logo）。",
    "recolor": "只改颜色，不改形状：衣服、墙面、汽车。",
}

# 各模式的默认重绘强度
DEFAULT_DENOISE = {
    "inpaint": 0.75,
    "outpaint": 1.0,
    "remove": 0.9,
    "replace": 0.85,
    "bgreplace": 0.55,     # 背景换掉，主体别动
    "detail": 0.45,       # 局部细节，轻改
    "upscale": 0.35,      # 清晰化，几乎不改内容
    "recolor": 0.40,      # 只换色
}

# 需要「整图蒙版」而不是涂抹蒙版的模式（换背景要保主体）
FULL_MASK_MODES = {"bgreplace"}

# 扩图预设：方向 → (左, 上, 右, 下) 占比
EXPAND_PRESETS: dict[str, tuple[float, float, float, float]] = {
    "right": (0.0, 0.0, 0.35, 0.0),
    "left": (0.35, 0.0, 0.0, 0.0),
    "down": (0.0, 0.0, 0.0, 0.35),
    "up": (0.0, 0.35, 0.0, 0.0),
    "all": (0.18, 0.18, 0.18, 0.18),
}


def _round8(n: float, step: int = 64) -> int:
    """尺寸取到 64 的倍数（FLUX 的 latent 对齐要求）。"""
    v = int(round(n / step)) * step
    return max(step, v)


def build_mask_from_canvas(
    image_path: str | Path,
    mask_path: str | Path,
    out_path: str | Path,
) -> Path:
    """把用户画的蒙版规整成「和原图同尺寸、白色=重绘」的单通道 PNG。"""
    img = Image.open(image_path)
    mask = Image.open(mask_path)
    # 前端画布是 RGBA，取 alpha 更稳（画笔用白色不透明，橡皮擦成透明）
    if mask.mode in ("RGBA", "LA"):
        alpha = mask.getchannel("A")
        if alpha.getextrema()[0] < 250:      # 有被擦成透明的区域 → 用 alpha
            mask_l = alpha
        else:
            mask_l = mask.convert("L")
    else:
        mask_l = mask.convert("L")
    if mask_l.size != img.size:
        mask_l = mask_l.resize(img.size, Image.NEAREST)
    mask_l = mask_l.point(lambda v: 255 if v >= 110 else 0, mode="L")
    out = Path(out_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    mask_l.save(out)
    return out


def _edge_fill(im: Image.Image, size: tuple[int, int], box: tuple[int, int]) -> Image.Image:
    """把原图贴到新画布中间，四周用「边缘像素拉伸」铺底，减少生成时的突兀接缝。"""
    W, H = size
    x0, y0 = box
    canvas = Image.new("RGB", (W, H), (128, 128, 128))
    canvas.paste(im, (x0, y0))
    iw, ih = im.size
    # 左右扩展：取原图最左/最右一列像素横向拉伸
    if x0 > 0:
        left = im.crop((0, 0, 1, ih)).resize((x0, ih), Image.BILINEAR)
        canvas.paste(left, (0, y0))
    if x0 + iw < W:
        right = im.crop((iw - 1, 0, iw, ih)).resize((W - x0 - iw, ih), Image.BILINEAR)
        canvas.paste(right, (x0 + iw, y0))
    # 上下扩展：取铺好左右之后的整行横向拉伸
    if y0 > 0:
        top = canvas.crop((0, y0, W, y0 + 1)).resize((W, y0), Image.BILINEAR)
        canvas.paste(top, (0, 0))
    if y0 + ih < H:
        bottom = canvas.crop((0, y0 + ih - 1, W, y0 + ih)).resize((W, H - y0 - ih), Image.BILINEAR)
        canvas.paste(bottom, (0, y0 + ih))
    return canvas


def prepare_outpaint(
    image_path: str | Path,
    expand: dict[str, Any] | None,
    out_dir: str | Path,
    *,
    direction: str = "right",
    ratio: float = 0.35,
    max_side: int = 1536,
) -> dict[str, Any]:
    """扩图预处理：放大画布 + 生成蒙版。

    返回 ``{image_path, mask_path, width, height, expand:{l,t,r,b}}``。
    """
    src = Path(image_path)
    im = Image.open(src).convert("RGB")
    iw, ih = im.size
    l = int((expand or {}).get("left") or 0)
    t = int((expand or {}).get("top") or 0)
    r = int((expand or {}).get("right") or 0)
    b = int((expand or {}).get("bottom") or 0)
    if not any((l, t, r, b)):
        pl, pt, pr, pb = EXPAND_PRESETS.get(direction, EXPAND_PRESETS["right"])
        l, t, r, b = int(iw * pl), int(ih * pt), int(iw * pr), int(ih * pb)
    # 至少给 64 像素，不然模型没空间画
    l, t = max(0, l), max(0, t)
    r, b = max(0, r), max(0, b)
    if l + r + t + b == 0:
        r = int(iw * ratio) or 256
    W, H = _round8(iw + l + r), _round8(ih + t + b)
    # 对齐 64 的零头补到**已经扩出去的那一边**，不要平白多扩另一边
    dw, dh = W - (iw + l + r), H - (ih + t + b)
    if dw:
        if r > 0:
            r = max(0, r + dw)
        elif l > 0:
            l = max(0, l + dw)
        else:
            r = max(0, r + dw)
    if dh:
        if b > 0:
            b = max(0, b + dh)
        elif t > 0:
            t = max(0, t + dh)
        else:
            b = max(0, b + dh)
    W, H = _round8(iw + l + r), _round8(ih + t + b)
    # 别无限放大（MPS 上 2048 就爆内存）
    if max(W, H) > max_side:
        scale = max_side / max(W, H)
        im = im.resize((max(64, int(iw * scale)), max(64, int(ih * scale))), Image.LANCZOS)
        iw, ih = im.size
        l, t = int(l * scale), int(t * scale)
        r, b = int(r * scale), int(b * scale)
        W, H = _round8(iw + l + r), _round8(ih + t + b)
        r, b = W - iw - l, H - ih - t
    canvas = _edge_fill(im, (W, H), (l, t))
    # 轻微模糊一下填充区，让接缝更自然（蒙版区反正会被重画）
    if l or t or r or b:
        canvas = canvas.filter(ImageFilter.GaussianBlur(2))
        canvas.paste(im, (l, t))
    stamp = f"{int(time.time() * 1000)}"
    outdir = Path(out_dir)
    outdir.mkdir(parents=True, exist_ok=True)
    canvas_path = outdir / f"{stamp}-outpaint-canvas.png"
    mask_path = outdir / f"{stamp}-outpaint-mask.png"
    canvas.save(canvas_path)
    mask = Image.new("L", (W, H), 255)
    mask.paste(Image.new("L", (iw, ih), 0), (l, t))
    mask.save(mask_path)
    return {
        "image_path": str(canvas_path),
        "mask_path": str(mask_path),
        "width": W,
        "height": H,
        "expand": {"left": l, "top": t, "right": r, "bottom": b},
    }


def build_full_mask(src_path: str, dest_path: str,
                    subject_box: tuple[int, int, int, int] | None = None,
                    feather: int = 24) -> str:
    """生成「整图蒙版」：**除了主体以外全是重绘区**（换背景用）。

    做法：
      1. 以主体框为中心，向外做羽化过渡，把主体「保护」成全黑（不重绘）；
      2. 其余区域全白（要重绘成新背景）；
      3. 没给主体框时，退化为「中心区域保护、四边重绘」——
         对半身/商品照够用，且不需要用户涂抹。

    返回蒙版路径。
    """
    src = Path(src_path)
    with Image.open(src) as im:
        im = im.convert("RGB")
        W, H = im.size
    mask = Image.new("L", (W, H), 255)          # 全白 = 全部重绘
    if subject_box:
        x0, y0, x1, y1 = subject_box
    else:
        # 默认：保护中间 60% 宽、85% 高（人的躯干范围）
        x0, x1 = int(W * 0.20), int(W * 0.80)
        y0, y1 = int(H * 0.06), int(H * 0.94)
    x0 = max(0, min(W, x0)); x1 = max(0, min(W, x1))
    y0 = max(0, min(H, y0)); y1 = max(0, min(H, y1))
    if x1 <= x0 or y1 <= y0:
        return str(dest_path)
    # 主体区画黑（保护），边缘羽化过渡
    prot = Image.new("L", (W, H), 0)
    from PIL import ImageDraw
    d = ImageDraw.Draw(prot)
    d.rectangle([x0, y0, x1, y1], fill=255)
    if feather > 0:
        prot = prot.filter(ImageFilter.GaussianBlur(radius=feather))
    # mask = 255(重绘) - prot(保护)
    mask = ImageOps.invert(prot)
    dest = Path(dest_path)
    dest.parent.mkdir(parents=True, exist_ok=True)
    mask.save(dest, "PNG")
    return str(dest)


def compose_prompt(sub_mode: str, user_prompt: str, replace_from: str = "") -> str:
    """按模式拼提示词。用户写的内容永远排在最前面（模型权重更高）。"""
    sub = sub_mode if sub_mode in PRESET_PROMPTS else "inpaint"
    user = (user_prompt or "").strip()
    preset = PRESET_PROMPTS.get(sub, "")
    if sub == "remove":
        return " ".join(x for x in (user, preset) if x)
    if sub == "replace" and replace_from.strip():
        lead = f'The object described as "{replace_from.strip()}" is replaced by: {user}.'
        return " ".join(x for x in (lead, preset) if x)
    if sub == "outpaint":
        return " ".join(x for x in (preset, user) if x)
    if sub == "bgreplace":
        # 换背景：环境描述在前，「主体不动」的约束在后（约束更硬）
        return " ".join(x for x in (user, preset) if x)
    if sub == "recolor":
        lead = f"Recolour the masked area to: {user}." if user else ""
        return " ".join(x for x in (lead, preset) if x)
    if sub in ("detail", "upscale"):
        return " ".join(x for x in (user, preset) if x)
    return user


def sub_mode_info() -> list[dict[str, Any]]:
    """所有修图模式（前端按这个渲染模式切换器）。"""
    order = ("inpaint", "outpaint", "remove", "replace",
             "bgreplace", "detail", "upscale", "recolor")
    return [
        {
            "id": k,
            "name": MODE_LABELS[k],
            "default_denoise": DEFAULT_DENOISE[k],
            # 换背景走「整图蒙版」逻辑；扩图不用蒙版；其余要涂抹
            "need_mask": k not in ("outpaint",),
            "full_mask": k in FULL_MASK_MODES,
            "hint": MODE_HINTS.get(k, ""),
        }
        for k in order
    ]
