"""小说书写台 · 样本读取（txt / epub / pdf / html）。

用于「上传一本书 → 蒸馏文风」和「给一个链接 → 读取后蒸馏」。

★ 设计要点：
  1. **纯标准库优先** —— txt 直接读；epub 用 zipfile 解 XHTML；
     pdf 尽量用已装库（pypdf/PyPDF2/pdfminer），没装就明确报错。
  2. **HTML → 纯文本** 自己实现一个够用的（去标签、去 script/style、
     还原实体、保留段落换行），不引 bs4（不一定装了）。
  3. **只取正文** —— 去掉导航、页眉页脚、脚本、样式等噪声。
"""
from __future__ import annotations

import html as _html
import re
import zipfile
from pathlib import Path
from typing import Any

# 支持的扩展名
TEXT_EXT = {".txt", ".text", ".md", ".markdown"}
EPUB_EXT = {".epub"}
PDF_EXT = {".pdf"}
HTML_EXT = {".html", ".htm"}


class ReadError(Exception):
    """读取失败（给用户看的消息）。"""


def read_any(path: str | Path, *, max_chars: int = 400_000) -> str:
    """按扩展名读取文本内容。"""
    p = Path(path).expanduser()
    if not p.is_file():
        raise ReadError(f"文件不存在：{p}")
    ext = p.suffix.lower()
    if ext in TEXT_EXT:
        raw = _read_text_file(p)
    elif ext in EPUB_EXT:
        raw = _read_epub(p)
    elif ext in PDF_EXT:
        raw = _read_pdf(p)
    elif ext in HTML_EXT:
        raw = html_to_text(p.read_text(encoding="utf-8", errors="replace"))
    else:
        raise ReadError(f"暂不支持这种文件：{ext or p.name}\n"
                        f"（支持 txt / epub / pdf / html）")
    return raw[:max_chars]


def _read_text_file(p: Path) -> str:
    data = p.read_bytes()
    for enc in ("utf-8-sig", "utf-8", "gb18030", "big5", "latin-1"):
        try:
            return data.decode(enc)
        except UnicodeDecodeError:
            continue
    return data.decode("utf-8", errors="replace")


def _read_epub(p: Path) -> str:
    """从 EPUB 里抽正文（按 spine 顺序读 XHTML/HTML）。"""
    try:
        zf = zipfile.ZipFile(p, "r")
    except zipfile.BadZipFile:
        raise ReadError("这个文件不是有效的 EPUB（zip 损坏）") from None
    parts: list[str] = []
    with zf:
        names = zf.namelist()
        # 按 spine 顺序优先
        ordered: list[str] = []
        try:
            opf = next(n for n in names if n.endswith(".opf"))
            raw = zf.read(opf).decode("utf-8", errors="replace")
            base = str(Path(opf).parent)
            for m in re.finditer(r'<itemref[^>]*href="([^"]+)"', raw):
                href = m.group(1)
                cand = str((Path(base) / href).as_posix())
                if cand in names:
                    ordered.append(cand)
        except (StopIteration, OSError):
            pass
        if not ordered:
            ordered = [n for n in names
                       if n.lower().endswith((".xhtml", ".html", ".htm"))
                       and not n.startswith(("OEBPS/toc", "OEBPS/nav"))]
        for n in ordered:
            try:
                raw = zf.read(n).decode("utf-8", errors="replace")
            except (KeyError, OSError):
                continue
            parts.append(html_to_text(raw))
    return "\n\n".join(parts)


def _read_pdf(p: Path) -> str:
    """读 PDF（用已装的库；没装就明确告诉用户装哪个）。"""
    data = p.read_bytes()
    # pypdf（新版）
    try:
        from pypdf import PdfReader  # type: ignore
        reader = PdfReader(str(p))
        return "\n\n".join((pg.extract_text() or "") for pg in reader.pages)
    except ImportError:
        pass
    except Exception as exc:  # noqa: BLE001
        raise ReadError(f"读取 PDF 失败：{exc}") from None
    # PyPDF2（旧版）
    try:
        from PyPDF2 import PdfReader  # type: ignore
        reader = PdfReader(str(p))
        return "\n\n".join((pg.extract_text() or "") for pg in reader.pages)
    except ImportError:
        pass
    except Exception as exc:  # noqa: BLE001
        raise ReadError(f"读取 PDF 失败：{exc}") from None
    # pdfminer
    try:
        from pdfminer.high_level import extract_text  # type: ignore
        return extract_text(str(p)) or ""
    except ImportError:
        pass
    except Exception as exc:  # noqa: BLE001
        raise ReadError(f"读取 PDF 失败：{exc}") from None
    # macOS 自带（文本 PDF）
    try:
        from Quartz import PDFDocument  # type: ignore
        import Quartz
        url = Quartz.CFURLCreateFromFileSystemRepresentation(
            None, str(p).encode("utf-8"), len(str(p).encode("utf-8")), False)
        doc = PDFDocument.CreatePDFDocument(url)
        text = ""
        page = doc.GetPage(1)
        while page:
            text += str(page.String()) or ""
            page = doc.GetNextPage(page)
        if text.strip():
            return text
    except Exception:  # noqa: BLE001
        pass
    raise ReadError(
        "读取 PDF 需要装一个库。推荐：\n"
        "  .venv/bin/pip install pypdf\n"
        "（或者把书转成 txt 再上传）")


# ── HTML → 纯文本 ───────────────────────────────────────

_DROP_BLOCKS = re.compile(
    r"<(script|style|noscript|svg|iframe|head|nav|footer|header|aside)\b[^>]*>"
    r".*?</\1>", re.IGNORECASE | re.DOTALL)
_COMMENTS = re.compile(r"<!--.*?-->", re.DOTALL)
_BLOCKS = re.compile(
    r"</?(p|div|br|li|tr|h[1-6]|section|article|blockquote|pre)\b[^>]*>",
    re.IGNORECASE)
_TAGS = re.compile(r"<[^>]+>")
_SPACES = re.compile(r"[ \t\xa0]+")
_MULTINL = re.compile(r"\n{3,}")


def html_to_text(raw: str) -> str:
    """把 HTML 转成可读纯文本（够用即可，不追求完整）。"""
    t = raw or ""
    t = _COMMENTS.sub(" ", t)
    t = _DROP_BLOCKS.sub(" ", t)
    t = re.sub(r"<(script|style)\b[^>]*>.*?</\1>", " ", t,
               flags=re.IGNORECASE | re.DOTALL)
    t = _BLOCKS.sub("\n", t)
    t = _TAGS.sub("", t)
    t = _html.unescape(t)
    t = _SPACES.sub(" ", t)
    t = "\n".join(ln.strip() for ln in t.splitlines())
    t = _MULTINL.sub("\n\n", t)
    return t.strip()


def fetch_url(url: str, *, timeout: int = 30,
              max_bytes: int = 4_000_000) -> tuple[str, str]:
    """抓一个网页，返回 (标题, 纯文本)。"""
    import urllib.request
    import urllib.error

    if not url.startswith(("http://", "https://")):
        url = "https://" + url
    req = urllib.request.Request(url, headers={
        "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
                      "AppleWebKit/537.36 (KHTML, like Gecko) "
                      "Chrome/124.0 Safari/537.36",
        "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8",
    })
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            raw = r.read(max_bytes)
            ctype = r.headers.get("Content-Type", "")
    except urllib.error.HTTPError as e:
        raise ReadError(f"抓取失败：HTTP {e.code} {e.reason}") from None
    except Exception as exc:  # noqa: BLE001
        raise ReadError(f"抓取失败：{exc}") from None

    # 编码
    data = raw
    m = re.search(r"charset=([\w-]+)", ctype, re.IGNORECASE)
    encs = []
    if m:
        encs.append(m.group(1))
    head = data[:2000].decode("latin-1", errors="replace")
    m2 = re.search(r'charset=["\']?([\w-]+)', head, re.IGNORECASE)
    if m2:
        encs.append(m2.group(1))
    encs += ["utf-8", "gb18030", "big5"]
    html_text = ""
    for e in encs:
        try:
            html_text = data.decode(e)
            break
        except (UnicodeDecodeError, LookupError):
            continue
    if not html_text:
        html_text = data.decode("utf-8", errors="replace")

    mt = re.search(r"<title[^>]*>(.*?)</title>", html_text,
                   re.IGNORECASE | re.DOTALL)
    title = _html.unescape(mt.group(1)).strip() if mt else url
    return title, html_to_text(html_text)
