"""文档美化 · 环境动态探测（LibreOffice / 渲染工具链 / 四格式能力）。

★ 为什么单独一个文件
--------------------
``renderer.py`` 里的 ``probe_env()`` 原来只是「有没有这个可执行文件」的
粗判断，而且模块文档里写死了一句「2026-12-01 实测：soffice 没装」。
★ 那句话一旦过时就会骗人 —— 用户在界面上看到「没装」，其实机器上装好了。
→ 这里改成**每次调用都真探一次**，探到的东西带版本号、带能力判定、
带「缺什么就给出对应命令」的修复建议。

**探测项**
---------
1. **可执行文件**：``soffice`` / ``libreoffice`` / ``pdftoppm`` / ``qlmanage`` /
   ``cupsfilter``（macOS 自带）
2. **Python 模块**：``fitz``（PyMuPDF）/ ``playwright`` / ``pptx`` / ``docx`` /
   ``openpyxl`` / ``xlsxwriter``
3. **soffice 版本**：真跑一次 ``soffice --version``，取第一行。
   ★ 版本号是「用户说环境有问题」时最有用的信息。

**能力判定（每种格式能不能渲染、走的哪条降级链）**
------------------------------------------------
``pptx`` / ``docx`` / ``xlsx`` / ``html`` 四个格式各给一条：
``can_render``（能不能出图）、``chain``（走哪条链）、``note``（原因）。
降级链的优先级与 ``renderer.render_pages()`` 保持一致：

    LibreOffice → qlmanage（仅 pptx 能逐页） → Playwright（仅 html） → 纯文本校验
"""
from __future__ import annotations

import os
import shutil
import subprocess
import time
from typing import Any

# ================================================================
# 一、常量：可执行文件候选名 / 模块名
# ================================================================
# LibreOffice 在 macOS 上装完是 /Applications/LibreOffice.app/Contents/MacOS/soffice
# ★ 不在 PATH 里 —— 所以探测时要额外扫这几个已知安装位。
SOFFICE_CANDIDATES = (
    "soffice",
    "libreoffice",
    "/Applications/LibreOffice.app/Contents/MacOS/soffice",
    "/Applications/LibreOffice.app/Contents/MacOS/soffice.bin",
    "/Applications/OpenOffice.app/Contents/MacOS/soffice",
    "/usr/local/bin/soffice",
    "/opt/homebrew/bin/soffice",
    "/usr/bin/soffice",
)

PDFTOPPM_CANDIDATES = (
    "pdftoppm",
    "/opt/homebrew/bin/pdftoppm",
    "/usr/local/bin/pdftoppm",
    "/usr/bin/pdftoppm",
)

# 装 LibreOffice 的推荐方式（给用户的修复建议用）
LO_INSTALL_HINT = {
    "brew": "brew install --cask libreoffice",
    "dmg": ("https://download.documentfoundation.org/libreoffice/stable/ "
            "→ 下载 macOS aarch64 版 .dmg → 拖进 /Applications"),
}


# ================================================================
# 二、基础探测工具
# ================================================================
def _which(cmd: str) -> str:
    """找可执行文件；找不到就返回空串。"""
    return shutil.which(cmd) or ""


def _find_soffice() -> str:
    """找 soffice：先查 PATH，再查 macOS 常见安装位。"""
    for name in ("soffice", "libreoffice"):
        p = _which(name)
        if p:
            return p
    for path in SOFFICE_CANDIDATES:
        if path.startswith("/") and os.path.isfile(path) and os.access(path, os.X_OK):
            return path
    return ""


def _find_pdftoppm() -> str:
    for name in ("pdftoppm",):
        p = _which(name)
        if p:
            return p
    for path in PDFTOPPM_CANDIDATES:
        if path.startswith("/") and os.path.isfile(path) and os.access(path, os.X_OK):
            return path
    return ""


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


def _soffice_version(soffice: str) -> str:
    """真跑一次 ``soffice --version`` 取版本号。

    ★ LibreOffice 第一次启动会初始化用户配置，慢的话要等 20~30 秒，
    所以超时给 40 秒；失败就返回空串（不抛异常）。
    """
    if not soffice:
        return ""
    try:
        r = subprocess.run([soffice, "--version"], capture_output=True,
                           timeout=40)
    except (subprocess.SubprocessError, OSError):
        return ""
    out = (r.stdout or b"") + (r.stderr or b"")
    if isinstance(out, bytes):
        out = out.decode("utf-8", "ignore")
    for line in str(out).splitlines():
        line = line.strip()
        if line and ("LibreOffice" in line or "OpenOffice" in line):
            return line
    for line in str(out).splitlines():
        if line.strip():
            return line.strip()
    return ""


# ================================================================
# 三、主探测函数
# ================================================================
def probe() -> dict[str, Any]:
    """完整环境探测 —— **每次调用都重新探**，不缓存、不写死。

    返回结构::

        {
          "soffice": "/Applications/.../soffice",   # 路径或 ""
          "soffice_version": "LibreOffice 26.2.7 ...",  # 版本或 ""
          "pdftoppm": "...", "pymupdf": True, "playwright": True,
          "chromium": "~/.../chromium-1187",
          "qlmanage": "/usr/bin/qlmanage",
          "renderer": "libreoffice|qlmanage|playwright|none",
          "note": "…",
          "formats": {
            "pptx": {"can_render": True, "chain": [...], "note": "…"},
            "docx": {...}, "xlsx": {...}, "html": {...},
          },
          "repair": [ {"level": "warn", "item": "…", "cmd": "…", "why": "…"}, ... ],
          "probed_at": "2026-12-06 20:31:05",
          "probe_seconds": 0.42,
        }
    """
    t0 = time.time()
    soffice = _find_soffice()
    version = _soffice_version(soffice) if soffice else ""
    pdftoppm = _find_pdftoppm()
    pymupdf = _has_module("pymupdf") or _has_module("fitz")
    playwright = _has_module("playwright")
    chromium = _chromium_dir() if playwright else ""
    qlmanage = _which("qlmanage")
    cupsfilter = _which("cupsfilter")

    # ---- 选主渲染器（与 renderer.render_pages 的优先级一致）----
    if soffice:
        renderer = "libreoffice"
        note = ("已装 LibreOffice，转 PDF 后逐页出图 —— "
                "一次能出全部页，pptx/docx/xlsx 全支持")
    elif qlmanage:
        renderer = "qlmanage"
        note = ("没有 LibreOffice，退到 macOS qlmanage 逐页渲染"
                "（只支持 pptx 逐页切片；docx/xlsx 只能出第 1 页）")
    elif playwright and chromium:
        renderer = "playwright"
        note = "没有 LibreOffice，只有 Playwright —— 只能对 HTML 输出做逐页截图"
    else:
        renderer = "none"
        note = "没有可用的渲染器，AI 检验降级为纯文本/结构校验（不出截图）"

    formats = _format_capabilities(soffice, pdftoppm, pymupdf,
                                   qlmanage, playwright and bool(chromium))

    env: dict[str, Any] = {
        "soffice": soffice,
        "soffice_version": version,
        "pdftoppm": pdftoppm,
        "pymupdf": pymupdf,
        "playwright": playwright,
        "chromium": chromium,
        "qlmanage": qlmanage,
        "cupsfilter": cupsfilter,
        # Python 文档库（写文件用，跟渲染无关但一并在界面上显示）
        "libs": {
            "python-pptx": _has_module("pptx"),
            "python-docx": _has_module("docx"),
            "openpyxl": _has_module("openpyxl"),
            "xlsxwriter": _has_module("xlsxwriter"),
        },
        "renderer": renderer,
        "note": note,
        "formats": formats,
        "repair": _repair_advice(soffice, pdftoppm, pymupdf,
                                 qlmanage, playwright, bool(chromium)),
        "probed_at": time.strftime("%Y-%m-%d %H:%M:%S"),
    }
    env["probe_seconds"] = round(time.time() - t0, 3)
    return env


def _format_capabilities(soffice: str, pdftoppm: str, pymupdf: bool,
                          qlmanage: str, playwright_ok: bool) -> dict[str, Any]:
    """每种格式当前能不能渲染 + 走的哪条降级链。"""
    out: dict[str, Any] = {}

    def _chain(*steps: str) -> list[str]:
        return [s for s in steps if s]

    # ---- pptx ----
    if soffice:
        out["pptx"] = {
            "can_render": True, "multipage": True,
            "chain": _chain("libreoffice", "pdf_to_png"),
            "note": "LibreOffice 转 PDF，再逐页转 PNG（一次出全部页）",
        }
    elif qlmanage:
        out["pptx"] = {
            "can_render": True, "multipage": True,
            "chain": _chain("qlmanage_slice", "qlmanage_thumb"),
            "note": ("qlmanage 逐页切片渲染 —— 慢，但能出全部页"
                     "（docx/xlsx 不行）"),
        }
    else:
        out["pptx"] = {
            "can_render": False, "multipage": False,
            "chain": [], "note": "没有可用渲染器，只做文本/结构校验",
        }

    # ---- docx / xlsx（qlmanage 只能出第 1 页，所以只有 LibreOffice 算「能渲染」）----
    for fmt, label in (("docx", "Word"), ("xlsx", "Excel")):
        if soffice:
            out[fmt] = {
                "can_render": True, "multipage": True,
                "chain": _chain("libreoffice", "pdf_to_png"),
                "note": f"LibreOffice 转 PDF 后逐页出图（{label} 全页）",
            }
        elif qlmanage:
            out[fmt] = {
                "can_render": False, "multipage": False,
                "chain": _chain("qlmanage_first_page_only"),
                "note": (f"qlmanage 对 {label} 只能出第 1 页，"
                         "装 LibreOffice 后才能逐页"),
            }
        else:
            out[fmt] = {
                "can_render": False, "multipage": False,
                "chain": [], "note": "没有可用渲染器，只做文本/结构校验",
            }

    # ---- html ----
    if playwright_ok:
        out["html"] = {
            "can_render": True, "multipage": True,
            "chain": _chain("playwright_screenshot"),
            "note": "Playwright 逐页截图（版式与最终 HTML 一致）",
        }
    elif soffice:
        out["html"] = {
            "can_render": True, "multipage": False,
            "chain": _chain("libreoffice", "pdf_to_png"),
            "note": "HTML 可经 LibreOffice 转 PDF 再出图（版式可能有偏差）",
        }
    else:
        out["html"] = {
            "can_render": False, "multipage": False,
            "chain": [], "note": "没有 Playwright 也没有 LibreOffice",
        }
    return out


def _repair_advice(soffice: str, pdftoppm: str, pymupdf: bool,
                   qlmanage: str, playwright: bool,
                   chromium_ok: bool) -> list[dict[str, str]]:
    """★ 缺什么就给出**对应的可复制命令**（让用户能一键照做）。"""
    advice: list[dict[str, str]] = []

    if not soffice:
        advice.append({
            "level": "error",
            "item": "LibreOffice（soffice）",
            "why": "没有它，pptx/docx/xlsx 只能出第 1 页或完全不出图",
            "cmd": LO_INSTALL_HINT["brew"],
            "cmd_alt": LO_INSTALL_HINT["dmg"],
        })
        advice.append({
            "level": "info",
            "item": "让 PATH 里的 soffice 可用",
            "why": "装完 LibreOffice 后，命令行默认找不到 soffice",
            "cmd": ('mkdir -p ~/.local/bin && '
                    'ln -sf "/Applications/LibreOffice.app/Contents/MacOS/soffice" '
                    '~/.local/bin/soffice'),
        })
        advice.append({
            "level": "info",
            "item": "macOS 首次启动过 Gatekeeper",
            "why": "从 dmg 装的 app 首次打开会被拦",
            "cmd": "xattr -dr com.apple.quarantine /Applications/LibreOffice.app",
        })
    else:
        advice.append({
            "level": "ok",
            "item": "LibreOffice 已就绪",
            "why": env_version_text(soffice),
            "cmd": "",
        })

    if not pymupdf and not pdftoppm:
        advice.append({
            "level": "warn",
            "item": "PDF 转图片（PyMuPDF 或 pdftoppm）",
            "why": "LibreOffice 只出 PDF，还需要一步转成 PNG 才能做视觉检验",
            "cmd": ".venv/bin/pip install pymupdf",
            "cmd_alt": "brew install poppler",
        })
    elif not pymupdf:
        advice.append({
            "level": "info",
            "item": "PyMuPDF 未装（已用 pdftoppm 兜底）",
            "why": "两条路都能把 PDF 转成 PNG，不影响使用",
            "cmd": ".venv/bin/pip install pymupdf",
        })

    if not playwright:
        advice.append({
            "level": "warn",
            "item": "Playwright（HTML 逐页截图）",
            "why": "没有它，HTML 输出无法逐页截图",
            "cmd": ".venv/bin/pip install playwright && .venv/bin/playwright install chromium",
        })
    elif not chromium_ok:
        advice.append({
            "level": "warn",
            "item": "Playwright 的 Chromium",
            "why": "装了 playwright 模块但没装浏览器内核",
            "cmd": ".venv/bin/playwright install chromium",
        })

    if not qlmanage:
        advice.append({
            "level": "info",
            "item": "macOS qlmanage",
            "why": "系统自带；有它才能在没有 LibreOffice 时逐页切 pptx",
            "cmd": "# 系统组件，无需安装（出现在这说明系统被精简过）",
        })
    return advice


def env_version_text(soffice: str) -> str:
    """版本文本（给修复建议用的小工具）。"""
    v = _soffice_version(soffice)
    return v or "已找到可执行文件，但 --version 没返回内容"


# ================================================================
# 四、给「装完就验」用的一次性检查
# ================================================================
def smoke_test() -> dict[str, Any]:
    """真跑一次转换，验证 soffice 真的能用（不是只找到个文件）。

    ★ 用一个 3 页的极简 pptx → PDF → 数页数。
    返回 ``{"ok":bool, "pages":int, "detail":str}``。
    """
    if not _find_soffice():
        return {"ok": False, "pages": 0, "detail": "没找到 soffice"}
    import tempfile
    try:
        from pptx import Presentation
        from pptx.util import Inches
    except Exception as e:      # noqa: BLE001
        return {"ok": False, "pages": 0, "detail": f"没有 python-pptx：{e}"}

    soffice = _find_soffice()
    try:
        with tempfile.TemporaryDirectory() as td:
          src = os.path.join(td, "smoke.pptx")
          prs = Presentation()
          for i in range(3):
              slide = prs.slides.add_slide(prs.slide_layouts[5])
              slide.shapes.title.text = f"Smoke {i + 1}"
          prs.save(src)
          try:
              subprocess.run([soffice, "--headless", "--convert-to", "pdf",
                              "--outdir", td, src],
                             capture_output=True, timeout=180)
          except (subprocess.SubprocessError, OSError) as e:
              return {"ok": False, "pages": 0, "detail": f"转换失败：{e}"}
          pdf = os.path.join(td, "smoke.pdf")
          if not os.path.exists(pdf):
              return {"ok": False, "pages": 0,
                      "detail": "LibreOffice 没产出 PDF（可能是首次启动未完成）"}
          pages = 0
          detail = "PDF 产出成功"
          # ★ 2026-12-07：★ `import fitz` 会打 FutureWarning（★ fitz API 已废弃）
          #   ⇒ 官方新名是 `pymupdf`，★ 行为完全一致。
          if _has_module("pymupdf") or _has_module("fitz"):
              try:
                  import pymupdf as _mupdf
              except ImportError:      # noqa: BLE001 —— ★ 老环境只有 fitz
                  import fitz as _mupdf
              d = _mupdf.open(pdf)
              pages = d.page_count
              d.close()
              detail = f"PDF 共 {pages} 页"
          else:
              with open(pdf, "rb") as f:
                  blob = f.read()
              pages = blob.count(b"/Type /Page") or blob.count(b"/Type/Page")
              detail = f"PDF 产出成功（粗略数到 {pages} 页）"
          return {"ok": pages >= 3, "pages": pages, "detail": detail}
    except Exception as e:      # noqa: BLE001
        return {"ok": False, "pages": 0, "detail": str(e)}


if __name__ == "__main__":
    import json
    print(json.dumps(probe(), ensure_ascii=False, indent=2))
