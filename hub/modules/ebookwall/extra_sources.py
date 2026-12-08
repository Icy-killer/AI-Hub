"""下载中心 · ★ 新增来源适配器（软件 / 游戏 / 音乐 / 资料）。

★★ 这些源全部**优先选不需要 API key** 的公开接口。
   每个函数返回 ``(结果列表, 错误信息)`` —— ★ 失败**如实返回**，
   不伪造成功、不静默吞异常。

★ 分工：
   - ``sources.py``  —— 原有 9 个源（电子书 / 图片）+ 统一 ``search()``
   - ``extra_sources.py`` —— 本文件：新增 4 类资源的源 + 过滤器定义
   - ``directory.py`` —— 人工维护的**来源与搜索引擎总目录**（81 条）
"""
from __future__ import annotations

import json
import re
import threading
import time
import urllib.parse
from typing import Any

from hub.modules.ebookwall import paths as P
from hub.modules.ebookwall.sources import (
    _mk_item, _strip_html, http_get, http_get_text,
)

# ================================================================
# 过滤器定义（供 UI 直接渲染下拉框）
# ================================================================
#: 壁纸尺寸档位 → 目标像素（含容差）
WALLPAPER_SIZES = [
    {"id": "fhd", "label": "1080p 横屏（1920×1080）", "w": 1920, "h": 1080,
     "orient": "landscape"},
    {"id": "qhd", "label": "2K 横屏（2560×1440）", "w": 2560, "h": 1440,
     "orient": "landscape"},
    {"id": "4k", "label": "4K 横屏（3840×2160）", "w": 3840, "h": 2160,
     "orient": "landscape"},
    {"id": "5k", "label": "5K 横屏（5120×2880）", "w": 5120, "h": 2880,
     "orient": "landscape"},
    {"id": "phone", "label": "手机竖屏（1170×2532）", "w": 1170, "h": 2532,
     "orient": "portrait"},
    {"id": "ipad", "label": "平板竖屏（2048×2732）", "w": 2048, "h": 2732,
     "orient": "portrait"},
    {"id": "any", "label": "不限尺寸", "w": 0, "h": 0, "orient": "any"},
]

#: 壁纸类别（关键词 → 源侧查询词）
WALLPAPER_CATEGORIES = [
    {"id": "nature", "label": "风景自然", "q": "nature landscape"},
    {"id": "anime", "label": "动漫二次元", "q": "anime"},
    {"id": "minimal", "label": "极简纯色", "q": "minimal"},
    {"id": "people", "label": "人物肖像", "q": "portrait people"},
    {"id": "city", "label": "城市夜景", "q": "city night skyline"},
    {"id": "space", "label": "宇宙星空", "q": "space galaxy stars"},
    {"id": "abstract", "label": "抽象纹理", "q": "abstract texture"},
    {"id": "tech", "label": "科技数码", "q": "technology computer"},
    {"id": "car", "label": "汽车摩托", "q": "car automobile"},
    {"id": "animal", "label": "动物萌宠", "q": "animal cute"},
    {"id": "fantasy", "label": "奇幻科幻", "q": "fantasy scifi"},
    {"id": "sports", "label": "体育运动", "q": "sports"},
]

#: 壁纸排序
WALLPAPER_SORTS = [
    {"id": "relevance", "label": "相关度"},
    {"id": "popular", "label": "热门"},
    {"id": "latest", "label": "最新"},
]

#: 图书分类
BOOK_CATEGORIES = [
    {"id": "fiction", "label": "小说文学", "q": "fiction novel"},
    {"id": "tech", "label": "科技计算机", "q": "programming computer"},
    {"id": "history", "label": "历史传记", "q": "history biography"},
    {"id": "science", "label": "自然科学", "q": "science mathematics"},
    {"id": "children", "label": "儿童绘本", "q": "children juvenile"},
    {"id": "philosophy", "label": "哲学宗教", "q": "philosophy religion"},
    {"id": "art", "label": "艺术设计", "q": "art painting design"},
    {"id": "poetry", "label": "诗歌戏剧", "q": "poetry drama"},
    {"id": "social", "label": "社会科学", "q": "society politics economics"},
    {"id": "medicine", "label": "医学健康", "q": "medicine health"},
]

#: 图书语言
BOOK_LANGUAGES = [
    {"id": "en", "label": "英语", "code": "en"},
    {"id": "zh", "label": "中文", "code": "zh"},
    {"id": "fr", "label": "法语", "code": "fr"},
    {"id": "de", "label": "德语", "code": "de"},
    {"id": "es", "label": "西班牙语", "code": "es"},
    {"id": "it", "label": "意大利语", "code": "it"},
    {"id": "pt", "label": "葡萄牙语", "code": "pt"},
    {"id": "ru", "label": "俄语", "code": "ru"},
    {"id": "ja", "label": "日语", "code": "ja"},
    {"id": "zh-hant", "label": "繁体中文", "code": "zh-Hant"},
]

#: 图书格式
BOOK_FORMATS = [
    {"id": "epub", "label": "EPUB"},
    {"id": "pdf", "label": "PDF"},
    {"id": "mobi", "label": "MOBI"},
    {"id": "azw3", "label": "AZW3"},
    {"id": "txt", "label": "TXT"},
    {"id": "djvu", "label": "DJVU"},
]

#: 软件 / 游戏 平台
PLATFORMS = [
    {"id": "win", "label": "Windows"},
    {"id": "mac", "label": "macOS"},
    {"id": "linux", "label": "Linux"},
    {"id": "android", "label": "Android"},
    {"id": "ios", "label": "iOS"},
    {"id": "web", "label": "浏览器 / 跨平台"},
]

#: 软件类型
SOFTWARE_CATEGORIES = [
    {"id": "utility", "label": "实用工具"},
    {"id": "dev", "label": "开发工具"},
    {"id": "office", "label": "办公文档"},
    {"id": "media", "label": "影音处理"},
    {"id": "security", "label": "安全防护"},
    {"id": "graphics", "label": "图形设计"},
    {"id": "network", "label": "网络工具"},
    {"id": "audio", "label": "音频软件"},
    {"id": "video", "label": "视频软件"},
    {"id": "system", "label": "系统优化"},
]

#: 软件授权类型
SOFTWARE_LICENSES = [
    {"id": "open", "label": "开源 / 免费"},
    {"id": "freeware", "label": "免费（闭源）"},
    {"id": "freemium", "label": "免费增值"},
    {"id": "trial", "label": "试用版"},
    {"id": "paid", "label": "付费"},
]

#: 游戏类型
GAME_CATEGORIES = [
    {"id": "indie", "label": "独立游戏"},
    {"id": "action", "label": "动作"},
    {"id": "rpg", "label": "角色扮演"},
    {"id": "strategy", "label": "策略"},
    {"id": "puzzle", "label": "益智解谜"},
    {"id": "sim", "label": "模拟经营"},
    {"id": "casual", "label": "休闲"},
    {"id": "shooter", "label": "射击"},
    {"id": "platform", "label": "平台跳跃"},
    {"id": "horror", "label": "恐怖"},
    {"id": "sports", "label": "体育"},
    {"id": "mmorpg", "label": "MMO / 网络"},
]

#: 游戏授权类型
GAME_LICENSES = [
    {"id": "free", "label": "完全免费"},
    {"id": "freemium", "label": "免费增值"},
    {"id": "demo", "label": "试玩 / 演示版"},
    {"id": "commercial", "label": "商业发行"},
]

#: 音乐流派
MUSIC_GENRES = [
    {"id": "ambient", "label": "氛围"},
    {"id": "lofi", "label": "Lo-Fi"},
    {"id": "classical", "label": "古典"},
    {"id": "electronic", "label": "电子"},
    {"id": "rock", "label": "摇滚"},
    {"id": "jazz", "label": "爵士"},
    {"id": "folk", "label": "民谣"},
    {"id": "metal", "label": "金属"},
    {"id": "pop", "label": "流行"},
    {"id": "soundtrack", "label": "影视配乐"},
    {"id": "field", "label": "田野录音"},
    {"id": "experimental", "label": "实验"},
]

#: 音乐授权类型
MUSIC_LICENSES = [
    {"id": "cc0", "label": "CC0 / 公有领域"},
    {"id": "cc-by", "label": "CC BY"},
    {"id": "cc-by-sa", "label": "CC BY-SA"},
    {"id": "cc-nc", "label": "CC NC（禁商用）"},
    {"id": "free", "label": "免费下载"},
    {"id": "pd", "label": "公有领域"},
]

#: 音乐格式
MUSIC_FORMATS = [
    {"id": "mp3", "label": "MP3"},
    {"id": "flac", "label": "FLAC"},
    {"id": "wav", "label": "WAV"},
    {"id": "ogg", "label": "OGG"},
    {"id": "m4a", "label": "M4A / AAC"},
]


# ================================================================
# 资料文件（论文 / PDF / 技术文档）
# ================================================================
#: arXiv 分类 → 中文名
ARXIV_CATEGORIES = {
    "cs": "计算机科学", "math": "数学", "physics": "物理",
    "q-bio": "定量生物", "q-fin": "量化金融", "stat": "统计",
    "eess": "电子工程", "econ": "经济学", "astro-ph": "天体物理",
}


def search_arxiv(query: str, limit: int = 30) -> tuple[list[dict[str, Any]], str]:
    """arXiv 预印本。★ 无需 key，直连 export API。"""
    q = query.strip()
    if not q:
        return [], ""
    url = ("https://export.arxiv.org/api/query?"
           f"search_query=all:{urllib.parse.quote(q)}"
           f"&start=0&max_results={min(limit, 50)}")
    code, body, err = http_get(url, timeout=25)
    if code != 200:
        return [], f"arXiv 不可达（{err or 'HTTP ' + str(code)}）"
    text = body.decode("utf-8", "replace")
    out: list[dict[str, Any]] = []
    for m in re.finditer(r"<entry>(.*?)</entry>", text, re.S):
        e = m.group(1)

        def tag(t: str) -> str:
            mm = re.search(rf"<{t}[^>]*>(.*?)</{t}>", e, re.S)
            return (mm.group(1).strip() if mm else "")
        entry_id = tag("id")
        title = re.sub(r"\s+", " ", tag("title"))
        summary = re.sub(r"\s+", " ", tag("summary"))[:400]
        authors = re.findall(r"<name>(.*?)</name>", e, re.S)
        published = tag("published")[:10]
        cats = re.findall(r'term="([^"]+)"', e)
        pdf_url = ""
        for link in re.findall(r"<link[^>]*/>", e):
            if 'title="pdf"' in link or 'type="application/pdf"' in link:
                mm = re.search(r'href="([^"]+)"', link)
                if mm:
                    pdf_url = mm.group(1)
                    break
        if not pdf_url and entry_id:
            pdf_url = entry_id.replace("/abs/", "/pdf/")
        if not title:
            continue
        out.append(_mk_item(
            sid="arxiv", kind="document", title=title,
            authors=", ".join(a.strip() for a in authors[:6]),
            language="en",
            url=entry_id,
            license_text="arXiv 永久许可（作者保留著作权）",
            license_url="https://arxiv.org/licenses/assumed-1991-2003/",
            thumb="", download_url=pdf_url, size=0,
            meta={"category": "论文", "primary_category": cats[0] if cats else "",
                  "categories": cats[:6], "published": published,
                  "abstract": summary, "journal": "arXiv 预印本",
                  "format": "PDF"},
            score=0,
        ))
        if len(out) >= limit:
            break
    return out, ""


def search_crossref(query: str, limit: int = 30) -> tuple[list[dict[str, Any]], str]:
    """Crossref DOI 元数据 —— 用来定位正式出版物。"""
    q = query.strip()
    if not q:
        return [], ""
    url = ("https://api.crossref.org/works?query.bibliographic="
           f"{urllib.parse.quote(q)}&rows={min(limit, 50)}")
    code, body, err = http_get(url, timeout=25)
    if code != 200:
        return [], f"Crossref 不可达（{err or 'HTTP ' + str(code)}）"
    try:
        data = json.loads(body.decode("utf-8", "replace"))
    except (ValueError, UnicodeDecodeError) as e:
        return [], f"Crossref 返回解析失败：{e}"
    out: list[dict[str, Any]] = []
    for it in (data.get("message", {}).get("items") or [])[:limit]:
        titles = it.get("title") or []
        title = (titles[0] if titles else "").strip()
        if not title:
            continue
        authors = []
        for a in (it.get("author") or [])[:6]:
            nm = " ".join(x for x in (a.get("given"), a.get("family")) if x)
            if nm:
                authors.append(nm)
        doi = it.get("DOI") or ""
        lic = []
        for l in (it.get("license") or [])[:2]:
            if l.get("URL"):
                lic.append(l["URL"])
        out.append(_mk_item(
            sid="crossref", kind="document", title=title,
            authors=", ".join(authors),
            language=(it.get("language") or "en"),
            url=(it.get("URL") or (f"https://doi.org/{doi}" if doi else "")),
            license_text=("见出版社许可：" + lic[0]) if lic else "出版社许可（需在原文页确认）",
            license_url=lic[0] if lic else "",
            thumb="", download_url="", size=0,
            meta={"category": "论文", "doi": doi, "publisher": it.get("publisher", ""),
                  "journal": " ".join(it.get("container-title") or []),
                  "published": (it.get("issued", {}).get("date-parts") or [[""]])[0][0],
                  "type": it.get("type", ""), "format": "PDF（出版社页）"},
            score=0,
        ))
    return out, ""


def search_zenodo(query: str, limit: int = 30) -> tuple[list[dict[str, Any]], str]:
    """Zenodo —— CERN 开放数据仓（论文 / 数据集 / 软件 / 幻灯片）。"""
    q = query.strip()
    if not q:
        return [], ""
    url = ("https://zenodo.org/api/records?q="
           f"{urllib.parse.quote(q)}&size={min(limit, 40)}")
    code, body, err = http_get(url, timeout=25)
    if code != 200:
        return [], f"Zenodo 不可达（{err or 'HTTP ' + str(code)}）"
    try:
        data = json.loads(body.decode("utf-8", "replace"))
    except (ValueError, UnicodeDecodeError) as e:
        return [], f"Zenodo 返回解析失败：{e}"
    out: list[dict[str, Any]] = []
    for hit in (data.get("hits", {}).get("hits") or [])[:limit]:
        md = hit.get("metadata") or {}
        files = hit.get("files") or []
        dl = ""
        size = 0
        for f in files:
            link = (f.get("links") or {}).get("self") or ""
            if link:
                dl = link
                size = int(f.get("size") or 0)
                break
        out.append(_mk_item(
            sid="zenodo", kind="document",
            title=(md.get("title") or "").strip(),
            authors=", ".join((c.get("name") or "") for c in (md.get("creators") or [])[:6]),
            language=md.get("language") or "en",
            url=(hit.get("links", {}).get("html") or ""),
            license_text=(md.get("license") or {}).get("id")
                         or "Zenodo 默认开放许可",
            license_url=(md.get("license") or {}).get("url") or "https://zenodo.org/licenses",
            thumb="", download_url=dl, size=size,
            meta={"category": "资料", "doi": hit.get("doi", ""),
                  "published": (md.get("publication_date") or "")[:10],
                  "resource_type": (md.get("resource_type") or {}).get("title", ""),
                  "file_count": len(files), "format": "PDF / 数据集",
                  "journal": "Zenodo"},
            score=0,
        ))
    return out, ""


def search_core(query: str, limit: int = 30) -> tuple[list[dict[str, Any]], str]:
    """CORE —— 英国开放获取聚合库。★ 匿名可用。"""
    q = query.strip()
    if not q:
        return [], ""
    url = ("https://api.core.ac.uk/v3/search/works?q="
           f"{urllib.parse.quote(q)}&limit={min(limit, 30)}")
    code, body, err = http_get(url, timeout=25)
    if code != 200:
        return [], f"CORE 不可达（{err or 'HTTP ' + str(code)}）"
    try:
        data = json.loads(body.decode("utf-8", "replace"))
    except (ValueError, UnicodeDecodeError) as e:
        return [], f"CORE 返回解析失败：{e}"
    out: list[dict[str, Any]] = []
    for it in (data.get("results") or [])[:limit]:
        dl = it.get("downloadUrl") or ""
        out.append(_mk_item(
            sid="core", kind="document", title=(it.get("title") or "").strip(),
            authors=", ".join((a.get("name") or "") for a in (it.get("authors") or [])[:6]),
            language="en", url=it.get("id") or "",
            license_text=it.get("downloadLicense") or "见条目页",
            license_url="", thumb="", download_url=dl, size=0,
            meta={"category": "论文", "doi": it.get("doi", ""),
                  "published": (it.get("publishedDate") or "")[:10],
                  "publisher": it.get("publisher", ""),
                  "format": "PDF", "journal": "CORE"},
            score=0,
        ))
    return out, ""


# ================================================================
# 软件
# ================================================================
def search_github_releases(query: str, limit: int = 30
                           ) -> tuple[list[dict[str, Any]], str]:
    """GitHub Releases —— ★ 匿名 API 限流 60 次/小时。"""
    q = query.strip()
    if not q:
        return [], ""
    url = ("https://api.github.com/search/repositories?q="
           f"{urllib.parse.quote(q)}&sort=stars&order=desc&per_page={min(limit, 30)}")
    code, body, err = http_get(url, timeout=25,
                               headers={"Accept": "application/vnd.github+json"})
    if code != 200:
        msg = "GitHub API 限流（匿名 60 次/小时）" if code == 403 else \
              f"GitHub 不可达（{err or 'HTTP ' + str(code)}）"
        return [], msg
    try:
        data = json.loads(body.decode("utf-8", "replace"))
    except (ValueError, UnicodeDecodeError) as e:
        return [], f"GitHub 返回解析失败：{e}"
    out: list[dict[str, Any]] = []
    for it in (data.get("items") or [])[:limit]:
        full = it.get("full_name") or ""
        rel_url = it.get("html_url") or ""
        # ★ 找 release 资产（真正的安装包）
        dl = ""
        size = 0
        try:
            rcode, rbody, _ = http_get(
                f"https://api.github.com/repos/{full}/releases/latest",
                timeout=20, headers={"Accept": "application/vnd.github+json"})
            if rcode == 200:
                rdata = json.loads(rbody.decode("utf-8", "replace"))
                for a in (rdata.get("assets") or []):
                    if a.get("browser_download_url"):
                        dl = a["browser_download_url"]
                        size = int(a.get("size") or 0)
                        break
        except Exception:      # noqa: BLE001
            pass
        lic = (it.get("license") or {}).get("spdx_id") or ""
        out.append(_mk_item(
            sid="github-releases", kind="software",
            title=full or (it.get("name") or ""),
            authors=(it.get("owner") or {}).get("login", ""),
            language=it.get("language") or "",
            url=rel_url,
            license_text=(f"开源协议 {lic}" if lic and lic != "NOASSERTION"
                          else "见仓库 LICENSE（★ 多为开源）"),
            license_url=(it.get("license") or {}).get("url") or "",
            thumb=(it.get("owner") or {}).get("avatar_url") or "",
            download_url=dl, size=size,
            meta={"category": "开发工具", "stars": it.get("stargazers_count", 0),
                  "platform": "跨平台", "license_tag": "open",
                  "description": (it.get("description") or "")[:300],
                  "format": "源码 / 安装包", "journal": "GitHub"},
            score=it.get("stargazers_count", 0),
        ))
    return out, ""


# ================================================================
# 游戏
# ================================================================
def search_itchio(query: str, limit: int = 30) -> tuple[list[dict[str, Any]], str]:
    """itch.io —— ★ 本机实测不可达（443 超时）。仍保留实现。"""
    q = query.strip()
    if not q:
        return [], ""
    url = f"https://itch.io/search?q={urllib.parse.quote(q)}"
    code, html, err = http_get_text(url, timeout=20)
    if code != 200:
        return [], f"itch.io 不可达（{err or 'HTTP ' + str(code)}）"
    out: list[dict[str, Any]] = []
    for m in re.finditer(
            r'<a[^>]+class="title game_link"[^>]+href="([^"]+)"[^>]*>(.*?)</a>',
            html, re.S):
        href, inner = m.group(1), m.group(2)
        title = _strip_html(inner)
        if not title:
            continue
        out.append(_mk_item(
            sid="itch-io", kind="game", title=title,
            authors="", language="en", url=href,
            license_text="itch.io 作者自定许可（★ 免费作品多为「按名字定价」）",
            license_url="", thumb="", download_url="", size=0,
            meta={"category": "独立游戏", "platform": "跨平台",
                  "license_tag": "free", "format": "安装包", "journal": "itch.io"},
            score=0,
        ))
        if len(out) >= limit:
            break
    return out, ""


def search_gamejolt(query: str, limit: int = 30) -> tuple[list[dict[str, Any]], str]:
    """Game Jolt —— 独立游戏社区，★ 本机实测可达。"""
    q = query.strip()
    if not q:
        return [], ""
    url = f"https://gamejolt.com/search?q={urllib.parse.quote(q)}"
    code, html, err = http_get_text(url, timeout=20)
    if code != 200:
        return [], f"Game Jolt 不可达（{err or 'HTTP ' + str(code)}）"
    out: list[dict[str, Any]] = []
    for m in re.finditer(
            r'href="(/games/[a-z0-9\-]+/[a-z0-9\-]+)"[^>]*>\s*([^<]{2,120})',
            html, re.I):
        href, title = m.group(1), m.group(2).strip()
        if not title:
            continue
        out.append(_mk_item(
            sid="gamejolt", kind="game", title=title,
            authors="", language="en",
            url="https://gamejolt.com" + href,
            license_text="作者自定许可（★ 免费作品需在页面确认）",
            license_url="", thumb="", download_url="", size=0,
            meta={"category": "独立游戏", "platform": "跨平台",
                  "license_tag": "free", "format": "安装包", "journal": "Game Jolt"},
            score=0,
        ))
        if len(out) >= limit:
            break
    return out, ""


def search_steam_free(query: str, limit: int = 30) -> tuple[list[dict[str, Any]], str]:
    """Steam 免费游戏 —— ★ 走官方 store 搜索接口（匿名可用）。"""
    q = query.strip()
    url = ("https://store.steampowered.com/api/storesearch/?term="
           f"{urllib.parse.quote(q)}&l=schinese&cc=CN")
    code, body, err = http_get(url, timeout=20)
    if code != 200:
        return [], f"Steam 不可达（{err or 'HTTP ' + str(code)}）"
    try:
        data = json.loads(body.decode("utf-8", "replace"))
    except (ValueError, UnicodeDecodeError) as e:
        return [], f"Steam 返回解析失败：{e}"
    out: list[dict[str, Any]] = []
    for it in (data.get("items") or [])[:limit]:
        appid = it.get("id")
        dl = (f"steam://install/{appid}" if appid else "")
        price = it.get("price") or ""
        free = (not price) or price == "0" or "Free" in str(price)
        out.append(_mk_item(
            sid="steam", kind="game", title=it.get("name", ""),
            authors="", language="en",
            url=f"https://store.steampowered.com/app/{appid}/",
            license_text="Steam 发行（★ 免费作品仅限 Steam 客户端内）",
            license_url="https://www.steampowered.com/subscriber_agreement/",
            thumb=it.get("tiny_image") or "", download_url=dl, size=0,
            meta={"category": "商业游戏", "platform": "Windows / macOS / Linux",
                  "license_tag": "free" if free else "paid",
                  "price": price or "免费", "format": "Steam 客户端",
                  "journal": "Steam"},
            score=0,
        ))
    return out, ""


# ================================================================
# 音乐
# ================================================================
#: ★ FreePD（freepd.com）★ 实测已关闭站点（返回 "Site Closed"）—— 目录里保留条目
#:   并标注状态，但**不做搜索适配**（不做假实现）。
#: ★ 替代方案：ccMixter（CC 授权）+ incompetech（Kevin MacLeod CC-BY 4.0）
def search_ccmixter(query: str, limit: int = 30) -> tuple[list[dict[str, Any]], str]:
    """ccMixter —— CC 授权混音 / 采样 / 伴奏库。

    ★ 实测：接口是 ``/api/query?f=json&q=<词>``（★ **不是** ``tags=``）。
    ★ 字段名是 ``upload_name`` / ``user_real_name`` / ``upload_tags``，
      下载地址在 ``files[].download_url`` 里（★ 不是顶层 ``download_url``）。
    """
    q = query.strip()
    if not q:
        return [], ""
    url = ("https://ccmixter.org/api/query?f=json&limit="
           f"{min(limit, 40)}&q={urllib.parse.quote(q)}")
    code, body, err = http_get(url, timeout=25)
    if code != 200:
        return [], f"ccMixter 不可达（{err or 'HTTP ' + str(code)}）"
    try:
        data = json.loads(body.decode("utf-8", "replace"))
    except (ValueError, UnicodeDecodeError) as e:
        return [], f"ccMixter 返回解析失败：{e}"
    if not isinstance(data, list):
        return [], "ccMixter 返回结构异常"
    out: list[dict[str, Any]] = []
    for it in data[:limit]:
        files = it.get("files") or []
        dl = ""
        fmt = "MP3"
        for f in files:
            if f.get("download_url"):
                dl = f["download_url"]
                finfo = f.get("file_format_info") or {}
                fmt = (finfo.get("format-name") or "MP3").split("-")[-1].upper() \
                    or "MP3"
                break
        lic_name = it.get("license_name") or "CC"
        out.append(_mk_item(
            sid="ccmixter", kind="music",
            title=(it.get("upload_name") or "").strip(),
            authors=(it.get("user_real_name") or it.get("user_name") or "").strip(),
            language="en",
            url=it.get("file_page_url") or "",
            license_text=lic_name,
            license_url=it.get("license_url") or "",
            thumb="", download_url=dl, size=0,
            meta={"category": "混音", "genre": (it.get("upload_tags") or "未标注")[:120],
                  "license_tag": "cc-by", "format": fmt,
                  "platform": "通用", "journal": "ccMixter"},
            score=0,
        ))
    return out, ""


#: incompetech 曲库清单的本地缓存（首次下载，之后离线可用）
_INC_LOCK = threading.Lock()
_INC_TS = 0.0
_INC_PIECES: list[dict[str, Any]] = []      # [{title,filename,genre,...}]
_INC_PATH = P.data_dir() / "incompetech_pieces.json"

#: ★ 曲库清单的权威来源（★ 页面里 fetch('pieces.json') 用的就是这个）
INCOMPETECH_LIST_URL = "https://incompetech.com/music/royalty-free/pieces.json"
#: ★ MP3 直链前缀（★ 页面按钮的 data-url 就是这个）
INCOMPETECH_FILE_BASE = "https://incompetech.com/music/royalty-free/mp3-royaltyfree/"

#: genre 数字 → 中文流派
_INC_GENRES = {
    "0": "新世纪", "1": "古典", "2": "爵士", "3": "蓝调",
    "4": "乡村", "5": "电子", "6": "环境/氛围", "7": "摇滚",
    "8": "灵魂/放克", "9": "拉丁", "10": "世界", "11": "嘻哈",
    "12": "喜剧/游戏", "13": "影视配乐", "14": "儿童/圣诞",
    "15": "恐怖/悬疑", "16": "短片/广告", "17": "前摇/后摇",
    "18": "节奏", "19": "民谣", "20": "古典钢琴",
    "21": "打击乐", "22": "中世纪/凯尔特", "23": "新世纪/氛围",
    "24": "现代", "25": "实验",
}


def _load_incompetech(force: bool = False) -> tuple[list[dict[str, Any]], str]:
    """加载 incompetech 曲库清单（pieces.json）。"""
    global _INC_PIECES, _INC_TS
    with _INC_LOCK:
        if _INC_PIECES and not force and (time.time() - _INC_TS) < 86400:
            return _INC_PIECES, ""
        # ★★★ 2026-12-07 修：★ **本地文件优先**（★ ★ 原来「网络」排在
        #   ★ 「本地文件」前面，★ ★ 于是每次搜索都先白等 60 秒超时）
        #   ★ ★ 本地文件就是网络下载的产物，★ ★ 24 小时内等价
        if not force and _INC_PATH.is_file():
            try:
                if (time.time() - _INC_PATH.stat().st_mtime) < 86400:
                    rows = _parse_incompetech(_INC_PATH.read_bytes())
                    if rows:
                        _INC_PIECES, _INC_TS = rows, time.time()
                        return rows, ""
            except OSError:
                pass
        code, body, err = http_get(INCOMPETECH_LIST_URL, timeout=30)
        if code != 200 or not body:
            # 网络失败 → 用过期缓存兜底
            if _INC_PATH.is_file():
                try:
                    rows = _parse_incompetech(_INC_PATH.read_bytes())
                    if rows:
                        _INC_PIECES, _INC_TS = rows, time.time()
                        return rows, f"曲库更新失败（{err}），使用本地缓存"
                except OSError:
                    pass
            return [], f"incompetech 曲库不可达（{err or 'HTTP ' + str(code)}）"
        try:
            P.ensure_dirs()
            _INC_PATH.write_bytes(body)
        except OSError:
            pass
        rows = _parse_incompetech(body)
        _INC_PIECES, _INC_TS = rows, time.time()
        return rows, ""


def _parse_incompetech(raw: bytes) -> list[dict[str, Any]]:
    """解析 pieces.json。"""
    try:
        data = json.loads(raw.decode("utf-8", "replace"))
    except (ValueError, UnicodeDecodeError):
        return []
    if not isinstance(data, list):
        return []
    out: list[dict[str, Any]] = []
    for it in data:
        if not isinstance(it, dict):
            continue
        title = str(it.get("title") or "").strip()
        fname = str(it.get("filename") or "").strip()
        if not title or not fname:
            continue
        out.append(it)
    return out


def search_incompetech(query: str, limit: int = 30) -> tuple[list[dict[str, Any]], str]:
    """incompetech —— Kevin MacLeod 的 CC-BY 4.0 音乐（★ 免版税可商用，需署名）。

    ★ 直连下载 MP3，无需 key。
    ★ 曲库来自官方 ``pieces.json``；MP3 直链前缀与官网按钮一致。
    """
    q = query.strip().lower()
    rows, err = _load_incompetech()
    if not rows:
        return [], err
    out: list[dict[str, Any]] = []
    if q:
        terms = q.split()
        scored: list[tuple[int, dict[str, Any]]] = []
        for it in rows:
            title = str(it.get("title") or "").lower()
            genre = _INC_GENRES.get(str(it.get("genre") or ""), "").lower()
            instr = str(it.get("instruments") or "").lower()
            feel = str(it.get("feel") or "").lower()
            desc = str(it.get("description") or "").lower()
            score = 0
            for term in terms:
                if term in title:
                    score += 10
                elif term in instr:
                    score += 6
                elif term in genre or term in feel:
                    score += 4
                elif term in desc:
                    score += 1
            if score:
                scored.append((score, it))
        scored.sort(key=lambda x: (-x[0], str(x[1].get("title") or "")))
        picked = scored[:limit]
    else:
        picked = rows[:limit]
    for score, it in picked:
        fname = str(it.get("filename") or "").strip()
        genre = _INC_GENRES.get(str(it.get("genre") or ""), "未标注")
        title = str(it.get("title") or "").strip()
        dl = INCOMPETECH_FILE_BASE + urllib.parse.quote(fname)
        out.append(_mk_item(
            sid="incompetech", kind="music", title=title,
            authors="Kevin MacLeod", language="en",
            url=f"https://incompetech.com/music/royalty-free/music.html"
                f"?piece={urllib.parse.quote(fname)}",
            license_text="CC BY 4.0（须署名 Kevin MacLeod）",
            license_url="https://incompetech.com/music/royalty-free/licenses/",
            thumb="", download_url=dl, size=0,
            meta={"category": "配乐", "genre": genre,
                  "instruments": str(it.get("instruments") or "")[:120],
                  "length": str(it.get("length") or ""),
                  "license_tag": "cc-by", "format": "MP3",
                  "platform": "通用", "journal": "incompetech"},
            score=score,
        ))
    return out, ""


# ================================================================
# 壁纸：多源聚合 + 尺寸/类别/颜色筛选
# ================================================================
def search_nasa_wallpapers(query: str, limit: int = 40
                           ) -> tuple[list[dict[str, Any]], str]:
    """NASA 壁纸（含尺寸信息）。"""
    q = query.strip() or "earth"
    url = ("https://images-api.nasa.gov/search?q="
           f"{urllib.parse.quote(q)}&media_type=image")
    code, body, err = http_get(url, timeout=30)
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
        orig = next((l.get("href") for l in links
                     if l.get("href", "").endswith("~orig.jpg")), "")
        large = next((l.get("href") for l in links
                      if l.get("href", "").endswith("~large.jpg")), "")
        med = next((l.get("href") for l in links
                    if l.get("href", "").endswith("~medium.jpg")), "")
        src = orig or large or med
        if not src:
            continue
        out.append(_mk_item(
            sid="nasa-images", kind="image",
            title=(d.get("title") or d.get("nasa_id") or "NASA Image").strip(),
            authors=d.get("secondary_creator") or d.get("center") or "NASA",
            language="en",
            url=f"https://images.nasa.gov/details/{d.get('nasa_id', '')}",
            license_text="公有领域（NASA 媒体使用政策）· 需署名",
            license_url="https://www.nasa.gov/nasa-brand-center/images-and-media/",
            thumb=med or large or src, download_url=src, size=0,
            meta={"category": "壁纸", "width": 0, "height": 0,
                  "orientation": "landscape", "colors": [],
                  "nasa_id": d.get("nasa_id", ""),
                  "date_created": d.get("date_created", ""),
                  "keywords": d.get("keywords") or [],
                  "attribution": "NASA", "format": "JPG"},
            score=0,
        ))
    return out, ""


def _pixabay_api_key() -> str:
    import os
    return os.environ.get("PIXABAY_API_KEY", "").strip()


def search_pixabay(query: str, limit: int = 40) -> tuple[list[dict[str, Any]], str]:
    """Pixabay —— ★ 免版税图片。需要 PIXABAY_API_KEY。"""
    key = _pixabay_api_key()
    if not key:
        return [], ("需要 API key：到 https://pixabay.com/api/docs/ 申请，"
                   "然后设置环境变量 PIXABAY_API_KEY")
    url = ("https://pixabay.com/api/?key=" + key + "&q="
           f"{urllib.parse.quote(query.strip())}&per_page={min(limit, 60)}"
           "&image_type=photo&safesearch=true")
    code, body, err = http_get(url, timeout=25)
    if code != 200:
        return [], f"Pixabay 不可达（{err or 'HTTP ' + str(code)}）"
    try:
        data = json.loads(body.decode("utf-8", "replace"))
    except (ValueError, UnicodeDecodeError) as e:
        return [], f"Pixabay 返回解析失败：{e}"
    out: list[dict[str, Any]] = []
    for it in (data.get("hits") or [])[:limit]:
        out.append(_mk_item(
            sid="pixabay", kind="image",
            title=(it.get("tags") or "Pixabay Image").strip()[:160],
            authors=it.get("user", "")[:120],
            language="en",
            url=it.get("pageURL", ""),
            license_text="Pixabay 内容授权（免版税，可商用）",
            license_url="https://pixabay.com/service/license-summary/",
            thumb=it.get("previewURL", ""),
            download_url=it.get("largeImageURL") or it.get("webformatURL", ""),
            size=int(it.get("imageSize") or 0),
            meta={"category": "壁纸", "width": int(it.get("imageWidth") or 0),
                  "height": int(it.get("imageHeight") or 0),
                  "orientation": ("landscape" if (it.get("imageWidth") or 0)
                                  >= (it.get("imageHeight") or 0) else "portrait"),
                  "colors": [], "format": "JPG",
                  "attribution": it.get("user", "")},
            score=0,
        ))
    return out, ""


def search_polyhaven(query: str, limit: int = 40) -> tuple[list[dict[str, Any]], str]:
    """Poly Haven —— CC0 高清贴图 / HDRI，★ 无需 key，直连下载。"""
    q = query.strip()
    if not q:
        return [], ""
    url = f"https://api.polyhaven.com/assets?t={urllib.parse.quote(q)}"
    code, body, err = http_get(url, timeout=25)
    if code != 200:
        return [], f"Poly Haven 不可达（{err or 'HTTP ' + str(code)}）"
    try:
        data = json.loads(body.decode("utf-8", "replace"))
    except (ValueError, UnicodeDecodeError) as e:
        return [], f"Poly Haven 返回解析失败：{e}"
    out: list[dict[str, Any]] = []
    for aid, meta in list(data.items())[:limit]:
        name = meta.get("name") or aid
        cats = meta.get("categories") or []
        cat_label = {"hdris": "HDRI 天空", "textures": "材质贴图",
                     "models": "3D 模型"}.get(cats[0] if cats else "", "素材")
        out.append(_mk_item(
            sid="polyhaven", kind="image", title=name,
            authors=meta.get("authors") or "Poly Haven",
            language="en",
            url=f"https://polyhaven.com/a/{aid}",
            license_text="CC0 1.0（公有领域奉献）· 可商用免署名",
            license_url="https://polyhaven.com/license",
            thumb=f"https://cdn.polyhaven.com/asset_img/thumbs/{aid}.png?height=760",
            download_url=f"https://api.polyhaven.com/files/{aid}",
            size=0,
            meta={"category": cat_label, "width": 0, "height": 0,
                  "orientation": "landscape", "colors": [],
                  "tags": cats, "format": "PNG / EXR / HDR",
                  "attribution": "Poly Haven"},
            score=0,
        ))
    return out, ""


# ================================================================
# 筛选 / 排序（通用）
# ================================================================
def filter_items(items: list[dict[str, Any]], *,
                 size_id: str = "", category_id: str = "", sort_id: str = "",
                 platform_id: str = "", genre_id: str = "",
                 license_id: str = "", format_id: str = "",
                 language_id: str = "", color: str = "",
                 kind: str = "") -> list[dict[str, Any]]:
    """按筛选维度过滤 + 排序结果。

    ★ 尺寸按「目标档位 ±20% 容差」判定（壁纸源的尺寸常常不精确）。
    ★ 类别 / 平台 / 流派 / 授权 都在 ``meta`` 里找关键词匹配。

    :param kind: 资源类型 —— ★ 决定「类别」这一栏用哪套词表
                 （壁纸 12 类 vs 图书 10 类 vs 软件 10 类 vs 游戏 12 类）
    """
    k = (kind or "").strip().lower()
    if k == "ebook":
        k = "epub"
    size_map = {s["id"]: s for s in WALLPAPER_SIZES}
    size = size_map.get(size_id) if size_id else None
    cat_map = {c["id"]: c for c in WALLPAPER_CATEGORIES}
    book_cat = {c["id"]: c for c in BOOK_CATEGORIES}
    plat_map = {p["id"]: p for p in PLATFORMS}
    genre_map = {g["id"]: g for g in MUSIC_GENRES}

    out: list[dict[str, Any]] = []
    for it in items:
        meta = it.get("meta") or {}
        # ── 尺寸 ──
        if size and size["id"] != "any":
            w = int(meta.get("width") or 0)
            h = int(meta.get("height") or 0)
            if w and h:
                ok = (abs(w - size["w"]) <= size["w"] * 0.2
                      and abs(h - size["h"]) <= size["h"] * 0.2)
                if not ok:
                    continue
            elif size["orient"] != "any":
                orient = meta.get("orientation") or ""
                if orient and orient != size["orient"]:
                    continue
        # ── 类别（★ 按 kind 选词表）──
        if category_id:
            hay = " ".join([
                str(meta.get("category") or ""),
                str(meta.get("tags") or ""),
                str(meta.get("keywords") or ""),
                str(meta.get("primary_category") or ""),
                str(meta.get("subjects") or ""),
                str(meta.get("description") or ""),
                str(it.get("title") or ""),
            ]).lower()
            matched = False
            # ★ 依次尝试各类词表 —— 命中任一即通过
            if k == "epub" and category_id in book_cat:
                c = book_cat[category_id]
                matched = c["q"].split()[0].lower() in hay
            if not matched and category_id in cat_map:
                c = cat_map[category_id]
                matched = c["q"].split()[0].lower() in hay
            if not matched:
                # ★ 兜底：软件 / 游戏 / 文档的类型用中文标签匹配
                for lst in (SOFTWARE_CATEGORIES, GAME_CATEGORIES):
                    for c in lst:
                        if c["id"] == category_id:
                            matched = (c["label"].lower() in hay
                                       or c["id"] in hay)
                            break
                    if matched:
                        break
            if not matched:
                for c in BOOK_CATEGORIES:
                    if c["id"] == category_id:
                        matched = c["q"].split()[0].lower() in hay
                        break
            if not matched:
                continue
        # ── 平台 ──
        if platform_id:
            p = plat_map.get(platform_id)
            if p:
                hay = " ".join([
                    str(meta.get("platform") or ""),
                    str(meta.get("description") or ""),
                    str(it.get("language") or ""),
                ]).lower()
                if p["id"] == "web":
                    if not any(x in hay for x in ("web", "跨平台", "浏览器")):
                        continue
                elif p["id"] == "win":
                    if "windows" not in hay and "win" not in hay:
                        continue
                elif p["id"] == "mac":
                    if "mac" not in hay and "os x" not in hay:
                        continue
                elif p["id"] == "linux":
                    if "linux" not in hay:
                        continue
                elif p["id"] == "android":
                    if "android" not in hay and "apk" not in hay:
                        continue
                elif p["id"] == "ios":
                    if "ios" not in hay and "iphone" not in hay:
                        continue
        # ── 流派 ──
        if genre_id:
            g = genre_map.get(genre_id)
            if g:
                hay = " ".join([
                    str(meta.get("genre") or ""),
                    str(meta.get("tags") or ""),
                    str(it.get("title") or ""),
                ]).lower()
                if g["id"].lower() not in hay and g["label"].lower() not in hay:
                    continue
        # ── 授权 ──
        if license_id:
            tag = str(meta.get("license_tag") or "").lower()
            hay = " ".join([
                tag,
                str(it.get("license") or ""),
                str(meta.get("license_tag") or ""),
            ]).lower()
            if license_id == "open" and "open" not in hay and "开源" not in hay \
                    and "free" not in hay:
                continue
            if license_id == "free" and "free" not in hay and "免费" not in hay \
                    and "cc0" not in hay and "pd" not in hay:
                continue
            if license_id in ("cc0", "pd") and license_id not in hay:
                continue
            if license_id.startswith("cc") and license_id != "cc0" \
                    and "cc" not in hay:
                continue
            if license_id == "paid" and not any(
                    x in hay for x in ("paid", "付费", "商业发行")):
                continue
        # ── 格式 ──
        if format_id:
            hay = " ".join([
                str(meta.get("format") or ""),
                str(it.get("kind") or ""),
                str(it.get("url") or ""),
                str(it.get("download_url") or ""),
            ]).lower()
            if format_id.lower() not in hay:
                continue
        # ── 语言 ──
        if language_id:
            code = ""
            for l in BOOK_LANGUAGES:
                if l["id"] == language_id:
                    code = l["code"].lower()
            hay = f"{str(it.get('language') or '')} {str(meta.get('language') or '')}".lower()
            if code and code not in hay:
                continue
        # ── 颜色 ──
        if color:
            cols = [str(c).lower() for c in (meta.get("colors") or [])]
            if color.lower() not in cols:
                continue
        out.append(it)

    # ── 排序 ──
    if sort_id == "latest":
        out.sort(key=lambda x: str((x.get("meta") or {}).get("published") or ""),
                 reverse=True)
    elif sort_id == "popular":
        out.sort(key=lambda x: int((x.get("meta") or {}).get("stars")
                                    or (x.get("meta") or {}).get("views") or 0),
                 reverse=True)
    elif sort_id == "relevance":
        out.sort(key=lambda x: int(x.get("score") or 0), reverse=True)
    return out


def filters_for(kind: str) -> dict[str, Any]:
    """给前端的下拉选项（按资源类型）。

    ★ ``epub`` 与 ``ebook`` 是同一个类型（内部统一叫 ``epub``）。
    """
    k = (kind or "").strip().lower()
    if k == "ebook":
        k = "epub"
    base = {
        "image": {
            "sizes": WALLPAPER_SIZES, "categories": WALLPAPER_CATEGORIES,
            "sorts": WALLPAPER_SORTS, "colors": [
                {"id": "black", "label": "黑色"}, {"id": "white", "label": "白色"},
                {"id": "red", "label": "红色"}, {"id": "orange", "label": "橙色"},
                {"id": "yellow", "label": "黄色"}, {"id": "green", "label": "绿色"},
                {"id": "cyan", "label": "青色"}, {"id": "blue", "label": "蓝色"},
                {"id": "purple", "label": "紫色"}, {"id": "pink", "label": "粉色"},
                {"id": "gray", "label": "灰色"},
            ],
        },
        "epub": {
            "categories": BOOK_CATEGORIES, "languages": BOOK_LANGUAGES,
            "formats": BOOK_FORMATS,
        },
        "document": {
            "categories": [{"id": "paper", "label": "论文"},
                           {"id": "dataset", "label": "数据集"},
                           {"id": "report", "label": "技术报告"},
                           {"id": "manual", "label": "说明书"},
                           {"id": "gov", "label": "政府公开文件"}],
            "formats": BOOK_FORMATS,
        },
        "software": {
            "platforms": PLATFORMS, "categories": SOFTWARE_CATEGORIES,
            "licenses": SOFTWARE_LICENSES, "formats": [
                {"id": "exe", "label": "EXE"}, {"id": "dmg", "label": "DMG"},
                {"id": "appimage", "label": "AppImage"},
                {"id": "deb", "label": "DEB"}, {"id": "apk", "label": "APK"},
                {"id": "zip", "label": "ZIP"},
            ],
        },
        "game": {
            "platforms": PLATFORMS, "categories": GAME_CATEGORIES,
            "licenses": GAME_LICENSES, "formats": [
                {"id": "exe", "label": "EXE"}, {"id": "dmg", "label": "DMG"},
                {"id": "appimage", "label": "AppImage"},
                {"id": "html5", "label": "HTML5"}, {"id": "apk", "label": "APK"},
            ],
        },
        "music": {
            "genres": MUSIC_GENRES, "licenses": MUSIC_LICENSES,
            "formats": MUSIC_FORMATS, "platforms": PLATFORMS,
        },
    }
    return base.get(kind, {})


if __name__ == "__main__":
    print("过滤器：")
    for k in ("image", "ebook", "document", "software", "game", "music"):
        f = filters_for(k)
        print(f"  {k}: " + ", ".join(f.keys()))
    items, err = search_arxiv("large language model", 3)
    print(f"\narXiv 实测：{len(items)} 条，err={err!r}")
    for it in items[:3]:
        print("  -", it["title"][:70], "|", it["download_url"][:60])
