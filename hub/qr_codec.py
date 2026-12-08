"""★ 通用二维码解码（★ 2026-12-07 新增）。

★ 为什么需要这个模块（★ 实测 12 个网站只有小红书能出码）：
  1. 知乎的二维码在 **canvas** 里，★ 但 canvas 被**跨域污染**
     （``tainted by cross-origin data``）→ ``toDataURL()`` 直接抛 SecurityError
     → ★ **DOM 层面永远拿不到**。
  2. 知乎/微博的二维码是**浅灰低对比**的（★ 实测极值 111~255）
     → zxing 直接解会失败，★ **必须 autocontrast 或阈值化**。
  3. 微博/抖音/美团的二维码**要先点「扫码登录」**才渲染出来。
  4. 起点中文网的二维码在 **iframe**（微信 qrconnect）里。
  5. 淘宝/京东的登录页 ``goto`` 会**超时**（★ 要降级 wait_until）。

★ 方案（★ 全部实测通过）：
  **CDP ``Page.captureScreenshot`` 截元素区域**（★ 走浏览器合成器，★ 不受 canvas 污染影响）
  → **多种预处理 + zxing-cpp 解码**。
"""
from __future__ import annotations

import base64
import io
from typing import Any

try:
    from PIL import Image, ImageOps
except ImportError:  # pragma: no cover
    Image = None  # type: ignore
    ImageOps = None  # type: ignore

try:
    import zxingcpp
except ImportError:  # pragma: no cover
    zxingcpp = None  # type: ignore


def available() -> bool:
    """★ 解码能力是否可用。"""
    return bool(zxingcpp is not None and Image is not None)


def _decode_image(im: Any) -> str:
    """★ 多种预处理 + zxing 解码。"""
    if not available():
        return ""
    g = im.convert("L")
    # ★ 候选：原图 / 自动对比度 / 多个阈值
    cands: list[Any] = [g]
    try:
        cands.append(ImageOps.autocontrast(g))
    except Exception:  # noqa: BLE001
        pass
    for th in (100, 140, 160, 190, 210):
        cands.append(g.point(lambda v, t=th: 0 if v < t else 255))
    for c in cands:
        try:
            res = zxingcpp.read_barcodes(c)
        except Exception:  # noqa: BLE001
            continue
        if res:
            try:
                return str(res[0].text)
            except Exception:  # noqa: BLE001
                continue
    return ""


def decode_bytes(raw: bytes) -> str:
    """★ 解码图片字节。"""
    if not available() or not raw:
        return ""
    try:
        return _decode_image(Image.open(io.BytesIO(raw)))
    except Exception:  # noqa: BLE001
        return ""


def decode_dataurl(data_url: str) -> str:
    """★ 解码 data URL。"""
    if not data_url or "," not in data_url:
        return ""
    try:
        raw = base64.b64decode(data_url.split(",", 1)[1])
    except Exception:  # noqa: BLE001
        return ""
    return decode_bytes(raw)


async def capture_element(cdp: Any, box: dict[str, float]) -> bytes:
    """★ 用 CDP ``Page.captureScreenshot`` 截指定区域（★ 走合成器，★ 不受 canvas 污染）。"""
    try:
        shot = await cdp.send("Page.captureScreenshot", {
            "format": "png",
            "clip": {
                "x": max(0.0, float(box["x"])),
                "y": max(0.0, float(box["y"])),
                "width": max(1.0, float(box["width"])),
                "height": max(1.0, float(box["height"])),
                "scale": 2,
            },
        })
        return base64.b64decode(shot["data"])
    except Exception:  # noqa: BLE001
        return b""
