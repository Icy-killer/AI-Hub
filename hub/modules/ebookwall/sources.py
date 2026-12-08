"""下载中心 · ★ 来源适配器（可直连下载的源）。

★★ 授权与性质红线（不可协商）：
   - **每条结果必须带许可信息** —— 没有许可的条目会被打上「许可缺失」标记
   - 需要 API key 的源（Unsplash / Pexels / Pixabay）**如实标注「需要 key」**
     并给申请链接，**绝不假装可用**
   - ★ **不伪装合法性** —— 未经授权的来源（zlibery / Z-Library / Libgen /
     Anna's Archive / Sci-Hub）**只做索引跳转**，并在界面上标注「未经授权」，
     绝不标成「官方 / 正版」
   - ★ **不破解 DRM** —— 不提供任何 DRM 破解工具 / 教程 / 指引
   - ★ **不投递恶意文件** —— 下载后仍走 ``safety.py`` 的**静态初检**
     （★ 那只是静态初检，不是杀毒结果）
   - ★ **不自动下载** —— 全部条目都要用户点；「扫描 / 建议 / 执行」三层
     确认机制不可绕过
   - ★ 人工维护的**总目录**（81 条源与搜索引擎）在 ``directory.py``

**本机实测可用性（2026-12-07 复测）**：
   - OK  Project Gutenberg（``www.gutenberg.org``）—— 公有领域，15561 本
   - OK  Standard Ebooks（``standardebooks.org``）—— 公有领域精校版
   - OK  NASA Image Library（``images-api.nasa.gov``）—— 公有领域
   - OK  arXiv（``export.arxiv.org``）· Crossref · CORE
   - OK  GitHub Releases · Game Jolt · Steam · incompetech · ccMixter
     · Poly Haven
   - WARN Gutenberg JSON 目录接口（``gutendex.com``）—— 实测被墙，改用官方 CSV 目录
   - FAIL Open Library / Internet Archive / Wikimedia Commons / Openverse
     —— 实测 DNS 被污染 + 443 不通，**代码保留但默认关闭**，环境页如实标注
"""
from __future__ import annotations

import csv
import gzip
import io
import json
import re
import ssl
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any

from hub.modules.ebookwall import paths as P

# ── HTTP 基础设施 ──────────────────────────────────────────
_UA = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 " \
      "(KHTML, like Gecko) Chrome/120.0 Safari/537.36 AIHub/1.0"

#: 各源的超时（秒）—— 实测网络很慢，给足时间
TIMEOUT = 30
#: 重试次数
RETRIES = 2

_SSL_CTX = ssl.create_default_context()

#: 全局限流：同一主机的两次请求最小间隔（秒）
_HOST_GAP = 0.6
_last_hit: dict[str, float] = {}
_hit_lock = threading.Lock()


def _throttle(host: str) -> None:
    """简单的主机级限流，避免把对方服务器打挂。"""
    with _hit_lock:
        now = time.time()
        gap = now - _last_hit.get(host, 0.0)
        if gap < _HOST_GAP:
            time.sleep(_HOST_GAP - gap)
        _last_hit[host] = time.time()


def http_get(url: str, *, timeout: int = TIMEOUT, retries: int = RETRIES,
             headers: dict[str, str] | None = None) -> tuple[int, bytes, str]:
    """GET 一个 URL。返回 ``(状态码, 内容, 错误信息)``。

    ★ 失败**如实返回**（不伪造成功、不吞异常）。
    """
    host = urllib.parse.urlparse(url).netloc
    last_err = ""
    for attempt in range(retries + 1):
        try:
            _throttle(host)
            req = urllib.request.Request(url, headers={"User-Agent": _UA,
                                                       "Accept": "*/*",
                                                       **(headers or {})})
            with urllib.request.urlopen(req, timeout=timeout,
                                        context=_SSL_CTX) as r:
                # ★★★ 2026-12-07：★ **分块读**（★ 大文件必须，★ 否则 IncompleteRead）
                #   ★ 实测：★ Gutenberg 目录 CSV 5.6MB，★ 单次 r.read() 会
                #   ★ IncompleteRead(741639 bytes read, 4860819 more expected)。
                chunks: list[bytes] = []
                while True:
                    chunk = r.read(65536)
                    if not chunk:
                        break
                    chunks.append(chunk)
                return r.status, b"".join(chunks), ""
        except urllib.error.HTTPError as e:
            body = b""
            try:
                body = e.read()[:4000]
            except Exception:      # noqa: BLE001
                pass
            if e.code in (429, 503) and attempt < retries:
                time.sleep(1.5 * (attempt + 1))
                continue
            return e.code, body, f"HTTP {e.code}"
        except Exception as e:   # noqa: BLE001
            last_err = f"{type(e).__name__}: {e}"
            if attempt < retries:
                time.sleep(1.0 * (attempt + 1))
                continue
    return 0, b"", last_err or "未知网络错误"


def http_get_large(url: str, *, timeout: int = 180, tries: int = 6,
                   headers: dict[str, str] | None = None
                   ) -> tuple[int, bytes, str]:
    """★ 大文件下载（★ 支持 Range 断点续传）。

    ★ 实测动机：★ Gutenberg 目录 5.6MB 单次读完会被掐断。
    ★ 这里的做法：★ **累计已下载字节**，★ 失败时带 ``Range: bytes=<已下载>-`` 重连，
    ★ 服务端回 206 就接着下，★ 回 200 就从头下。

    ★ 返回 ``(状态码, 内容, 错误信息)``；★ 全失败时返回最后一个错误。
    """
    host = urllib.parse.urlparse(url).netloc
    buf = bytearray()
    last_err = ""
    for attempt in range(tries):
        try:
            _throttle(host)
            h = {"User-Agent": _UA, "Accept": "*/*", **(headers or {})}
            if buf:
                h["Range"] = f"bytes={len(buf)}-"
            req = urllib.request.Request(url, headers=h)
            with urllib.request.urlopen(req, timeout=timeout,
                                        context=_SSL_CTX) as r:
                if r.status == 206 and buf:
                    # ★ 续传：★ 只追加新到的部分
                    while True:
                        chunk = r.read(65536)
                        if not chunk:
                            break
                        buf.extend(chunk)
                else:
                    # ★ 服务端忽略 Range（或从头开始）→ ★ 重置缓冲
                    buf = bytearray()
                    while True:
                        chunk = r.read(65536)
                        if not chunk:
                            break
                        buf.extend(chunk)
                return r.status, bytes(buf), ""
        except Exception as e:      # noqa: BLE001
            last_err = f"{type(e).__name__}: {e}"
            if attempt < tries - 1:
                time.sleep(1.2 * (attempt + 1))
    return 0, bytes(buf), last_err or "下载失败"


def http_get_text(url: str, **kw: Any) -> tuple[int, str, str]:
    code, body, err = http_get(url, **kw)
    return code, body.decode("utf-8", "replace"), err


def _referer_for(url: str) -> str:
    """★ 按来源给出 Referer —— 某些站有防盗链（没 Referer 直接 403）。

    ★ 实测：ccMixter 的 MP3 直链必须带 ``Referer: https://ccmixter.org/``。
    """
    host = urllib.parse.urlparse(url).netloc.lower()
    if not host:
        return ""
    for dom, ref in _REFERER_RULES:
        if host == dom or host.endswith("." + dom):
            return ref
    return ""


#: 域名 → Referer
_REFERER_RULES = [
    ("ccmixter.org", "https://ccmixter.org/"),
    ("incompetech.com", "https://incompetech.com/music/royalty-free/music.html"),
    ("standardebooks.org", "https://standardebooks.org/"),
    ("gutenberg.org", "https://www.gutenberg.org/"),
]


# ================================================================
# 来源定义
# ================================================================
#: 每个来源的静态描述（UI 的「环境 / 来源」页直接用）
SOURCES: list[dict[str, Any]] = [
    {
        "id": "gutenberg",
        "name": "Project Gutenberg",
        "kind": "epub",
        "home": "https://www.gutenberg.org/",
        "license": "Public Domain（公有领域）",
        "license_url": "https://www.gutenberg.org/policy/permission.html",
        "needs_key": False,
        "note": "世界上最大的公有领域电子书库。目录来自官方 CSV feed，"
                "正文为官方 EPUB3 打包。",
        "attribution": "Project Gutenberg",
    },
    {
        "id": "standardebooks",
        "name": "Standard Ebooks",
        "kind": "epub",
        "home": "https://standardebooks.org/",
        "license": "Public Domain（公有领域）",
        "license_url": "https://standardebooks.org/about/",
        "needs_key": False,
        "note": "公有领域书的精校排版版（EPUB3 / Kindle / AZW3）。"
                "下载走两步：先取下载令牌再取文件。",
        "attribution": "Standard Ebooks",
    },
    {
        "id": "nasa",
        "name": "NASA Image Library",
        "kind": "image",
        "home": "https://images.nasa.gov/",
        "license": "Public Domain（NASA 媒体使用政策）",
        "license_url": "https://www.nasa.gov/nasa-brand-center/images-and-media/",
        "needs_key": False,
        "note": "NASA 官方图片库，含高分辨率壁纸。公有领域，需署名 NASA/来源。",
        "attribution": "NASA",
    },
    {
        "id": "gutendex",
        "name": "Gutendex API",
        "kind": "epub",
        "home": "https://gutendex.com/",
        "license": "Public Domain（继承 Gutenberg）",
        "license_url": "https://www.gutenberg.org/policy/permission.html",
        "needs_key": False,
        # ★ 2026-12-07 网络恢复后实测：★ HTTP 200 可达 → ★ 打开
        "enabled": True,
        "note": "Gutenberg 的 JSON 封装 API。★ 本机实测**可达**（★ HTTP 200）；"
                "★ 但 Gutenberg 收录以**古典文学**为主，★ 现代编程书极少"
                "（★ 搜 python 只命中 1 本同名小说《Plague of Pythons》）。",
        "attribution": "Gutendex",
    },
    {
        "id": "openlibrary",
        "name": "Open Library",
        "kind": "epub",
        "home": "https://openlibrary.org/",
        "license": "混合（多数为借阅或公有领域）",
        "license_url": "https://openlibrary.org/licenses",
        "needs_key": False,
        "enabled": False,
        "note": "只取「可下载」条目（借阅制条目不提供下载）。"
                "★ 本机实测**连接被阻断**（★ 复测 2/2 超时，★ DoH 的正确 IP 也连不上 → ★ 是出口层被拦，★ 不是 DNS 问题）。",
        "attribution": "Internet Archive / Open Library",
    },
    {
        "id": "commons",
        "name": "Wikimedia Commons",
        "kind": "image",
        "home": "https://commons.wikimedia.org/",
        "license": "自由许可（CC BY / CC BY-SA / Public Domain 混合）",
        "license_url": "https://commons.wikimedia.org/wiki/Commons:Licensing",
        "needs_key": False,
        "enabled": False,
        "note": "必须带作者与许可。★ 本机实测**连接被阻断**（★ 复测 2/2 超时；★ DoH 的正确 IP 也连不上 → ★ 出口层被拦）。",
        "attribution": "Wikimedia Commons contributors",
    },
    {
        "id": "openverse",
        "name": "Openverse",
        "kind": "image",
        "home": "https://openverse.org/",
        "license": "CC 许可聚合（CC0 / CC BY / CC BY-SA 等）",
        "license_url": "https://openverse.org/terms/",
        "needs_key": False,
        "enabled": False,
        "note": "聚合各 CC 图源。匿名可用但限流较紧。★ 本机实测**连接被阻断**"
                "（★ 复测 2/2 超时；★ DoH 拿到的正确 IP 也连不上 → ★ 出口层被拦，"
                "★ 不是 DNS 问题），★ 代码保留但默认关闭。",
        "attribution": "Openverse",
    },
    {
        "id": "unsplash",
        "name": "Unsplash",
        "kind": "image",
        "home": "https://unsplash.com/",
        "license": "Unsplash License",
        "license_url": "https://unsplash.com/license",
        "needs_key": True,
        "enabled": False,
        "key_env": "UNSPLASH_ACCESS_KEY",
        "apply_url": "https://unsplash.com/developers",
        "note": "高清壁纸首选。**需要 API key** —— 到 Unsplash 开发者页申请，"
                "然后把 key 填进环境变量 UNSPLASH_ACCESS_KEY。",
        "attribution": "Unsplash 摄影师",
    },
    {
        "id": "pexels",
        "name": "Pexels",
        "kind": "image",
        "home": "https://www.pexels.com/",
        "license": "Pexels License",
        "license_url": "https://www.pexels.com/license/",
        "needs_key": True,
        "enabled": False,
        "key_env": "PEXELS_API_KEY",
        "apply_url": "https://www.pexels.com/api/",
        "note": "高清壁纸首选。**需要 API key** —— 到 Pexels API 页申请，"
                "然后把 key 填进环境变量 PEXELS_API_KEY。",
        "attribution": "Pexels 摄影师",
    },
    # ── 2026-12-07 新增：资料文件 / 软件 / 游戏 / 音乐 ─────────
    {
        "id": "arxiv",
        "name": "arXiv",
        "kind": "document",
        "home": "https://arxiv.org/",
        "license": "arXiv 永久许可（作者保留著作权）",
        "license_url": "https://arxiv.org/licenses/assumed-1991-2003/",
        "needs_key": False,
        "note": "物理 / 数学 / CS 预印本，★ 多数可免费下 PDF。实测可达。",
        "attribution": "arXiv 作者",
    },
    {
        "id": "crossref",
        "name": "Crossref",
        "kind": "document",
        "home": "https://www.crossref.org/",
        "license": "出版社许可（需在原文页确认）",
        "license_url": "https://www.crossref.org/",
        "needs_key": False,
        "note": "DOI 元数据聚合，可顺着 DOI 找出版社全文。实测可达。",
        "attribution": "Crossref",
    },
    {
        "id": "zenodo",
        "name": "Zenodo",
        "kind": "document",
        "home": "https://zenodo.org/",
        "license": "Zenodo 默认开放许可",
        "license_url": "https://zenodo.org/licenses",
        "needs_key": False,
        "note": "CERN 开放数据仓 —— 论文 / 数据集 / 软件 / 幻灯片。实测可达。",
        "attribution": "Zenodo / CERN",
    },
    {
        "id": "core",
        "name": "CORE",
        "kind": "document",
        "home": "https://core.ac.uk/",
        "license": "开放获取（逐条不同）",
        "license_url": "https://core.ac.uk/",
        "needs_key": False,
        "note": "英国开放获取聚合库，全文可下。实测可达。",
        "attribution": "CORE",
    },
    {
        "id": "github-releases",
        "name": "GitHub Releases",
        "kind": "software",
        "home": "https://github.com/",
        "license": "多为开源（见仓库 LICENSE）",
        "license_url": "https://docs.github.com/licenses",
        "needs_key": False,
        "note": "开源项目官方发布页。★ 匿名 API 限流 60 次/小时。实测可达。",
        "attribution": "各项目作者",
    },
    {
        "id": "gamejolt",
        "name": "Game Jolt",
        "kind": "game",
        "home": "https://gamejolt.com/",
        "license": "作者自定许可（免费作品需页面确认）",
        "license_url": "https://gamejolt.com/",
        "needs_key": False,
        "note": "独立游戏社区，★ 不少作品免费。实测可达。",
        "attribution": "各作者",
    },
    {
        "id": "steam",
        "name": "Steam",
        "kind": "game",
        "home": "https://store.steampowered.com/",
        "license": "Steam 发行（免费作品限客户端内）",
        "license_url": "https://www.steampowered.com/subscriber_agreement/",
        "needs_key": False,
        "note": "★ 免费游戏专区。实测可达。",
        "attribution": "各发行商",
    },
    {
        "id": "itch-io",
        "name": "itch.io",
        "kind": "game",
        "home": "https://itch.io/",
        "license": "作者自定许可（★ 多为按名字定价）",
        "license_url": "https://itch.io/",
        "needs_key": False,
        "enabled": False,
        "note": "独立游戏平台，★ 大量免费作品。**本机实测 443 不通**，"
                "已实现但默认关闭。",
        "attribution": "各作者",
    },
    {
        "id": "incompetech",
        "name": "incompetech（Kevin MacLeod）",
        "kind": "music",
        "home": "https://incompetech.com/music/royalty-free/music.html",
        "license": "CC BY 4.0（须署名 Kevin MacLeod）",
        "license_url": "https://incompetech.com/music/royalty-free/licenses/",
        "needs_key": False,
        "note": "★ 免版税配乐，MP3 直连下载。曲库清单本地缓存。实测可达。",
        "attribution": "Kevin MacLeod",
    },
    {
        "id": "ccmixter",
        "name": "ccMixter",
        "kind": "music",
        "home": "https://ccmixter.org/",
        "license": "CC 授权（逐条不同）",
        "license_url": "https://ccmixter.org/",
        "needs_key": False,
        "note": "CC 授权混音 / 采样 / 伴奏库。实测可达。",
        "attribution": "各艺术家",
    },
]

SOURCE_BY_ID = {s["id"]: s for s in SOURCES}


def _enabled(source_id: str) -> bool:
    return bool(SOURCE_BY_ID.get(source_id, {}).get("enabled", True))


# ================================================================
# Project Gutenberg —— 官方 CSV 目录 + EPUB3 下载
# ================================================================
#: 目录 CSV 的本地缓存（首次访问时下载，之后离线可用）
_CATALOG_LOCK = threading.Lock()
_CATALOG: list[dict[str, str]] = []
_CATALOG_TS = 0.0
_CATALOG_PATH = P.data_dir() / "pg_catalog.csv"

GUTENBERG_CSV_URL = "https://www.gutenberg.org/cache/epub/feeds/pg_catalog.csv.gz"


def load_gutenberg_catalog(force: bool = False) -> tuple[list[dict[str, str]], str]:
    """加载 Gutenberg 官方目录。返回 ``(行, 错误信息)``。

    优先用本地缓存（24 小时内有效），否则下载。
    """
    global _CATALOG, _CATALOG_TS
    with _CATALOG_LOCK:
        if _CATALOG and not force and (time.time() - _CATALOG_TS) < 86400:
            return _CATALOG, ""
        # 本地缓存
        if not force and _CATALOG_PATH.is_file():
            try:
                age = time.time() - _CATALOG_PATH.stat().st_mtime
                if age < 86400:
                    rows = _read_catalog_csv(_CATALOG_PATH.read_bytes())
                    if rows:
                        _CATALOG, _CATALOG_TS = rows, time.time()
                        return rows, ""
            except Exception:      # noqa: BLE001
                pass
        # 网络下载
        # ★ 2026-12-07：★ 用带 Range 续传的大文件下载（★ 5.6MB 单次读会被掐断）
        code, body, err = http_get_large(GUTENBERG_CSV_URL, timeout=180, tries=6)
        if code != 200 or not body:
            # 网络失败 → 用过期缓存兜底
            if _CATALOG_PATH.is_file():
                try:
                    rows = _read_catalog_csv(_CATALOG_PATH.read_bytes())
                    if rows:
                        _CATALOG, _CATALOG_TS = rows, time.time()
                        return rows, f"目录更新失败（{err}），使用本地缓存"
                except Exception:      # noqa: BLE001
                    pass
            return [], f"Gutenberg 目录下载失败：{err or 'HTTP ' + str(code)}"
        try:
            raw = gzip.decompress(body)
        except OSError:
            raw = body
        rows = _read_catalog_csv(raw)
        if not rows:
            return [], "Gutenberg 目录解析失败"
        try:
            P.ensure_dirs()
            _CATALOG_PATH.write_bytes(raw)
        except OSError:
            pass
        _CATALOG, _CATALOG_TS = rows, time.time()
        return rows, ""


def _read_catalog_csv(raw: bytes) -> list[dict[str, str]]:
    """解析 Gutenberg 目录 CSV。"""
    try:
        text = raw.decode("utf-8", "replace")
    except Exception:      # noqa: BLE001
        return []
    try:
        reader = csv.DictReader(io.StringIO(text))
        rows = []
        for r in reader:
            if r.get("Type") == "Text":     # 只要正文（Text），排除 StillImage
                rows.append(r)
        return rows
    except csv.Error:
        return []


def _gutenberg_cover_url(text_no: str) -> str:
    """Gutenberg 封面缩略图。"""
    return f"https://www.gutenberg.org/cache/epub/{text_no}/pg{text_no}.jpg"


def _gutenberg_epub_url(text_no: str) -> str:
    """Gutenberg EPUB3（含插图）下载地址。"""
    return f"https://www.gutenberg.org/ebooks/{text_no}.epub3.images"


def _gutenberg_epub_plain_url(text_no: str) -> str:
    """Gutenberg EPUB3（纯文本，无插图）—— 更小。"""
    return f"https://www.gutenberg.org/ebooks/{text_no}.epub3.no-images"


def search_gutenberg(query: str, limit: int = 30) -> tuple[list[dict[str, Any]], str]:
    """在 Gutenberg 目录里搜索。返回 ``(结果列表, 错误信息)``。"""
    rows, err = load_gutenberg_catalog()
    if not rows:
        return [], err
    q = query.strip().lower()
    if not q:
        return [], ""
    terms = q.split()
    scored: list[tuple[int, dict[str, str]]] = []
    for r in rows:
        title = (r.get("Title") or "").lower()
        authors = (r.get("Authors") or "").lower()
        subjects = (r.get("Subjects") or "").lower()
        score = 0
        for t in terms:
            if t in title:
                score += 10
            if t in authors:
                score += 6
            if t in subjects:
                score += 2
        if score:
            # 标题开头命中的排前面
            if title.startswith(q):
                score += 20
            scored.append((score, r))
    scored.sort(key=lambda x: (-x[0], x[1].get("Title") or ""))
    out: list[dict[str, Any]] = []
    for score, r in scored[:limit]:
        no = (r.get("Text#") or "").strip()
        title = (r.get("Title") or "").strip()
        if not no or not title:
            continue
        out.append(_mk_item(
            sid="gutenberg",
            kind="epub",
            title=title,
            authors=(r.get("Authors") or "").strip(),
            language=(r.get("Language") or "en").strip(),
            url=_gutenberg_epub_url(no),
            license_text="Public Domain（Project Gutenberg）",
            license_url="https://www.gutenberg.org/policy/permission.html",
            thumb=_gutenberg_cover_url(no),
            download_url=_gutenberg_epub_url(no),
            size=0,
            meta={
                "gutenberg_id": no,
                "subjects": (r.get("Subjects") or "")[:400],
                "issued": (r.get("Issued") or "").strip(),
                "bookshelves": (r.get("Bookshelves") or "")[:200],
                "bookshelf": (r.get("Bookshelves") or "")[:200],
                "category": "Public Domain",
                "format": "EPUB",
            },
            score=score,
        ))
    return out, ""


# ================================================================
# Standard Ebooks —— HTML 搜索 + 两步令牌下载
# ================================================================
SE_SEARCH = "https://standardebooks.org/ebooks?query={q}"

#: 从搜索页抓 /ebooks/<author-slug>/<book-slug>/<reader-slug>
_SE_RE = re.compile(
    r'href="(/ebooks/([a-z0-9-]+)/([a-z0-9-]+)/([a-z0-9-]+))"')
#: 搜索页上的书名（在链接文本里）
_SE_TITLE_RE = re.compile(
    r'<a href="(/ebooks/[a-z0-9-]+/[a-z0-9-]+/[a-z0-9-]+)"[^>]*>(.*?)</a>',
    re.S)


def _se_cover_url(book_slug: str) -> str:
    return f"https://standardebooks.org/ebooks/{book_slug}/cover.jpg"


def search_standardebooks(query: str, limit: int = 30
                          ) -> tuple[list[dict[str, Any]], str]:
    """搜索 Standard Ebooks。返回 ``(结果, 错误)``。"""
    url = SE_SEARCH.format(q=urllib.parse.quote(query.strip()))
    code, html, err = http_get_text(url)
    if code != 200:
        return [], f"Standard Ebooks 不可达（{err or 'HTTP ' + str(code)}）"
    seen: set[str] = set()
    out: list[dict[str, Any]] = []
    for m in _SE_TITLE_RE.finditer(html):
        href, inner = m.group(1), m.group(2)
        if href in seen:
            continue
        seen.add(href)
        title = re.sub(r"<[^>]+>", "", inner).strip()
        if not title:
            continue
        parts = href.strip("/").split("/")     # ebooks/author/book/reader
        if len(parts) < 4:
            continue
        author_slug, book_slug, reader_slug = parts[1], parts[2], parts[3]
        dl_name = f"{author_slug}_{book_slug}_{reader_slug}.epub"
        out.append(_mk_item(
            sid="standardebooks",
            kind="epub",
            title=title,
            authors=author_slug.replace("-", " ").title(),
            language="en",
            url=f"https://standardebooks.org{href}",
            license_text="Public Domain（Standard Ebooks 精校版）",
            license_url="https://standardebooks.org/about/",
            thumb=_se_cover_url(f"{author_slug}/{book_slug}"),
            download_url=f"https://standardebooks.org{href}/downloads/{dl_name}",
            size=0,
            meta={
                "author_slug": author_slug,
                "book_slug": book_slug,
                "reader_slug": reader_slug,
                "download_name": dl_name,
                "category": "Public Domain",
                "se_kind": "standard_ebooks",
            },
            score=0,
        ))
        if len(out) >= limit:
            break
    return out, ""


def se_resolve_download(download_url: str) -> tuple[str, str]:
    """★ Standard Ebooks 需要两步：先取下载令牌，再取真正的文件。

    返回 ``(最终文件 URL, 错误信息)``。
    """
    code, html, err = http_get_text(download_url)
    if code != 200:
        return "", f"取下载令牌失败（{err or 'HTTP ' + str(code)}）"
    m = re.search(r"download-token=[0-9a-zA-Z.]+", html)
    if not m:
        return "", "下载页里没找到下载令牌（Standard Ebooks 页面结构可能变了）"
    joiner = "&" if "?" in download_url else "?"
    return f"{download_url}{joiner}{m.group(0)}", ""


# ================================================================
# NASA Image Library —— 公有领域图片
# ================================================================
NASA_SEARCH = "https://images-api.nasa.gov/search?q={q}&media_type=image"


def _nasa_pick_link(links: list[dict[str, Any]], prefer: str = "~orig.jpg") -> str:
    """从 links 里挑一个尺寸合适的图。"""
    thumbs = [l for l in links if l.get("href", "").endswith("~thumb.jpg")]
    medium = [l for l in links if l.get("href", "").endswith("~medium.jpg")]
    orig = [l for l in links if l.get("href", "").endswith("~orig.jpg")]
    for group in (medium, orig, thumbs):
        if group:
            return group[0]["href"]
    return links[0]["href"] if links else ""


def search_nasa(query: str, limit: int = 30) -> tuple[list[dict[str, Any]], str]:
    """搜索 NASA 图片库。返回 ``(结果, 错误)``。"""
    url = NASA_SEARCH.format(q=urllib.parse.quote(query.strip()))
    code, body, err = http_get(url, timeout=40)
    if code != 200:
        return [], f"NASA 图片库不可达（{err or 'HTTP ' + str(code)}）"
    try:
        data = json.loads(body.decode("utf-8", "replace"))
    except (ValueError, UnicodeDecodeError) as e:
        return [], f"NASA 返回解析失败：{e}"
    items = (data.get("collection") or {}).get("items") or []
    out: list[dict[str, Any]] = []
    for it in items[:limit]:
        d = (it.get("data") or [{}])[0]
        links = it.get("links") or []
        src = _nasa_pick_link(links)
        if not src:
            continue
        nasa_id = d.get("nasa_id") or ""
        creator = d.get("secondary_creator") or d.get("center") or "NASA"
        out.append(_mk_item(
            sid="nasa",
            kind="image",
            title=(d.get("title") or nasa_id or "NASA Image").strip(),
            authors=creator,
            language="en",
            url=f"https://images.nasa.gov/details/{nasa_id}",
            license_text="Public Domain（NASA 媒体使用政策）",
            license_url="https://www.nasa.gov/nasa-brand-center/images-and-media/",
            thumb=src,
            download_url=src,
            size=0,
            meta={
                "nasa_id": nasa_id,
                "center": d.get("center") or "",
                "date_created": d.get("date_created") or "",
                "description": (d.get("description") or "")[:600],
                "keywords": d.get("keywords") or [],
                "category": "Public Domain",
                "attribution": f"NASA / {creator}",
            },
            score=0,
        ))
    return out, ""


# ================================================================
# 已实现但默认关闭的源（网络不通时可手动开启）
# ================================================================
def search_gutendex(query: str, limit: int = 30
                    ) -> tuple[list[dict[str, Any]], str]:
    """Gutendex（Gutenberg JSON API）。"""
    url = f"https://gutendex.com/books?search={urllib.parse.quote(query.strip())}"
    code, body, err = http_get(url)
    if code != 200:
        return [], f"Gutendex 不可达（{err or 'HTTP ' + str(code)}）"
    try:
        data = json.loads(body.decode("utf-8", "replace"))
    except (ValueError, UnicodeDecodeError) as e:
        return [], f"Gutendex 返回解析失败：{e}"
    out: list[dict[str, Any]] = []
    for b in (data.get("results") or [])[:limit]:
        fmts = b.get("formats") or {}
        epub = fmts.get("application/epub+zip") or fmts.get("application/epub")
        if not epub:
            continue          # ★ 只取可下载的
        out.append(_mk_item(
            sid="gutendex",
            kind="epub",
            title=(b.get("title") or "").strip(),
            authors=", ".join(a.get("name", "") for a in b.get("authors") or []),
            language=(b.get("languages") or ["en"])[0],
            url=f"https://gutendex.com/books/{b.get('id')}",
            license_text="Public Domain（Project Gutenberg）",
            license_url="https://www.gutenberg.org/policy/permission.html",
            thumb=(b.get("formats") or {}).get("image/jpeg", ""),
            download_url=epub,
            size=0,
            meta={"gutenberg_id": b.get("id"), "category": "Public Domain"},
            score=0,
        ))
    return out, ""


def search_openlibrary(query: str, limit: int = 30
                        ) -> tuple[list[dict[str, Any]], str]:
    """Open Library —— 只取「可下载」（ebook_access=public）条目。"""
    url = ("https://openlibrary.org/search.json?q={q}&limit={n}"
           "&fields=key,title,author_name,ia,ebook_access,first_publish_year")
    code, body, err = http_get(url)
    if code != 200:
        return [], f"Open Library 不可达（{err or 'HTTP ' + str(code)}）"
    try:
        data = json.loads(body.decode("utf-8", "replace"))
    except (ValueError, UnicodeDecodeError) as e:
        return [], f"Open Library 返回解析失败：{e}"
    out: list[dict[str, Any]] = []
    for d in (data.get("docs") or [])[:limit * 2]:
        access = (d.get("ebook_access") or "").lower()
        if access not in ("public", "printdisabled", "borrowable"):
            continue          # ★ borrowable = 只能借阅，不能下载 → 跳过
        if access == "borrowable":
            continue
        ia = d.get("ia") or []
        if not ia:
            continue
        ident = ia[0]
        out.append(_mk_item(
            sid="openlibrary",
            kind="epub",
            title=(d.get("title") or "").strip(),
            authors=", ".join(d.get("author_name") or []),
            language="en",
            url=f"https://openlibrary.org{d.get('key', '')}",
            license_text="Public Domain / 可下载（Open Library）",
            license_url="https://openlibrary.org/licenses",
            thumb=f"https://covers.openlibrary.org/b/id/{ident}-M.jpg",
            download_url=f"https://archive.org/download/{ident}/{ident}.epub",
            size=0,
            meta={"archive_id": ident, "category": "Public Domain"},
            score=0,
        ))
        if len(out) >= limit:
            break
    return out, ""


def search_commons(query: str, limit: int = 30
                   ) -> tuple[list[dict[str, Any]], str]:
    """Wikimedia Commons —— 必须带作者与许可。"""
    url = ("https://commons.wikimedia.org/w/api.php?action=query&format=json"
           "&generator=search&gsrsearch={q}&gsrnamespace=6&gsrlimit={n}"
           "&prop=imageinfo&iiprop=url|size|mime|extmetadata")
    code, body, err = http_get(url)
    if code != 200:
        return [], f"Wikimedia Commons 不可达（{err or 'HTTP ' + str(code)}）"
    try:
        data = json.loads(body.decode("utf-8", "replace"))
    except (ValueError, UnicodeDecodeError) as e:
        return [], f"Commons 返回解析失败：{e}"
    out: list[dict[str, Any]] = []
    pages = (data.get("query") or {}).get("pages") or {}
    for page in pages.values():
        ii = (page.get("imageinfo") or [{}])[0]
        meta_raw = ii.get("extmetadata") or {}

        def mv(k: str) -> str:
            return (meta_raw.get(k) or {}).get("value", "") or ""
        out.append(_mk_item(
            sid="commons",
            kind="image",
            title=(page.get("title") or "").replace("File:", "").strip(),
            authors=_strip_html(mv("Artist"))[:120],
            language="en",
            url=f"https://commons.wikimedia.org/wiki/{urllib.parse.quote(page.get('title', ''))}",
            license_text=_strip_html(mv("LicenseShortName")) or "见来源页",
            license_url="https://commons.wikimedia.org/wiki/Commons:Licensing",
            thumb=ii.get("thumburl") or ii.get("url", ""),
            download_url=ii.get("url", ""),
            size=int(ii.get("size") or 0),
            meta={"description": _strip_html(mv("ImageDescription"))[:400],
                  "attribution": _strip_html(mv("Artist"))[:120],
                  "category": "自由许可"},
            score=0,
        ))
        if len(out) >= limit:
            break
    return out, ""


def search_openverse(query: str, limit: int = 30
                     ) -> tuple[list[dict[str, Any]], str]:
    """Openverse —— 聚合 CC 图源。"""
    url = f"https://api.openverse.org/v1/images/?q={urllib.parse.quote(query.strip())}" \
          f"&page_size={min(limit, 20)}"
    code, body, err = http_get(url)
    if code != 200:
        return [], f"Openverse 不可达（{err or 'HTTP ' + str(code)}）"
    try:
        data = json.loads(body.decode("utf-8", "replace"))
    except (ValueError, UnicodeDecodeError) as e:
        return [], f"Openverse 返回解析失败：{e}"
    out: list[dict[str, Any]] = []
    for r in (data.get("results") or [])[:limit]:
        out.append(_mk_item(
            sid="openverse",
            kind="image",
            title=(r.get("title") or r.get("foreign_landing_url") or "").strip(),
            authors=(r.get("creator") or "")[:120],
            language="en",
            url=r.get("foreign_landing_url") or "",
            license_text=(r.get("license") or "").upper() or "见来源页",
            license_url=r.get("license_url") or "",
            thumb=r.get("thumbnail") or r.get("url", ""),
            download_url=r.get("url", ""),
            size=0,
            meta={"attribution": (r.get("creator") or "")[:120],
                  "category": "CC 许可"},
            score=0,
        ))
    return out, ""


def _strip_html(s: str) -> str:
    return re.sub(r"<[^>]+>", "", s or "").strip()


# ================================================================
# Unsplash / Pexels —— 需要 API key
# ================================================================
def search_unsplash(query: str, limit: int = 30
                    ) -> tuple[list[dict[str, Any]], str]:
    """Unsplash —— 需要 ``UNSPLASH_ACCESS_KEY``。"""
    import os
    key = os.environ.get("UNSPLASH_ACCESS_KEY", "").strip()
    if not key:
        return [], "需要 API key：请到 https://unsplash.com/developers 申请，" \
                   "然后设置环境变量 UNSPLASH_ACCESS_KEY"
    url = f"https://api.unsplash.com/search/photos?query={urllib.parse.quote(query.strip())}" \
          f"&per_page={min(limit, 30)}"
    code, body, err = http_get(url, headers={"Authorization": f"Client-ID {key}"})
    if code != 200:
        return [], f"Unsplash 不可达（{err or 'HTTP ' + str(code)}）"
    try:
        data = json.loads(body.decode("utf-8", "replace"))
    except (ValueError, UnicodeDecodeError) as e:
        return [], f"Unsplash 返回解析失败：{e}"
    out: list[dict[str, Any]] = []
    for r in (data.get("results") or [])[:limit]:
        out.append(_mk_item(
            sid="unsplash",
            kind="image",
            title=(r.get("description") or r.get("alt_description") or "").strip()[:160],
            authors=(r.get("user") or {}).get("name", "")[:120],
            language="en",
            url=r.get("links", {}).get("html", ""),
            license_text="Unsplash License",
            license_url="https://unsplash.com/license",
            thumb=r.get("urls", {}).get("small", ""),
            download_url=r.get("urls", {}).get("full", ""),
            size=0,
            meta={"attribution": (r.get("user") or {}).get("name", "")[:120],
                  "category": "Unsplash License"},
            score=0,
        ))
    return out, ""


def search_pexels(query: str, limit: int = 30
                  ) -> tuple[list[dict[str, Any]], str]:
    """Pexels —— 需要 ``PEXELS_API_KEY``。"""
    import os
    key = os.environ.get("PEXELS_API_KEY", "").strip()
    if not key:
        return [], "需要 API key：请到 https://www.pexels.com/api/ 申请，" \
                   "然后设置环境变量 PEXELS_API_KEY"
    url = f"https://api.pexels.com/v1/search?query={urllib.parse.quote(query.strip())}" \
          f"&per_page={min(limit, 80)}"
    code, body, err = http_get(url, headers={"Authorization": key})
    if code != 200:
        return [], f"Pexels 不可达（{err or 'HTTP ' + str(code)}）"
    try:
        data = json.loads(body.decode("utf-8", "replace"))
    except (ValueError, UnicodeDecodeError) as e:
        return [], f"Pexels 返回解析失败：{e}"
    out: list[dict[str, Any]] = []
    for r in (data.get("photos") or [])[:limit]:
        src = r.get("src") or {}
        out.append(_mk_item(
            sid="pexels",
            kind="image",
            title=(r.get("alt") or "")[:160] or "Pexels Photo",
            authors=r.get("photographer", "")[:120],
            language="en",
            url=r.get("url", ""),
            license_text="Pexels License",
            license_url="https://www.pexels.com/license/",
            thumb=src.get("medium") or src.get("large", ""),
            download_url=src.get("original") or src.get("large", ""),
            size=0,
            meta={"attribution": r.get("photographer", "")[:120],
                  "category": "Pexels License"},
            score=0,
        ))
    return out, ""


# ================================================================
# 统一入口
# ================================================================
#: kind → 可用来源
#:
#: ★ 2026-12-07 扩充：★ 从 2 类（epub / image）扩到 **6 类**
#:   image（图片 / 壁纸）· ebook（电纸书）· document（资料文件）
#:   software（软件）· game（游戏）· music（音乐）
_KIND_SOURCES = {
    "epub": [("gutenberg", search_gutenberg),
             ("standardebooks", search_standardebooks),
             ("gutendex", search_gutendex),
             ("openlibrary", search_openlibrary),
             # ★★ 2026-12-07 新增（★ 全部免 key，★ 全部本机实测可达）
             ("gutenberg-text", "gutenberg_text"),
             ("netlib", "netlib"),
             ("audiobookbay", "audiobookbay"),
             ("douban-books", "douban_books"),
             # ★★ 2026-12-07 第二轮（★ 实测记录 probe_round2/3）
             #   ★ github-ebooks —— ★ api.github.com 仓库搜索（★ 不用 token）
             #   ★ gutenberg-direct —— ★ PG 纯文本直链（★ 实测 200）
             #   ★ shuge / chaoxing / nlc —— ★ 国内图书站
             ("github-ebooks", "github_ebooks"),
             ("gutenberg-direct", "gutenberg_direct"),
             ("shuge", "shuge_books"),
             ("chaoxing", "chaoxing_books"),
             ("nlc", "nlc_books")],
    "image": [("nasa", search_nasa),
              ("commons", search_commons),
              ("openverse", search_openverse),
              ("unsplash", search_unsplash),
              ("pexels", search_pexels),
              # ★★ 2026-12-07 新增（★ 全部免 key，★ 全部本机实测可达）
              ("bing-cn-images", "bing_cn_images"),
              ("sogou-images", "sogou_images"),
              ("so-images", "so_images"),
              ("wallpapers-com", "wallpapers_com"),
              ("picsum", "picsum"),
              # ★★ 2026-12-07 第二轮（★ 国内免费图库 + Bing 壁纸频道）
              ("cn-stock", "cn_stock"),
              ("bing-wallpaper", "bing_wallpaper"),
              ("picsum-list", "picsum_list"),
              ("safebooru", "safebooru"),
              ("wallpaperaccess", "wallpaperaccess")],
    # ── 新增 4 类（实现在 extra_sources.py）──
    "document": [("arxiv", "arxiv"),
                 ("crossref", "crossref"),
                 ("zenodo", "zenodo"),
                 ("core", "core"),
                 # ★★ 2026-12-07 新增（★ 全部免 key，★ 全部本机实测可达）
                 ("hal", "hal"),
                 ("datacite", "datacite"),
                 ("doaj-api", "doaj_api"),
                 ("osf-api", "osf_api"),
                 ("bilibili-search", "bilibili_search"),
                 ("csdn-search", "csdn_search"),
                 # ★★ 2026-12-07 第二轮（★ OpenAlex / PubMed · ★ 实测 200）
                 ("openalex", "openalex"),
                 ("pubmed", "pubmed")],
    "software": [("github-releases", "github_releases"),
                 # ★★ 2026-12-07 新增
                 ("npmmirror", "npmmirror"),
                 ("crates-io", "crates_io"),
                 ("gitee-search", "gitee_search"),
                 # ★★ 2026-12-07 第二轮（★ GitHub 仓库搜索 / Homebrew / conda-forge）
                 ("github-repos", "github_repos"),
                 ("homebrew", "homebrew"),
                 ("conda-forge", "conda_forge"),
                 ("unpkg", "unpkg_pkg"),
                 ("aliyun-mirror", "aliyun_mirror")],
    "game": [("gamejolt", "gamejolt"),
             ("steam", "steam_free"),
             ("itch-io", "itchio"),
             # ★★ 2026-12-07 新增
             ("steam-search", "steam_search"),
             ("steam-free-json", "steam_free_json"),
             ("lutris-api", "lutris_api")],
    "music": [("incompetech", "incompetech"),
              ("ccmixter", "ccmixter"),
              # ★★ 2026-12-07 新增
              ("itunes-search", "itunes_search"),
              ("musicbrainz", "musicbrainz")],
    # ── ★ 网盘资源（★ 用户提供的 mac-gm.com）──
    "netdisk": [("macgm", "macgm"),
                # ★★ 2026-12-07 第二轮（★ GitHub 加速镜像 · ★ 实测下载成功）
                ("gh-accelerate", "gh_accelerate")],
}

#: 旧 kind 名 → 新 kind 名（保持前端向后兼容）
_KIND_ALIAS = {
    "epub": "epub",
    "ebook": "epub",
    "book": "epub",
    "image": "image",
    "wallpaper": "image",
    "wall": "image",
    "document": "document",
    "doc": "document",
    "paper": "document",
    "software": "software",
    "app": "software",
    "game": "game",
    "music": "music",
    "audio": "music",
    # ★ 网盘（★ mac-gm.com）
    "netdisk": "netdisk",
    "pan": "netdisk",
    "网盘": "netdisk",
}


#: ★ 浏览模式（空关键词）时各类型使用的**默认关键词**
#:   —— ★ 有些源的 API 必须带 q（★ 不给就返回空），
#:   ⇒ 浏览模式给一个中性词，★ 让「不搜索也能看到东西」
_BROWSE_DEFAULT = {
    "epub": "fiction",
    "image": "earth",
    "document": "research",
    "software": "python",
    "game": "game",
    "music": "instrumental",
    "netdisk": "Mac",
}


def _resolve_kind(kind: str) -> str:
    """把前端传来的 kind 规整到内部标准名。"""
    k = (kind or "").strip().lower()
    return _KIND_ALIAS.get(k, k if k in _KIND_SOURCES else "epub")


def _mk_item(*, sid: str, kind: str, title: str, authors: str, language: str,
             url: str, license_text: str, license_url: str, thumb: str,
             download_url: str, size: int, meta: dict[str, Any],
             score: int = 0) -> dict[str, Any]:
    """统一的搜索结果条目。"""
    _ensure_new_sources()
    return {
        "id": f"{sid}:{abs(hash(download_url or url)) & 0xFFFFFFFF:08x}",
        "source": sid,
        "source_name": SOURCE_BY_ID.get(sid, {}).get("name", sid),
        "kind": kind,
        "title": title,
        "authors": authors,
        "language": language,
        "url": url,
        "license": license_text or "许可信息缺失",
        "license_url": license_url,
        "license_missing": not bool(license_text.strip()),
        "thumb": thumb,
        "download_url": download_url,
        "size": size,
        "size_text": P.human_size(size) if size else "未知",
        "meta": meta,
        "score": score,
    }


def search(query: str, kind: str = "epub", sources: list[str] | None = None,
           limit: int = 30, *,
           browse: bool = False,
           filters: dict[str, Any] | None = None) -> dict[str, Any]:
    """跨来源搜索 / 浏览。

    :param kind: ``epub`` / ``image`` / ``document`` / ``software`` /
                 ``game`` / ``music``（旧名 ``wallpaper`` / ``book`` 也认）
    :param sources: 指定来源 id 列表；空 = 该类型下所有**已启用**的源
    :param browse: ★ True = **浏览模式** —— 允许关键词为空
                  （★ 用户诉求：「要搜索才能下载」是错的 ⇒ 必须能直接浏览 + 筛选）
    :param filters: 筛选维度（见 ``extra_sources.filter_items``）
    :return: ``{"items": [...], "by_source": {...}, "errors": [...], "query": ...}``
    """
    query = (query or "").strip()
    kind = _resolve_kind(kind)
    _ensure_new_sources()
    # ★ filters 归一化成 dict（★ 否则 **None 会炸）
    filters = dict(filters or {})
    out: dict[str, Any] = {"items": [], "by_source": {}, "errors": [],
                           "query": query, "kind": kind, "total": 0,
                           "browse": bool(browse)}
    if not query and not browse:
        out["errors"].append("关键词为空")
        return out
    # ★ 浏览模式：★ 用中性默认词（★ 有些源的 API 不给 q 就返回空）
    eff_query = query or _BROWSE_DEFAULT.get(kind, "the")
    allowed = sources or []
    # ★ 2026-12-07：★ 收集待执行的源（★ ★ 循环结束后统一并发跑）
    _plan: list[tuple[str, Any]] = []
    for sid, fn in _KIND_SOURCES[kind]:
        if allowed and sid not in allowed:
            continue
        # ★ 只对**旧源表**里的源查 enabled 开关；新源默认启用
        if sid in SOURCE_BY_ID and not _enabled(sid):
            src = SOURCE_BY_ID.get(sid, {})
            out["errors"].append({
                "source": sid,
                "name": src.get("name", sid),
                "skipped": True,
                "reason": src.get("note", "该来源当前不可用"),
            })
            continue
        # 新源用的是 extra_sources 里的函数（名字不同）
        if isinstance(fn, str):
            # ★★ 2026-12-07：★ 先试 new_sources（★ 新增的无 key 源）
            #   ★ —— ★ 键是**源 id**（★ 与 ``_KIND_SOURCES`` 一致）
            #   ★ 没有再回落 extra_sources（★ 旧的四类源）
            resolved = None
            try:
                from hub.modules.ebookwall import new_sources as NS
                resolved = NS.SEARCH_FUNCS.get(sid)
                if resolved is None:
                    resolved = NS.SEARCH_FUNCS.get(fn)
            except Exception:       # noqa: BLE001
                resolved = None
            if resolved is None:
                # ★★ 2026-12-07 第二轮：★ round2_sources（★ GitHub 系 + 国内站）
                try:
                    from hub.modules.ebookwall import round2_sources as R2
                    resolved = R2.ROUND2_SEARCH_FUNCS.get(sid)
                    if resolved is None:
                        resolved = R2.ROUND2_SEARCH_FUNCS.get(fn)
                except Exception:       # noqa: BLE001
                    resolved = None
            if resolved is not None:
                fn = resolved
            else:
                try:
                    from hub.modules.ebookwall import extra_sources as EX
                    fn = getattr(EX, "search_" + fn)
                except Exception as e:       # noqa: BLE001
                    out["errors"].append({"source": sid, "name": sid,
                                          "reason": f"源未加载：{e}"})
                    continue
        # ★★★ 2026-12-07：★ **并发执行**（★ ★ **原来是串行，★ 一个被墙的源
        #   就拖 30 秒，★ 实测搜索要 49 秒**）★★
        #   ★ 做法：★ 收集要跑的源 → ★ **线程池并行** → ★ **按原顺序拼回**
        #   ★ ★ 保证输出稳定（★ 不因并发完成顺序而抖动）
        _plan.append((sid, fn))
    # ★★★ 2026-12-07：★ **并发执行所有源**（★ ★ 串行时 49 秒）
    if _plan:
        def _run_one(entry: tuple[str, Any]) -> tuple[str, list[Any], str]:
            """★ 跑一个源，★ 返回 (sid, items, err)。★ ★ 绝不抛异常出去。"""
            sid, fn = entry
            # ★ 网盘源：★ 走自己的适配器（★ 目录在本地缓存，★ 网盘链另解析）
            if sid == "macgm":
                try:
                    from hub.modules.ebookwall import netdisk as ND
                    rows, nerr = ND.search(eff_query, limit=limit)
                    if nerr:
                        return sid, ND.to_items(rows), nerr
                    return sid, ND.to_items(rows), ""
                except Exception as e:       # noqa: BLE001
                    return sid, [], f"内部错误：{type(e).__name__}: {e}"
            try:
                if isinstance(fn, str):
                    items, err = fn(eff_query, limit)
                else:
                    # ★★ 新源函数：★ 把筛选维度**真的传进去**
                    fk = dict(filters or {})
                    try:
                        items, err = fn(eff_query, limit=limit, **fk)
                    except TypeError as te:
                        # ★ 有些源不接筛选参数 —— ★ ★ **不要**在这里吞掉
                        #   源内部的 TypeError（★ 会掩盖真错）
                        msg = str(te)
                        if "positional argument" in msg or \
                                "unexpected keyword" in msg:
                            items, err = fn(eff_query, limit=limit)
                        else:
                            raise
            except Exception as e:       # noqa: BLE001
                items, err = [], f"内部错误：{type(e).__name__}: {e}"
            return sid, items, err

        # ★ ★ **线程池**：★ 源是同步 IO（urllib），★ ★ **用线程而不是 asyncio**
        from concurrent.futures import ThreadPoolExecutor
        workers = min(12, max(2, len(_plan)))
        with ThreadPoolExecutor(max_workers=workers,
                                thread_name_prefix="ewsearch") as _pool:
            _futures = [_pool.submit(_run_one, e) for e in _plan]
            _results: dict[str, tuple[list[Any], str]] = {}
            for _f in _futures:
                try:
                    _sid, _items, _err = _f.result()
                except Exception as e:       # noqa: BLE001
                    _sid, _items, _err = "", [], f"内部错误：{type(e).__name__}: {e}"
                _results[_sid] = (_items, _err)
        # ★ ★ **按源表原顺序拼回**（★ ★ 保证输出稳定）
        for _sid, _fn in _plan:
            _items, _err = _results.get(_sid, ([], ""))
            if _err:
                out["errors"].append({
                    "source": _sid,
                    "name": SOURCE_BY_ID.get(_sid, {}).get("name", _sid),
                    "reason": _err})
            out["by_source"][_sid] = len(_items)
            out["items"].extend(_items)

    # 去重（同一 URL 只留一条）
    seen: set[str] = set()
    uniq: list[dict[str, Any]] = []
    for it in out["items"]:
        key = it.get("download_url") or it.get("url")
        if key and key in seen:
            continue
        if key:
            seen.add(key)
        uniq.append(it)
    # ★ 筛选 + 排序
    if filters:
        try:
            from hub.modules.ebookwall import extra_sources as EX
            # ★★ 图片类：★ 走**真实像素**筛选（★ 新源已经把尺寸/类别
            #   ★ 传给源侧了，★ 这里只按实测像素做最后一道把关）
            if kind == "image":
                from hub.modules.ebookwall import new_sources as NS
                before = len(uniq)
                uniq = NS.filter_by_real_size(
                    uniq, filters.get("size_id") or "",
                    filters.get("aspect") or "",
                    probe=10)
                if before != len(uniq):
                    out["filtered_by_real_size"] = {
                        "before": before, "after": len(uniq)}
            else:
                uniq = EX.filter_items(uniq, kind=kind, **filters)
        except Exception as e:       # noqa: BLE001
            out["errors"].append({"source": "filter",
                                  "name": "筛选器",
                                  "reason": f"筛选失败：{e}"})
    out["items"] = uniq[:P.MAX_ENTRIES]
    out["total"] = len(out["items"])
    return out


def source_status() -> list[dict[str, Any]]:
    """各来源的状态（UI 的「环境 / 来源」页）。"""
    import os
    _ensure_new_sources()
    out: list[dict[str, Any]] = []
    for s in SOURCES:
        item = dict(s)
        item["enabled"] = bool(s.get("enabled", True))
        if s.get("needs_key"):
            key = os.environ.get(s.get("key_env", ""), "").strip()
            item["has_key"] = bool(key)
            item["key_state"] = "已配置" if key else "需要 key"
        else:
            item["has_key"] = True
            item["key_state"] = "无需 key"
        out.append(item)
    return out


# ================================================================
# ★ 新源登记（★ 必须放在**文件末尾** —— ★ 否则 new_sources 导入
#   sources 时会形成循环导入，★ 且 new_sources 还没定义完）
# ================================================================
# ★ ★ 注意：★ **不要**在这里直接调用 —— ★ 会形成循环导入
#   （new_sources → sources → new_sources）。
#   ★ 改成**懒注册**：★ 第一次用到 SOURCES / SOURCE_BY_ID 时才注册。
_REGISTERED = False


def _ensure_new_sources() -> None:
    """★ 懒注册新源（★ 避免循环导入）。"""
    global _REGISTERED
    if _REGISTERED:
        return
    _REGISTERED = True
    entries: list[dict[str, Any]] = []
    try:
        from hub.modules.ebookwall import new_sources as NS
        entries += list(NS.NEW_SOURCES) + list(NS.REVERSE_SOURCE_ENTRIES)
    except Exception:      # noqa: BLE001
        pass
    # ★★ 2026-12-07 第二轮（★ GitHub 系 + 国内站）
    try:
        from hub.modules.ebookwall import round2_sources as R2
        entries += list(R2.ROUND2_SOURCES)
    except Exception:      # noqa: BLE001
        pass
    for entry in entries:
        sid = entry.get("id")
        if not sid or sid in SOURCE_BY_ID:
            continue
        item = {
            "id": sid,
            "name": entry.get("name", sid),
            "kind": entry.get("kind", "image"),
            "home": entry.get("home", ""),
            "license": entry.get("license", ""),
            "license_url": entry.get("license_url", ""),
            "needs_key": bool(entry.get("needs_key", False)),
            "direct_download": bool(entry.get("direct_download", False)),
            "enabled": True,
            "note": entry.get("note", ""),
            "added": entry.get("added", "2026-12-07"),
        }
        SOURCES.append(item)
        SOURCE_BY_ID[sid] = item
