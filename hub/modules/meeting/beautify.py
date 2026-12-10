#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""会议纪要 → 文档美化模块（★ 一键导出 PPT / Word / Excel ★）

用户原话：「增加会议纪要一键导入美化文档，进行 PPT/Word/Excel等整理输出」。

怎么接（★ 选型理由 ★）
----------------------
★ ★ ★ **meeting 转发调用 docbeautify 的 HTTP API** ★ ★ ★
—— 为什么不让前端直接调 docbeautify？★★ ★ ★
   ① **跨域**：★ 两个模块两个端口（8911 / 8924），★ 前端直连要处理 CORS，
      ★ 而且 **前端页面来源是 8911**，★ 直连 8924 会带 Origin 头，
      ★   ★ FastAPI 默认不放行 ★ ★ ★
   ② **下载**：★ docbeautify 的产物走 ``GET /api/download/{tid}``，
      ★ 前端直连要自己处理二进制流 + 文件名 ★ ★ ★
   ③ **一致性**：★ 会议纪要页面里已经有「导出 HTML / 导出 PDF / 保存并同步」
      这一排按钮，★ ★ ★ 转发能让它们**走同一套下载与提示逻辑** ★ ★ ★
—— 为什么不用「前端直连 + meeting 只给链接」？★★ ★ ★
   —— 那样 CORS 问题还在，★ 而且**用户体验割裂**（一个页面两套下载逻辑）★★ ★ ★

接口清单（★ docbeautify 的现成 API，★ 一行没改 ★）
--------------------------------------------------
    GET  /api/meta                        → 风格 / 汇报对象 / 输出格式清单
    POST /api/upload      (multipart)     → 上传 .md，★ 解析并建任务
    POST /api/generate                     → 按风格/对象/格式生成
    GET  /api/task?task_id=                → 查任务状态
    GET  /api/download/{tid}               → 下载成品

★ ★ ★ 关键点：★ 会议纪要本来就有 **Markdown**（``render.render_markdown``）★★ ★ ★
★ ★ ★ docbeautify 的 ``ALLOWED_INPUT_EXT`` 含 ``.md``，★ ★ ★
★ ★ ★ 所以**直接把纪要的 Markdown 传过去** ★ ★ ★
★ ★ ★ —— 不用另写一套「HTML → docbeautify」的转换器 ★ ★ ★
"""
from __future__ import annotations

import io
import json
import mimetypes
import os
import re
import urllib.error
import urllib.request
import uuid
from typing import Any

import mpaths


# ---------------------------------------------------------------------------
# ★ 跨模块地址（★ 从工作台 registry 读 ★）★★ ★ ★
# ---------------------------------------------------------------------------
def _registry_port(module_id: str, default: int) -> int:
    try:
        reg = mpaths.HUB_ROOT.parent / "registry.yaml"
        if not reg.exists():
            return default
        cur = None
        for line in reg.read_text(encoding="utf-8").splitlines():
            m = re.match(r"^-\s+id:\s*(\S+)\s*$", line)
            if m:
                cur = m.group(1)
                continue
            if cur == module_id:
                m2 = re.match(r"^\s+port:\s*(\d+)\s*$", line)
                if m2:
                    return int(m2.group(1))
    except Exception:      # noqa: BLE001
        pass
    return default


DOCBEAUTIFY_PORT = _registry_port("docbeautify", 8924)
DOCBEAUTIFY_BASE = "http://127.0.0.1:%d" % DOCBEAUTIFY_PORT

#: docbeautify 生成要跑 AI 重排提纲，★ 可能比较慢 ★
TIMEOUT_UPLOAD = 60
TIMEOUT_GENERATE = 600
TIMEOUT_DOWNLOAD = 120


def available() -> bool:
    st, _ = _get_json(DOCBEAUTIFY_BASE + "/health", timeout=4)
    return st == 200


def hint() -> str:
    """给界面看的提示（★ 服务没连上时说明白 ★）。"""
    if available():
        return ""
    return ("文档美化模块没连上（127.0.0.1:%d）。"
            "★ 在工作台里启动它，或检查端口 ★" % DOCBEAUTIFY_PORT)


# ---------------------------------------------------------------------------
# HTTP 小工具
# ---------------------------------------------------------------------------
def _get_json(url: str, timeout: int = 30) -> tuple[int, Any]:
    req = urllib.request.Request(url, method="GET")
    req.add_header("Accept", "application/json")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            body = resp.read().decode("utf-8", "replace")
            status = resp.status
    except urllib.error.HTTPError as e:
        try:
            body = e.read().decode("utf-8", "replace")
        except Exception:      # noqa: BLE001
            body = ""
        return e.code, body or ("HTTP %d" % e.code)
    except Exception as e:      # noqa: BLE001
        return 0, "NETWORK_ERROR: %s" % str(e)[:200]
    try:
        return status, json.loads(body)
    except Exception:          # noqa: BLE001
        return status, body


def _post_json(url: str, payload: Any, timeout: int = 60) -> tuple[int, Any]:
    data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(url, data=data, method="POST")
    req.add_header("Content-Type", "application/json; charset=utf-8")
    req.add_header("Accept", "application/json")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            body = resp.read().decode("utf-8", "replace")
            status = resp.status
    except urllib.error.HTTPError as e:
        try:
            body = e.read().decode("utf-8", "replace")
        except Exception:      # noqa: BLE001
            body = ""
        return e.code, body or ("HTTP %d" % e.code)
    except Exception as e:      # noqa: BLE001
        return 0, "NETWORK_ERROR: %s" % str(e)[:200]
    try:
        return status, json.loads(body)
    except Exception:          # noqa: BLE001
        return status, body


def _post_multipart(url: str, filename: str, content: bytes,
                    fields: dict[str, str], timeout: int = 60) -> tuple[int, Any]:
    """发 multipart/form-data（★ 手工拼，★ 不引第三方依赖 ★）。"""
    boundary = "----AIHubMeeting%s" % uuid.uuid4().hex[:12]
    buf = io.BytesIO()

    def _w(s: str):
        buf.write(s.encode("utf-8"))

    for k, v in (fields or {}).items():
        _w("--%s\r\n" % boundary)
        _w('Content-Disposition: form-data; name="%s"\r\n\r\n' % k)
        _w("%s\r\n" % v)
    ctype = mimetypes.guess_type(filename)[0] or "text/markdown"
    _w("--%s\r\n" % boundary)
    _w('Content-Disposition: form-data; name="file"; filename="%s"\r\n'
       % os.path.basename(filename))
    _w("Content-Type: %s\r\n\r\n" % ctype)
    buf.write(content)
    _w("\r\n--%s--\r\n" % boundary)

    data = buf.getvalue()
    req = urllib.request.Request(url, data=data, method="POST")
    req.add_header("Content-Type",
                   "multipart/form-data; boundary=%s" % boundary)
    req.add_header("Accept", "application/json")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            body = resp.read().decode("utf-8", "replace")
            status = resp.status
    except urllib.error.HTTPError as e:
        try:
            body = e.read().decode("utf-8", "replace")
        except Exception:      # noqa: BLE001
            body = ""
        return e.code, body or ("HTTP %d" % e.code)
    except Exception as e:      # noqa: BLE001
        return 0, "NETWORK_ERROR: %s" % str(e)[:200]
    try:
        return status, json.loads(body)
    except Exception:          # noqa: BLE001
        return status, body


def _download(url: str, timeout: int = TIMEOUT_DOWNLOAD
              ) -> tuple[int, bytes, str]:
    """下载二进制产物，返回 (status, bytes, content-type)。"""
    req = urllib.request.Request(url, method="GET")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.status, resp.read(), (resp.headers.get("Content-Type")
                                              or "application/octet-stream")
    except urllib.error.HTTPError as e:
        try:
            return e.code, e.read(), "application/octet-stream"
        except Exception:      # noqa: BLE001
            return e.code, b"", "application/octet-stream"
    except Exception as e:      # noqa: BLE001
        return 0, str(e)[:200].encode("utf-8"), "text/plain; charset=utf-8"


# ---------------------------------------------------------------------------
# 对外主接口
# ---------------------------------------------------------------------------
def meta() -> dict[str, Any]:
    """文档美化的能力清单（★ 风格 / 汇报对象 / 输出格式 ★）。"""
    st, body = _get_json(DOCBEAUTIFY_BASE + "/api/meta", timeout=15)
    if st != 200:
        return {"ok": False, "error": hint() or ("读取失败：%s" % _err(body))}
    return {"ok": True, **(body if isinstance(body, dict) else {})}


def beautify(markdown: str, title: str = "", style_key: str = "business",
             audience: str = "leader", out_format: str = "pptx",
             anti_ai: bool = True, settings: dict[str, Any] | None = None,
             on_step=None) -> dict[str, Any]:
    """把一段 Markdown 送进文档美化，产出成品。

    返回 ``{"ok", "task_id", "download_url", "filename", "source", ...}``。

    ★ ★ ★ 三步：★ upload → generate → download ★ ★ ★
    ★ ★ ★ 全部调 docbeautify 的现成接口，★ ★ ★
    ★ ★ ★ **不调它底层的 cap_excel / pptx_* 模块**（★ 那是它内部实现，★ 不该被外部直接调 ★）★★ ★ ★
    """
    md = (markdown or "").strip()
    if not md:
        return {"ok": False, "error": "没有内容可以导出"}

    def _say(msg: str):
        if callable(on_step):
            try:
                on_step(msg)
            except Exception:      # noqa: BLE001
                pass

    # ── ① upload ──
    _say("上传纪要草稿…")
    fname = "%s.md" % re.sub(r"[^\w一-龥.-]+", "_", (title or "会议纪要"))[:40]
    st, body = _post_multipart(
        DOCBEAUTIFY_BASE + "/api/upload", fname, md.encode("utf-8"),
        {"audience": audience, "style_key": style_key, "out_format": out_format},
        timeout=TIMEOUT_UPLOAD)
    if st != 200:
        return {"ok": False, "error": "上传失败：%s" % _err(body)}
    if not isinstance(body, dict) or not body.get("task_id"):
        return {"ok": False, "error": "上传失败：%s" % _err(body)}
    tid = int(body["task_id"])

    # ── ② generate ──
    _say("按「%s / %s」重排并生成…" % (style_key, audience))
    payload = {"task_id": tid, "style_key": style_key, "audience": audience,
               "out_format": out_format, "anti_ai": bool(anti_ai)}
    if settings:
        payload["settings"] = settings
    st, body = _post_json(DOCBEAUTIFY_BASE + "/api/generate", payload,
                           timeout=TIMEOUT_GENERATE)
    if st != 200:
        return {"ok": False, "error": "生成失败：%s" % _err(body), "task_id": tid}
    if isinstance(body, dict) and body.get("ok") is False:
        return {"ok": False, "error": str(body.get("message")
                                          or body.get("error") or "生成失败"),
                "task_id": tid}

    # ── ③ download ──
    _say("下载成品…")
    ext = {"pptx": "pptx", "docx": "docx", "xlsx": "xlsx",
           "html": "html"}.get(out_format, out_format)
    dl_name = "%s.%s" % (re.sub(r"[^\w一-龥.-]+", "_", (title or "会议纪要"))[:40],
                         ext)
    url = DOCBEAUTIFY_BASE + "/api/download/%d" % tid
    st, data, ctype = _download(url)
    if st != 200 or not data:
        return {"ok": False, "error": "下载失败：%s" % _err(data[:120]),
                "task_id": tid}

    return {
        "ok": True,
        "task_id": tid,
        "filename": dl_name,
        "content_type": ctype,
        "size": len(data),
        # ★ 产物直接给前端下载，★ 不用再让浏览器去 8924 拿 ★ ★ ★
        "content": data,
        "source": body if isinstance(body, dict) else {},
    }


def _err(body: Any) -> str:
    if isinstance(body, dict):
        d = body.get("detail")
        if isinstance(d, list) and d:
            return str(d[0].get("msg") or d[0])[:200]
        return str(body.get("message") or body.get("error") or body)[:200]
    return str(body)[:200]
