"""小说发布工具 · 各平台发布器。

★ 平台抽象见 ``base.py``（三段式：prepare → preview → publish → readback）。
"""
from __future__ import annotations

from typing import Any

from hub.modules.novel_publisher.publishers.base import (BasePublisher,
                                                          PlatformError)
from hub.modules.novel_publisher.publishers.douyin import DouyinPublisher
from hub.modules.novel_publisher.publishers.xhs import XhsPublisher
from hub.modules.novel_publisher.publishers.zhihu import ZhihuPublisher

#: 平台 key → 适配器
PUBLISHERS: dict[str, BasePublisher] = {
    "xhs": XhsPublisher(),
    "zhihu": ZhihuPublisher(),
    "douyin": DouyinPublisher(),
}


def get_publisher(platform: str) -> BasePublisher:
    p = PUBLISHERS.get(str(platform or "").strip().lower())
    if not p:
        raise PlatformError(
            f"不支持的平台：{platform}（支持：{'、'.join(PUBLISHERS)}）")
    return p


def all_publishers() -> list[dict[str, Any]]:
    out = []
    for key, p in PUBLISHERS.items():
        out.append({
            "key": key,
            "label": p.label(),
            "title_limit": p.title_limit,
            "body_limit": p.body_limit,
            "image_limit": p.image_limit,
            "default_real_publish": p.default_real_publish,
        })
    return out


__all__ = ["PUBLISHERS", "get_publisher", "all_publishers", "BasePublisher",
           "PlatformError", "XhsPublisher", "ZhihuPublisher",
           "DouyinPublisher"]
