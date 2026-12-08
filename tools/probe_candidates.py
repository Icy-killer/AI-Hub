#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""下载中心 · ★ 第二轮：候选新源广泛实测（找「无需 key 且本机可达」的源）。

★ 目标：找出 ≥15 条**本机真实可达**的新源，其中 ≥5 条是图搜图 / 聚合。
★ 逐个试：状态码 · 耗时 · 是否 TLS/连接被重置。
"""
from __future__ import annotations

import json
import ssl
import sys
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

UA = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36")
CTX = ssl.create_default_context()
CTX.check_hostname = False
CTX.verify_mode = ssl.CERT_NONE

#: (id, 名称, URL, 额外头)
CANDIDATES = [
    # ── 图搜图 / 聚合 ─────────────────────────────────────
    ("saucenao", "SauceNAO", "https://saucenao.com/search.php?db=999&url=https://example.com/a.png", {}),
    ("ascii2d", "ASCII2D", "https://ascii2d.net/search/url/https://example.com/a.png",
     {"Referer": "https://ascii2d.net/", "Accept": "text/html"}),
    ("iqdb", "IQDB", "https://iqdb.org/?url=https://example.com/a.png", {}),
    ("tineye", "TinEye", "https://tineye.com/search?url=https://example.com/a.png", {}),
    ("googlelens", "Google Lens", "https://lens.google.com/uploadbyurl?url=https://example.com/a.png", {}),
    ("bingvisual", "Bing Visual Search", "https://www.bing.com/images/search?q=imgurl:https://example.com/a.png", {}),
    ("yandeximg", "Yandex 图片", "https://yandex.com/images/search?rpt=imageview&url=https://example.com/a.png", {}),
    ("pixiv", "Pixiv", "https://www.pixiv.net/ajax/search/illust?word=cyberpunk", {}),
    ("safebooru", "safebooru", "https://safebooru.org/index.php?page=dapi&s=post&q=cyberpunk&limit=1&json=1", {}),
    ("rule34", "Rule34", "https://rule34.xxx/api/v2/json", {}),
    ("gelbooru", "gelbooru", "https://gelbooru.com/index.php?page=dapi&s=post&q=cyberpunk&limit=1&json=1", {}),
    ("yande", "yande.re", "https://yande.re/post.json?tags=cyberpunk&limit=1", {}),
    ("lolibox", " Lolibox", "https://api.lolibox.cc/resource/list?type=resource", {}),
    ("wallhaven-api", "Wallhaven API", "https://wallhaven.cc/api/v1/search?q=cyberpunk", {}),
    ("openverse-api", "Openverse API", "https://api.openverse.org/v1/images/?q=cat&page_size=2", {}),
    ("wikimedia-api", "Wikimedia Commons API", "https://commons.wikimedia.org/w/api.php?action=query&list=search&srsearch=cat&format=json", {}),
    ("openlibrary-api", "Open Library API", "https://openlibrary.org/search.json?q=dune&limit=2", {}),
    ("archive-adv", "Internet Archive", "https://archive.org/advancedsearch.php?q=dune&fl%5B%5D=identifier&rows=2&output=json", {}),

    # ── 电纸书候选 ────────────────────────────────────────
    ("gutenberg-rss", "Gutenberg (RSS)", "https://www.gutenberg.org/ebooks/search/?query=dune&submit_search=Go%21", {}),
    ("standardebooks", "Standard Ebooks", "https://standardebooks.org/ebooks?query=dune", {}),
    ("libgen-json", "Libgen JSON", "https://libgen.is/json.php?req=dune&res=25", {}),
    ("libgen-lc", "Libgen.lc", "https://libgen.lc/json.php?req=dune&res=25", {}),
    ("libgen-rs", "libgen.rs", "https://libgen.rs/json.php?req=dune&res=25", {}),
    ("libgen-e", "libgen.rs/e", "https://libgen.rs/e/dune", {}),
    ("annas-lst", "Anna's Archive (lst)", "https://annas-archive.org/search?q=dune", {}),
    ("annas-dyn", "Anna's Archive (dyn)", "https://annas-archive.li/search?q=dune", {}),
    ("zlibery", "zlibery", "https://zlibery.com/search?q=dune", {}),
    ("zlibrary", "Z-Library", "https://z-lib.io/s/dune", {}),
    ("zlib-se", "Z-Library se", "https://z-library.sk/s/dune", {}),
    ("epdf.pub", "epdf.pub", "https://epdf.pub/search/dune", {}),
    ("vdoc.pub", "vdoc.pub", "https://vdoc.pub/search/dune", {}),
    ("idoc.pub", "idoc.pub", "https://idoc.pub/search/dune", {}),
    ("booksc", "Booksc", "https://booksc.eu/search?q=dune", {}),
    ("hathitrust", "HathiTrust", "https://catalog.hathitrust.org/Search/SearchExport?lookfor=dune&style=csv", {}),
    ("gutendex", "Gutendex", "https://gutendex.com/books?search=dune", {}),
    ("openlibrary-alt", "OpenLibrary alt", "https://openlibrary.org/search.json?q=dune", {}),
    ("librivox", "LibriVox", "https://librivox.org/api/feed/audiobooks/?title=dune&format=json&limit=2", {}),
    ("audiobookbay", "AudioBookBay", "https://audiobookbay.is/?s=dune", {}),
    ("annas", "Anna's Archive se", "https://annas-archive.se/search?q=dune", {}),

    # ── 壁纸 / 图片候选 ───────────────────────────────────
    ("wallpapers-com", "wallpapers.com", "https://wallpapers.com/search?q=cyberpunk", {}),
    ("wallpaperflare", "Wallpaper Flare", "https://wallpaperflare.com/search?q=cyberpunk", {}),
    ("wallpaper-cave", "Wallpaper Cave", "https://wallpapercave.com/search?q=cyberpunk", {}),
    ("best-wallpaper", "Best Wallpaper", "https://best-wallpaper.com/search?q=cyberpunk", {}),
    ("hdwallpapers", "HDWallpapers", "https://www.hdwallpapers.com/search?q=cyberpunk", {}),
    ("wallpaperaccess", "WallpaperAccess", "https://wallpaperaccess.com/search?q=cyberpunk", {}),
    ("uhdwallpapers", "UHD Wallpapers", "https://uhdwallpapers.com/search?q=cyberpunk", {}),
    ("imgix", "Imgix (proxy)", "https://imgix.net/", {}),
    ("reddit-wallpapers", "Reddit r/wallpapers", "https://www.reddit.com/r/wallpapers/search.json?q=cyberpunk&limit=5", {}),
    ("reddit-json", "Reddit JSON", "https://www.reddit.com/r/wallpapers/top.json?t=day&limit=5", {}),
    ("deviantart", "DeviantArt", "https://www.deviantart.com/", {}),
    ("artstation", "ArtStation", "https://www.artstation.com/", {}),
    ("unsplash-src", "Unsplash Source", "https://source.unsplash.com/1600x900/?cyberpunk", {}),
    ("loremflickr", "LoremFlickr", "https://loremflickr.com/1920/1080/cyberpunk", {}),
    ("picsum", "Picsum", "https://picsum.photos/1920/1080", {}),
    ("placehold", "placehold.co", "https://placehold.co/1920x1080.png", {}),
    ("picsum-list", "Picsum list", "https://picsum.photos/v2/list?page=2&limit=5", {}),
    ("wallhaven-cc-api", "wallhaven.cc api", "https://wallhaven.cc/api/v1/search?categories=010&purity=100", {}),

    # ── 其他资源 ─────────────────────────────────────────
    ("f-droid-index", "F-Droid", "https://f-droid.org/en/packages/?q=termux", {}),
    ("f-droid-repo", "F-Droid repo", "https://f-droid.org/repo/index-v1.jar", {}),
    ("apkmirror", "APKMirror", "https://www.apkmirror.com/apk/", {}),
    ("apkpure", "APKPure", "https://d.apkpure.com/b/APK/com.termux/", {}),
    ("itch", "itch.io", "https://itch.io/games", {}),
    ("itch-api", "itch.io API", "https://itch.io/api/1/x/wharf/latest?target=mac&channel_name=stable", {}),
    ("nexus", "Nexus Mods", "https://www.nexusmods.com/", {}),
    ("nexus-api", "Nexus API", "https://api.nexusmods.com/v1/games", {}),
    ("moddb", "ModDB", "https://www.moddb.com/", {}),
    ("sourceforge", "SourceForge", "https://sourceforge.net/", {}),
    ("bandcamp", "Bandcamp", "https://bandcamp.com/", {}),
    ("itch-io-games", "itch.io games", "https://itch.io/games/tag-cyberpunk", {}),
    ("gamedev-market", "Game Jolt", "https://gamejolt.com/", {}),
    ("mirrors-ustc", "中科大镜像", "https://mirrors.ustc.edu.cn/", {}),
    ("tuna", "清华镜像", "https://mirrors.tuna.tsinghua.edu.cn/", {}),
    ("aliyun-mirror", "阿里云镜像", "https://mirrors.aliyun.com/", {}),
    ("huggingface", "HuggingFace", "https://huggingface.co/api/models?search=flux&limit=2", {}),
    ("modelscope", "ModelScope", "https://www.modelscope.cn/api/v1/models?page=1&page_size=2", {}),
    ("gitee", "Gitee", "https://gitee.com/api/v5/repos/explore", {}),
    ("jsdelivr", "jsDelivr", "https://data.jsdelivr.com/v1/packages/npm/react", {}),
    ("unpkg", "unpkg", "https://unpkg.com/react@18/package.json", {}),
    ("nasa-images", "NASA", "https://images-api.nasa.gov/search?q=earth&media_type=image", {}),
    ("apod", "NASA APOD", "https://api.nasa.gov/planetary/apod?api_key=DEMO_KEY", {}),
    ("arxiv", "arXiv", "https://export.arxiv.org/api/query?search_query=all:dune&max_results=1", {}),
    ("crossref", "Crossref", "https://api.crossref.org/works?rows=1", {}),
    ("core", "CORE", "https://api.core.ac.uk/v3/search/works?q=dune&limit=2", {}),
    ("hal", "HAL (法国开放)", "https://api.archives-ouvertes.fr/search/?q=dune&rows=2&fl=title_s,uri_s", {}),
    ("base", "BASE", "https://www.base-search.net/Search/Results?lookfor=dune", {}),
    ("doaj-api", "DOAJ API", "https://doaj.org/api/search/articles/test?pageSize=2", {}),
    ("pubmed", "PubMed E-utilities", "https://eutils.ncbi.nlm.nih.gov/entrez/eutils/esearch.fcgi?db=pubmed&term=dune&retmax=2&retmode=json", {}),
    ("openaire", "OpenAIRE", "https://api.openaire.eu/search/publications?title=dune&size=2", {}),
    ("zenodo-api", "Zenodo API", "https://zenodo.org/api/records?q=dune&size=2", {}),
    ("figshare-api", "Figshare API", "https://api.figshare.com/v2/articles?page_size=2", {}),
    ("osf-api", "OSF API", "https://api.osf.io/v2/nodes/?page[size]=2", {}),
    ("datacite", "DataCite", "https://api.datacite.org/dois?page[size]=2", {}),
    ("unpaywall", "Unpaywall", "https://api.unpaywall.org/v2/search?query=dune&email=test@example.com", {}),
    ("ccmixter", "ccMixter", "https://ccmixter.org/api/query?f=json&limit=2", {}),
    ("jamendo", "Jamendo", "https://api.jamendo.com/v3.0/tracks/?client_id=2b58a9f8&limit=2&format=json", {}),
    ("fma", "Free Music Archive", "https://freemusicarchive.org/search/?quicksearch=dune&page=1", {}),
    ("musicbrainz", "MusicBrainz", "https://musicbrainz.org/ws/2/recording?query=dune&fmt=json&limit=2", {}),
    ("iTunes", "iTunes Search", "https://itunes.apple.com/search?term=dune&limit=2&media=music", {}),
    ("openopus", "Open Opus", "https://openopus.org/worklist.json", {}),
    ("netlib", "Netlib", "https://www.netlib.org/", {}),
    ("sourceforge-files", "SourceForge files", "https://sourceforge.net/projects/sevenzip/files/", {}),
    ("majorgeeks", "MajorGeeks", "https://www.majorgeeks.com/", {}),
    ("ninite", "Ninite", "https://ninite.com/", {}),
    ("scoop", "Scoop", "https://scoop.sh/", {}),
    ("homebrew", "Homebrew", "https://formulae.brew.sh/api/formula.json", {}),
    ("chocolatey", "Chocolatey", "https://community.chocolatey.org/api/v2/", {}),
    ("macgm", "mac-gm", "https://www.mac-gm.com/macgames/", {}),
    ("macgm-api", "mac-gm 搜索", "https://www.mac-gm.com/search.php?keyword=dune", {}),
    ("pcgames", "PCGames (RAR)", "https://www.pcgames123.com/", {}),
    ("gameabc", "GameABC", "https://www.gameabc.com/", {}),
    ("gamerar", "GameRar", "https://gamerar.com/", {}),
    ("fitgirl", "FitGirl", "https://fitgirl-repacks.site/", {}),
    ("dodi", "DODI", "https://dodi-repacks.site/", {}),
    ("elamigos", "ElAmigos", "https://elamigos.com/", {}),
    ("steam-depot", "SteamDB", "https://steamdb.info/", {}),
    ("softpedia", "Softpedia", "https://www.softpedia.com/", {}),
    ("filehorse", "FileHorse", "https://www.filehorse.com/", {}),
    ("techspot", "TechSpot", "https://www.techspot.com/downloads/", {}),
    ("portablefreeware", "PortableFreeware", "https://www.portablefreeware.com/", {}),
    ("fosshub", "FossHub", "https://fosshub.com/", {}),
]


def probe(name_url):
    cid, cname, url, extra = name_url
    headers = {"User-Agent": UA, "Accept": "*/*", "Accept-Language": "en-US,en;q=0.9"}
    headers.update(extra)
    t0 = time.time()
    try:
        req = urllib.request.Request(url, headers=headers)
        with urllib.request.urlopen(req, timeout=12, context=CTX) as r:
            body = r.read(4000)
            ms = int((time.time() - t0) * 1000)
            snippet = ""
            try:
                snippet = body[:400].decode("utf-8", "replace").replace("\n", " ")[:160]
            except Exception:      # noqa: BLE001
                pass
            return {"id": cid, "name": cname, "url": url, "code": r.status,
                    "ms": ms, "len": len(body), "err": "",
                    "snippet": snippet, "ok": 200 <= r.status < 400}
    except urllib.error.HTTPError as e:
        ms = int((time.time() - t0) * 1000)
        try:
            e.read(2000)
        except Exception:      # noqa: BLE001
            pass
        return {"id": cid, "name": cname, "url": url, "code": e.code, "ms": ms,
                "len": 0, "err": f"HTTP {e.code}", "snippet": "",
                "ok": False}
    except Exception as e:   # noqa: BLE001
        ms = int((time.time() - t0) * 1000)
        return {"id": cid, "name": cname, "url": url, "code": 0, "ms": ms,
                "len": 0, "err": f"{type(e).__name__}: {str(e)[:70]}",
                "snippet": "", "ok": False}


def main() -> int:
    print(f"== 候选 {len(CANDIDATES)} 条 ==", flush=True)
    out = []
    with ThreadPoolExecutor(max_workers=14) as pool:
        futs = [pool.submit(probe, c) for c in CANDIDATES]
        for i, fut in enumerate(as_completed(futs), 1):
            out.append(fut.result())
            if i % 15 == 0:
                print(f"  ... {i}/{len(CANDIDATES)}", flush=True)
    out.sort(key=lambda r: (not r["ok"], r["ms"]))
    p = Path(__file__).resolve().parent.parent / "data" / "ebookwall" / \
        "candidate_probe.json"
    p.write_text(json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"\n== 写入 {p} ==\n")
    print("--- ★ 可达 (2xx/3xx) ---")
    for r in out:
        if r["ok"]:
            print(f"  {r['id']:22s} {r['code']:3d} {r['ms']:6d}ms  {r['url'][:64]}")
    print("\n--- 不可达 ---")
    for r in out:
        if not r["ok"]:
            print(f"  {r['id']:22s} {r['err'][:56]:58s} {r['url'][:50]}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
