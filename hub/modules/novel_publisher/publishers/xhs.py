"""小红书发布器。

复用本机成熟的发布 skill：
    ~/.dsh/profiles/desktop/node_modules/dsh-video-pipeline/skills/
      xiaohongshu-skills/scripts/publish_pipeline.py

用法：
    publish_pipeline.py --headless --title-file T --content-file C --images a.png b.png
    publish_pipeline.py --preview  --title-file T --content-file C --images ...
    publish_pipeline.py --headless --title-file T --content-file C --video x.mp4 --cover c.png

★ 必须用 `/Users/jiahu/AI-Hub/.venv/bin/python` 跑（系统 python3 是 3.9，
  脚本用了 3.10+ 语法）。

★ 退出码：0 = 成功（PUBLISHED / READY_TO_PUBLISH），1 = 没登录，2 = 出错。
"""
from __future__ import annotations

import os
import re
import shutil
import subprocess
import time
from pathlib import Path
from typing import Any

from hub.modules.novel_publisher import cookie_bridge as CB
from hub.modules.novel_publisher.publishers.base import (BasePublisher,
                                                          PlatformError)

#: 发布 skill 的脚本目录
SKILL_SCRIPTS = Path(
    os.environ.get("XHS_SKILL_SCRIPTS")
    or (Path.home() / ".dsh/profiles/desktop/node_modules/dsh-video-pipeline"
        / "skills/xiaohongshu-skills/scripts"))

#: ★ 必须用工作台的 venv python（系统 python3 是 3.9，脚本用了 3.10+ 语法）
VENV_PYTHON = Path(os.environ.get("HUB_VENV_PYTHON")
                   or "/Users/jiahu/AI-Hub/.venv/bin/python")

#: 小红书创作者后台
XHS_CREATOR_HOME = "https://creator.xiaohongshu.com/publish/publish"
XHS_WEB_HOME = "https://www.xiaohongshu.com/explore"


class XhsPublisher(BasePublisher):
    key = "xhs"
    label_name = "小红书"
    default_real_publish = True
    title_limit = 38          # ★ 小红书标题 ≤38（中文按 2 算 → ≤19 汉字）
    body_limit = 1000
    image_limit = 18

    # ── 检查 ───────────────────────────────────────────
    def check(self, task: dict[str, Any], opts: dict[str, Any]) -> list[str]:
        problems = super().check(task, opts)
        if not SKILL_SCRIPTS.is_dir():
            problems.append(
                f"找不到发布 skill 脚本目录：{SKILL_SCRIPTS}")
        elif not (SKILL_SCRIPTS / "publish_pipeline.py").is_file():
            problems.append(
                f"publish_pipeline.py 不存在：{SKILL_SCRIPTS}")
        if not VENV_PYTHON.exists():
            problems.append(f"找不到 venv python：{VENV_PYTHON}")
        images = [p for p in (task.get("images") or []) if p]
        video = str(task.get("video_path") or "")
        if not images and not video:
            problems.append("没有配图也没有视频 —— 小红书图文笔记至少要 1 张图")
        for p in images:
            if not Path(p).exists():
                problems.append(f"配图文件不存在：{p}")
        if video and not Path(video).exists():
            problems.append(f"视频文件不存在：{video}")
        return problems

    async def check_login(self) -> dict[str, Any]:
        """★ 发布前的登录态校验（三态：none / guest / ok）。"""
        from hub.modules.novel_publisher import login_state as LS
        return await LS.check_platform("xhs")

    async def inject_cookie(self, cdp_port: int = 9222) -> dict[str, Any]:
        """把统一存的 cookie 注入发布浏览器（★ skill 用自己的 Chrome profile，
        读不到我们统一存的 cookie → 必须走 CDP 注入）。"""
        return CB.inject_cookie_to_browser("xhs", cdp_port=cdp_port)

    # ── 准备 ───────────────────────────────────────────
    def prepare(self, task: dict[str, Any], opts: dict[str, Any]) -> dict[str, Any]:
        """准备文案文件（发布脚本要的是文件路径，不是参数）。"""
        from hub.modules.novel_publisher import paths
        work = paths.ensure_task_dirs(int(task["id"])) / "work"
        title_file = work / "title.txt"
        body_file = work / "body.txt"
        title_file.write_text(str(task.get("title") or ""), encoding="utf-8")
        body_file.write_text(str(task.get("body") or ""), encoding="utf-8")
        return {
            "ok": True,
            "title_file": str(title_file),
            "content_file": str(body_file),
            "images": list(task.get("images") or []),
            "video": str(task.get("video_path") or ""),
            "summary": f"文案已写入 {work}",
        }

    # ── 预览 ───────────────────────────────────────────
    def preview(self, task: dict[str, Any], opts: dict[str, Any]) -> dict[str, Any]:
        info = super().preview(task, opts)
        info["title_weight"] = self.title_weight(task.get("title") or "")
        info["title_limit"] = self.title_limit
        info["can_publish"] = not self.check(task, opts)
        info["problems"] = self.check(task, opts)
        info["note"] = (
            "预览会打开小红书创作者后台并停在发布页（不点发布）。"
            "确认无误后再点「发布」。")
        return info

    # ── 发布 ───────────────────────────────────────────
    def publish(self, task: dict[str, Any], opts: dict[str, Any]) -> dict[str, Any]:
        """真发布。★ 调用方必须已经确认过。"""
        problems = self.check(task, opts)
        if problems:
            raise PlatformError("发布前检查没通过：" + "；".join(problems))

        prepared = self.prepare(task, opts)
        title_file = prepared["title_file"]
        content_file = prepared["content_file"]
        images = [p for p in prepared["images"] if Path(p).exists()]
        video = prepared["video"]

        # ★ 关键：skill 用的是**它自己的 Chrome profile**，读不到我们统一存的
        #   cookie → 发布前必须先把统一 cookie 注入浏览器。
        #   （不注入的话，登录中心明明显示已登录，发布时还是 NOT_LOGGED_IN。）
        bridge_note = ""
        if opts.get("skip_cookie_bridge"):
            bridge_note = "（按选项跳过了 cookie 注入）"
        else:
            inj = CB.inject_cookie_to_browser(
                "xhs", cdp_port=int(opts.get("cdp_port") or 9222))
            bridge_note = str(inj.get("message") or "")
            missing = ((inj.get("verified") or {}).get("missing") or [])
            if missing:
                raise PlatformError(
                    f"注入统一登录态失败：{len(missing)} 个 cookie 没落盘"
                    f"（{', '.join(missing[:6])}）—— {bridge_note}")

        cmd = [str(VENV_PYTHON), str(SKILL_SCRIPTS / "publish_pipeline.py")]
        cmd += ["--headless", "--title-file", title_file,
                "--content-file", content_file]
        if video and Path(video).exists():
            cmd += ["--video", video]
            cover = opts.get("cover")
            if cover and Path(str(cover)).exists():
                cmd += ["--cover", str(cover)]
        else:
            cmd += ["--images"] + images
        if opts.get("account"):
            cmd += ["--account", str(opts["account"])]
        if opts.get("reuse_existing_tab"):
            cmd += ["--reuse-existing-tab"]

        proc = subprocess.run(cmd, capture_output=True, text=True,
                              timeout=int(opts.get("timeout") or 600))
        stdout = proc.stdout or ""
        stderr = proc.stderr or ""
        log = (stdout + ("\n--- stderr ---\n" + stderr if stderr else "")).strip()

        if proc.returncode == 1:
            raise PlatformError(
                "小红书未登录（NOT_LOGGED_IN）—— 需要先在浏览器里扫码登录。\n"
                + log[-1200:])
        if proc.returncode != 0:
            raise PlatformError(
                f"小红书发布失败（退出码 {proc.returncode}）：\n{log[-1500:]}")

        url = _extract_url(stdout)
        note_id = _extract_id(stdout)
        status = "PUBLISHED" if "PUBLISH_STATUS: PUBLISHED" in stdout else ""
        return {
            "ok": True,
            "url": url,
            "id": note_id,
            "log": log[-4000:],
            "published": bool(status),
            "bridge": bridge_note,
            "note": ("发布成功" if status
                     else "脚本已跑完（未检测到 PUBLISHED 标记）"),
        }

    # ── 回读 ───────────────────────────────────────────
    def readback(self, task: dict[str, Any], opts: dict[str, Any]) -> dict[str, Any]:
        url = str(task.get("published_url") or "")
        return {
            "ok": True,
            "url": url,
            "id": str(task.get("published_id") or ""),
            "note": ("已从发布脚本回读到笔记链接" if url
                     else "发布脚本没有回读到链接，请到创作者后台确认"),
        }


_URL_RE = re.compile(r"https?://[^\s\"'<>]*xiaohongshu\.com[^\s\"'<>]*")
_ID_RE = re.compile(r"(?:note|explore)[/=]([0-9a-f]{16,32})", re.I)


def _extract_url(text: str) -> str:
    m = _URL_RE.findall(text or "")
    return m[-1] if m else ""


def _extract_id(text: str) -> str:
    m = _ID_RE.findall(text or "")
    return m[-1] if m else ""


def pipeline_available() -> bool:
    """发布 skill 是否就位。"""
    return ((SKILL_SCRIPTS / "publish_pipeline.py").is_file()
            and VENV_PYTHON.exists())
