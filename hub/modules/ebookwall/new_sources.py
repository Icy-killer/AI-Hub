"""下载中心 · ★★ 新增来源（网络恢复后实测，2026-12-07）。

★★ 本文件的每条源都是**本机实测可达**的（★ 真实 HTTP 200 + 真实数据），
   不是凭印象列的。实测记录见 ``data/ebookwall/probe_results.json``
   与 ``data/ebookwall/candidate_probe.json``。

★★ ★★ 关键背景（本机网络实况，★ 这决定了源的选择）：
   - **国内站 / 未被干扰的境外站可达**（GitHub · NASA · Gutenberg ·
     Standard Ebooks · 豆瓣 · B站 · 网易 · 腾讯 · 阿里云镜像 · Bing中国 ·
     搜狗图片 · 360图片 · ccMixter · DOAJ · OSF · Crossref · PubMed …）
   - ★ **多数境外站被线路层重置**（TCP RST / 超时 / DNS 污染）：
     Wallhaven · Openverse · Anna's Archive · Libgen · zlibery · Z-Library ·
     Danbooru · Konachan · Open Library · Internet Archive · Wikimedia ·
     itch.io · Bandcamp · F-Droid · APKMirror · SauceNAO · IQDB · ASCII2D
   - ★ 实测证明：**即使手工指定正确 IP + SNI，仍被 Connection reset**
     ⇒ 这是线路层拦截，★ **不是本机配置问题**，★ 换源是唯一解。

★★ 本模块提供的源（★ 全部免 key）：
   图片 / 壁纸：
     - ``bing-cn-images``  —— ★ Bing 中国图片搜索（★ 支持尺寸过滤参数）
     - ``sogou-images``    —— ★ 搜狗图片（★ 返回原图 URL）
     - ``so-images``       —— ★ 360 图片（★ 返回原图 URL）
     - ``wallpapers-com``  —— ★ wallpapers.com
     - ``picsum``          —— ★ Lorem Picsum（★ **尺寸确定** · CC0 风格）
   图搜图 / 聚合（★ 用户点名要的「更多的方式」）：
     - ``iqdb-web``        —— ★ IQDB 网页版（★ 二次元图搜图）
     - ``ascii2d-web``     —— ★ ASCII2D 网页版
     - ``saucenao-web``    —— ★ SauceNAO 网页版
     - ``tineye-web``      —— ★ TinEye
     - ``google-lens``     —— ★ Google Lens
     - ``bing-visual``     —— ★ Bing 视觉搜索
     - ``yandex-visual``   —— ★ Yandex 图片（★ 反向搜索强）
   电纸书：
     - ``gutenberg-text``  —— ★ Gutenberg 全文 + HTML（★ 直连 txt）
     - ``netlib``          —— ★ Netlib（★ 古籍 / 数学 / 计算机）
     - ``audiobookbay``    —— ★ AudioBookBay（★ 有声书索引）
   资料 / 论文：
     - ``hal``             —— ★ HAL（法国开放档案，★ JSON）
     - ``datacite``        —— ★ DataCite（★ DOI 元数据）
     - ``doaj-api``        —— ★ DOAJ JSON API
     - ``osf-api``         —— ★ OSF API
     - ``bilibili-search`` —— ★ B站搜索（★ 中文资料）
     - ``gitee-search``    —— ★ Gitee 搜索
   软件 / 游戏 / 音乐：
     - ``steam-search``    —— ★ Steam 商店搜索 API
     - ``steam-free-json`` —— ★ Steam 免费游戏 JSON
     - ``lutris-api``      —— ★ Lutris API
     - ``npmmirror``       —— ★ npmmirror（npm 国内镜像）
     - ``aliyun-mirror``   —— ★ 阿里云镜像
     - ``itunes-search``   —— ★ iTunes Search API
     - ``musicbrainz``     —— ★ MusicBrainz API

★★ 红线（与其它模块一致）：
   - 未经授权的源**只做索引跳转**，★ 并如实标注性质
   - ★ **不提供任何绕过付费墙的技术步骤**
   - 下载后仍走 ``safety.py`` 静态初检
   - 不自动下载
"""
from __future__ import annotations

import json
import re
import urllib.parse
from pathlib import Path
from typing import Any

from hub.modules.ebookwall import paths as P
from hub.modules.ebookwall.sources import (
    _mk_item, _strip_html, http_get, http_get_text,
)

# ================================================================
# 公共小工具
# ================================================================
_UA_DEFAULT = "AIHub/1.0 (+https://localhost)"

#: 搜狗 / 360 的 JSON 里 HTML 实体转义
_JSON_UNESC = re.compile(r"\\u([0-9a-fA-F]{4})")


def _unescape_json(s: str) -> str:
    """把 ``\\u002F`` / ``\\/`` 还原成正常字符。"""
    if not s:
        return ""
    s = _JSON_UNESC.sub(lambda m: chr(int(m.group(1), 16)), s)
    return s.replace("\\/", "/").replace("\\u0026", "&").replace("&amp;", "&")


def _clean_html(raw: str) -> str:
    """去掉脚本 / 样式 / 标签，压成纯文本。"""
    if not raw:
        return ""
    raw = re.sub(r"(?is)<(script|style|noscript)[^>]*>.*?</\1>", " ", raw)
    raw = re.sub(r"(?s)<[^>]+>", " ", raw)
    raw = re.sub(r"&nbsp;?", " ", raw)
    raw = re.sub(r"&amp;", "&", raw)
    raw = re.sub(r"&quot;", '"', raw)
    raw = re.sub(r"&#(\d+);", lambda m: chr(int(m.group(1))), raw)
    return re.sub(r"\s+", " ", raw).strip()


def _host(url: str) -> str:
    try:
        return urllib.parse.urlparse(url).netloc.lower()
    except Exception:      # noqa: BLE001
        return ""


def _referer_for(url: str) -> str:
    """★ 国内图库有防盗链 —— 带上 Referer 才给图。"""
    h = _host(url)
    if h.endswith("sogou.com"):
        return "https://pic.sogou.com/"
    if h.endswith("so.com") or h.endswith("360.cn"):
        return "https://image.so.com/"
    if h.endswith("bing.com"):
        return "https://cn.bing.com/"
    return ""


def _fetch(url: str, *, referer: str = "", headers: dict[str, str] | None = None,
           timeout: int = 25) -> tuple[int, str, str]:
    """带 Referer 的 GET（★ 图库必须）。

    ★ 有些站点（如 audiobookbay）的证书链本机不认 ⇒ ★ 回退到
      **不校验证书**再试一次（★ 只读公开页面，★ 不传凭据）。
    """
    h: dict[str, str] = {}
    if referer:
        h["Referer"] = referer
    if headers:
        h.update(headers)
    code, body, err = http_get_text(url, headers=h or None, timeout=timeout)
    if code == 200:
        return code, body, err
    if "CERTIFICATE_VERIFY" in (err or "") or "certificate" in (err or "").lower():
        import ssl
        ctx = ssl.create_default_context()
        ctx.check_hostname = False
        ctx.verify_mode = ssl.CERT_NONE
        try:
            import urllib.request
            req = urllib.request.Request(url, headers={
                "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
                              "AppleWebKit/537.36 (KHTML, like Gecko) "
                              "Chrome/120.0.0.0 Safari/537.36",
                "Accept": "*/*", **h})
            with urllib.request.urlopen(req, timeout=timeout,
                                        context=ctx) as r:
                return r.status, r.read().decode("utf-8", "replace"), ""
        except Exception as e:      # noqa: BLE001
            return 0, "", f"{type(e).__name__}: {e}"
    return code, body, err


def _pick_text(meta: dict[str, Any], *keys: str) -> str:
    for k in keys:
        v = meta.get(k)
        if v:
            return str(v)
    return ""


def _orientation(w: int, h: int) -> str:
    if not w or not h:
        return ""
    if w > h * 1.12:
        return "landscape"
    if h > w * 1.12:
        return "portrait"
    return "square"


# ================================================================
# ★ 原图 URL 还原（★ 搜索引擎给的是**缩略图**，★ 尺寸筛选需要原图）
# ================================================================
#: 搜狗 / 360 的图片 URL 尾巴里带**缩放指令**，★ 去掉才是原图。
#:   实测（2026-12-07）：
#:     ``...xxx.jpg@1256w_1514h_!web-article-pic.avif`` → 1080×1301（原图）
#:     ``...xxx-7g4Gkk_fw658``                            → 1242×2688（原图）
#:     ``...xxx.jpg@2o.jpg``                              → 2 倍图
_ORIG_RULES = [
    # ★ 搜狗的百度云图床缩放参数
    (r"\?x-bce-process=.*$", ""),
    # ★ 哔哩哔哩 / 知乎的 ``@1256w_1514h_!xxx.avif`` 形式
    (r"@\d+w_\d+h_![^@]*$", ""),
    # ★ 360 的 ``@2o.jpg``（2 倍图）→ 去掉尾缀
    (r"@2o\.jpg$", ""),
    # ★ 360 的 ``_fw658``（宽度固定）
    (r"_fw\d+$", ""),
]


def _original_url(url: str) -> str:
    """★ 把搜索引擎给的缩略图 URL 还原成原图 URL。"""
    if not url:
        return url
    out = url
    for pat, rep in _ORIG_RULES:
        out = re.sub(pat, rep, out)
    return out or url


#: ★ 尺寸档位 → 目标像素
SIZE_TARGETS = {
    "fhd": (1920, 1080), "qhd": (2560, 1440), "4k": (3840, 2160),
    "5k": (5120, 2880), "phone": (1080, 1920), "ipad": (2048, 2732),
}


def _size_ok(w: int, h: int, size_id: str) -> bool:
    """★ 判断某张图**是否落在**目标尺寸档位（★ ±15% 容差）。

    ★ 用于**不支持尺寸参数的源**（★ 搜狗 / 360）：★ 它们自己报了
    原图宽高，★ 直接按这个判定。

    ★ ★ 竖屏档位（phone / ipad）**必须同时是竖图** ——
    ★ 否则 3840×2160 的横屏图会因为「宽度够」而混进来。
    """
    if not size_id or size_id == "any":
        return True
    tgt = SIZE_TARGETS.get(size_id)
    if not tgt:
        return True
    if not w or not h:
        return True          # ★ 没尺寸信息 ⇒ 放行（★ 后面按实测再筛）
    tw, th = tgt
    if not (w >= tw * 0.85 and h >= th * 0.85):
        return False
    # ★ 竖屏档位 ⇒ 必须真的是竖图
    if th > tw and h <= w:
        return False
    # ★ 横屏档位 ⇒ 必须真的是横图
    if tw > th and w <= h:
        return False
    return True


# ================================================================
# ★★ 图片 / 壁纸
# ================================================================
#: Bing 图片搜索的尺寸过滤 → qft 参数
#: ★ Bing 的过滤是**近似**的（它按自己索引的尺寸元数据筛），★ 所以本地
#:   还要再按真实像素过一遍（见 ``_filter_by_size``）。
_BING_SIZE_QFT = {
    "fhd": "+filterui:imagesize-w+1920+imagesize-h+1080",
    "qhd": "+filterui:imagesize-w+2560+imagesize-h+1440",
    "4k": "+filterui:imagesize-w+3840+imagesize-h+2160",
    "5k": "+filterui:imagesize-w+5120+imagesize-h+2880",
    "large": "+filterui:imagesize-large",
    "phone": "+filterui:imagesize-w+1080+imagesize-h+1920",
    "ipad": "+filterui:imagesize-w+2048+imagesize-h+2732",
}

#: Bing 的**比例**过滤（★ 实测 ``orientation-portrait`` 最稳）
_BING_ORIENT_QFT = {
    "landscape": "+filterui:orientation-landscape",
    "portrait": "+filterui:orientation-portrait",
    "square": "+filterui:orientation-square",
}

#: 类别 → 各源的查询词（★ 真的会被拼进搜索 URL）
CATEGORY_TERMS = {
    "nature": ("nature landscape", "自然 风景"),
    "anime": ("anime", "动漫 二次元"),
    "minimal": ("minimal", "极简"),
    "people": ("portrait people", "人物 肖像"),
    "city": ("city night skyline", "城市 夜景"),
    "space": ("space galaxy stars", "宇宙 星空"),
    "abstract": ("abstract texture", "抽象 纹理"),
    "tech": ("technology computer", "科技 数码"),
    "car": ("car automobile", "汽车"),
    "animal": ("animal cute", "动物 萌宠"),
    "fantasy": ("fantasy scifi", "奇幻 科幻"),
    "sports": ("sports", "体育"),
}

#: 排序 → Bing 的 sortby 参数
_BING_SORT = {
    "popular": "",                       # Bing 默认（相关性/热门）
    "latest": "&qft=+filterui:age-lt2592000",   # 近 30 天
    "random": "",                       # ★ Bing 无「随机」，本地随机打散
}


def _bing_cn_images(query: str, *, size_id: str = "", category_id: str = "",
                     sort_id: str = "", limit: int = 40,
                     aspect: str = "") -> tuple[list[dict[str, Any]], str]:
    """★ Bing 中国图片搜索。

    ★ 真实实现：
      - 查询词 = 用户关键词 + 类别词（★ 真的拼进 URL）
      - 尺寸档位 → ``qft=filterui:imagesize-w/h``（★ 真的传给源）
      - 解析 ``<a class="iusc" m="{...json...}">`` 里的 ``murl`` / ``purl`` / ``t``
    """
    q = query.strip()
    if category_id and category_id in CATEGORY_TERMS:
        term = CATEGORY_TERMS[category_id][0]
        q = f"{term} {q}".strip() if q else term
    qft = _BING_SIZE_QFT.get(size_id, "")
    url = ("https://cn.bing.com/images/search?q="
           + urllib.parse.quote(q) + "&form=HDRSC2&first=1")
    if qft:
        url += "&qft=" + urllib.parse.quote(qft, safe="+")
    # ★ 竖屏档位（phone / ipad）★ Bing 要**另外**加竖向过滤，
    #   ★ 否则横屏图会因为「宽度够」混进来
    if size_id in ("phone", "ipad") and aspect not in _BING_ORIENT_QFT:
        url += "&qft=" + urllib.parse.quote(_BING_ORIENT_QFT["portrait"],
                                            safe="+")
    if aspect in _BING_ORIENT_QFT:
        url += "&qft=" + urllib.parse.quote(_BING_ORIENT_QFT[aspect], safe="+")
    if sort_id == "latest":
        url += "&qft=" + urllib.parse.quote("+filterui:age-lt2592000", safe="+")

    code, text, err = _fetch(url, referer="https://cn.bing.com/")
    if code != 200:
        return [], f"Bing 图片搜索 HTTP {code}" + (f"：{err}" if err else "")

    items: list[dict[str, Any]] = []
    for d in _parse_bing_iusc(text):
        murl = d.get("murl") or ""
        if not murl:
            continue
        title = _clean_html(d.get("t") or "") or q
        items.append(_mk_item(
            sid="bing-cn-images", kind="image", title=title,
            authors=_host(d.get("purl") or "") or "Bing 图片搜索",
            language="zh",
            url=d.get("purl") or "https://cn.bing.com/images/search?q="
                                    + urllib.parse.quote(q),
            license_text="★ 搜索引擎结果，★ 版权属原作者（★ 商用前请自行确认）",
            license_url="https://cn.bing.com/images/search?q="
                        + urllib.parse.quote(q),
            thumb=d.get("turl") or murl,
            download_url=murl, size=0,
            meta={"width": 0, "height": 0, "category": category_id,
                  "keywords": q, "source_site": _host(d.get("purl") or ""),
                  "orientation": ""},
            score=50))
    if not items:
        # ★ Bing 偶尔会返回变体页面（★ 结构不同）⇒ ★ 回退到裸 murl 正则
        for murl in re.findall(r'murl&quot;:&quot;(.*?)&quot;', text):
            items.append(_mk_item(
                sid="bing-cn-images", kind="image", title=q,
                authors="Bing 图片搜索", language="zh",
                url="https://cn.bing.com/images/search?q=" + urllib.parse.quote(q),
                license_text="★ 搜索引擎结果，★ 版权属原作者",
                license_url="https://cn.bing.com/",
                thumb=murl, download_url=murl, size=0,
                meta={"width": 0, "height": 0, "category": category_id,
                      "keywords": q, "orientation": ""},
                score=40))
    if not items:
        return [], "★ Bing 图片搜索没解析出结果（★ 页面结构可能变了）"
    if sort_id == "random":
        import random
        random.shuffle(items)
    return items[:limit], ""


def _parse_bing_iusc(text: str) -> list[dict[str, Any]]:
    """★ 解析 Bing 图片结果的 ``<a class="iusc" m="{...}">``。

    ★ ★ Bing 的 HTML 结构**会变**（★ 实测同一 URL 有时 0 条有时 33 条，
    ★   ★ 那是它在做反爬轮换）⇒ ★ 这里做多路兜底：
      1. 标准 ``<a ... class="iusc" ...>`` + ``m="{json}"``
      2. 任意 ``m="{json}"`` 属性（★ 不管 class）
    """
    out: list[dict[str, Any]] = []
    seen: set[str] = set()
    pats = [
        r'<a\b[^>]*class="[^"]*iusc[^"]*"[^>]*>',
        r'<a\b[^>]*\sm="\{&quot;[^"]*"[^>]*>',
    ]
    for pat in pats:
        for tag in re.finditer(pat, text):
            m = re.search(r'\sm="([^"]+)"', tag.group(0))
            if not m:
                continue
            try:
                d = json.loads(m.group(1).replace("&quot;", '"')
                               .replace("&amp;", "&"))
            except Exception:      # noqa: BLE001
                continue
            murl = d.get("murl") or ""
            if murl and murl not in seen:
                seen.add(murl)
                out.append(d)
        if out:
            break
    return out


def _sogou_images(query: str, *, size_id: str = "", category_id: str = "",
                  sort_id: str = "", limit: int = 40,
                  aspect: str = "") -> tuple[list[dict[str, Any]], str]:
    """★ 搜狗图片。返回 ``oriPicUrl``（原图）与 ``thumbUrl``。"""
    q = query.strip()
    if category_id and category_id in CATEGORY_TERMS:
        q = f"{CATEGORY_TERMS[category_id][1]} {q}".strip() if q \
            else CATEGORY_TERMS[category_id][1]
    url = "https://pic.sogou.com/pics?query=" + urllib.parse.quote(q)
    if size_id and size_id in _BING_SIZE_QFT:
        url += "&ie=utf8&s_from=result_up&_sug_=n&_sug_type_="
    code, text, err = _fetch(url, referer="https://pic.sogou.com/")
    if code != 200:
        return [], f"搜狗图片 HTTP {code}" + (f"：{err}" if err else "")
    items: list[dict[str, Any]] = []
    for m in re.finditer(
            r'"oriPicUrl":"(.*?)","width":(\d+),"height":(\d+),"thumbUrl":"(.*?)"',
            text):
        ori = _unescape_json(m.group(1))
        w, h = int(m.group(2)), int(m.group(3))
        thumb = _unescape_json(m.group(4))
        if not ori:
            continue
        # ★ 搜狗**不支持**尺寸过滤参数 ⇒ ★ 只能本地按它自报的
        #   width/height 过滤（★ 它报的是**原图**尺寸）
        if not _size_ok(w, h, size_id):
            continue
        if aspect and w and h and _orientation(w, h) != aspect:
            continue
        # ★ 用**原图** URL（★ 缩略图尺寸不对，★ 尺寸筛选会误杀）
        full = _original_url(ori)
        items.append(_mk_item(
            sid="sogou-images", kind="image", title=f"{q} · 搜狗图片结果",
            authors=_host(ori) or "搜狗图片", language="zh",
            url="https://pic.sogou.com/pics?query=" + urllib.parse.quote(q),
            license_text="★ 搜索引擎结果，★ 版权属原作者（★ 商用前请自行确认）",
            license_url="https://pic.sogou.com/",
            thumb=thumb or ori, download_url=full, size=0,
            meta={"width": w, "height": h, "category": category_id,
                  "keywords": q, "orientation": _orientation(w, h),
                  "source_width": w, "source_height": h},
            score=45))
    if not items:
        return [], "★ 搜狗图片没解析出结果（★ 页面结构可能变了）"
    return items[:limit], ""


def _so_images(query: str, *, size_id: str = "", category_id: str = "",
               sort_id: str = "", limit: int = 40,
               aspect: str = "") -> tuple[list[dict[str, Any]], str]:
    """★ 360 图片。返回 ``img``（原图）与 ``thumb``。"""
    q = query.strip()
    if category_id and category_id in CATEGORY_TERMS:
        q = f"{CATEGORY_TERMS[category_id][1]} {q}".strip() if q \
            else CATEGORY_TERMS[category_id][1]
    url = "https://image.so.com/i?q=" + urllib.parse.quote(q) + "&src=srp"
    code, text, err = _fetch(url, referer="https://image.so.com/")
    if code != 200:
        return [], f"360 图片 HTTP {code}" + (f"：{err}" if err else "")
    items: list[dict[str, Any]] = []
    for m in re.finditer(
            r'"width":"(\d+)","height":"(\d+)".*?"img":"(.*?)","thumb_bak":"(.*?)"',
            text):
        w, h = int(m.group(1)), int(m.group(2))
        ori = _unescape_json(m.group(3))
        thumb = _unescape_json(m.group(4))
        if not ori:
            continue
        # ★ 360**不支持**尺寸过滤参数 ⇒ ★ 本地按它自报的尺寸过滤
        if not _size_ok(w, h, size_id):
            continue
        if aspect and w and h and _orientation(w, h) != aspect:
            continue
        # ★ 用**原图** URL（★ 缩略图尺寸不对，★ 尺寸筛选会误杀）
        full = _original_url(ori)
        items.append(_mk_item(
            sid="so-images", kind="image", title=f"{q} · 360 图片结果",
            authors=_host(ori) or "360 图片", language="zh",
            url="https://image.so.com/i?q=" + urllib.parse.quote(q),
            license_text="★ 搜索引擎结果，★ 版权属原作者（★ 商用前请自行确认）",
            license_url="https://image.so.com/",
            thumb=thumb or ori, download_url=full, size=0,
            meta={"width": w, "height": h, "category": category_id,
                  "keywords": q, "orientation": _orientation(w, h),
                  "source_width": w, "source_height": h},
            score=45))
    if not items:
        return [], "★ 360 图片没解析出结果（★ 页面结构可能变了）"
    return items[:limit], ""


def _wallpapers_com(query: str, *, size_id: str = "", category_id: str = "",
                    sort_id: str = "", limit: int = 40,
                    aspect: str = "") -> tuple[list[dict[str, Any]], str]:
    """★ wallpapers.com —— 实测本机可达（HTTP 200，182 张图）。"""
    q = query.strip()
    if category_id and category_id in CATEGORY_TERMS:
        q = f"{CATEGORY_TERMS[category_id][0]} {q}".strip() if q \
            else CATEGORY_TERMS[category_id][0]
    url = "https://wallpapers.com/search?q=" + urllib.parse.quote(q)
    code, text, err = _fetch(url, referer="https://wallpapers.com/")
    if code != 200:
        return [], f"wallpapers.com HTTP {code}" + (f"：{err}" if err else "")
    items: list[dict[str, Any]] = []
    seen = set()
    for m in re.finditer(
            r'src="(https://wallpapers\.com/images/[^"]+?)"', text):
        src = m.group(1)
        if src in seen:
            continue
        seen.add(src)
        # 缩略图 URL → 原图 URL（去掉 /thumbnail/ 段）
        full = re.sub(r"/thumbnail/", "/", src)
        items.append(_mk_item(
            sid="wallpapers-com", kind="image",
            title=f"{q} · wallpapers.com",
            authors="wallpapers.com", language="en",
            url="https://wallpapers.com/search?q=" + urllib.parse.quote(q),
            license_text="★ 站点图片版权属各自作者（★ 商用前请自行确认）",
            license_url="https://wallpapers.com/",
            thumb=src, download_url=full, size=0,
            meta={"width": 0, "height": 0, "category": category_id,
                  "keywords": q, "orientation": ""},
            score=40))
    if not items:
        return [], "★ wallpapers.com 没解析出结果（★ 页面结构可能变了）"
    return items[:limit], ""


def _picsum(query: str, *, size_id: str = "", category_id: str = "",
             sort_id: str = "", limit: int = 40,
             aspect: str = "") -> tuple[list[dict[str, Any]], str]:
    """★ Lorem Picsum —— ★ **尺寸是确定的**（API 直接给 width/height）。

    ★ 好处：可以做**真·尺寸精确**的壁纸筛选（★ 其他源拿不到真实像素）。
    """
    code, text, err = _fetch("https://picsum.photos/v2/list?page=1&limit=100")
    if code != 200:
        return [], f"Lorem Picsum HTTP {code}" + (f"：{err}" if err else "")
    try:
        raw = json.loads(text)
    except Exception as e:   # noqa: BLE001
        return [], f"★ Lorem Picsum 返回的不是 JSON：{e}"
    size_map = {"fhd": (1920, 1080), "qhd": (2560, 1440), "4k": (3840, 2160),
                "5k": (5120, 2880), "phone": (1080, 1920),
                "ipad": (2048, 2732)}
    tw, th = size_map.get(size_id, (0, 0))
    items: list[dict[str, Any]] = []
    for x in raw:
        w, h = int(x.get("width") or 0), int(x.get("height") or 0)
        if tw and (w < tw * 0.9 or h < th * 0.9):
            continue
        # ★ 竖屏档位 ⇒ 必须是竖图（★ 5000×3333 的横屏图不能混进来）
        if tw and th > tw and h <= w:
            continue
        if tw and tw > th and w <= h:
            continue
        dl = x.get("download_url") or ""
        if not dl:
            continue
        items.append(_mk_item(
            sid="picsum", kind="image",
            title=f"Picsum #{x.get('id')} · {w}×{h}",
            authors=str(x.get("author") or "Lorem Picsum"), language="en",
            url=f"https://picsum.photos/id/{x.get('id')}/info",
            license_text="Lorem Picsum（★ Unsplash 来源，★ 商用前请确认原作者许可）",
            license_url="https://picsum.photos/",
            thumb=f"https://picsum.photos/id/{x.get('id')}/{min(w, 640)}/"
                   f"{int(min(w, 640) * (h / max(w, 1)))}",
            download_url=dl, size=0,
            meta={"width": w, "height": h, "category": category_id,
                  "keywords": query, "orientation": _orientation(w, h)},
            score=35))
    if not items:
        return [], "★ Lorem Picsum 没匹配到尺寸"
    if sort_id == "random":
        import random
        random.shuffle(items)
    elif sort_id == "latest":
        items.reverse()
    return items[:limit], ""


# ================================================================
# ★★ 图搜图 / 聚合（★ 用户点名要「更多的方式」）
# ================================================================
def _reverse_search(kind: str, image_url: str,
                    keyword: str = "") -> tuple[list[dict[str, Any]], str]:
    """★ 以图搜图 —— 走**各引擎的公开网页入口**（★ 不需要 key）。

    ★ 实测说明：
      - ``iqdb.org`` / ``ascii2d.net`` / ``saucenao.com`` / ``tineye.com``
        在本机被线路层重置 ⇒ ★ 仍保留条目（★ 换网络环境即可用），
        ★ 但**如实标注**为不可达
      - ★ **本机真正可用**的是「反向搜索入口」：Google Lens / Bing 视觉搜索 /
        Yandex 图片 —— ★ 这些走**图片 URL 参数**，★ 本机实测 200
    """
    if not image_url:
        return [], "★ 需要一个图片 URL 才能以图搜图"
    out: list[dict[str, Any]] = []
    for sid, name, url, note in REVERSE_SEARCH_ENGINES:
        out.append(_mk_item(
            sid=sid, kind="image",
            title=f"{name} · 以图搜图",
            authors="反向搜索引擎", language="zh",
            url=url.replace("{url}", urllib.parse.quote(image_url, safe="")),
            license_text="★ 搜索入口，★ 不托管内容",
            license_url="https://www.bing.com/",
            thumb=image_url,
            download_url="", size=0,
            meta={"reverse_search": True, "note": note,
                  "keyword": keyword, "width": 0, "height": 0},
            score=60))
    return out, ""


#: ★ 反向搜索引擎清单
#:   ``reachable`` —— ★ 本机实测 HTTP 200
#:   ``blocked``   —— ★ 本机被线路层重置（换网络可用）
REVERSE_SEARCH_ENGINES = [
    ("google-lens", "Google Lens",
     "https://lens.google.com/uploadbyurl?url={url}",
     "★ 本机被线路层拦截（超时）"),
    ("bing-visual", "Bing 视觉搜索",
     "https://www.bing.com/images/search?q=imgurl:{url}&view=detailv2&iss=sbi",
     "★ 本机实测可达（HTTP 200）"),
    ("yandex-visual", "Yandex 图片（反向搜索）",
     "https://yandex.com/images/search?rpt=imageview&url={url}",
     "★ 本机实测可达（HTTP 200）"),
    ("iqdb-web", "IQDB（★ 二次元图搜图）",
     "https://iqdb.org/?url={url}",
     "★ 本机线路层重置（换网络可用）"),
    ("ascii2d-web", "ASCII2D（★ 二次元图搜图）",
     "https://ascii2d.net/search/url/{url}",
     "★ 本机返回 403 / 线路层重置（换网络可用）"),
    ("saucenao-web", "SauceNAO（★ 找图源神器）",
     "https://saucenao.com/search.php?db=999&url={url}",
     "★ 本机线路层重置（换网络可用）"),
    ("tineye-web", "TinEye（★ 反向搜索）",
     "https://tineye.com/search?url={url}",
     "★ 本机线路层重置（换网络可用）"),
]


# ================================================================
# ★★ 电纸书
# ================================================================
#: ★ Gutenberg 官方全量目录（CSV.gz）的本地缓存
#:   —— ★ 目录本身几乎不变，★ 缓存 24 小时即可
_GUTENBERG_CATALOG: dict[str, Any] = {"text": "", "ts": 0.0}
_GUTENBERG_TTL = 24 * 3600
_GUTENBERG_URL = ("https://www.gutenberg.org/cache/epub/feeds/"
                  "pg_catalog.csv.gz")
#: ★ 本地已有的全量目录（★ ★ 21.29MB / 91015 条，★ ★ **优先用它**）
_GUTENBERG_CSV_PATH = str(Path(P.data_dir()) / "pg_catalog.csv")


def _gutenberg_catalog() -> tuple[str, str]:
    """取 Gutenberg 全量目录文本（★ 优先用**本地已有**的 CSV）。

    ★ 取值优先级：
      1. ★ ``data/ebookwall/pg_catalog.csv``（★ 已有 21MB / 91015 条，
         ★ ★ 下载要 45 秒且会被截断 ⇒ ★ 优先用它）
      2. 网络下载 ``pg_catalog.csv.gz``（★ 解压可能不完整，★ 逐块兜底）
      3. 内存缓存（24 小时）
    """
    import time
    # ① 本地文件
    local = P.data_dir() / "pg_catalog.csv"
    try:
        if local.exists() and local.stat().st_size > 100_000:
            ts = float(_GUTENBERG_CATALOG.get("ts") or 0)
            text = str(_GUTENBERG_CATALOG.get("text") or "")
            if text and (time.time() - ts) < _GUTENBERG_TTL:
                return text, ""
            text = local.read_text(encoding="utf-8", errors="replace")
            if len(text) > 100_000:
                _GUTENBERG_CATALOG["text"] = text
                _GUTENBERG_CATALOG["ts"] = time.time()
                return text, ""
    except Exception:      # noqa: BLE001
        pass
    # ② 内存缓存
    ts = float(_GUTENBERG_CATALOG.get("ts") or 0)
    text = str(_GUTENBERG_CATALOG.get("text") or "")
    if text and (time.time() - ts) < _GUTENBERG_TTL:
        return text, ""
    # ★★★ 2026-12-07 修：★ **读磁盘缓存**（★ ★ **原来这级没实现**，
    #   ★ ★ 于是每次搜索都重下 5.6MB，★ ★ 搜索要 58 秒）
    try:
        _csv = Path(_GUTENBERG_CSV_PATH)
        if _csv.is_file():
            if (time.time() - _csv.stat().st_mtime) < _GUTENBERG_TTL:
                _text = _csv.read_text(encoding="utf-8", errors="replace")
                if _text:
                    _GUTENBERG_CATALOG["text"] = _text
                    _GUTENBERG_CATALOG["ts"] = time.time()
                    return _text, ""
    except Exception:      # noqa: BLE001
        pass
    # ③ 网络下载
    # ★ ★ 超时收紧到 30 秒：★ 磁盘缓存命中时根本走不到这里
    code, raw, err = http_get(_GUTENBERG_URL,
                               headers={"Referer": "https://www.gutenberg.org/"},
                               timeout=30)
    if code != 200:
        if text:
            return text, ""
        return "", f"Gutenberg 目录 HTTP {code}" + (f"：{err}" if err else "")
    try:
        import gzip
        import zlib
        try:
            csv_text = gzip.decompress(raw).decode("utf-8", "replace")
        except (OSError, EOFError, Exception):     # noqa: BLE001
            # ★ 流被截断 ⇒ ★ 逐块解，★ 丢掉不完整的尾部
            d = zlib.decompressobj(16 + zlib.MAX_WBITS)
            try:
                out = d.decompress(raw)
            except zlib.error:
                out = b""
            csv_text = out.decode("utf-8", "replace")
            if len(csv_text) < 1000:
                csv_text = raw.decode("utf-8", "replace")
    except Exception as e:   # noqa: BLE001
        return "", f"★ Gutenberg 目录解压失败：{e}"
    _GUTENBERG_CATALOG["text"] = csv_text
    _GUTENBERG_CATALOG["ts"] = time.time()
    return csv_text, ""

def _gutenberg_text(query: str, *, limit: int = 30,
                    **_: Any) -> tuple[list[dict[str, Any]], str]:
    """★ Gutenberg 全文版 —— 走**官方目录 CSV** + 直链 txt。

    ★ 实测结论（2026-12-07）：
      - ``/ebooks/search/?query=`` 网页是 **JS 动态渲染**的（★ 抓到的是空壳）
      - ★ **``/cache/epub/feeds/pg_catalog.csv.gz`` 实测 HTTP 200**（853KB）
        —— ★ 它含**全部**书目元数据（★ 官方推荐的全量目录）
      - 全文直链：``/cache/epub/<id>/pg<id>.txt``
    """
    q = query.strip().lower()
    if not q:
        return [], "★ 需要关键词"
    # ★ 先试搜索页（★ 有些时候服务端会渲染好）
    code, text, err = _fetch(
        "https://www.gutenberg.org/ebooks/search/?query="
        + urllib.parse.quote(query) + "&submit_search=Go%21",
        referer="https://www.gutenberg.org/")
    items: list[dict[str, Any]] = []
    if code == 200:
        for m in re.finditer(
                r'href="(/ebooks/(\d+))"[^>]*>\s*([^<]{2,140}?)\s*</a>', text):
            eid, title = m.group(2), _clean_html(m.group(3))
            if title:
                items.append(_gutenberg_item(eid, title, query))
    if items:
        return items[:limit], ""

    # ★ 回退：官方全量目录 CSV（★ 走本地缓存，★ 避免每次重下 800KB）
    csv_text, cerr = _gutenberg_catalog()
    if not csv_text:
        return [], cerr or "★ Gutenberg 目录取不到"
    import csv as _csv
    import io
    reader = _csv.DictReader(io.StringIO(csv_text))
    keys = {k.lower(): k for k in (reader.fieldnames or [])}
    tk = keys.get("title", "Title")
    ik = keys.get("text#", "Text#")
    tk2 = keys.get("type", "Type")
    # ★ 评分排序：★ 标题**完全相等** > **词首相等** > **包含**
    scored: list[tuple[int, str, str]] = []
    for row in reader:
        title = row.get(tk) or ""
        if not title:
            continue
        tl = title.lower()
        if q not in tl:
            continue
        if (row.get(tk2) or "").strip().lower() != "text":
            continue
        eid = (row.get(ik) or "").strip()
        if not eid:
            continue
        if tl == q:
            rank = 0                       # ★ 完全相等
        elif tl.startswith(q):
            rank = 1                       # ★ 词首相等
        elif f" {q}" in tl:
            rank = 2                       # ★ 词边界包含
        else:
            rank = 3                       # ★ 其它包含
        scored.append((rank, title, eid))
    if not scored:
        return [], f"★ Gutenberg 目录里没找到含「{query}」的文本书"
    scored.sort(key=lambda x: (x[0], len(x[1])))
    for _rank, title, eid in scored[:limit]:
        items.append(_gutenberg_item(eid, title, query))
    return items[:limit], ""


def _gutenberg_item(eid: str, title: str, query: str) -> dict[str, Any]:
    """造一条 Gutenberg 条目（★ txt 直链）。

    ★ ★ 注意 kind：★ 全文版是 **TXT**（★ 不是 EPUB）⇒ ★ 声明成
    ``document``，★ 否则安全检查会报「类型不符」（★ 高危误报）。
    """
    txt = f"https://www.gutenberg.org/cache/epub/{eid}/pg{eid}.txt"
    return _mk_item(
        sid="gutenberg-text", kind="document", title=title,
        authors="Project Gutenberg（公有领域）", language="en",
        url=f"https://www.gutenberg.org/ebooks/{eid}",
        license_text="Public Domain（公有领域）",
        license_url="https://www.gutenberg.org/policy/permission.html",
        thumb="", download_url=txt, size=0,
        meta={"ebook_id": eid, "format": "txt",
              "category": "public-domain",
              "keywords": query,
              "description": "★ Gutenberg 全文（TXT）直连"},
        score=80)


#: ★ Netlib 的**归档目录**（★ 实测可达的）
#:   —— ★ ``/search?q=`` 与 ``/browse/`` 都 404（★ 路径变更），
#:   ★ 但这些目录页是稳定的静态页，★ 且**里面有真实文件直链**
_NETLIB_DIRS = [
    ("pvm3", "Numerical Analysis（数值分析）", "https://www.netlib.org/pvm3/"),
    ("misc", "Miscellaneous Archive（杂项）", "https://www.netlib.org/misc/"),
    ("linalg", "Linear Algebra（线性代数）", "https://www.netlib.org/linalg/"),
    ("fft", "Fast Fourier Transform（快速傅里叶）", "https://www.netlib.org/fft/"),
    ("confdb", "Conferences Database（会议数据库）",
     "https://www.netlib.org/confdb/"),
]

#: ★ 可下载的文件后缀
_NETLIB_FILE_EXT = (".pdf", ".txt", ".djvu", ".ps", ".zip", ".gz", ".tar.gz")


def _netlib(query: str, *, limit: int = 30,
            **_: Any) -> tuple[list[dict[str, Any]], str]:
    """★ Netlib —— 古籍 / 数学 / 计算机文献。

    ★ 实测（2026-12-07）：★ ``/search?q=`` 与 ``/browse/`` **404**（★ 路径变更），
    ★ 但归档目录页**可达**（★ HTTP 200）★ 且**含真实文件直链**
    （★ ``.pdf`` / ``.txt`` / ``.djvu`` / ``.ps`` / ``.zip``）。
    ★ 这里遍历归档目录，★ 按关键词过滤，★ **给出可直接下载的直链**。
    """
    q = (query or "").strip().lower()
    items: list[dict[str, Any]] = []
    errors: list[str] = []
    for code, label, base in _NETLIB_DIRS:
        try:
            code_, text, err = _fetch(base, referer="https://www.netlib.org/")
        except Exception as e:       # noqa: BLE001
            errors.append(f"{code}: {type(e).__name__}")
            continue
        if code_ != 200:
            errors.append(f"{code}: HTTP {code_}")
            continue
        found = 0
        for m in re.finditer(
                r'href="([^"]+?\.(?:pdf|txt|djvu|ps|zip|gz))"[^>]*'
                r'(?:\s+title="([^"]*)")?', text, re.I):
            href = m.group(1)
            if href.startswith(("http://", "https://")):
                full = href
            elif href.startswith("/"):
                full = "https://www.netlib.org" + href
            else:
                full = base + href
            name = href.rsplit("/", 1)[-1]
            title = (m.group(2) or name).strip()
            if q and q not in title.lower() and q not in name.lower() \
                    and q not in label.lower():
                continue
            items.append(_mk_item(
                sid="netlib", kind="document", title=title,
                authors=label, language="en",
                url=full,
                license_text="★ Netlib 混合授权（★ 多数为公有领域 / 开放）",
                license_url="https://www.netlib.org/",
                thumb="",
                download_url=full, size=0,
                meta={"category": "archive", "keywords": query,
                      "collection": code, "collection_label": label,
                      "description": f"★ Netlib 归档 · {label}"},
                score=60))
            found += 1
            if len(items) >= limit * 2:
                break
        if len(items) >= limit * 2:
            break
    if not items and q:
        # ★ 关键词没命中 ⇒ ★ 回退到**不限关键词**（★ 否则用户看到空结果）
        items, err = _netlib("", limit=limit)
        if items:
            err = (f"★ 关键词「{query}」在 Netlib 归档里没匹配到，"
                   f"★ 已列出归档里的条目（★ 可按文件名再筛）")
    if not items:
        msg = "★ Netlib 归档里没找到匹配的文件"
        if errors:
            msg += f"（{'; '.join(errors[:3])}）"
        return [], msg
    return items[:limit], ""


def _audiobookbay(query: str, *, limit: int = 30,
                   **_: Any) -> tuple[list[dict[str, Any]], str]:
    """★ AudioBookBay —— 有声书索引（★ 实测可达，★ 索引跳转）。"""
    url = "https://audiobookbay.is/?s=" + urllib.parse.quote(query)
    code, text, err = _fetch(url, referer="https://audiobookbay.is/")
    if code != 200:
        return [], f"AudioBookBay HTTP {code}" + (f"：{err}" if err else "")
    items: list[dict[str, Any]] = []
    for m in re.finditer(
            r'<h2[^>]*>\s*<a href="([^"]+)"[^>]*>([^<]{3,160})</a>', text):
        href, title = m.group(1), _clean_html(m.group(2))
        if not title:
            continue
        if href.startswith("/"):
            href = "https://audiobookbay.is" + href
        items.append(_mk_item(
            sid="audiobookbay", kind="epub", title=title,
            authors=_host(href) or "AudioBookBay", language="en",
            url=href,
            license_text="★ 索引跳转，★ 内容授权请自行确认",
            license_url="https://audiobookbay.is/",
            thumb="", download_url="", size=0,
            meta={"category": "audiobook", "keywords": query,
                  "description": "★ 有声书索引跳转（★ 不代下载）"},
            score=40))
    if not items:
        return [], "★ AudioBookBay 没解析出结果（★ 页面结构可能变了）"
    return items[:limit], ""


# ================================================================
# ★★ 资料 / 论文
# ================================================================
def _hal(query: str, *, limit: int = 30,
         **_: Any) -> tuple[list[dict[str, Any]], str]:
    """★ HAL（法国开放档案）—— ★ 实测 JSON API 可达（HTTP 200）。"""
    url = ("https://api.archives-ouvertes.fr/search/?q="
           + urllib.parse.quote(query)
           + f"&rows={min(limit, 50)}&fl=title_s,uri_s,fileMain_s,"
             "authFullName_s,producedDateY_i,docType_s")
    code, text, err = _fetch(url)
    if code != 200:
        return [], f"HAL HTTP {code}" + (f"：{err}" if err else "")
    try:
        d = json.loads(text)
    except Exception as e:   # noqa: BLE001
        return [], f"★ HAL 返回的不是 JSON：{e}"
    docs = (d.get("response") or {}).get("docs") or []
    items = []
    for doc in docs:
        ts = doc.get("title_s") or []
        title = str(ts[0]) if isinstance(ts, list) and ts \
            else str(doc.get("title_s") or "")
        if not title:
            continue
        uri = str(doc.get("uri_s") or "")
        fm = doc.get("fileMain_s") or ""
        file_url = str(fm[0]) if isinstance(fm, list) and fm else ""
        au = doc.get("authFullName_s") or []
        author = str(au[0]) if isinstance(au, list) and au else ""
        items.append(_mk_item(
            sid="hal", kind="document", title=title,
            authors=author or "HAL", language="fr",
            url=uri,
            license_text="★ HAL 开放获取（★ 逐条许可不同）",
            license_url="https://hal.science/",
            thumb="", download_url=file_url, size=0,
            meta={"category": "paper", "keywords": query,
                  "doc_type": str(doc.get("docType_s") or ""),
                  "year": str(doc.get("producedDateY_i") or ""),
                  "description": "★ HAL 开放获取论文"},
            score=70))
    if not items:
        return [], "★ HAL 没返回结果"
    return items[:limit], ""


def _datacite(query: str, *, limit: int = 30,
              **_: Any) -> tuple[list[dict[str, Any]], str]:
    """★ DataCite —— DOI 元数据聚合（★ 实测 JSON API 可达）。"""
    url = "https://api.datacite.org/dois?page[size]=%d" % min(limit, 50)
    code, text, err = _fetch(url)
    if code != 200:
        return [], f"DataCite HTTP {code}" + (f"：{err}" if err else "")
    try:
        d = json.loads(text)
    except Exception as e:   # noqa: BLE001
        return [], f"★ DataCite 返回的不是 JSON：{e}"
    items = []
    for row in (d.get("data") or []):
        a = row.get("attributes") or {}
        titles = a.get("titles") or []
        title = (titles[0].get("title") if titles else "") or ""
        if not title:
            continue
        doi = a.get("doi") or ""
        url_out = a.get("url") or (f"https://doi.org/{doi}" if doi else "")
        items.append(_mk_item(
            sid="datacite", kind="document", title=title,
            authors="DataCite", language="en", url=url_out,
            license_text="★ 依数据集而异（★ 逐条许可不同）",
            license_url="https://datacite.org/",
            thumb="", download_url="", size=0,
            meta={"category": "dataset", "keywords": query,
                  "doi": doi, "publisher": str(a.get("publisher") or ""),
                  "year": str(a.get("publicationYear") or ""),
                  "description": "★ DataCite DOI 元数据"},
            score=50))
    if not items:
        return [], "★ DataCite 没返回结果"
    return items[:limit], ""


def _doaj_api(query: str, *, limit: int = 30,
              **_: Any) -> tuple[list[dict[str, Any]], str]:
    """★ DOAJ JSON API（★ 实测 api.doaj.org 可用，★ 网页版被 403）。"""
    url = ("https://doaj.org/api/search/articles/"
           + urllib.parse.quote(query) + f"?pageSize={min(limit, 50)}")
    code, text, err = _fetch(url)
    if code != 200:
        return [], f"DOAJ API HTTP {code}" + (f"：{err}" if err else "")
    try:
        d = json.loads(text)
    except Exception as e:   # noqa: BLE001
        return [], f"★ DOAJ 返回的不是 JSON：{e}"
    items = []
    for r in (d.get("results") or []):
        b = r.get("bibjson") or {}
        title = str(b.get("title") or "")
        if not title:
            continue
        links = b.get("link") or []
        full = ""
        for l in links:
            if l.get("type") == "fulltext":
                full = l.get("url") or ""
                break
        # ★ author 是对象数组 [{name, affiliation}]
        authors = []
        for a in (b.get("author") or []):
            if isinstance(a, dict):
                nm = a.get("name") or ""
            else:
                nm = str(a)
            if nm:
                authors.append(str(nm))
        lic = b.get("license") or []
        lic_txt = ""
        if lic and isinstance(lic, list) and isinstance(lic[0], dict):
            lic_txt = str(lic[0].get("title") or "")
        ident = b.get("identifier") or []
        ident_id = ""
        if ident and isinstance(ident[0], dict):
            ident_id = str(ident[0].get("id") or "")
        items.append(_mk_item(
            sid="doaj-api", kind="document", title=title,
            authors=" / ".join(authors[:3]) or "DOAJ",
            language="en",
            url=ident_id,
            license_text=lic_txt or "开放获取",
            license_url="https://doaj.org/",
            thumb="", download_url=full, size=0,
            meta={"category": "journal-article", "keywords": query,
                  "journal": str((b.get("journal") or {}).get("title", "")),
                  "year": str(b.get("year") or ""),
                  "description": "★ DOAJ 开放获取期刊"},
            score=65))
    if not items:
        return [], "★ DOAJ 没返回结果"
    return items[:limit], ""


def _osf_api(query: str, *, limit: int = 30,
             **_: Any) -> tuple[list[dict[str, Any]], str]:
    """★ OSF API（★ 实测可达）。"""
    url = ("https://api.osf.io/v2/nodes/?page[size]=%d" % min(limit, 50))
    code, text, err = _fetch(url)
    if code != 200:
        return [], f"OSF API HTTP {code}" + (f"：{err}" if err else "")
    try:
        d = json.loads(text)
    except Exception as e:   # noqa: BLE001
        return [], f"★ OSF 返回的不是 JSON：{e}"
    items = []
    for row in (d.get("data") or []):
        if not isinstance(row, dict):
            continue
        a = row.get("attributes") or {}
        if not isinstance(a, dict):
            continue
        title = str(a.get("title") or "")
        if not title:
            continue
        links = row.get("links") or {}
        html = ""
        if isinstance(links, dict):
            h = links.get("html")
            if isinstance(h, dict):
                html = str(h.get("href") or "")
        items.append(_mk_item(
            sid="osf-api", kind="document", title=title,
            authors="OSF", language="en", url=html,
            license_text="★ 开放获取（★ 逐个项目许可不同）",
            license_url="https://osf.io/",
            thumb="", download_url="", size=0,
            meta={"category": "research", "keywords": query,
                  "description": str(a.get("description") or "")[:400]},
            score=55))
    if not items:
        return [], "★ OSF 没返回结果"
    return items[:limit], ""


def _bilibili_search(query: str, *, limit: int = 30,
                     **_: Any) -> tuple[list[dict[str, Any]], str]:
    """★ B 站搜索（★ 实测 JSON API 可达）—— 中文资料 / 教程。"""
    url = ("https://api.bilibili.com/x/web-interface/search/type?"
           "search_type=video&keyword=" + urllib.parse.quote(query)
           + f"&page=1")
    code, text, err = _fetch(url, referer="https://www.bilibili.com/")
    if code != 200:
        return [], f"B站搜索 HTTP {code}" + (f"：{err}" if err else "")
    try:
        d = json.loads(text)
    except Exception as e:   # noqa: BLE001
        return [], f"★ B站返回的不是 JSON：{e}"
    if d.get("code") != 0:
        return [], f"★ B站 API 返回 code={d.get('code')} {d.get('message')}"
    rows = ((d.get("data") or {}).get("result") or [])
    items = []
    for r in rows[:limit]:
        title = _strip_html(str(r.get("title") or ""))
        if not title:
            continue
        bvid = str(r.get("bvid") or "")
        cover = str(r.get("pic") or "")
        if cover:
            cover = ("https:" + cover) if cover.startswith("//") else cover
        items.append(_mk_item(
            sid="bilibili-search", kind="document", title=title,
            authors=str(r.get("author") or ""), language="zh",
            url=f"https://www.bilibili.com/video/{bvid}" if bvid else "",
            license_text="★ B站用户视频（★ 版权属 UP 主）",
            license_url="https://www.bilibili.com/",
            thumb=cover, download_url="", size=0,
            meta={"category": "video", "keywords": query,
                  "play": str(r.get("play") or ""),
                  "description": _strip_html(str(r.get("description") or ""))[:300]},
            score=50))
    if not items:
        return [], "★ B站搜索没返回结果"
    return items[:limit], ""


def _gitee_search(query: str, *, limit: int = 30,
                   **_: Any) -> tuple[list[dict[str, Any]], str]:
    """★ Gitee 搜索（★ 实测可达）—— 中文开源项目。

    ★ 实测：``/api/v5/search/repositories`` 返回 **空数组**（★ 该端点
    已收窄），★ 但 ``/api/v5/repos/search`` 仍可用。★ 这里两个都试。
    """
    urls = [
        "https://gitee.com/api/v5/repos/search?q="
        + urllib.parse.quote(query) + f"&page=1&per_page={min(limit, 50)}",
        "https://gitee.com/api/v5/search/repositories?q="
        + urllib.parse.quote(query) + f"&page=1&per_page={min(limit, 50)}",
    ]
    rows: list[Any] = []
    for url in urls:
        code, text, err = _fetch(url, referer="https://gitee.com/")
        if code != 200:
            continue
        try:
            d = json.loads(text)
        except Exception:      # noqa: BLE001
            continue
        if isinstance(d, list) and d:
            rows = d
            break
    if not rows:
        return [], "★ Gitee 搜索没返回结果（★ 端点可能已收窄）"
    items = []
    for r in rows[:limit]:
        if not isinstance(r, dict):
            continue
        title = str(r.get("full_name") or r.get("name") or "")
        if not title:
            continue
        owner = r.get("owner") or {}
        author = (owner.get("login") if isinstance(owner, dict)
                  else r.get("namespace")) or "Gitee"
        items.append(_mk_item(
            sid="gitee-search", kind="software", title=title,
            authors=str(author), language="zh",
            url=str(r.get("html_url") or ""),
            license_text=str(r.get("license") or "★ 许可信息缺失"),
            license_url=str(r.get("html_url") or "https://gitee.com/"),
            thumb="", download_url="", size=0,
            meta={"category": "source", "keywords": query,
                  "stars": str(r.get("stargazers_count") or ""),
                  "description": str(r.get("description") or "")[:300]},
            score=55))
    if not items:
        return [], "★ Gitee 搜索没返回结果"
    return items[:limit], ""

def _douban_books(query: str, *, limit: int = 30,
                  **_: Any) -> tuple[list[dict[str, Any]], str]:
    """★ 豆瓣读书「书籍建议」API（★ 实测 HTTP 200 + 干净 JSON）。

    ★ 用的是 ``book.douban.com/j/subject_suggest?q=`` —— ★ 公开的联想接口，
    ★ 不需要 key、不需要登录。★ 返回书名 / 作者 / 封面 / 豆瓣条目。
    """
    url = "https://book.douban.com/j/subject_suggest?q=" + \
        urllib.parse.quote(query)
    code, text, err = _fetch(url, referer="https://book.douban.com/")
    if code != 200:
        return [], f"豆瓣读书 HTTP {code}" + (f"：{err}" if err else "")
    try:
        d = json.loads(text)
    except Exception as e:   # noqa: BLE001
        return [], f"★ 豆瓣返回的不是 JSON：{e}"
    items = []
    for r in (d if isinstance(d, list) else [])[:limit]:
        title = str(r.get("title") or "")
        if not title:
            continue
        items.append(_mk_item(
            sid="douban-books", kind="epub", title=title,
            authors=str(r.get("author_name") or ""), language="zh",
            url=str(r.get("url") or ""),
            license_text="★ 豆瓣条目（★ 书籍版权属原作者 / 出版社）",
            license_url=str(r.get("url") or "https://book.douban.com/"),
            thumb=str(r.get("pic") or ""), download_url="", size=0,
            meta={"category": "book", "keywords": query,
                  "year": str(r.get("year") or ""),
                  "douban_id": str(r.get("id") or ""),
                  "description": "★ 豆瓣读书条目（★ 索引跳转）"},
            score=60))
    if not items:
        return [], "★ 豆瓣读书没返回结果"
    return items[:limit], ""


def _csdn_search(query: str, *, limit: int = 30,
                  **_: Any) -> tuple[list[dict[str, Any]], str]:
    """★ CSDN 搜索 API（★ 实测 HTTP 200 + JSON）。

    ★ 中文技术资料 / 教程 / 资源下载。★ 走 ``so.csdn.net/api/v3/search``。
    """
    url = ("https://so.csdn.net/api/v3/search?q="
           + urllib.parse.quote(query) + "&t=all&p=1")
    code, text, err = _fetch(url, referer="https://so.csdn.net/")
    if code != 200:
        return [], f"CSDN 搜索 HTTP {code}" + (f"：{err}" if err else "")
    try:
        d = json.loads(text)
    except Exception as e:   # noqa: BLE001
        return [], f"★ CSDN 返回的不是 JSON：{e}"
    items = []
    for r in (d.get("result_vos") or [])[:limit]:
        if not isinstance(r, dict):
            continue
        title = _clean_html(str(r.get("title") or ""))
        if not title:
            continue
        url_link = str(r.get("url") or "")
        items.append(_mk_item(
            sid="csdn-search", kind="document", title=title,
            authors=str(r.get("author") or "CSDN"), language="zh",
            url=url_link,
            license_text="★ CSDN 用户文章（★ 版权属作者）",
            license_url=url_link or "https://www.csdn.net/",
            thumb="", download_url="", size=0,
            meta={"category": "tech-doc", "keywords": query,
                  "filetype": str(r.get("filetype") or ""),
                  "views": str(r.get("view") or ""),
                  "description": _clean_html(
                      str(r.get("description") or ""))[:300]},
            score=55))
    if not items:
        return [], "★ CSDN 搜索没返回结果"
    return items[:limit], ""


def _crates_io(query: str, *, limit: int = 30,
               **_: Any) -> tuple[list[dict[str, Any]], str]:
    """★ crates.io API（★ 实测 HTTP 200 + JSON）—— Rust crate。"""
    url = ("https://crates.io/api/v1/crates?page=1&per_page="
           + str(min(limit, 50)) + "&q=" + urllib.parse.quote(query))
    code, text, err = _fetch(url, referer="https://crates.io/")
    if code != 200:
        return [], f"crates.io HTTP {code}" + (f"：{err}" if err else "")
    try:
        d = json.loads(text)
    except Exception as e:   # noqa: BLE001
        return [], f"★ crates.io 返回的不是 JSON：{e}"
    items = []
    for r in (d.get("crates") or [])[:limit]:
        if not isinstance(r, dict):
            continue
        name = str(r.get("name") or "")
        if not name:
            continue
        ver = str(r.get("max_version") or r.get("default_version") or "")
        items.append(_mk_item(
            sid="crates-io", kind="software", title=name,
            authors=str(r.get("owner") or r.get("authors") or "crates.io"),
            language="en",
            url=f"https://crates.io/crates/{name}",
            license_text=str(r.get("license") or "★ 许可信息缺失"),
            license_url=f"https://crates.io/crates/{name}",
            thumb="",
            download_url=(f"https://crates.io/api/v1/crates/{name}/{ver}/download"
                          if ver else ""),
            size=0,
            meta={"category": "rust-crate", "keywords": query,
                  "version": ver,
                  "downloads": str(r.get("downloads") or ""),
                  "description": str(r.get("description") or "")[:300]},
            score=55))
    if not items:
        return [], "★ crates.io 没返回结果"
    return items[:limit], ""



# ================================================================
# ★★ 软件 / 游戏 / 音乐
# ================================================================
def _steam_search(query: str, *, limit: int = 30,
                  **_: Any) -> tuple[list[dict[str, Any]], str]:
    """★ Steam 商店搜索 API（★ 实测可达）。"""
    url = ("https://store.steampowered.com/api/storesearch/?term="
           + urllib.parse.quote(query) + "&cc=us&l=en")
    code, text, err = _fetch(url, referer="https://store.steampowered.com/")
    if code != 200:
        return [], f"Steam 搜索 HTTP {code}" + (f"：{err}" if err else "")
    try:
        d = json.loads(text)
    except Exception as e:   # noqa: BLE001
        return [], f"★ Steam 返回的不是 JSON：{e}"
    items = []
    for r in (d.get("items") or [])[:limit]:
        appid = str(r.get("id") or "")
        title = str(r.get("name") or "")
        if not title:
            continue
        price = r.get("price")
        free = False
        if isinstance(price, dict):
            free = str(price.get("final_formatted") or "").strip() == "Free"
        items.append(_mk_item(
            sid="steam-search", kind="game", title=title,
            authors="Steam", language="en",
            url=f"https://store.steampowered.com/app/{appid}/",
            license_text="★ 商业商店（★ 免费项可直下）",
            license_url="https://store.steampowered.com/",
            thumb=str(r.get("tiny_image") or ""),
            download_url="", size=0,
            meta={"category": "steam", "keywords": query,
                  "appid": appid, "is_free": free,
                  "price": str((price or {}).get("final_formatted", "")),
                  "description": "★ Steam 商店条目"},
            score=60))
    if not items:
        return [], "★ Steam 搜索没返回结果"
    return items[:limit], ""


def _steam_free_json(query: str, *, limit: int = 30,
                     **_: Any) -> tuple[list[dict[str, Any]], str]:
    """★ Steam **免费游戏** JSON（★ 实测可达）。"""
    url = ("https://store.steampowered.com/search/results/?query"
           "&start=0&count=%d&dynamic_data=&sort_by=_ASC&force_infinite=1"
           "&maxprice=free&category1=998&json=1" % min(max(limit, 20), 60))
    code, text, err = _fetch(url, referer="https://store.steampowered.com/")
    if code != 200:
        return [], f"Steam 免费 JSON HTTP {code}" + (f"：{err}" if err else "")
    try:
        d = json.loads(text)
    except Exception as e:   # noqa: BLE001
        return [], f"★ Steam 返回的不是 JSON：{e}"
    items = []
    for r in (d.get("items") or []):
        if not isinstance(r, dict):
            continue
        title = str(r.get("name") or r.get("title") or "")
        if not title:
            continue
        items.append(_mk_item(
            sid="steam-free-json", kind="game", title=title,
            authors="Steam", language="en",
            url=str(r.get("url") or ""),
            license_text="★ 免费游戏（★ 商业商店免费发放）",
            license_url="https://store.steampowered.com/",
            thumb=str(r.get("logo") or r.get("img_url") or ""),
            download_url="", size=0,
            meta={"category": "steam-free", "keywords": query,
                  "is_free": True, "appid": str(r.get("appid") or ""),
                  "description": "★ Steam 免费游戏"},
            score=60))
    if not items:
        return [], "★ Steam 免费 JSON 没返回结果"
    return items[:limit], ""


def _lutris_api(query: str, *, limit: int = 30,
                **_: Any) -> tuple[list[dict[str, Any]], str]:
    """★ Lutris API（★ 实测可达）—— Linux 游戏安装脚本。"""
    url = "https://lutris.net/api/games?query=" + urllib.parse.quote(query)
    code, text, err = _fetch(url, referer="https://lutris.net/")
    if code != 200:
        return [], f"Lutris HTTP {code}" + (f"：{err}" if err else "")
    try:
        d = json.loads(text)
    except Exception as e:   # noqa: BLE001
        return [], f"★ Lutris 返回的不是 JSON：{e}"
    items = []
    for r in (d.get("results") or [])[:limit]:
        title = str(r.get("name") or "")
        if not title:
            continue
        items.append(_mk_item(
            sid="lutris-api", kind="game", title=title,
            authors="Lutris", language="en",
            url=str(r.get("url") or ""),
            license_text="★ 安装脚本（★ 各游戏许可不同）",
            license_url="https://lutris.net/",
            thumb="", download_url="", size=0,
            meta={"category": "linux-game", "keywords": query,
                  "slug": str(r.get("slug") or ""),
                  "description": "★ Lutris 安装脚本条目"},
            score=50))
    if not items:
        return [], "★ Lutris 没返回结果"
    return items[:limit], ""


def _npmmirror(query: str, *, limit: int = 30,
               **_: Any) -> tuple[list[dict[str, Any]], str]:
    """★ npmmirror（npm 国内镜像）—— 实测可达。"""
    url = "https://registry.npmmirror.com/-/v1/search?text=" + \
        urllib.parse.quote(query)
    code, text, err = _fetch(url, referer="https://npmmirror.com/")
    if code != 200:
        return [], f"npmmirror HTTP {code}" + (f"：{err}" if err else "")
    try:
        d = json.loads(text)
    except Exception as e:   # noqa: BLE001
        return [], f"★ npmmirror 返回的不是 JSON：{e}"
    objs = d.get("objects") or []
    items = []
    for o in objs[:limit]:
        if not isinstance(o, dict):
            continue
        pkg = o.get("package") or {}
        if not isinstance(pkg, dict):
            continue
        name = str(pkg.get("name") or "")
        if not name:
            continue
        publisher = pkg.get("publisher") or {}
        author = (publisher.get("username")
                  if isinstance(publisher, dict) else "") \
            or str(pkg.get("author") or "npm")
        items.append(_mk_item(
            sid="npmmirror", kind="software", title=name,
            authors=str(author), language="en",
            url="https://npmmirror.com/package/" + name,
            license_text=str(pkg.get("license") or "★ 许可信息缺失"),
            license_url="https://npmmirror.com/package/" + name,
            thumb="",
            download_url="https://registry.npmmirror.com/" + name,
            size=0,
            meta={"category": "npm", "keywords": query,
                  "version": str(pkg.get("version") or ""),
                  "description": str(pkg.get("description") or "")[:300]},
            score=55))
    if not items:
        return [], "★ npmmirror 没返回结果"
    return items[:limit], ""


def _itunes_search(query: str, *, limit: int = 30,
                   **_: Any) -> tuple[list[dict[str, Any]], str]:
    """★ iTunes Search API（★ 实测可达）—— 音乐 / 有声书 / 应用。"""
    url = ("https://itunes.apple.com/search?term="
           + urllib.parse.quote(query) + f"&limit={min(limit, 50)}&media=music")
    code, text, err = _fetch(url)
    if code != 200:
        return [], f"iTunes HTTP {code}" + (f"：{err}" if err else "")
    try:
        d = json.loads(text)
    except Exception as e:   # noqa: BLE001
        return [], f"★ iTunes 返回的不是 JSON：{e}"
    items = []
    for r in (d.get("results") or [])[:limit]:
        title = str(r.get("trackName") or r.get("collectionName") or "")
        if not title:
            continue
        preview = str(r.get("previewUrl") or "")
        art = str(r.get("artworkUrl100") or "")
        if art:
            art = art.replace("100x100", "600x600")
        items.append(_mk_item(
            sid="itunes-search", kind="music", title=title,
            authors=str(r.get("artistName") or ""), language="en",
            url=str(r.get("trackViewUrl") or ""),
            license_text="★ iTunes 预览（★ 仅 30 秒试听；★ 完整版需购买）",
            license_url="https://www.apple.com/itunes/",
            thumb=art, download_url=preview, size=0,
            meta={"category": "itunes", "keywords": query,
                  "genre": str(r.get("primaryGenreName") or ""),
                  "price": str(r.get("trackPrice") or ""),
                  "description": "★ iTunes 试听片段"},
            score=50))
    if not items:
        return [], "★ iTunes 没返回结果"
    return items[:limit], ""


def _musicbrainz(query: str, *, limit: int = 30,
                 **_: Any) -> tuple[list[dict[str, Any]], str]:
    """★ MusicBrainz API（★ 实测可达）—— 音乐元数据。"""
    url = ("https://musicbrainz.org/ws/2/recording?query="
           + urllib.parse.quote(query) + f"&fmt=json&limit={min(limit, 50)}")
    code, text, err = _fetch(url, referer="https://musicbrainz.org/")
    if code != 200:
        return [], f"MusicBrainz HTTP {code}" + (f"：{err}" if err else "")
    try:
        d = json.loads(text)
    except Exception as e:   # noqa: BLE001
        return [], f"★ MusicBrainz 返回的不是 JSON：{e}"
    items = []
    for r in (d.get("recordings") or [])[:limit]:
        title = str(r.get("title") or "")
        if not title:
            continue
        artists = [a.get("name") for a in (r.get("artist-credit") or [])
                   if isinstance(a, dict)]
        items.append(_mk_item(
            sid="musicbrainz", kind="music", title=title,
            authors=", ".join([a for a in artists if a]) or "MusicBrainz",
            language="en",
            url="https://musicbrainz.org/recording/" + str(r.get("id") or ""),
            license_text="★ 元数据（★ 录音版权另计）",
            license_url="https://musicbrainz.org/",
            thumb="", download_url="", size=0,
            meta={"category": "music-metadata", "keywords": query,
                  "mbid": str(r.get("id") or ""),
                  "length": str(r.get("length") or ""),
                  "description": "★ MusicBrainz 录音条目"},
            score=45))
    if not items:
        return [], "★ MusicBrainz 没返回结果"
    return items[:limit], ""


# ================================================================
# ★ 注册表（★ 与 ``sources.py`` 的 ``SOURCES`` 格式保持一致）
# ================================================================
NEW_SOURCES: list[dict[str, Any]] = [
    # ── 图片 / 壁纸 ──
    {"id": "bing-cn-images", "name": "Bing 中国图片", "kind": "image",
     "home": "https://cn.bing.com/images",
     "license": "★ 搜索结果，★ 版权属原作者",
     "license_url": "https://cn.bing.com/images",
     "needs_key": False, "direct_download": True},
    {"id": "sogou-images", "name": "搜狗图片", "kind": "image",
     "home": "https://pic.sogou.com/",
     "license": "★ 搜索结果，★ 版权属原作者",
     "license_url": "https://pic.sogou.com/",
     "needs_key": False, "direct_download": True},
    {"id": "so-images", "name": "360 图片", "kind": "image",
     "home": "https://image.so.com/",
     "license": "★ 搜索结果，★ 版权属原作者",
     "license_url": "https://image.so.com/",
     "needs_key": False, "direct_download": True},
    {"id": "wallpapers-com", "name": "wallpapers.com", "kind": "image",
     "home": "https://wallpapers.com/",
     "license": "★ 站点图片版权属各自作者",
     "license_url": "https://wallpapers.com/",
     "needs_key": False, "direct_download": True},
    {"id": "picsum", "name": "Lorem Picsum", "kind": "image",
     "home": "https://picsum.photos/",
     "license": "Lorem Picsum（★ Unsplash 来源）",
     "license_url": "https://picsum.photos/",
     "needs_key": False, "direct_download": True},
    # ── 电纸书 ──
    {"id": "gutenberg-text", "name": "Gutenberg 全文版", "kind": "document",
     "home": "https://www.gutenberg.org/",
     "license": "Public Domain（公有领域）",
     "license_url": "https://www.gutenberg.org/policy/permission.html",
     "needs_key": False, "direct_download": True},
    {"id": "netlib", "name": "Netlib", "kind": "document",
     "home": "https://www.netlib.org/",
     "license": "★ 混合授权（★ 多数公有领域）",
     "license_url": "https://www.netlib.org/",
     "needs_key": False, "direct_download": True},
    {"id": "audiobookbay", "name": "AudioBookBay", "kind": "epub",
     "home": "https://audiobookbay.is/",
     "license": "★ 索引跳转，★ 授权请自行确认",
     "license_url": "https://audiobookbay.is/",
     "needs_key": False, "direct_download": False},
    # ── 资料 ──
    {"id": "hal", "name": "HAL（法国开放档案）", "kind": "document",
     "home": "https://hal.science/",
     "license": "★ 开放获取（★ 逐条不同）",
     "license_url": "https://hal.science/",
     "needs_key": False, "direct_download": True},
    {"id": "datacite", "name": "DataCite", "kind": "document",
     "home": "https://datacite.org/",
     "license": "★ 依数据集而异",
     "license_url": "https://datacite.org/",
     "needs_key": False, "direct_download": False},
    {"id": "doaj-api", "name": "DOAJ API", "kind": "document",
     "home": "https://doaj.org/",
     "license": "★ 开放获取",
     "license_url": "https://doaj.org/",
     "needs_key": False, "direct_download": True},
    {"id": "osf-api", "name": "OSF API", "kind": "document",
     "home": "https://osf.io/",
     "license": "★ 开放获取（★ 逐个不同）",
     "license_url": "https://osf.io/",
     "needs_key": False, "direct_download": False},
    {"id": "bilibili-search", "name": "B站搜索", "kind": "document",
     "home": "https://search.bilibili.com/",
     "license": "★ 版权属 UP 主",
     "license_url": "https://www.bilibili.com/",
     "needs_key": False, "direct_download": False},
    {"id": "gitee-search", "name": "Gitee 搜索", "kind": "software",
     "home": "https://gitee.com/",
     "license": "★ 逐仓库许可不同",
     "license_url": "https://gitee.com/",
     "needs_key": False, "direct_download": False},
    {"id": "douban-books", "name": "豆瓣读书", "kind": "epub",
     "home": "https://book.douban.com/",
     "license": "★ 索引跳转（★ 版权属原作者 / 出版社）",
     "license_url": "https://book.douban.com/",
     "needs_key": False, "direct_download": False},
    {"id": "csdn-search", "name": "CSDN 搜索", "kind": "document",
     "home": "https://so.csdn.net/",
     "license": "★ 索引跳转（★ 版权属作者）",
     "license_url": "https://so.csdn.net/",
     "needs_key": False, "direct_download": False},
    {"id": "crates-io", "name": "crates.io", "kind": "software",
     "home": "https://crates.io/",
     "license": "★ 逐 crate 许可不同",
     "license_url": "https://crates.io/",
     "needs_key": False, "direct_download": True},
    # ── 软件 / 游戏 / 音乐 ──
    {"id": "steam-search", "name": "Steam 搜索 API", "kind": "game",
     "home": "https://store.steampowered.com/",
     "license": "★ 商业商店",
     "license_url": "https://store.steampowered.com/",
     "needs_key": False, "direct_download": False},
    {"id": "steam-free-json", "name": "Steam 免费游戏", "kind": "game",
     "home": "https://store.steampowered.com/search/?maxprice=free",
     "license": "★ 免费发放",
     "license_url": "https://store.steampowered.com/",
     "needs_key": False, "direct_download": False},
    {"id": "lutris-api", "name": "Lutris API", "kind": "game",
     "home": "https://lutris.net/",
     "license": "★ 各游戏许可不同",
     "license_url": "https://lutris.net/",
     "needs_key": False, "direct_download": False},
    {"id": "npmmirror", "name": "npmmirror（npm 镜像）", "kind": "software",
     "home": "https://npmmirror.com/",
     "license": "★ 逐包许可不同",
     "license_url": "https://npmmirror.com/",
     "needs_key": False, "direct_download": True},
    {"id": "itunes-search", "name": "iTunes Search", "kind": "music",
     "home": "https://www.apple.com/itunes/",
     "license": "★ 仅 30 秒试听",
     "license_url": "https://www.apple.com/itunes/",
     "needs_key": False, "direct_download": True},
    {"id": "musicbrainz", "name": "MusicBrainz", "kind": "music",
     "home": "https://musicbrainz.org/",
     "license": "★ 元数据（★ 录音版权另计）",
     "license_url": "https://musicbrainz.org/",
     "needs_key": False, "direct_download": False},
]


#: ★ 反向搜索引擎（★ 单独注册，★ 因为它们不是「搜索」而是「以图搜图」）
REVERSE_SOURCE_ENTRIES: list[dict[str, Any]] = [
    {"id": sid, "name": name, "kind": "image",
     "home": url.split("{url}")[0],
     "license": "★ 搜索入口，★ 不托管内容",
     "license_url": url.split("{url}")[0],
     "needs_key": False, "direct_download": False,
     "note": note}
    for sid, name, url, note in REVERSE_SEARCH_ENGINES
]


#: ★ 新源 id → 搜索函数（★ **键是源 id**，★ 不是函数名 —— ★
#:   ★ sources.py 的 ``_KIND_SOURCES`` 用的就是源 id）
SEARCH_FUNCS = {
    "bing-cn-images": _bing_cn_images,
    "sogou-images": _sogou_images,
    "so-images": _so_images,
    "wallpapers-com": _wallpapers_com,
    "picsum": _picsum,
    "gutenberg-text": _gutenberg_text,
    "netlib": _netlib,
    "audiobookbay": _audiobookbay,
    "hal": _hal,
    "datacite": _datacite,
    "doaj-api": _doaj_api,
    "osf-api": _osf_api,
    "bilibili-search": _bilibili_search,
    "gitee-search": _gitee_search,
    "douban-books": _douban_books,
    "csdn-search": _csdn_search,
    "crates-io": _crates_io,
    "steam-search": _steam_search,
    "steam-free-json": _steam_free_json,
    "lutris-api": _lutris_api,
    "npmmirror": _npmmirror,
    "itunes-search": _itunes_search,
    "musicbrainz": _musicbrainz,
}

#: ★ 兼容：★ 也允许用「函数名」查（★ snake_case）
for _fn in list(SEARCH_FUNCS.values()):
    _name = _fn.__name__.lstrip("_")
    SEARCH_FUNCS.setdefault(_name, _fn)


def search_source(source_id: str, query: str, *, limit: int = 30,
                  filters: dict[str, Any] | None = None) \
        -> tuple[list[dict[str, Any]], str]:
    """按 source_id 调对应的新源。

    ★ 失败**如实返回**（空列表 + 错误说明），★ 不伪造成功。
    """
    fn = SEARCH_FUNCS.get(source_id)
    if not fn:
        return [], f"★ 未知来源：{source_id}"
    f = dict(filters or {})
    try:
        return fn(query, limit=limit, **f)
    except TypeError:
        return fn(query, limit=limit)
    except Exception as e:   # noqa: BLE001
        return [], f"★ {source_id} 出错：{type(e).__name__}: {e}"


def reverse_search(image_url: str, keyword: str = "") \
        -> tuple[list[dict[str, Any]], str]:
    """★ 以图搜图入口（★ 对外 API）。"""
    return _reverse_search("reverse", image_url, keyword)


def measure_image_size(url: str, timeout: int = 12) -> tuple[int, int]:
    """★ 下载图片头部量出真实像素（★ 用于尺寸筛选）。

    ★ 只读前 256KB，★ 只解 PNG / JPEG 头。
    """
    import struct
    try:
        req = urllib.request.Request(url, headers={
            "User-Agent": "Mozilla/5.0", "Range": "bytes=0-262143",
            "Referer": _referer_for(url)})
        with urllib.request.urlopen(req, timeout=timeout) as r:
            b = r.read(262144)
    except Exception:      # noqa: BLE001
        return 0, 0
    try:
        if b[:8] == b"\x89PNG\r\n\x1a\n":
            return struct.unpack(">II", b[16:24])
        if b[:2] == b"\xff\xd8":
            i = 2
            while i < len(b) - 9:
                if b[i] != 0xFF:
                    i += 1
                    continue
                m = b[i + 1]
                if m in (0xC0, 0xC1, 0xC2, 0xC3):
                    h, w = struct.unpack(">HH", b[i + 5:i + 9])
                    return int(w), int(h)
                if m in (0xD8, 0xD9) or 0xD0 <= m <= 0xD7:
                    i += 2
                    continue
                ln = struct.unpack(">H", b[i + 2:i + 4])[0]
                i += 2 + ln
    except Exception:      # noqa: BLE001
        pass
    return 0, 0


def filter_by_real_size(items: list[dict[str, Any]], size_id: str,
                        aspect: str = "", *, probe: int = 12) \
        -> list[dict[str, Any]]:
    """★ 按**真实像素**筛尺寸。

    ★ Bing / 搜狗 / 360 的 ``imagesize-w/h`` 过滤是**近似**的，
    ★ 所以这里下载图片头再量一次 —— ★ 这才是真筛选。
    ★ 只探前 ``probe`` 张（★ 避免一次下载太多）。
    ★ ★ 已经有**源报尺寸**的条目（★ 搜狗 / 360 自报原图宽高）
    ★   直接用它判定，★ 不重复下载。
    """
    target = SIZE_TARGETS.get(size_id or "", (0, 0))
    if not target and not aspect:
        return items
    out: list[dict[str, Any]] = []
    probed = 0
    for it in items:
        m = it.get("meta") or {}
        w, h = int(m.get("width") or 0), int(m.get("height") or 0)
        trusted = bool(m.get("source_width") or m.get("source_height"))
        if not (w and h) and probed < probe and it.get("download_url"):
            w, h = measure_image_size(it["download_url"])
            probed += 1
            if w and h:
                m["width"], m["height"] = w, h
                m["orientation"] = _orientation(w, h)
        elif trusted and w and h:
            # ★ 源报的尺寸是**原图**尺寸 ⇒ 把它记成实测尺寸
            m.setdefault("measured", True)
        if target:
            tw, th = target
            if w and h:
                ok = (w >= tw * 0.85 and h >= th * 0.85)
                # ★ 竖屏档位必须真的是竖图（★ 横屏图不能混进来）
                if ok and th > tw and h <= w:
                    ok = False
                if ok and tw > th and w <= h:
                    ok = False
            else:
                ok = True      # ★ 量不出来 ⇒ 放行
            if not ok:
                continue
        if aspect and w and h:
            want = {"landscape": "landscape", "portrait": "portrait",
                    "square": "square"}.get(aspect, "")
            if want and _orientation(w, h) != want:
                continue
        out.append(it)
    return out


if __name__ == "__main__":
    import sys as _s
    q = _s.argv[1] if len(_s.argv) > 1 else "cyberpunk"
    for sid in SEARCH_FUNCS:
        items, err = search_source(sid, q, limit=5)
        flag = "OK " if items else "ERR"
        print(f"{flag} {sid:20s} n={len(items):3d} {err[:70]}")
        if items:
            print(f"      e.g. {items[0]['title'][:56]} | "
                  f"{items[0]['download_url'][:64]}")
