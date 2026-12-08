"""小说书写台 · 导出（TXT / EPUB）。

★ EPUB 用**标准库手写**（zip + mimetype + container.xml + opf + xhtml），
  不引第三方库 —— 因为：
    1. EPUB 2.0/3.0 的最小结构其实很简单
    2. 引库要处理版本兼容，而且 EPUB 结构偶尔有坑
    3. 自己写能精确控制元数据（书名/作者/章节/封面/目录）
"""
from __future__ import annotations

import html
import re
import zipfile
from pathlib import Path
from typing import Any

from . import store

# EPUB 3.0 最小骨架
_CONTAINER_XML = """<?xml version="1.0" encoding="UTF-8"?>
<container version="1.0" xmlns="urn:oasis:names:tc:opendocument:xmlns:container">
  <rootfiles>
    <rootfile full-path="OEBPS/content.opf" media-type="application/oebps-package+xml"/>
  </rootfiles>
</container>
"""

_MIMETYPE = "application/epub+zip"


def _esc(s: str) -> str:
    return html.escape(str(s or ""), quote=True)


def build_txt(book: dict[str, Any],
              chapters: list[dict[str, Any]]) -> str:
    """导出标准 TXT（UTF-8，带 BOM 以便 Windows 记事本正确识别中文）。"""
    out: list[str] = []
    title = book.get("title") or "未命名"
    out.append(title)
    out.append("=" * max(8, len(title) * 2))
    meta = []
    if book.get("genre"):
        meta.append(f"类型：{book['genre']}")
    if book.get("author"):
        meta.append(f"作者：{book['author']}")
    if book.get("logline"):
        meta.append(f"梗概：{book['logline']}")
    if meta:
        out.extend(meta)
        out.append("")
    out.append("")
    for c in chapters:
        idx = int(c.get("chapter_index") or 0)
        ctitle = c.get("title") or f"第{idx}章"
        out.append("")
        out.append(f"第{idx}章  {ctitle}")
        out.append("")
        body = str(c.get("content") or "").strip()
        out.append(body)
        out.append("")
    return "\n".join(out).rstrip() + "\n"


def _chapter_xhtml(title: str, content: str) -> str:
    """把正文转成 XHTML 段落。"""
    paras = [p.strip() for p in re.split(r"\n\s*\n", content or "") if p.strip()]
    body = "\n".join(f"    <p>{_esc(p)}</p>" for p in paras)
    return f"""<?xml version="1.0" encoding="utf-8"?>
<!DOCTYPE html>
<html xmlns="http://www.w3.org/1999/xhtml" xml:lang="zh-CN" lang="zh-CN">
<head>
  <meta charset="utf-8"/>
  <title>{_esc(title)}</title>
  <link rel="stylesheet" type="text/css" href="../style/style.css"/>
</head>
<body>
  <h2 class="chapter-title">{_esc(title)}</h2>
{body}
</body>
</html>
"""


_STYLE_CSS = """@charset "utf-8";
body { margin: 1.2em 1em; line-height: 1.8; font-family: serif; }
h1 { text-align: center; margin: 2em 0 3em; font-size: 1.6em; }
h2.chapter-title { text-align: center; margin: 2.2em 0 1.6em; font-size: 1.25em;
  page-break-before: always; }
p { margin: 0 0 0.9em; text-indent: 2em; text-align: justify; }
p.first { text-indent: 0; }
"""


def build_epub(book: dict[str, Any], chapters: list[dict[str, Any]],
               *, cover_path: str | None = None,
               author: str = "") -> bytes:
    """生成 EPUB 3 文件内容（bytes）。"""
    import io

    title = book.get("title") or "未命名"
    author = author or book.get("author") or "贾虎 AI 工作台"
    uid = f"urn:aihub:novel:{book.get('slug') or 'book'}"

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        # mimetype 必须是第一个且**不压缩**（EPUB 规范要求）
        zi = zipfile.ZipInfo("mimetype")
        zi.compress_type = zipfile.ZIP_STORED
        zf.writestr(zi, _MIMETYPE)
        zf.writestr("META-INF/container.xml", _CONTAINER_XML)

        # 封面
        has_cover = bool(cover_path and Path(cover_path).is_file())
        if has_cover:
            data = Path(cover_path).read_bytes()
            ext = Path(cover_path).suffix.lower().lstrip(".") or "png"
            if ext == "jpg":
                ext = "jpeg"
            zf.writestr(f"OEBPS/cover.{ext}", data)

        # 章节
        chapter_files: list[tuple[str, str, str]] = []   # (href, title, uid)
        n = 0
        for c in chapters:
            n += 1
            idx = int(c.get("chapter_index") or 0)
            ctitle = c.get("title") or f"第{idx}章"
            href = f"text/chap{n:03d}.xhtml"
            zf.writestr(f"OEBPS/{href}", _chapter_xhtml(f"第{idx}章 {ctitle}",
                                                      str(c.get("content") or "")))
            chapter_files.append((href, f"第{idx}章 {ctitle}",
                                  f"chap{n:03d}"))
        zf.writestr("OEBPS/style/style.css", _STYLE_CSS)

        # 目录页
        toc_items = "\n".join(
            f'      <li><a href="{_esc(h)}">{_esc(t)}</a></li>'
            for h, t, _ in chapter_files)
        zf.writestr("OEBPS/toc.ncx", f"""<?xml version="1.0" encoding="utf-8"?>
<ncx xmlns="http://www.daisy.org/z3986/2005/ncx/" version="2005-1">
  <head>
    <meta name="dtb:uid" content="{_esc(uid)}"/>
    <meta name="dtb:depth" content="1"/>
    <meta name="dtb:totalPageCount" content="0"/>
    <meta name="dtb:maxPageNumber" content="0"/>
  </head>
  <docTitle><text>{_esc(title)}</text></docTitle>
  <navMap>
    <navPoint id="np-1" playOrder="1">
      <navLabel><text>开始</text></navLabel>
      <content src="text/chap001.xhtml"/>
    </navPoint>
{toc_items}
  </navMap>
</ncx>
""")

        # 内容页（导航）
        zf.writestr("OEBPS/nav.xhtml", f"""<?xml version="1.0" encoding="utf-8"?>
<!DOCTYPE html>
<html xmlns="http://www.w3.org/1999/xhtml" xmlns:epub="http://www.idpf.org/2007/ops">
<head><meta charset="utf-8"/><title>目录</title></head>
<body>
  <nav epub:type="toc" id="toc">
    <h1>目录</h1>
    <ol>
      <li><a href="text/chap001.xhtml">开始</a></li>
{toc_items}
    </ol>
  </nav>
</body>
</html>
""")

        manifest = [
            '    <item id="nav" href="nav.xhtml" media-type="application/xhtml+xml" properties="nav"/>',
            '    <item id="ncx" href="toc.ncx" media-type="application/x-dtbncx+xml"/>',
            '    <item id="css" href="style/style.css" media-type="text/css"/>',
        ]
        spine = ['    <itemref idref="nav"/>']
        for i, (href, _, cid) in enumerate(chapter_files, 1):
            manifest.append(f'    <item id="{cid}" href="{_esc(href)}" '
                            f'media-type="application/xhtml+xml"/>')
            spine.append(f'    <itemref idref="{cid}"/>')
        if has_cover:
            ext = Path(cover_path).suffix.lower().lstrip(".") or "png"
            if ext == "jpg":
                ext = "jpeg"
            manifest.append(f'    <item id="cover-image" href="cover.{ext}" '
                            f'media-type="image/{ext}" properties="cover-image"/>')
            manifest.insert(0, '    <item id="cover" href="cover.xhtml" '
                               'media-type="application/xhtml+xml"/>')
            spine.insert(0, '    <itemref idref="cover"/>')
            zf.writestr("OEBPS/cover.xhtml", f"""<?xml version="1.0" encoding="utf-8"?>
<!DOCTYPE html>
<html xmlns="http://www.w3.org/1999/xhtml">
<head><meta charset="utf-8"/><title>封面</title>
<link rel="stylesheet" type="text/css" href="style/style.css"/></head>
<body><div><img src="cover.{ext}" alt="封面" style="max-width:100%"/></div></body>
</html>
""")

        meta = f"""
  <dc:identifier id="pub-id">{_esc(uid)}</dc:identifier>
  <dc:title>{_esc(title)}</dc:title>
  <dc:creator>{_esc(author)}</dc:creator>
  <dc:language>zh-CN</dc:language>
  <dc:description>{_esc(book.get('logline') or '')}</dc:description>
  <meta property="dcterms:modified">2026-01-01T00:00:00Z</meta>"""
        zf.writestr("OEBPS/content.opf", f"""<?xml version="1.0" encoding="utf-8"?>
<package xmlns="http://www.idpf.org/2007/opf" version="3.0" unique-identifier="pub-id">
  <metadata xmlns:dc="http://purl.org/dc/elements/1.1/">{meta}
  </metadata>
  <manifest>
{chr(10).join(manifest)}
  </manifest>
  <spine>
{chr(10).join(spine)}
  </spine>
</package>
""")
    return buf.getvalue()


def export_book(book: dict[str, Any], chapters: list[dict[str, Any]],
                *, fmt: str = "txt", cover_path: str | None = None,
                out_dir: Path | None = None) -> dict[str, Any]:
    """导出并落盘。返回 {path, format, bytes}。"""
    slug = book.get("slug") or "book"
    title = book.get("title") or slug
    out_dir = out_dir or Path(book.get("source_root") or "") / "exports"
    out_dir.mkdir(parents=True, exist_ok=True)

    if fmt == "epub":
        data = build_epub(book, chapters, cover_path=cover_path)
        path = out_dir / f"{slug}.epub"
        path.write_bytes(data)
        return {"path": str(path), "format": "epub", "bytes": len(data)}
    else:
        text = build_txt(book, chapters)
        path = out_dir / f"{slug}.txt"
        # 带 BOM，Windows 记事本才不会乱码
        path.write_text(text, encoding="utf-8-sig")
        return {"path": str(path), "format": "txt",
                "bytes": path.stat().st_size,
                "words": store.count_words(text)}
