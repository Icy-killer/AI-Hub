#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""验证「可达」候选源是否**真的返回可用数据**（★ 不是 200 错误页）。

对每个源：抓 JSON / HTML，解析出条目数、字段样例。
"""
from __future__ import annotations

import json
import re
import ssl
import sys
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

UA = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36")
CTX = ssl.create_default_context()
CTX.check_hostname = False
CTX.verify_mode = ssl.CERT_NONE


def get(url, referer=None, extra=None):
    headers = {"User-Agent": UA, "Accept": "*/*",
               "Accept-Language": "en-US,en;q=0.9,zh-CN;q=0.8"}
    if referer:
        headers["Referer"] = referer
    if extra:
        headers.update(extra)
    req = urllib.request.Request(url, headers=headers)
    with urllib.request.urlopen(req, timeout=20, context=CTX) as r:
        return r.status, r.read(400000)


CHECKS = [
    # id, 名称, url, referer, 解析方式
    ("safebooru", "safebooru JSON",
     "https://safebooru.org/index.php?page=dapi&s=post&q=cyberpunk&limit=20&json=1", None, "json"),
    ("safebooru-tags", "safebooru 标签",
     "https://safebooru.org/index.php?page=dapi&s=post&q=cyberpunk&limit=20", None, "jsonish"),
    ("yandex", "Yandex 图搜",
     "https://yandex.com/images/search?rpt=imageview&url=https://example.com/a.png", None, "html"),
    ("bing-visual", "Bing 图搜",
     "https://www.bing.com/images/search?q=imgurl:https://example.com/a.png", None, "html"),
    ("wallpapers-com", "wallpapers.com",
     "https://wallpapers.com/search?q=cyberpunk", None, "html"),
    ("wallpaperaccess", "WallpaperAccess",
     "https://wallpaperaccess.com/search?q=cyberpunk", None, "html"),
    ("fma-json", "Free Music Archive API",
     "https://freemusicarchive.org/search/?quicksearch=dune&page=1", None, "html"),
    ("ccmixter-json", "ccMixter JSON",
     "https://ccmixter.org/api/query?f=json&limit=5", None, "json"),
    ("jamendo-json", "Jamendo",
     "https://api.jamendo.com/v3.0/tracks/?client_id=2b58a9f8&limit=3&format=json", None, "json"),
    ("musicbrainz-json", "MusicBrainz",
     "https://musicbrainz.org/ws/2/recording?query=dune&fmt=json&limit=3", None, "json"),
    ("hal-json", "HAL",
     "https://api.archives-ouvertes.fr/search/?q=dune&rows=3&fl=title_s,uri_s,fileMain_s", None, "json"),
    ("datacite-json", "DataCite",
     "https://api.datacite.org/dois?page[size]=3", None, "json"),
    ("doaj-json", "DOAJ API",
     "https://doaj.org/api/search/articles/quantum?pageSize=3", None, "json"),
    ("osf-json", "OSF API",
     "https://api.osf.io/v2/nodes/?page[size]=3", None, "json"),
    ("itunes-json", "iTunes",
     "https://itunes.apple.com/search?term=dune&limit=3&media=music", None, "json"),
    ("choco-v2", "Chocolatey",
     "https://community.chocolatey.org/api/v2/Packages()?$top=3", None, "jsonish"),
    ("jsdelivr-json", "jsDelivr",
     "https://data.jsdelivr.com/v1/packages/npm/react", None, "json"),
    ("picsum-list-json", "Picsum list",
     "https://picsum.photos/v2/list?page=1&limit=5", None, "json"),
    ("arx-api", "arXiv",
     "https://export.arxiv.org/api/query?search_query=all:quantum&max_results=3", None, "html"),
    ("gutenberg-search", "Gutenberg 搜索页",
     "https://www.gutenberg.org/ebooks/search/?query=dune&submit_search=Go%21", None, "html"),
    ("se-search", "Standard Ebooks",
     "https://standardebooks.org/ebooks?query=dune", None, "html"),
    ("macgm-list", "mac-gm 列表",
     "https://www.mac-gm.com/macgames/", None, "html"),
    ("macgm-search", "mac-gm 搜索",
     "https://www.mac-gm.com/search.php?keyword=dune", None, "html"),
    ("fitgirl-list", "FitGirl",
     "https://fitgirl-repacks.site/", None, "html"),
    ("dodi-list", "DODI",
     "https://dodi-repacks.site/", None, "html"),
    ("netlib-list", "Netlib",
     "https://www.netlib.org/", None, "html"),
    ("audiobookbay", "AudioBookBay",
     "https://audiobookbay.is/?s=dune", None, "html"),
    ("nasa-api", "NASA API",
     "https://images-api.nasa.gov/search?q=cyberpunk&media_type=image", None, "json"),
    ("crossref-json", "Crossref",
     "https://api.crossref.org/works?query=dune&rows=3", None, "json"),
    ("pubmed-json", "PubMed",
     "https://eutils.ncbi.nlm.nih.gov/entrez/eutils/esearch.fcgi?db=pubmed&term=dune&retmax=3&retmode=json", None, "json"),
]


def summarize(text):
    """给一段文本一个粗略的内容摘要。"""
    t = text.strip()
    if not t:
        return "空"
    # 是不是错误页
    low = t.lower()
    for kw in ("cloudflare", "access denied", "are you a robot", "captcha",
               "请开启javascript", "unusual traffic", "forbidden"):
        if kw in low[:3000]:
            return f"疑似拦截页({kw})"
    return f"{len(t)}字符"


def main() -> int:
    for cid, cname, url, referer, mode in CHECKS:
        try:
            code, body = get(url, referer=referer)
            text = body.decode("utf-8", "replace")
            info = summarize(text)
            extra = ""
            if mode == "json":
                try:
                    d = json.loads(text)
                    if isinstance(d, list):
                        extra = f" list len={len(d)}"
                        if d and isinstance(d[0], dict):
                            extra += f" keys={list(d[0].keys())[:8]}"
                    elif isinstance(d, dict):
                        extra = f" dict keys={list(d.keys())[:8]}"
                        for k in ("results", "items", "data", "posts", "response"):
                            if isinstance(d.get(k), list):
                                extra += f" {k}.len={len(d[k])}"
                except Exception as e:   # noqa: BLE001
                    extra = f" JSON解析失败: {str(e)[:60]}"
            elif mode == "jsonish":
                extra = f" {info}"
            else:
                # HTML：数一下链接 / 标题
                links = re.findall(r'href="([^"]+)"', text)
                imgs = re.findall(r'<img[^>]+src="([^"]+)"', text)
                extra = f" links={len(links)} imgs={len(imgs)} {info}"
                if links:
                    extra += f" e.g. {links[1][:60] if len(links)>1 else links[0][:60]}"
            print(f"[{'OK ' if code==200 else code}] {cid:20s} {extra}")
        except urllib.error.HTTPError as e:
            print(f"[{e.code:3d}] {cid:20s} HTTPError")
        except Exception as e:   # noqa: BLE001
            print(f"[ERR] {cid:20s} {type(e).__name__}: {str(e)[:70]}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
