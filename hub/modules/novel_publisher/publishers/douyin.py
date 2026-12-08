"""抖音发布器。

★ 用户原话：「抖音是漫画发布+配乐」
→ 漫画图序列 → 视频（每张图一段，带转场）→ 加配乐 → 发布。

★ ★ 抖音同样**默认不自动发**（需要账号权限 / 创作者平台登录）→ 做成可选。

复用：
  · 本机 ``dsh-video-pipeline`` 里也有抖音发布能力；
  · 本模块的 ``assets_gen.build_video`` 负责「图 → 视频 + 配乐」。
"""
from __future__ import annotations

import os
import re
import shutil
import subprocess
from pathlib import Path
from typing import Any

from hub.modules.novel_publisher.publishers.base import (BasePublisher,
                                                          PlatformError)

#: 本机可能存在的抖音发布脚本（按优先级找）
_DOUYIN_SCRIPT_CANDIDATES: list[Path] = [
    Path.home() / (".dsh/profiles/desktop/node_modules/dsh-video-pipeline"
                   "/skills/douyin-publish/scripts/publish.py"),
    Path.home() / (".dsh/profiles/desktop/node_modules/dsh-video-pipeline"
                   "/skills/douyin-publish-skill/scripts/publish.py"),
]

VENV_PYTHON = Path(os.environ.get("HUB_VENV_PYTHON")
                   or "/Users/jiahu/AI-Hub/.venv/bin/python")

DOUYIN_HOME = "https://creator.douyin.com/creator-micro/content/upload"


class DouyinPublisher(BasePublisher):
    key = "douyin"
    label_name = "抖音"
    #: ★ 需要账号权限 → 默认不真发
    default_real_publish = False
    title_limit = 55
    body_limit = 1000
    image_limit = 1

    # ── 检查 ───────────────────────────────────────────
    def check(self, task: dict[str, Any], opts: dict[str, Any]) -> list[str]:
        problems = super().check(task, opts)
        video = str(task.get("video_path") or "")
        if not video:
            problems.append(
                "没有视频 —— 抖音要发的是「漫画视频 + 配乐」，"
                "请先跑「合成漫画视频」步骤")
        elif not Path(video).exists():
            problems.append(f"视频文件不存在：{video}")
        images = [p for p in (task.get("images") or []) if p]
        if len(images) > self.image_limit:
            problems.append(
                f"抖音封面用 1 张，当前配图 {len(images)} 张（第一张作封面）")
        return problems

    async def check_login(self) -> dict[str, Any]:
        from hub.modules.novel_publisher import login_state as LS
        return await LS.check_platform("douyin")

    # ── 准备 ───────────────────────────────────────────
    def prepare(self, task: dict[str, Any], opts: dict[str, Any]) -> dict[str, Any]:
        from hub.modules.novel_publisher import paths
        work = paths.ensure_task_dirs(int(task["id"])) / "work"
        title_file = work / "douyin_title.txt"
        body_file = work / "douyin_body.txt"
        title_file.write_text(str(task.get("title") or ""), encoding="utf-8")
        body_file.write_text(str(task.get("body") or ""), encoding="utf-8")
        images = list(task.get("images") or [])
        cover = images[0] if images else ""
        return {
            "ok": True,
            "title_file": str(title_file),
            "content_file": str(body_file),
            "video": str(task.get("video_path") or ""),
            "cover": cover,
            "music": str(opts.get("music_path") or ""),
            "summary": (f"视频 {Path(str(task.get('video_path') or '')).name}"
                        + (f" + 封面 {Path(cover).name}" if cover else "")
                        + "，已可上传到抖音创作者中心"),
        }

    # ── 预览 ───────────────────────────────────────────
    def preview(self, task: dict[str, Any], opts: dict[str, Any]) -> dict[str, Any]:
        info = super().preview(task, opts)
        info["video"] = str(task.get("video_path") or "")
        info["cover"] = (list(task.get("images") or []) or [""])[0]
        info["problems"] = self.check(task, opts)
        info["can_publish"] = not info["problems"]
        info["real_publish_allowed"] = bool(opts.get("allow_real_publish"))
        info["risk_note"] = (
            "抖音发布需要创作者平台登录态，且有作品审核。"
            "默认只做「准备 + 预览」，真发布需要显式打开。")
        return info

    # ── 发布 ───────────────────────────────────────────
    def publish(self, task: dict[str, Any], opts: dict[str, Any]) -> dict[str, Any]:
        if not opts.get("allow_real_publish"):
            raise PlatformError(
                "抖音真发布默认关闭（需要创作者平台账号权限）。"
                "请在发布选项里勾选「允许真实发布」，"
                "或手动到创作者中心上传视频。")
        problems = self.check(task, opts)
        if problems:
            raise PlatformError("发布前检查没通过：" + "；".join(problems))

        script = _find_douyin_script()
        if not script:
            raise PlatformError(
                "本机没找到抖音发布脚本（查过："
                + ", ".join(str(p) for p in _DOUYIN_SCRIPT_CANDIDATES)
                + "）。请手动到抖音创作者中心上传视频。")
        if not VENV_PYTHON.exists():
            raise PlatformError(f"找不到 venv python：{VENV_PYTHON}")

        prepared = self.prepare(task, opts)
        cmd = [str(VENV_PYTHON), str(script),
               "--video", prepared["video"],
               "--title-file", prepared["title_file"]]
        if prepared.get("cover") and Path(prepared["cover"]).exists():
            cmd += ["--cover", prepared["cover"]]
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=900)
        log = ((proc.stdout or "") + "\n--- stderr ---\n" + (proc.stderr or "")).strip()
        if proc.returncode != 0:
            raise PlatformError(
                f"抖音发布失败（退出码 {proc.returncode}）：\n{log[-1500:]}")
        url = _extract_url(proc.stdout or "")
        return {"ok": True, "url": url, "id": "",
                "log": log[-4000:], "published": True,
                "note": "发布脚本已跑完，请到创作者中心确认作品状态"}

    # ── 回读 ───────────────────────────────────────────
    def readback(self, task: dict[str, Any], opts: dict[str, Any]) -> dict[str, Any]:
        return {
            "ok": True,
            "url": str(task.get("published_url") or ""),
            "id": str(task.get("published_id") or ""),
            "note": "抖音发布后需到创作者中心确认作品链接",
        }


def _find_douyin_script() -> Path | None:
    for p in _DOUYIN_SCRIPT_CANDIDATES:
        if p.is_file():
            return p
    # 再在本机 skills 目录里找
    root = Path.home() / (".dsh/profiles/desktop/node_modules/dsh-video-pipeline"
                          "/skills")
    if root.is_dir():
        for p in sorted(root.rglob("publish*.py")):
            if "douyin" in str(p).lower():
                return p
    return None


_URL_RE = re.compile(r"https?://[^\s\"'<>]*(?:douyin\.com|iesdouyin\.com)[^\s\"'<>]*")


def _extract_url(text: str) -> str:
    m = _URL_RE.findall(text or "")
    return m[-1] if m else ""
