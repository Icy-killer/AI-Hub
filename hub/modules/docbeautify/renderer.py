"""文档美化 · 渲染与 AI 检验。

**环境探测**
------------
★ **动态探测**（2026-12-06 改）：环境说明不再写死日期。
真实探测逻辑在 ``env_probe.py``，``probe_env()`` 只是它的薄封装。
每次调用都重新探一遍，探到的结果带版本号、带每种格式的能力判定、
带「缺什么就给什么命令」的修复建议。

工具链（由 ``env_probe.probe()`` 运行时给出，不写死）：

====================  ==============================================
工具                    用途
====================  ==============================================
``soffice``/``libreoffice``  LibreOffice → PDF → PNG：最准，**一次出全部页**
``pdftoppm``            PDF → PNG（PyMuPDF 的备用路径）
``PyMuPDF`` (fitz)      PDF → PNG（首选路径）
``playwright`` + chromium  HTML → 逐页截图
macOS ``qlmanage``      兜底：pptx 逐页切片渲染
                        （**只出第 1 页**是 docx/xlsx 的限制）
macOS ``cupsfilter``    兜底（不认 Office 的 MIME，实际不可用）
====================  ==============================================

**渲染策略（按优先级自动降级）**
--------------------------------
1. **LibreOffice**（``soffice``）→ PDF → PNG：最准，能一次出全部页。
2. **qlmanage 单页切片**：把 pptx 按页拆成单页文件（改 XML + 关系表），
   每页跑一次 ``qlmanage -t``。得到的是**真实 PPT 渲染**，
   不是我自己画的示意图 —— 文字挤占这类问题只有真实渲染才看得出来。
3. **HTML 输出** → Playwright 逐页截图：能出全部页，版式与最终 HTML 一致。
4. **降级**：只做文本/结构校验，并明确告诉用户为什么没截图。

**AI 检验**
----------
``hub.ai`` 的 ``ChatMessage.with_images`` 支持多模态。实测 MiniMax-M3
（Anthropic 兼容通道）能正确读出图片里的文字，bailian 的 qwen3-coder-flash
不行（纯文本模型）。所以视觉检验走 minimax-cn。
"""
from __future__ import annotations

import asyncio
import json
import os
import re
import shutil
import subprocess
import sys
import zipfile
from typing import Any

from . import paths as db_paths


# ================================================================
# 一、环境探测
# ================================================================
def probe_env() -> dict[str, Any]:
    """探测渲染工具链，返回给 UI 显示。

    ★ 2026-12-06：改成**动态探测**（每次调用真探一次）。
      原来这里只判断「可执行文件在不在」，而且模块文档写死了
      「2026-12-01 实测 soffice 没装」—— 那句话会骗人。
      → 真正的探测逻辑搬到 ``env_probe.py``：带版本号、带每种格式
        的能力判定、带「缺什么给什么命令」的修复建议。
      本函数保留旧字段名（``soffice`` / ``renderer`` / ``note`` …）以兼容
      已有调用方，同时把新字段一起带出来。
    """
    from . import env_probe

    full = env_probe.probe()
    env: dict[str, Any] = {
        # ---- 兼容旧字段 ----
        "soffice": full["soffice"],
        "pdftoppm": full["pdftoppm"],
        "pymupdf": full["pymupdf"],
        "qlmanage": full["qlmanage"],
        "cupsfilter": full["cupsfilter"],
        "playwright": full["playwright"],
        "chromium": full["chromium"],
        "renderer": full["renderer"],
        "note": full["note"],
        # ---- 新增字段 ----
        "soffice_version": full["soffice_version"],
        "libs": full["libs"],
        "formats": full["formats"],
        "repair": full["repair"],
        "probed_at": full["probed_at"],
        "probe_seconds": full["probe_seconds"],
    }
    return env


def _which(cmd: str) -> str:
    return shutil.which(cmd) or ""


def _has_module(name: str) -> bool:
    try:
        __import__(name)
        return True
    except Exception:       # noqa: BLE001
        return False


def _chromium_dir() -> str:
    import glob
    base = os.path.expanduser("~/Library/Caches/ms-playwright")
    hits = sorted(glob.glob(os.path.join(base, "chromium-*")))
    return hits[-1] if hits else ""


# ================================================================
# 二、渲染：把成品变成逐页 PNG
# ================================================================
def render_pages(out_path: str, out_format: str, work_dir: str) -> dict[str, Any]:
    """把成品渲染成逐页 PNG。

    返回 ``{"ok":bool, "pages":[{"path":..., "index":n}], "renderer":..., "note":...}``
    """
    env = probe_env()
    fmt = (out_format or "").lower()
    os.makedirs(work_dir, exist_ok=True)

    if fmt == "html":
        return _render_html_pages(out_path, work_dir, env)
    if fmt in ("pptx", "docx", "xlsx"):
        if env["renderer"] == "libreoffice":
            r = _render_via_libreoffice(out_path, work_dir, fmt)
            if r.get("ok"):
                return r
        if env["renderer"] in ("qlmanage", "playwright"):
            if fmt == "pptx":
                r = _render_pptx_qlmanage(out_path, work_dir)
                if r.get("ok"):
                    return r
            # docx/xlsx 的 qlmanage 只出第 1 页 —— 用 LibreOffice 才行
            return {"ok": False, "pages": [], "renderer": env["renderer"],
                    "note": ("qlmanage 只能渲染 Office 文档的第 1 页，"
                             "无法逐页截图。"
                             "建议输出 HTML 格式（Playwright 可逐页截图），"
                             "或安装 LibreOffice 后重试。")}
        return {"ok": False, "pages": [], "renderer": "none",
                "note": env["note"]}
    return {"ok": False, "pages": [], "renderer": "none",
            "note": f"不支持渲染的格式 {fmt}"}


# ---- LibreOffice 路径 ----
def _render_via_libreoffice(out_path: str, work_dir: str, fmt: str) -> dict[str, Any]:
    # ★ 用 env_probe 的发现逻辑（会扫 /Applications/LibreOffice.app/…）
    #   —— 原来只用 shutil.which()，PATH 里没有 soffice 时永远找不到。
    from . import env_probe
    soffice = env_probe._find_soffice()
    if not soffice:
        return {"ok": False, "pages": [], "note": "没有 soffice"}
    try:
        subprocess.run(
            [soffice, "--headless", "--convert-to", "pdf",
             "--outdir", work_dir, out_path],
            check=True, timeout=180, capture_output=True)
    except (subprocess.SubprocessError, OSError) as e:
        return {"ok": False, "pages": [], "note": f"LibreOffice 转换失败：{e}"}
    pdf = os.path.join(
        work_dir, os.path.splitext(os.path.basename(out_path))[0] + ".pdf")
    if not os.path.exists(pdf):
        return {"ok": False, "pages": [], "note": "LibreOffice 没产出 PDF"}
    return _pdf_to_png(pdf, work_dir)


def _pdf_to_png(pdf: str, work_dir: str) -> dict[str, Any]:
    # ★ 2026-12-07：★ fitz 已废弃（★ 会打 FutureWarning）→ ★ 用官方新名 pymupdf
    if _has_module("pymupdf") or _has_module("fitz"):
        try:
            try:
                import pymupdf as _mupdf
            except ImportError:      # noqa: BLE001 —— ★ 老环境只有 fitz
                import fitz as _mupdf
            doc = _mupdf.open(pdf)
            pages = []
            for i, page in enumerate(doc):
                pm = page.get_pixmap(dpi=130)
                p = os.path.join(work_dir, f"page-{i+1:03d}.png")
                pm.save(p)
                pages.append({"path": p, "index": i + 1})
            doc.close()
            return {"ok": True, "pages": pages, "renderer": "pymupdf",
                    "note": f"PDF 逐页渲染，共 {len(pages)} 页"}
        except Exception as e:      # noqa: BLE001
            last = f"PyMuPDF 渲染失败：{e}"
    else:
        last = "没有 PyMuPDF"
    if _which("pdftoppm"):
        try:
            subprocess.run(["pdftoppm", "-png", "-r", "130", pdf,
                            os.path.join(work_dir, "page")],
                           check=True, timeout=180, capture_output=True)
            files = sorted(f for f in os.listdir(work_dir)
                           if f.startswith("page") and f.endswith(".png"))
            pages = [{"path": os.path.join(work_dir, f), "index": i + 1}
                     for i, f in enumerate(files)]
            if pages:
                return {"ok": True, "pages": pages, "renderer": "pdftoppm",
                        "note": f"PDF 逐页渲染，共 {len(pages)} 页"}
        except (subprocess.SubprocessError, OSError) as e:
            last = f"pdftoppm 失败：{e}"
    return {"ok": False, "pages": [], "renderer": "none", "note": last}


# ---- qlmanage：pptx 按页切片后逐页渲染 ----
def _render_pptx_qlmanage(out_path: str, work_dir: str) -> dict[str, Any]:
    """把 pptx 拆成单页文件，逐页 qlmanage。

    做法：复制一份 zip，把要保留的 slide 从 ``presentation.xml`` 的
    ``sldIdLst`` 里摘掉，再删掉其他 slide 部件和它们的 rels。
    """
    ql = _which("qlmanage")
    if not ql:
        return {"ok": False, "pages": [], "note": "没有 qlmanage"}
    os.makedirs(work_dir, exist_ok=True)
    try:
        slides = list_pptx_slide_parts(out_path)
    except Exception as e:      # noqa: BLE001
        return {"ok": False, "pages": [], "note": f"读 pptx 结构失败：{e}"}
    if not slides:
        return {"ok": False, "pages": [], "note": "pptx 里没有找到幻灯片"}

    pages: list[dict[str, Any]] = []
    notes: list[str] = []
    for idx, part in enumerate(slides, start=1):
        one = os.path.join(work_dir, f"slice-{idx:03d}.pptx")
        try:
            _write_single_slide_pptx(out_path, one, part)
        except Exception as e:      # noqa: BLE001
            notes.append(f"第 {idx} 页切片失败：{e}")
            continue
        png = os.path.join(work_dir, f"page-{idx:03d}.png")
        try:
            subprocess.run([ql, "-t", "-s", "1600", "-o", work_dir, one],
                           check=False, timeout=90, capture_output=True)
        except (subprocess.SubprocessError, OSError) as e:
            notes.append(f"第 {idx} 页渲染失败：{e}")
            continue
        produced = os.path.join(work_dir, f"slice-{idx:03d}.pptx.png")
        if os.path.exists(produced):
            if os.path.exists(png):
                os.remove(png)
            os.replace(produced, png)
            pages.append({"path": png, "index": idx})
        else:
            notes.append(f"第 {idx} 页没出图")
    if not pages:
        return {"ok": False, "pages": [],
                "note": "qlmanage 逐页渲染全部失败：" + "；".join(notes[:3])}
    return {"ok": True, "pages": pages, "renderer": "qlmanage",
            "note": f"qlmanage 逐页渲染，共 {len(pages)} 页"}


def list_pptx_slide_parts(pptx_path: str) -> list[str]:
    """按顺序返回 pptx 里的 slide 部件名（ppt/slides/slideN.xml）。"""
    from xml.etree import ElementTree as ET

    NS = {
        "p": "http://schemas.openxmlformats.org/presentationml/2006/main",
        "r": "http://schemas.openxmlformats.org/officeDocument/2006/relationships",
        "rel": "http://schemas.openxmlformats.org/package/2006/relationships",
    }
    with zipfile.ZipFile(pptx_path) as z:
        pres = ET.fromstring(z.read("ppt/presentation.xml"))
        rels = ET.fromstring(z.read("ppt/_rels/presentation.xml.rels"))
        relmap = {r.get("Id"): r.get("Target")
                  for r in rels.findall("rel:Relationship", NS)}
        out: list[str] = []
        lst = pres.find("p:sldIdLst", NS)
        if lst is None:
            return out
        for sid in lst.findall("p:sldId", NS):
            rid = sid.get(f"{{{NS['r']}}}id")
            target = relmap.get(rid, "")
            if not target:
                continue
            target = target.replace("../", "ppt/")
            if not target.startswith("ppt/"):
                target = "ppt/" + target.lstrip("/")
            if target in z.namelist():
                out.append(target)
        return out


def _resolve_rel_target(base_dir: str, target: str) -> str:
    """把 .rels 里的相对 Target 解析成 zip 内的完整部件名。

    ``base_dir`` 是 .rels 所在部件的目录（例如 ``ppt``）。
    ``ppt/_rels/presentation.xml.rels`` 里的 ``slides/slide1.xml``
    → ``ppt/slides/slide1.xml``；``../docProps/app.xml``
    → ``docProps/app.xml``。
    """
    parts = [p for p in base_dir.split("/") if p]
    for seg in target.split("/"):
        if seg in ("", "."):
            continue
        if seg == "..":
            if parts:
                parts.pop()
            continue
        parts.append(seg)
    return "/".join(parts)


def _write_single_slide_pptx(src: str, dst: str, keep_part: str) -> None:
    """写出一个只含 ``keep_part`` 这一页的 pptx（其余页从 sldIdLst 摘掉）。"""
    from xml.etree import ElementTree as ET

    NS_P = "http://schemas.openxmlformats.org/presentationml/2006/main"
    NS_R = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
    NS_REL = "http://schemas.openxmlformats.org/package/2006/relationships"
    ET.register_namespace("p", NS_P)
    ET.register_namespace("r", NS_R)
    ET.register_namespace("", NS_REL)

    with zipfile.ZipFile(src) as zin:
        names = zin.namelist()
        blobs = {n: zin.read(n) for n in names}

    # 找 presentation.xml.rels 里各 slide 的 rId
    rels = ET.fromstring(blobs["ppt/_rels/presentation.xml.rels"])
    rid_to_target: dict[str, str] = {}
    for r in rels.findall(f"{{{NS_REL}}}Relationship"):
        rid_to_target[r.get("Id", "")] = r.get("Target", "")

    pres = ET.fromstring(blobs["ppt/presentation.xml"])
    sldlst = pres.find(f"{{{NS_P}}}sldIdLst")
    if sldlst is None:
        raise ValueError("presentation.xml 里没有 sldIdLst")
    keep_rid = None
    for sid in list(sldlst):
        rid = sid.get(f"{{{NS_R}}}id")
        target = rid_to_target.get(rid, "")
        norm = ("ppt/" + target.replace("../", "")) if not target.startswith("ppt/") \
            else target.replace("../", "")
        if norm == keep_part:
            keep_rid = rid
        else:
            sldlst.remove(sid)

    # 从 rels 里去掉「其他幻灯片」的关系。
    # ★ 只能按 Type 判断 —— 用 Target 里含 "slide" 判断会误伤
    #   slideMaster / slideLayout（它们的名字里也有 slide）。
    SLIDE_REL = ("http://schemas.openxmlformats.org/officeDocument/2006/"
                 "relationships/slide")
    for r in list(rels.findall(f"{{{NS_REL}}}Relationship")):
        rtype = (r.get("Type") or "").rstrip("/")
        if rtype == SLIDE_REL and r.get("Id") != keep_rid:
            rels.remove(r)

    blobs["ppt/presentation.xml"] = ET.tostring(pres, encoding="UTF-8",
                                                xml_declaration=True)
    blobs["ppt/_rels/presentation.xml.rels"] = ET.tostring(
        rels, encoding="UTF-8", xml_declaration=True)

    # ★ 关键（实测）：**不要删掉其他 slide 的部件**。
    #   macOS QuickLook 遇到「声明了但文件不存在」的部件会**卡死**（不是报错，
    #   是 qlmanage 一直不返回，进程被 timeout 杀掉）。
    #   正确做法：只把 sldIdLst 里其他页摘掉 + 把对应的 Relationship 删掉，
    #   其余部件（slide2.xml / slide3.xml / 它们的 rels / Content_Types 里的
    #   Override）**原样保留** —— 变成「孤儿部件」，QuickLook 能正常渲染。
    #   验证过：只改 sldIdLst（部件全留）→ 0.2s 出图；
    #   删部件 + 清 Content_Types → 卡死。

    # presentation.xml 里可能还有悬空 id，把指向不存在实体的关系清掉
    for n in list(blobs):
        if n.endswith(".rels"):
            try:
                rr = ET.fromstring(blobs[n])
            except ET.ParseError:
                continue
            changed = False
            # ★ rels 文件所在目录：``ppt/_rels/presentation.xml.rels`` → ``ppt``；
            #   ``_rels/.rels`` → ``""``（包根）。
            base_dir = n.rsplit("/_rels/", 1)[0] if "/_rels/" in n else ""
            for r in list(rr.findall(f"{{{NS_REL}}}Relationship")):
                tgt = (r.get("Target") or "")
                if tgt.startswith("http") or tgt.startswith("/"):
                    continue
                # ★ 相对路径要按 rels 所在目录解析：
                #   ppt/_rels/presentation.xml.rels 里的 "slides/slide1.xml"
                #   → ppt/slides/slide1.xml；"../foo" → 上一级
                full = _resolve_rel_target(base_dir, tgt)
                if full not in blobs:
                    rr.remove(r)
                    changed = True
            if changed:
                blobs[n] = ET.tostring(rr, encoding="UTF-8",
                                       xml_declaration=True)

    with zipfile.ZipFile(dst, "w", zipfile.ZIP_DEFLATED) as zout:
        for n, data in blobs.items():
            zout.writestr(n, data)


# ---- Playwright：HTML 逐页截图 ----
def _render_html_pages(html_path: str, work_dir: str,
                       env: dict[str, Any]) -> dict[str, Any]:
    if not env.get("playwright") or not env.get("chromium"):
        return {"ok": False, "pages": [], "renderer": "none",
                "note": "没有 Playwright/Chromium"}
    try:
        from playwright.sync_api import sync_playwright
    except ImportError as e:
        return {"ok": False, "pages": [], "renderer": "none",
                "note": f"Playwright 不可用：{e}"}
    url = "file://" + os.path.abspath(html_path)
    pages: list[dict[str, Any]] = []
    try:
        with sync_playwright() as pw:
            browser = pw.chromium.launch()
            page = browser.new_page(viewport={"width": 1280, "height": 900})
            page.goto(url, wait_until="networkidle", timeout=45000)
            sections = page.query_selector_all("section.page")
            for i, sec in enumerate(sections, start=1):
                p = os.path.join(work_dir, f"page-{i:03d}.png")
                try:
                    sec.screenshot(path=p)
                    pages.append({"path": p, "index": i})
                except Exception as e:      # noqa: BLE001
                    pages.append({"path": "", "index": i, "error": str(e)[:120]})
            browser.close()
    except Exception as e:      # noqa: BLE001
        return {"ok": False, "pages": [], "renderer": "playwright",
                "note": f"Playwright 截图失败：{type(e).__name__}: {e}"}
    good = [p for p in pages if p.get("path") and os.path.exists(p["path"])]
    if not good:
        return {"ok": False, "pages": [], "renderer": "playwright",
                "note": "Playwright 没截到任何页"}
    return {"ok": True, "pages": good, "renderer": "playwright",
            "note": f"Playwright 逐页截图，共 {len(good)} 页"}


# ================================================================
# 三、缩略图
# ================================================================
def make_thumb(src_png: str, dst_png: str, width: int = 480) -> bool:
    """把截图缩成缩略图。"""
    try:
        from PIL import Image
        im = Image.open(src_png)
        im = im.convert("RGB")
        ratio = width / im.width
        im = im.resize((width, max(1, int(im.height * ratio))), Image.LANCZOS)
        im.save(dst_png, "PNG")
        return True
    except Exception:       # noqa: BLE001
        return False


# ================================================================
# 四、纯文本/结构校验（降级路径）
# ================================================================
def structural_check(pages: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """不截图也能查的问题：字数、元素数、空页。"""
    issues: list[dict[str, Any]] = []
    for i, p in enumerate(pages, start=1):
        title = str(p.get("title") or "")
        kind = p.get("kind", "list")
        body_len = _page_text_len(p)
        if kind != "cover" and not title.strip():
            issues.append({"id": f"s{i}-t", "severity": "medium",
                           "category": "empty",
                           "problem": f"第 {i} 页没有标题",
                           "fix": "给这一页补一个标题"})
        if kind != "cover" and body_len == 0:
            issues.append({"id": f"s{i}-e", "severity": "high",
                           "category": "empty",
                           "problem": f"第 {i} 页（{title or '无标题'}）正文是空的",
                           "fix": "这一页要删掉，或补内容"})
        if body_len > 900:
            issues.append({"id": f"s{i}-l", "severity": "medium",
                           "category": "crowded",
                           "problem": f"第 {i} 页文字 {body_len} 字，一页放不下",
                           "fix": "拆成两页，或把细节移到备注"})
        bullets = p.get("bullets") or []
        if len(bullets) > 9:
            issues.append({"id": f"s{i}-b", "severity": "medium",
                           "category": "crowded",
                           "problem": f"第 {i} 页有 {len(bullets)} 条要点，太挤",
                           "fix": "合并同类项，留 5-7 条"})
    return issues


def _page_text_len(p: dict[str, Any]) -> int:
    n = len(str(p.get("lead") or ""))
    for b in (p.get("bullets") or []):
        n += len(str(b.get("head") or "")) + len(str(b.get("text") or ""))
    for k in (p.get("kpis") or []):
        n += len(str(k.get("name") or "")) + len(str(k.get("value") or ""))
    for s in (p.get("steps") or []):
        n += len(str(s.get("text") or ""))
    tb = p.get("table")
    if tb:
        n += sum(len(str(c)) for c in (tb.get("header") or []))
        n += sum(len(str(c)) for r in (tb.get("rows") or []) for c in r)
    return n


# ================================================================
# 五、AI 逐页检验
# ================================================================
async def review_task(task_id: int, pages: list[dict[str, Any]],
                      out_path: str, out_format: str,
                      use_ai: bool = True) -> dict[str, Any]:
    """跑一遍 AI 检验：渲染 → 逐页截图 → 多模态模型看 → 问题清单。

    返回 ``{"ok", "renderer", "note", "results":[...]}``。
    """
    from . import ai_helper
    from . import store

    env = probe_env()
    work_dir = os.path.join(db_paths.WORK_DIR, f"task-{task_id}")
    os.makedirs(work_dir, exist_ok=True)

    render = {"ok": False, "pages": [], "renderer": env["renderer"],
              "note": env["note"]}
    if out_format == "html" or env["renderer"] != "none":
        render = render_pages(out_path, out_format, work_dir)

    results: list[dict[str, Any]] = []

    if not render.get("ok"):
        # ---- 降级：只做结构校验 ----
        issues = structural_check(pages)
        for i, p in enumerate(pages, start=1):
            page_issues = [x for x in issues
                           if x["id"].split("-")[0] == f"s{i}"]
            results.append({
                "page_index": i,
                "page_title": str(p.get("title") or ""),
                "thumb_path": "", "shot_path": "",
                "status": "issues" if page_issues else "ok",
                "issues": page_issues,
                "verdict": render.get("note", ""),
                "ai_used": 0,
                "error": "",
            })
        return {"ok": True, "degraded": True, "renderer": "none",
                "note": (f"{render.get('note', '')}。已降级为文本/结构校验，"
                         f"没有截图。"),
                "results": results}

    # ---- 逐页截图 + 送模型 ----
    shot_pages = render.get("pages") or []
    for i, sp in enumerate(shot_pages):
        idx = sp.get("index", i + 1)
        page_meta = pages[idx - 1] if idx - 1 < len(pages) else {}
        title = str(page_meta.get("title") or "")
        shot = sp.get("path", "")
        thumb = ""
        if shot and os.path.exists(shot):
            # ★ 复制到 shots/ 下并改成任务唯一名 ——
            #   否则不同任务都是 page-001.png，会互相覆盖。
            fname = f"t{task_id}-p{idx:03d}.png"
            dst = db_paths.SHOTS_DIR / fname
            try:
                shutil.copyfile(shot, dst)
            except OSError:
                dst = Path(shot)
            shot = str(dst)
            thumb = os.path.join(db_paths.THUMB_DIR, f"t{task_id}-p{idx:03d}.png")
            make_thumb(shot, thumb, 480)
        rec: dict[str, Any] = {
            "page_index": idx, "page_title": title,
            "thumb_path": thumb, "shot_path": shot,
            "status": "ok", "issues": [], "verdict": "",
            "ai_used": 0, "error": "",
        }
        if not shot or not os.path.exists(shot):
            rec["status"] = "failed"
            rec["error"] = "截图没生成"
            results.append(rec)
            continue
        if not use_ai:
            rec["verdict"] = "未启用 AI，仅保留截图"
            results.append(rec)
            continue
        try:
            with open(shot, "rb") as f:
                data = f.read()
            r = await ai_helper.inspect_page(data, str(idx), title)
            rec["status"] = r.get("verdict", "ok")
            rec["issues"] = r.get("issues", [])
            rec["verdict"] = r.get("summary", "")
            rec["ai_used"] = 1
        except Exception as e:      # noqa: BLE001
            rec["status"] = "failed"
            rec["error"] = str(e)[:200]
            # 视觉失败也要给结构校验结果
            s_issues = [x for x in structural_check(pages)
                        if x["id"].split("-")[0] == f"s{idx}"]
            rec["issues"] = s_issues
        results.append(rec)

    # 没渲染到的页也补结构校验
    if len(results) < len(pages):
        all_struct = structural_check(pages)
        for i in range(len(results), len(pages)):
            pi = i + 1
            s_issues = [x for x in all_struct
                        if x["id"].split("-")[0] == f"s{pi}"]
            results.append({
                "page_index": pi,
                "page_title": str(pages[i].get("title") or ""),
                "thumb_path": "", "shot_path": "",
                "status": "issues" if s_issues else "ok",
                "issues": s_issues, "verdict": "未渲染到该页（结构校验）",
                "ai_used": 0, "error": "",
            })

    return {"ok": True, "degraded": False,
            "renderer": render.get("renderer", ""),
            "note": render.get("note", ""),
            "results": results}
