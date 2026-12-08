"""小说发布工具 · 产物生成（封面 / 摘要漫画图 / 视频 / 配乐）。

★ 核心原则：**本地模型很贵**（FLUX 一张 5-12 分钟）→ 每张图都是**异步提交 + 轮询**，
  绝不阻塞 HTTP 请求；调用方拿到 job_id 后自己去查。

imagegen 契约（端口 8916）：
    POST /api/generate/job  {"mode":"t2i","prompt":...,"width":...,"height":...}
        → {"ok":true,"job_id":"..."}
    GET  /api/job?id=<job_id>
        → {"job":{"status":"ok|error|running","result":{...},"error":"..."}}
        result 里有 file_path / preview_url / width / height / duration_ms

manju 契约（端口 8917）：
    见 manju 模块的 server.py（装配视频用）
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

from hub.modules.novel_publisher import paths

# ── 尺寸约定 ────────────────────────────────────────────

#: 封面尺寸（竖版约 2:3）
COVER_W, COVER_H = 832, 1216
#: 摘要漫画图尺寸（竖版）
SUMMARY_W, SUMMARY_H = 832, 1216

#: 引擎与耗时（★ 前端要显示）
ENGINES: dict[str, dict[str, Any]] = {
    "flux": {
        "name": "FLUX.1-dev FP8",
        "steps": 24,
        "seconds_per_image": 360,      # ★ 5-6 分钟
        "note": "高清，慢",
    },
    "zimage": {
        "name": "Z-Image Turbo",
        "steps": 8,
        "seconds_per_image": 140,      # ★ 93-198 秒
        "note": "快，草稿够用",
    },
}

DEFAULT_ENGINE = "flux"


def _http_json(url: str, payload: dict[str, Any] | None = None,
               timeout: float = 30.0) -> dict[str, Any]:
    """调本机兄弟服务。失败时**如实抛出**（带对方原文）。"""
    data = None
    headers = {"Accept": "application/json"}
    if payload is not None:
        data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(url, data=data, headers=headers,
                                 method="POST" if payload is not None else "GET")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            body = r.read().decode("utf-8", errors="replace")
    except urllib.error.HTTPError as e:
        body = e.read().decode("utf-8", errors="replace")
        raise RuntimeError(f"调用失败 HTTP {e.code}：{body[:400]}") from e
    except urllib.error.URLError as e:
        raise RuntimeError(
            f"连不上本机服务（{url}）：{e.reason}"
            " —— 请确认生图服务已启动") from e
    try:
        return json.loads(body)
    except (TypeError, ValueError) as e:
        raise RuntimeError(f"对方返回的不是 JSON：{body[:400]}") from e


def imagegen_base() -> str:
    port = os.environ.get("HUB_IMAGEGEN_PORT") or paths.IMAGEGEN_PORT
    return f"http://127.0.0.1:{port}"


def manju_base() -> str:
    port = os.environ.get("HUB_MANJU_PORT") or paths.MANJU_PORT
    return f"http://127.0.0.1:{port}"


def novel_base() -> str:
    port = os.environ.get("HUB_NOVEL_PORT") or paths.NOVEL_PORT
    return f"http://127.0.0.1:{port}"


# ── 出图 ────────────────────────────────────────────────

def submit_image(*, prompt: str, out_dir: Path, engine: str = DEFAULT_ENGINE,
                 width: int = COVER_W, height: int = COVER_H,
                 steps: int = 0, negative: str = "",
                 seed: int = 0, filename_prefix: str = "novelpub") -> dict[str, Any]:
    """向 imagegen 提交一个出图任务（**异步**，立刻返回 job_id）。

    ★ 不阻塞 —— FLUX 要 5-12 分钟。
    """
    eng = ENGINES.get(engine) or ENGINES[DEFAULT_ENGINE]
    payload = {
        "mode": "t2i",
        "engine": engine,
        "prompt": prompt,
        "negative": negative,
        "width": int(width),
        "height": int(height),
        "steps": int(steps or eng["steps"]),
        "seed": int(seed or 0),
        "_title": filename_prefix,
    }
    res = _http_json(f"{imagegen_base()}/api/generate/job", payload)
    if not res.get("ok") or not res.get("job_id"):
        raise RuntimeError(f"生图服务没有接受任务：{res}")
    return {
        "job_id": str(res["job_id"]),
        "engine": engine,
        "engine_name": eng["name"],
        "expected_seconds": eng["seconds_per_image"],
        "width": int(width),
        "height": int(height),
        "out_dir": str(out_dir),
        "prompt": prompt,
    }


def poll_image(job_id: str) -> dict[str, Any]:
    """查一个出图任务的状态。"""
    res = _http_json(f"{imagegen_base()}/api/job?id={job_id}")
    job = res.get("job") or {}
    if not job:
        raise RuntimeError(f"生图任务查不到（可能已过期）：{job_id}")
    return {
        "job_id": job_id,
        "status": job.get("status", "unknown"),
        "stage": job.get("stage", ""),
        "progress": float(job.get("progress") or 0),
        "expected_seconds": int(job.get("expected_s") or 0),
        "elapsed_seconds": int(float(job.get("started_at") or time.time())
                               - float(job.get("created_at") or time.time())) if job.get("started_at") else 0,
        "error": str(job.get("error") or ""),
        "result": job.get("result") or {},
    }


def collect_image(job_info: dict[str, Any], dest_dir: Path,
                  name: str) -> dict[str, Any]:
    """把出图结果落到本任务目录（拷一份，别引用 imagegen 的缓存目录）。"""
    result = job_info.get("result") or {}
    src = result.get("file_path") or ""
    if not src or not Path(src).exists():
        raise RuntimeError(f"出图结果文件不存在：{src or '(空)'}")
    dest_dir.mkdir(parents=True, exist_ok=True)
    dest = dest_dir / name
    if Path(src).resolve() != dest.resolve():
        shutil.copy2(src, dest)
    return {
        "path": str(dest),
        "name": dest.name,
        "width": result.get("width"),
        "height": result.get("height"),
        "seed": result.get("seed"),
        "duration_ms": result.get("duration_ms"),
        "engine": job_info.get("engine"),
    }


# ── 文案 ────────────────────────────────────────────────

def build_cover_prompt(book: dict[str, Any], style_hint: str = "") -> str:
    """封面提示词（英文）。"""
    title = str(book.get("title") or "").strip()
    genre = str(book.get("genre") or "").strip()
    logline = str(book.get("logline") or "").strip()
    theme = str(book.get("theme") or "").strip()
    parts = [
        "novel cover artwork, vertical portrait composition, "
        "cinematic key art, dramatic lighting, rich atmosphere",
    ]
    if genre:
        parts.append(f"genre: {genre}")
    if theme:
        parts.append(f"theme: {theme}")
    if logline:
        parts.append(f"mood: {logline[:180]}")
    if style_hint:
        parts.append(style_hint)
    parts.append(
        "no text, no letters, no logo, no watermark, "
        "highly detailed, professional book cover illustration")
    return ", ".join(parts)


def build_summary_prompt(panel: dict[str, Any]) -> str:
    """摘要图提示词（英文）。"""
    img = str(panel.get("image_prompt") or "").strip()
    caption = str(panel.get("caption") or "").strip()
    parts = [img] if img else []
    if caption:
        # ★ 台词只作为「情绪/情境提示」喂给模型，**不让模型画文字**
        parts.append(f"expressive scene conveying: {caption[:180]}")
    parts.append("no text, no speech bubble, no watermark")
    return ", ".join(p for p in parts if p)


# ── 视频（漫画图 → 视频）────────────────────────────────

def build_video(*, images: list[str], out_dir: Path, title: str = "",
                 body: str = "", seconds_per_image: float = 3.0,
                 music_path: str = "") -> dict[str, Any]:
    """把漫画图序列做成竖版视频。

    ★ 优先调 manju 的装配能力（它有配音/字幕/拼接）；
      manju 不可用时**优雅降级**为 ffmpeg 直接拼接（图片 + 转场）。
    """
    out_dir.mkdir(parents=True, exist_ok=True)
    out = out_dir / "comic.mp4"
    existing = [p for p in images if p and Path(p).exists()]
    if not existing:
        raise RuntimeError("没有可用的漫画图，无法合成视频")

    try:
        return _build_video_manju(existing, out, title, body,
                                  seconds_per_image, music_path)
    except Exception as exc:  # noqa: BLE001
        print(f"[novel-pub] manju 装配不可用，降级到 ffmpeg：{exc}")
        return _build_video_ffmpeg(existing, out, seconds_per_image, music_path)


def _build_video_manju(images: list[str], out: Path, title: str,
                       body: str, spi: float, music_path: str) -> dict[str, Any]:
    """调 manju 的 HTTP 接口装配。"""
    payload = {
        "images": images,
        "output": str(out),
        "title": title,
        "body": body,
        "seconds_per_image": spi,
        "music": music_path,
    }
    res = _http_json(f"{manju_base()}/api/assemble", payload, timeout=300)
    if not res.get("ok"):
        raise RuntimeError(f"manju 装配失败：{res}")
    return {"path": str(out), "via": "manju", "detail": res}


def _build_video_ffmpeg(images: list[str], out: Path, spi: float,
                        music_path: str) -> dict[str, Any]:
    """降级方案：ffmpeg 把图片拼成竖版视频（zoompan 运镜）。"""
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        raise RuntimeError("找不到 ffmpeg，无法合成视频")
    tmp = out.parent / "_frames"
    tmp.mkdir(parents=True, exist_ok=True)
    parts: list[str] = []
    for i, img in enumerate(images):
        seg = tmp / f"seg{i}.mp4"
        cmd = [
            ffmpeg, "-y", "-loop", "1", "-i", img,
            "-t", str(spi),
            "-vf", f"scale=1080:1920:force_original_aspect_ratio=increase,"
                   f"crop=1080:1920,zoompan=z='min(zoom+0.0008,1.12)':"
                   f"d=1:s=1080x1920:fps=24",
            "-r", "24", "-pix_fmt", "yuv420p", "-c:v", "libx264",
            str(seg),
        ]
        subprocess.run(cmd, check=True, capture_output=True)
        parts.append(str(seg))

    inputs: list[str] = []
    for p in parts:
        inputs += ["-i", p]
    streams = "".join(f"[{i}:v]" for i in range(len(parts)))
    filt = (f"{streams}concat=n={len(parts)}:v=1:a=0[vout]")
    cmd = [ffmpeg, "-y"] + inputs + [
        "-filter_complex", filt, "-map", "[vout]", "-pix_fmt", "yuv420p",
        "-c:v", "libx264", str(out)]
    if music_path and Path(music_path).exists():
        cmd += ["-i", music_path, "-map", "0:v", "-map",
                f"{len(parts)}:a", "-c:a", "aac", "-shortest"]
    subprocess.run(cmd, check=True, capture_output=True)
    return {"path": str(out), "via": "ffmpeg", "images": len(images)}


# ── 配乐 ────────────────────────────────────────────────

def pick_music(out_dir: Path) -> dict[str, Any]:
    """配乐：优先用 manju 引擎里的素材库；没有就如实说「暂无配乐」。"""
    out_dir.mkdir(parents=True, exist_ok=True)
    engine = paths.MODULE_DIR.parent / "manju" / "engine" / "manju"
    for cand in sorted(engine.rglob("*.mp3")) + sorted(engine.rglob("*.wav")):
        dest = out_dir / cand.name
        shutil.copy2(cand, dest)
        return {"path": str(dest), "source": str(cand)}
    # 再找 manju 的 assets 目录
    assets = paths.MODULE_DIR.parent / "manju" / "assets"
    if assets.exists():
        for cand in sorted(assets.rglob("*.mp3")) + sorted(assets.rglob("*.wav")):
            dest = out_dir / cand.name
            shutil.copy2(cand, dest)
            return {"path": str(dest), "source": str(cand)}
    raise RuntimeError(
        "漫剧素材库里没有现成的配乐 —— 先去漫剧模块加素材，"
        "或手动放一个 mp3 到 data/novel_publisher/music/")
