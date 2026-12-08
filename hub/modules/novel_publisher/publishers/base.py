"""小说发布工具 · 平台抽象。

★ 三段式（★ 安全第一）：
    prepare（准备素材） → preview（预览，用户确认） → publish（真发）

★ `publish` **必须**显式 `confirm=True`，否则拒绝 —— 发布是外部副作用
  （发到公开平台），不能让「跑一遍任务」顺手就发了。

★ 每个平台的适配器实现：
    platform_key()     平台标识
    label()            中文名
    check(task, opts)  发布前检查（cookie / 长度 / 素材）→ 返回问题清单
    prepare(task, opts)→ 准备产物（文案、图片、视频）→ 返回摘要
    preview(task, opts)→ 产出预览信息（不外发）
    publish(task, opts)→ 真发布 → 返回 {ok, url, id, log}
    readback(task, opts)→ 发布后回读平台上的结果
"""
from __future__ import annotations

import re
from typing import Any

#: 中文按 2 个字符算（小红书标题 ≤38「字」实际是 ≤38 个英文字符位）
_CJK = re.compile(r"[\u2e80-\u9fff\u3000-\u303f\uff00-\uffef]")


def title_weight(text: str) -> int:
    """标题长度权重：中文/全角算 2，其余算 1。"""
    return sum(2 if _CJK.match(ch) else 1 for ch in str(text or ""))


class PlatformError(RuntimeError):
    """平台发布失败。★ message 里带平台原文。"""


class BasePublisher:
    """平台适配器基类。"""

    key: str = ""
    label_name: str = ""
    #: 默认是否允许真发布（★ 知乎/抖音默认关闭 —— 反爬严 / 需要账号权限）
    default_real_publish: bool = True
    title_limit: int = 100
    body_limit: int = 10000
    image_limit: int = 9

    # ── 基础信息 ────────────────────────────────────────
    def platform_key(self) -> str:
        return self.key

    def label(self) -> str:
        return self.label_name or self.key

    def title_weight(self, text: str) -> int:
        return title_weight(text)

    # ── 检查 ───────────────────────────────────────────
    def check(self, task: dict[str, Any], opts: dict[str, Any]) -> list[str]:
        """返回**问题清单**（空列表 = 可以发）。"""
        problems: list[str] = []
        title = str(task.get("title") or "")
        body = str(task.get("body") or "")
        images = list(task.get("images") or [])

        w = self.title_weight(title)
        if not title.strip():
            problems.append("标题是空的")
        elif w > self.title_limit:
            problems.append(
                f"标题超长：{w} 字符位（上限 {self.title_limit}）")
        if not body.strip():
            problems.append("正文是空的")
        elif len(body) > self.body_limit:
            problems.append(f"正文超长：{len(body)} 字（上限 {self.body_limit}）")
        if len(images) > self.image_limit:
            problems.append(
                f"图片太多：{len(images)} 张（上限 {self.image_limit}）")
        return problems

    # ── 三段式 ──────────────────────────────────────────
    def prepare(self, task: dict[str, Any], opts: dict[str, Any]) -> dict[str, Any]:
        return {"ok": True, "summary": "无需额外准备"}

    def preview(self, task: dict[str, Any], opts: dict[str, Any]) -> dict[str, Any]:
        return {"ok": True, "title": task.get("title"),
                "body": task.get("body"), "images": task.get("images")}

    def publish(self, task: dict[str, Any], opts: dict[str, Any]) -> dict[str, Any]:
        raise NotImplementedError

    def readback(self, task: dict[str, Any], opts: dict[str, Any]) -> dict[str, Any]:
        return {"ok": True, "url": "", "id": "", "note": "该平台不支持回读"}
