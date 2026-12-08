#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""MiniMax H3 视频生成客户端（异步 API）。

用户诉求（2026-12-05）：
    「快速视频、**minimax H3 的极高标准视频**」

★ 为什么单独一个模块：
  - `hub/ai.py` 里的 MiniMax 只有**文本**（Anthropic 兼容层 /v1/messages）
  - H3 是**视频**模型，端点是 `POST /v2/video_generation`（与文本完全不同的协议）
  - 视频侧（漫剧）此前**只走本地 Wan2.2**，没有接 H3

★ 实测结论（2026-12-05 本机跑通）：
  - 端点：`POST https://api.minimaxi.com/v2/video_generation`
  - 查询：`GET  https://api.minimaxi.com/v2/query/video_generation?task_id=<id>`
  - ★ 必须用 ``content`` 数组（不是老版的 ``prompt`` 字段）
  - ★ 768P / 4 秒 / 16:9 → **82 秒出片**，产物**带原生音轨**
  - 老端点 ``/v1/video_generation`` 会回「该模型请使用 /v2/video_generation 接口」

★ 密钥来源：``data/.env`` 的 ``MINIMAX_API_KEY``（国际站）或
  ``MINIMAX_CN_API_KEY``（国内站）。
"""
from __future__ import annotations

import json
import os
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

# ---------------------------------------------------------------- 常量

INTL_BASE = "https://api.minimaxi.com"
CN_BASE = "https://api.minimax.cn"

#: H3 系列模型（实测国际站 /v1/models 不列视频模型 → 只能按文档硬编码）
H3_MODELS = {
    "h3": "MiniMax-H3",
    "h3_highspeed": "MiniMax-H3-Highspeed",
    "h3_lite": "MiniMax-H3-Lite",
    "h3_max": "MiniMax-H3-Max",
    "h3_max_turbo": "MiniMax-H3-Max-Turbo",
}

#: 支持的分辨率档位
RESOLUTIONS = ("480P", "768P", "1080P", "2K", "4K")

#: 支持的画幅
RATIOS = ("adaptive", "21:9", "16:9", "4:3", "1:1", "3:4", "9:16")


class H3Error(RuntimeError):
    """H3 调用失败。"""


# ---------------------------------------------------------------- 凭据

def _load_env() -> None:
    """把 ``data/.env`` 里的键读进 os.environ（不覆盖已有值）。"""
    env_path = Path(__file__).resolve().parents[1] / "data" / ".env"
    if not env_path.exists():
        return
    try:
        for line in env_path.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            k, v = line.split("=", 1)
            os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))
    except Exception:       # noqa: BLE001
        pass


def _api_key(prefer_cn: bool = False) -> tuple[str, str]:
    """返回 (base_url, api_key)。两个站都试。"""
    _load_env()
    order = (("MINIMAX_CN_API_KEY", CN_BASE), ("MINIMAX_API_KEY", INTL_BASE))
    if prefer_cn:
        order = order[::-1]
    for name, base in order:
        key = (os.environ.get(name) or "").strip()
        if key:
            return base, key
    raise H3Error(
        "没找到 MiniMax API Key —— 请在 data/.env 里配置 "
        "MINIMAX_API_KEY（国际站）或 MINIMAX_CN_API_KEY（国内站）")


def available() -> bool:
    """本机是否配了 MiniMax 密钥。"""
    try:
        _api_key()
        return True
    except H3Error:
        return False


# ---------------------------------------------------------------- 素材

def image_to_data_url(path: Path | str) -> str:
    """★ 把本地图片转成 **data URL**（base64 内联）。

    ★★ 为什么需要它（2026-12-05 实测文档）：
      H3 是云端 API，``image_url`` 需要**公网可访问的 URL**；
      但官方文档明确支持 **URL 或 base64** 两种形式
      → ★ 所以本地关键帧直接 base64 内联即可，**不需要公网图床**。
      ★ 限制：图片单张 ≤30MB，宽高 256~5760。
    """
    import base64
    import mimetypes

    p = Path(path)
    if not p.exists():
        raise H3Error(f"图片不存在：{p}")
    size = p.stat().st_size
    if size > 30 * 1024 * 1024:
        raise H3Error(f"图片超过 30MB 上限：{p.name}（{size/1048576:.1f}MB）")
    mime = mimetypes.guess_type(p.name)[0] or "image/png"
    b64 = base64.b64encode(p.read_bytes()).decode("ascii")
    return f"data:{mime};base64,{b64}"


def upload_file(path: Path | str, *, purpose: str = "t2a_async_input",
                prefer_cn: bool = False) -> str:
    """把本地文件上传到 MiniMax，返回 file_id。

    ★ 端点：``POST /v1/files/upload``（multipart/form-data）
    ★ 上传后可把 ``mm_file://<file_id>`` 传给 H3 的 content。
    """
    base, key = _api_key(prefer_cn)
    p = Path(path)
    boundary = "----AIHubH3Boundary7MA4YWxkTrZu0gW"
    body = bytearray()
    body += f"--{boundary}\r\n".encode()
    body += (f'Content-Disposition: form-data; name="purpose"\r\n\r\n'
             f"{purpose}\r\n").encode()
    body += f"--{boundary}\r\n".encode()
    body += (f'Content-Disposition: form-data; name="file"; '
             f'filename="{p.name}"\r\n'
             f"Content-Type: application/octet-stream\r\n\r\n").encode()
    body += p.read_bytes()
    body += f"\r\n--{boundary}--\r\n".encode()

    req = urllib.request.Request(
        f"{base}/v1/files/upload", data=bytes(body),
        headers={"Authorization": f"Bearer {key}",
                 "Content-Type": f"multipart/form-data; boundary={boundary}"})
    try:
        with urllib.request.urlopen(req, timeout=300) as r:
            d = json.loads(r.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        raise H3Error(f"H3 上传 HTTP {e.code}：{e.read()[:300].decode('utf-8', 'replace')}") from e
    except Exception as e:      # noqa: BLE001
        raise H3Error(f"H3 上传失败：{e}") from e
    fid = str((d.get("file") or {}).get("file_id") or d.get("file_id") or "")
    if not fid:
        raise H3Error(f"H3 上传没返回 file_id：{json.dumps(d, ensure_ascii=False)[:300]}")
    return fid


# ---------------------------------------------------------------- 请求

def _post(url: str, key: str, body: dict[str, Any],
          timeout: int = 60) -> dict[str, Any]:
    req = urllib.request.Request(
        url, data=json.dumps(body).encode("utf-8"),
        headers={"Authorization": f"Bearer {key}",
                 "Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return json.loads(r.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        body_txt = e.read()[:400].decode("utf-8", errors="replace")
        raise H3Error(f"H3 HTTP {e.code}：{body_txt}") from e
    except Exception as e:      # noqa: BLE001
        raise H3Error(f"H3 请求失败：{e}") from e


def _get(url: str, key: str, timeout: int = 30) -> dict[str, Any]:
    req = urllib.request.Request(url, headers={"Authorization": f"Bearer {key}"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return json.loads(r.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        raise H3Error(f"H3 查询 HTTP {e.code}：{e.read()[:300].decode('utf-8', 'replace')}") from e
    except Exception as e:      # noqa: BLE001
        raise H3Error(f"H3 查询失败：{e}") from e


# ---------------------------------------------------------------- 核心

def _as_url(value: str | Path) -> str:
    """★ 本地路径 → data URL（base64）；已经是 URL 就原样返回。

    ★ H3 文档明确支持 base64 内联 → ★ 不需要公网图床。
    """
    v = str(value)
    if v.startswith(("http://", "https://", "data:", "mm_file://")):
        return v
    return image_to_data_url(v)


def submit(
    prompt: str,
    *,
    model: str = "MiniMax-H3",
    resolution: str = "768P",
    duration: int = 5,
    ratio: str = "16:9",
    first_frame_url: str | None = None,
    last_frame_url: str | None = None,
    generate_audio: bool = True,
    prefer_cn: bool = False,
) -> str:
    """提交一个 H3 视频任务，返回 task_id。

    ★ ``prompt`` 是**必填**（H3 要求非空文字）。
    ★ 图生视频（首帧 / 尾帧）走 ``content`` 里的 image_url。
    """
    base, key = _api_key(prefer_cn)
    resolution = str(resolution or "768P").upper()
    if resolution not in RESOLUTIONS:
        raise H3Error(f"不支持的分辨率 {resolution}（可选：{'/'.join(RESOLUTIONS)}）")
    if str(ratio) not in RATIOS:
        raise H3Error(f"不支持的画幅 {ratio}（可选：{'/'.join(RATIOS)}）")

    content: list[dict[str, Any]] = [{"type": "text", "text": str(prompt).strip()}]
    if first_frame_url:
        # ★ role 必填（★ 不给就报 content[1].role 不能为空）
        content.append({"type": "image_url", "role": "first_frame",
                        "image_url": {"url": _as_url(first_frame_url)}})
    if last_frame_url:
        # ★★★ 2026-12-06 实测：★ 尾帧（content[1]）**必须带 role 字段**，
        #   否则 H3 报 400：「content[1].role 不能为空 (2013)」
        #   → 首帧（content[1] 位）没这要求？—— 有首帧时尾帧变成 content[2]，
        #     但**每个 image_url 都带 role** 最保险（首帧也补上）
        content.append({"type": "image_url", "role": "last_frame",
                        "image_url": {"url": _as_url(last_frame_url)}})

    body: dict[str, Any] = {
        "model": model,
        "content": content,
        "duration": int(duration),
        "resolution": resolution,
        "generate_audio": bool(generate_audio),
    }
    # ★ 有图片素材时比例可省（adaptive）；文生视频**必须**指定具体比例
    if first_frame_url or last_frame_url:
        body["ratio"] = "adaptive" if ratio == "adaptive" else ratio
    else:
        if ratio == "adaptive":
            raise H3Error("文生视频必须指定具体画幅（不能用 adaptive）")
        body["ratio"] = ratio

    d = _post(f"{base}/v2/video_generation", key, body)
    tid = str(d.get("task_id") or "")
    if not tid:
        raise H3Error(f"H3 没返回 task_id：{json.dumps(d, ensure_ascii=False)[:300]}")
    return tid


def query(task_id: str, *, prefer_cn: bool = False) -> dict[str, Any]:
    """查询任务状态（★ 返回**属于本 task_id** 的那一条）。

    ★★★ 坑（2026-12-06 实测）：`/v2/query/video_generation?task_id=<id>`
    ★ 返回的是**任务列表**（items 数组，按创建时间排序），
    ★ **不是**只返回这一个任务 —— ★ 直接取 items[0] 会拿到**最新的那个任务**。
    ★ 后果：连续生成多个镜头时，每个镜头都下载了**同一个**（最后一个）视频，
    ★ ★ 实测 S01~S04 的 md5 完全相同。
    ✓ 修法：按 id 字段精确匹配；匹配不到再退回 items[0]。
    """
    base, key = _api_key(prefer_cn)
    d = _get(f"{base}/v2/query/video_generation?task_id={task_id}", key)
    items = d.get("items") or []
    for it in items:
        if str(it.get("id") or "") == str(task_id):
            return it
    # ★ 兜底：有些部署只返回这一条
    if len(items) == 1:
        return items[0]
    return {}


def wait(task_id: str, *, timeout: int = 1800, poll: int = 10,
         on_progress=None, prefer_cn: bool = False) -> dict[str, Any]:
    """轮询到任务结束，返回最终 item（含 content.url）。"""
    t0 = time.time()
    while True:
        item = query(task_id, prefer_cn=prefer_cn)
        st = str(item.get("status") or "")
        if on_progress:
            try:
                on_progress(st)
            except Exception:   # noqa: BLE001
                pass
        if st == "succeeded":
            return item
        if st in ("failed", "error", "cancelled"):
            raise H3Error(f"H3 任务 {st}：{json.dumps(item, ensure_ascii=False)[:300]}")
        if time.time() - t0 > timeout:
            raise H3Error(f"H3 任务超时（{timeout}s），当前状态 {st}")
        time.sleep(poll)


def download(task_id: str, out_path: Path, *, prefer_cn: bool = False) -> Path:
    """等任务完成并把 mp4 下载到 ``out_path``。"""
    item = wait(task_id, prefer_cn=prefer_cn)
    url = str((item.get("content") or {}).get("url") or "")
    if not url:
        raise H3Error(f"H3 任务完成但没返回视频 URL：{json.dumps(item, ensure_ascii=False)[:300]}")
    out_path.parent.mkdir(parents=True, exist_ok=True)
    with urllib.request.urlopen(url, timeout=600) as r, open(out_path, "wb") as f:
        while True:
            chunk = r.read(262144)
            if not chunk:
                break
            f.write(chunk)
    return out_path


def generate(
    prompt: str,
    out_path: Path,
    *,
    model: str = "MiniMax-H3",
    resolution: str = "768P",
    duration: int = 5,
    ratio: str = "16:9",
    first_frame_url: str | None = None,
    last_frame_url: str | None = None,
    generate_audio: bool = True,
    prefer_cn: bool = False,
    on_progress=None,
) -> Path:
    """一步到位：提交 → 等待 → 下载。"""
    tid = submit(
        prompt, model=model, resolution=resolution, duration=duration,
        ratio=ratio, first_frame_url=first_frame_url,
        last_frame_url=last_frame_url, generate_audio=generate_audio,
        prefer_cn=prefer_cn)
    return download(tid, out_path, prefer_cn=prefer_cn)
