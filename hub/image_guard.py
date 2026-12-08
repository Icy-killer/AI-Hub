"""图片安全闸门 —— 防止「超长整页截图」触发模型敏感图熔断。

【为什么有这个模块】
------------------
2026-11-30 实战复盘：新闻日报长截图 ``web-report.png``
（3186 × 6930 px = 22.1 MP，PNG 6.2 MB）发给 MiniMax-M3 API 时返回：

    {"type":"error","error":{"type":"api_error",
     "message":"input new_sensitive, messages[0]'s content[1] image is sensitive (1026)"}}

该请求 500 → MiniMax-M3 被熔断器标记不可用 → fallback 链
（backup → bailian → deepseek-v4-pro）**全部耗尽** →
表现成「所有模型都返回错误、不再执行任务」。

所以问题不在「模型坏了」，而是**一张图打死了整条链**。
本模块在图片进入模型之前设闸：

  1. 超限 → 自动降采样（等比缩放 + 重编码 JPEG），不让超大图裸奔
  2. 降采样后仍超限 → 明确拒绝，并说清原因（不要闷头发出去再 500）
  3. 尺寸正常 → 原样放行，**零行为变化**

【硬上限】
--------
===================== ======== ==========
指标                   上限     理由
===================== ======== ==========
最长边                 2048 px  视觉模型有效分辨率，超了只是烧 token
像素总量               4.0 MP   长截图最容易破这条（3186×6930 = 22 MP）
文件体积               2.0 MB   base64 后膨胀 4/3，超过就换请求体太大
一次最多图片张数       4 张    避免一次塞十张把上下文打爆
===================== ======== ==========

【用在哪】
----------
所有模块统一走 ``hub.ai``，所以闸门装在 ``AIService.chat()`` 入口，
一处生效、全局受益。任何新增模块不用重复写这套检查。
"""
from __future__ import annotations

import io
import logging
from typing import Any

log = logging.getLogger("hub.image_guard")

# ---------------------------------------------------------------- 阈值

MAX_EDGE = 2048           # 最长边上限（px）
MAX_PIXELS = 4_000_000    # 像素总量上限（≈ 4 MP）
MAX_BYTES = 2_000_000     # 文件体积上限（≈ 2 MB）
MAX_IMAGES = 4            # 单次请求最多带几张图
TARGET_EDGE = 1600        # 降采样目标最长边（留余量，别卡在边界反复触发）

# 明确的高危文件名：这些是整版长截图的历史产物
KNOWN_DANGEROUS = {
    "web-report.png",
    "web-home-newspaper.png",
}


class ImageTooLargeError(ValueError):
    """图片超限且无法安全降采样。调用方应跳过该图，而不是让整次调用 500。"""


# ---------------------------------------------------------------- 探测


def _decode_size(data: bytes) -> tuple[int, int, str] | None:
    """读出 (宽, 高, 格式)。读不出来返回 None。"""
    try:
        from PIL import Image
        im = Image.open(io.BytesIO(data))
        return int(im.width), int(im.height), str(im.format or "")
    except Exception:                       # noqa: BLE001
        return None


def inspect(img: dict[str, Any]) -> dict[str, Any]:
    """检查单张图，返回诊断信息（不发网络请求）。"""
    info: dict[str, Any] = {
        "ok": True,
        "width": 0, "height": 0, "bytes": 0,
        "action": "none",          # none | downscale | reject
        "reason": "",
    }
    data = img.get("data")
    if isinstance(data, str):
        try:
            import base64 as _b64
            data = _b64.b64decode(data)
        except Exception:                   # noqa: BLE001
            info.update(ok=False, action="reject", reason="base64 解码失败")
            return info
    if not isinstance(data, (bytes, bytearray)):
        # 远程 URL：本地无法校验尺寸，放行（由调用方保证可信）
        info["reason"] = "url 图片跳过本地校验"
        return info

    data = bytes(data)
    info["bytes"] = len(data)
    dims = _decode_size(data)
    if dims is None:
        info.update(ok=False, action="reject", reason="无法解码为图片")
        return info

    w, h, _fmt = dims
    info["width"], info["height"] = w, h
    if w <= 0 or h <= 0:
        info.update(ok=False, action="reject", reason="尺寸非法")
        return info

    if len(data) > MAX_BYTES:
        info["action"] = "downscale"
        info["reason"] = f"体积 {len(data) // 1024}KB 超上限"
    elif max(w, h) > MAX_EDGE:
        info["action"] = "downscale"
        info["reason"] = f"最长边 {max(w, h)}px 超上限"
    elif w * h > MAX_PIXELS:
        info["action"] = "downscale"
        info["reason"] = f"像素 {w * h // 1000}K 超上限"

    return info


# ---------------------------------------------------------------- 降采样


def _downscale(data: bytes, w: int, h: int) -> tuple[bytes, int, int]:
    """等比缩放并重编码 JPEG，直到同时满足所有上限。"""
    from PIL import Image
    im = Image.open(io.BytesIO(data))
    im.load()
    if im.mode not in ("RGB", "L"):
        im = im.convert("RGB")

    longest = max(im.width, im.height)
    scale = TARGET_EDGE / float(longest) if longest > TARGET_EDGE else 1.0
    # 像素总量也要压：面积上限对应的等比缩放因子
    if im.width * im.height > MAX_PIXELS:
        scale = min(scale, (MAX_PIXELS / float(im.width * im.height)) ** 0.5)
    scale = max(0.05, min(1.0, scale))

    if scale < 1.0:
        im = im.resize((max(1, round(im.width * scale)),
                        max(1, round(im.height * scale))), Image.LANCZOS)

    # 二分试质量，保证体积也达标
    for quality in (86, 78, 70, 62, 55, 48):
        buf = io.BytesIO()
        im.save(buf, "JPEG", quality=quality, optimize=True)
        raw = buf.getvalue()
        if len(raw) <= MAX_BYTES:
            break
    return raw, im.width, im.height


def guard_image(img: dict[str, Any]) -> dict[str, Any]:
    """对单张图过闸。返回处理后的图描述。

    - 正常 → 原样返回（``action == "none"``）
    - 超限 → 降采样后返回，``media_type`` 改成 ``image/jpeg``
    - 降采样后仍超限 / 无法解码 → 抛 ``ImageTooLargeError``
    """
    data = img.get("data")
    if isinstance(data, str):
        import base64 as _b64
        try:
            data = _b64.b64decode(data)
        except Exception as e:               # noqa: BLE001
            raise ImageTooLargeError(f"base64 解码失败：{e}") from e
    if not isinstance(data, (bytes, bytearray)):
        return dict(img)                     # URL 图，放行

    data = bytes(data)
    dims = _decode_size(data)
    if dims is None:
        raise ImageTooLargeError("图片无法解码，已拦截（避免触发模型敏感图检测）")

    w, h, _fmt = dims
    need = (len(data) > MAX_BYTES
            or max(w, h) > MAX_EDGE
            or w * h > MAX_PIXELS)
    if not need:
        return dict(img)

    raw, nw, nh = _downscale(data, w, h)
    if max(nw, nh) > MAX_EDGE or nw * nh > MAX_PIXELS or len(raw) > MAX_BYTES:
        raise ImageTooLargeError(
            f"图片降采样后仍超限（{nw}×{nh}, {len(raw) // 1024}KB），已拦截。"
            "长截图请先切成 ≤1600px 的小图再发。")

    log.info("[image_guard] 降采样 %dx%d → %dx%d（%dKB → %dKB）",
             w, h, nw, nh, len(data) // 1024, len(raw) // 1024)
    out = dict(img)
    out["data"] = raw
    out["media_type"] = "image/jpeg"
    return out


def guard_messages(messages: list[Any]) -> list[Any]:
    """对一批消息过闸。返回新消息列表。

    - 图片数超上限 → 截断到前 ``MAX_IMAGES`` 张（并记日志）
    - 单张图降采样 / 拦截
    - 纯文本消息完全不受影响
    """
    out: list[Any] = []
    for m in messages:
        imgs = list(getattr(m, "images", None) or [])
        if not imgs:
            out.append(m)
            continue

        if len(imgs) > MAX_IMAGES:
            log.warning("[image_guard] 单次请求 %d 张图，截断到前 %d 张",
                        len(imgs), MAX_IMAGES)
            imgs = imgs[:MAX_IMAGES]

        guarded: list[dict[str, Any]] = []
        for img in imgs:
            try:
                guarded.append(guard_image(img))
            except ImageTooLargeError as e:
                # 单张图被拦 → 跳过这张，而不是让整次调用炸掉
                log.warning("[image_guard] 拦截一张图：%s", e)
                continue
        out.append(_with_images(m, guarded))
    return out


def _with_images(msg: Any, images: list[dict[str, Any]]) -> Any:
    """复制一条消息并替换 images。"""
    try:
        clone = msg.__class__(role=msg.role, content=msg.content, images=images)
        return clone
    except TypeError:
        # 兼容只接受 role/content 的老消息类
        clone = msg.__class__(role=msg.role, content=msg.content)
        if hasattr(clone, "images"):
            clone.images = images
        return clone


def scan_dir(root: str, patterns: tuple[str, ...] = ("*.png", "*.jpg", "*.jpeg")) -> list[dict[str, Any]]:
    """扫描目录，列出所有「高危图」。给排查用，不删文件。"""
    from pathlib import Path
    base = Path(root).expanduser()
    out: list[dict[str, Any]] = []
    if not base.exists():
        return out
    for pat in patterns:
        for p in base.rglob(pat):
            try:
                size = p.stat().st_size
                dims = _decode_size(p.read_bytes())
            except Exception:                   # noqa: BLE001
                continue
            w, h = (dims[0], dims[1]) if dims else (0, 0)
            risky = (max(w, h) > MAX_EDGE or w * h > MAX_PIXELS
                     or size > MAX_BYTES or p.name in KNOWN_DANGEROUS)
            if risky:
                out.append({
                    "path": str(p),
                    "name": p.name,
                    "width": w, "height": h,
                    "bytes": size,
                    "megapixels": round(w * h / 1_000_000, 1) if w else 0,
                    "reason": ("已知高危整版截图" if p.name in KNOWN_DANGEROUS else
                               f"{w}×{h} / {size // 1024}KB"),
                })
    return out
