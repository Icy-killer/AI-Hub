"""E书与壁纸下载中心 · 已下载库。

**职责**
  - 扫描 ``data/ebookwall/`` 下的已下载文件
  - 解析 EPUB 的元数据与**目录（TOC）** —— 从 ``META-INF/container.xml`` 找 OPF，
    再从 OPF 的 ``<spine>`` 与 ``nav.xhtml`` / ``toc.ncx`` 抽章节
  - ★ 只读解析，**不解压到磁盘**（全部在内存里读）

**元数据来源**
  - EPUB：OPF 里的 ``dc:title`` / ``dc:creator`` / ``dc:language`` / ``dc:rights``
  - 图片：文件名 + 同目录的 ``.meta.json``（下载时写入）
"""
from __future__ import annotations

import json
import re
import zipfile
from pathlib import Path
from typing import Any
import xml.etree.ElementTree as ET

from hub.modules.ebookwall import paths as P
from hub.modules.ebookwall import safety as SAFE

_NS = {
    "opf": "http://www.idpf.org/2007/opf",
    "dc": "http://purl.org/dc/elements/1.1/",
    "container": "urn:oasis:names:tc:opendocument:xmlns:container",
    "ncx": "http://www.daisy.org/z3986/2005/ncx/",
    "xhtml": "http://www.w3.org/1999/xhtml",
}


def _meta_path(p: Path) -> Path:
    return p.with_suffix(p.suffix + ".meta.json")


def write_meta(path: Path, data: dict[str, Any]) -> None:
    """把下载来源信息写成同目录的 ``.meta.json``。"""
    try:
        _meta_path(path).write_text(
            json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    except OSError:
        pass


def read_meta(path: Path) -> dict[str, Any]:
    mp = _meta_path(path)
    if not mp.is_file():
        return {}
    try:
        return json.loads(mp.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


# ── EPUB 解析 ───────────────────────────────────────────────
def _parse_opf(zf: zipfile.ZipFile, opf_name: str) -> dict[str, Any]:
    """从 OPF 里抽元数据与 spine。"""
    out: dict[str, Any] = {"title": "", "authors": [], "language": "",
                           "rights": "", "publisher": "", "identifier": "",
                           "spine": [], "opf": opf_name}
    try:
        raw = zf.read(opf_name)
    except KeyError:
        return out
    try:
        root = ET.fromstring(raw)
    except ET.ParseError:
        return out

    def text_of(tag: str) -> str:
        el = root.find(f".//dc:{tag}", _NS)
        return (el.text or "").strip() if el is not None else ""

    out["title"] = text_of("title")
    out["language"] = text_of("language")
    out["rights"] = text_of("rights")
    out["publisher"] = text_of("publisher")
    out["identifier"] = text_of("identifier")
    authors = [e.text.strip() for e in root.findall(".//dc:creator", _NS)
               if e.text and e.text.strip()]
    out["authors"] = authors

    # spine（章节文件顺序）
    base = opf_name.rsplit("/", 1)[0] if "/" in opf_name else ""
    manifest: dict[str, str] = {}
    for item in root.findall(".//opf:manifest/opf:item", _NS):
        iid = item.get("id") or ""
        href = item.get("href") or ""
        mtype = item.get("media-type") or ""
        if iid and href:
            manifest[iid] = (mtype, href)
    for ref in root.findall(".//opf:spine/opf:itemref", _NS):
        iid = ref.get("idref") or ""
        if iid in manifest:
            mtype, href = manifest[iid]
            if "html" in mtype or href.lower().endswith((".xhtml", ".html")):
                out["spine"].append(href)
    return out


def _parse_nav_toc(zf: zipfile.ZipFile, opf: dict[str, Any]) -> list[dict[str, Any]]:
    """从 nav.xhtml 或 toc.ncx 抽目录条目。"""
    chapters: list[dict[str, Any]] = []
    names = zf.namelist()
    base = opf["opf"].rsplit("/", 1)[0] if "/" in opf["opf"] else ""

    def join(href: str) -> str:
        if base and not href.startswith("/"):
            return f"{base}/{href}"
        return href.lstrip("/")

    # 1) nav.xhtml（EPUB3）
    nav_name = next((n for n in names if n.lower().endswith(("nav.xhtml", "nav.html"))),
                    "")
    if nav_name:
        try:
            raw = zf.read(nav_name)
            text = raw.decode("utf-8", "replace")
            # 取 epub:type="toc" 的 nav 里的 a 标签
            for m in re.finditer(
                    r'<a[^>]+href="([^"]+)"[^>]*>(.*?)</a>', text, re.S):
                label = re.sub(r"<[^>]+>", "", m.group(2)).strip()
                if label:
                    chapters.append({"title": label, "href": join(m.group(1))})
            if chapters:
                return chapters[:200]
        except (KeyError, OSError):
            pass

    # 2) toc.ncx（EPUB2 兼容）
    ncx_name = next((n for n in names if n.lower().endswith("toc.ncx")), "")
    if ncx_name:
        try:
            root = ET.fromstring(zf.read(ncx_name))
            for navpoint in root.findall(".//ncx:navPoint", _NS):
                label_el = navpoint.find("./ncx:navLabel/ncx:text", _NS)
                content_el = navpoint.find("./ncx:content", _NS)
                label = (label_el.text or "").strip() if label_el is not None else ""
                href = content_el.get("src", "") if content_el is not None else ""
                if label:
                    chapters.append({"title": label, "href": join(href)})
        except (KeyError, ET.ParseError, OSError):
            pass
    return chapters[:200]


def parse_epub(path: Path) -> dict[str, Any]:
    """解析 EPUB：元数据 + 目录。**不解压到磁盘**。"""
    out: dict[str, Any] = {
        "title": "", "authors": [], "language": "", "rights": "",
        "publisher": "", "identifier": "", "chapters": [],
        "spine_count": 0, "ok": False, "error": "",
    }
    try:
        with zipfile.ZipFile(path) as zf:
            opf_name = ""
            try:
                container = ET.fromstring(zf.read("META-INF/container.xml"))
                rf = container.find(".//container:rootfile", _NS)
                if rf is not None:
                    opf_name = rf.get("full-path", "")
            except (KeyError, ET.ParseError):
                opf_name = ""
            if not opf_name:
                opf_name = next((n for n in zf.namelist()
                                 if n.lower().endswith(".opf")), "")
            if not opf_name:
                out["error"] = "找不到 OPF 书目文件"
                return out
            opf = _parse_opf(zf, opf_name)
            out.update({
                "title": opf["title"], "authors": opf["authors"],
                "language": opf["language"], "rights": opf["rights"],
                "publisher": opf["publisher"], "identifier": opf["identifier"],
            })
            out["spine_count"] = len(opf["spine"])
            out["chapters"] = _parse_nav_toc(zf, opf)
            out["ok"] = True
    except zipfile.BadZipFile:
        out["error"] = "不是合法的 EPUB（ZIP 损坏）"
    except Exception as e:      # noqa: BLE001
        out["error"] = f"解析失败：{type(e).__name__}: {e}"
    return out


# ── 库扫描 ──────────────────────────────────────────────────
#: kind → (目录, 允许的扩展名)
#: ★ 2026-12-07 扩充到 6 类资源
_SCAN_DIRS = [
    ("epub", P.epub_dir, P.EPUB_EXTS),
    ("image", P.image_dir, P.IMAGE_EXTS),
    ("document", P.doc_dir, P.DOC_EXTS),
    ("software", P.software_dir, P.SOFTWARE_EXTS),
    ("game", P.game_dir, P.GAME_EXTS),
    ("music", P.music_dir, P.MUSIC_EXTS),
]


def scan_library() -> list[dict[str, Any]]:
    """扫描已下载库。返回条目列表。"""
    P.ensure_dirs()
    out: list[dict[str, Any]] = []
    for kind, dir_fn, exts in _SCAN_DIRS:
        directory = dir_fn()
        if not directory.is_dir():
            continue
        for p in sorted(directory.iterdir()):
            if not p.is_file():
                continue
            # 跳过 .part 与 .meta.json
            if p.name.endswith(".part") or p.name.endswith(".meta.json"):
                continue
            if p.suffix.lower() not in exts:
                continue
            meta = read_meta(p)
            try:
                size = p.stat().st_size
            except OSError:
                size = 0
            item: dict[str, Any] = {
                "path": str(p),
                "name": p.name,
                "kind": kind,
                "size": size,
                "size_text": P.human_size(size),
                "title": meta.get("title") or p.stem,
                "authors": meta.get("authors", ""),
                "language": meta.get("language", ""),
                "license": meta.get("license", ""),
                "license_url": meta.get("license_url", ""),
                "source": meta.get("source", ""),
                "source_name": meta.get("source_name", ""),
                "page_url": meta.get("page_url", ""),
                "thumb": meta.get("thumb", ""),
                "meta": meta.get("meta", {}),
                "mtime": p.stat().st_mtime,
                "epub": None,
            }
            if kind == "epub":
                ep = parse_epub(p)
                if ep.get("ok"):
                    item["epub"] = ep
                    if ep.get("title"):
                        item["title"] = ep["title"]
                    if ep.get("authors"):
                        item["authors"] = ", ".join(ep["authors"])
                    if ep.get("language"):
                        item["language"] = ep["language"]
                    if ep.get("rights") and not item["license"]:
                        item["license"] = ep["rights"]
                else:
                    item["epub"] = {"ok": False, "error": ep.get("error", "")}
            out.append(item)
    out.sort(key=lambda x: -x["mtime"])
    return out


def library_with_safety() -> list[dict[str, Any]]:
    """库 + 安全评级（每次扫描重算 —— 保证评级与当前文件一致）。"""
    out = []
    for item in scan_library():
        try:
            item["safety"] = SAFE.assess_file(
                Path(item["path"]), kind=item["kind"],
                license_info=item.get("license", ""))
        except Exception as e:      # noqa: BLE001
            item["safety"] = {
                "level": SAFE.LEVEL_NOTICE, "score": 0,
                "reasons": [(SAFE.LEVEL_NOTICE, f"安全检查失败：{e}")],
                "checks": {}, "size": item["size"], "magic": "unknown",
                "scanners": [],
                "scanner_note": "安全检查异常，未能完成",
            }
        out.append(item)
    return out


def delete_item(path_str: str) -> tuple[bool, str]:
    """从库里删一个文件（连同 .meta.json）。"""
    p = Path(path_str).expanduser()
    # ★ 只能删自己目录下的文件
    try:
        p.resolve().relative_to(P.data_dir().resolve())
    except (ValueError, OSError):
        return False, "只能删除 ebookwall 数据目录下的文件"
    if not p.is_file():
        return False, "文件不存在"
    try:
        p.unlink()
    except OSError as e:
        return False, f"删除失败：{e}"
    mp = _meta_path(p)
    if mp.is_file():
        try:
            mp.unlink()
        except OSError:
            pass
    return True, ""


def reveal_folder(path_str: str) -> tuple[bool, str]:
    """在文件管理器里打开所在文件夹。"""
    import subprocess
    import sys
    p = Path(path_str).expanduser()
    if not p.is_file():
        return False, "文件不存在"
    folder = str(p.parent)
    try:
        if sys.platform == "darwin":
            subprocess.run(["open", "-R", str(p)], check=False, timeout=10)
        elif sys.platform.startswith("win"):
            subprocess.run(["explorer", "/select,", str(p)], check=False, timeout=10)
        else:
            subprocess.run(["xdg-open", folder], check=False, timeout=10)
    except (OSError, subprocess.SubprocessError) as e:
        return False, f"打开文件夹失败：{e}"
    return True, folder
