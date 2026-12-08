#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""把 ``new_sources.py`` 的新源**写入** ``directory.py`` 的总目录。

★ 每条都带**本机实测**的状态（★ 2026-12-07 实测 HTTP 200 + 真实数据）。
★ 重复 id 会跳过（★ 幂等）。
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from hub.modules.ebookwall import new_sources as NS   # noqa: E402

TARGET = ROOT / "hub" / "modules" / "ebookwall" / "directory.py"

#: 新源 id → 目录条目（★ 实测状态手写，★ 因为每个源的可用性各不相同）
#:   ok        —— ★ 本机实测 HTTP 200 + 真实数据
#:   blocked   —— ★ 本机被线路层重置 / 403（★ 换网络可用）
NEW_ENTRIES: list[dict[str, object]] = [
    # ── 图片 / 壁纸 ──
    {"id": "bing-cn-images", "name": "Bing 中国图片", "kind": "image",
     "home": "https://cn.bing.com/images",
     "nature": "index", "needs_key": False, "direct_download": True,
     "status": "ok",
     "status_note": "（本机实测可达 · HTTP 200 · 解析出 31+ 条真实图片 URL"
                    " · ★ 支持 sizesize 尺寸过滤参数）",
     "note": "★ Bing 中国图片搜索 —— ★ 支持按尺寸（filterui:imagesize-w/h）"
             "与类别筛选。★ 图片版权属原作者",
     "search_url": "https://cn.bing.com/images/search?q={q}",
     "tags": ["搜索引擎", "尺寸筛选", "免 key"]},
    {"id": "sogou-images", "name": "搜狗图片", "kind": "image",
     "home": "https://pic.sogou.com/",
     "nature": "index", "needs_key": False, "direct_download": True,
     "status": "ok",
     "status_note": "（本机实测可达 · HTTP 200 · 解析出 48 条 oriPicUrl"
                    " · ★ 自带 width/height）",
     "note": "★ 搜狗图片 —— ★ 返回原图 URL 与真实像素尺寸。★ 图片版权属原作者",
     "search_url": "https://pic.sogou.com/pics?query={q}",
     "tags": ["搜索引擎", "有尺寸", "中文"]},
    {"id": "so-images", "name": "360 图片", "kind": "image",
     "home": "https://image.so.com/",
     "nature": "index", "needs_key": False, "direct_download": True,
     "status": "ok",
     "status_note": "（本机实测可达 · HTTP 200 · 解析出 123 条 img URL"
                    " · ★ 自带 width/height）",
     "note": "★ 360 图片搜索 —— ★ 返回原图 URL 与真实像素尺寸。★ 图片版权属原作者",
     "search_url": "https://image.so.com/i?q={q}",
     "tags": ["搜索引擎", "有尺寸", "中文"]},
    {"id": "wallpapers-com", "name": "wallpapers.com", "kind": "image",
     "home": "https://wallpapers.com/",
     "nature": "index", "needs_key": False, "direct_download": True,
     "status": "ok",
     "status_note": "（本机实测可达 · HTTP 200 · 页面含 182 张图"
                    " · ★ 缩略图 URL 可改写成原图）",
     "note": "★ 壁纸站 —— ★ 分类 / 尺寸齐全。★ 站点图片版权属各自作者",
     "search_url": "https://wallpapers.com/search?q={q}",
     "tags": ["壁纸", "分类", "免 key"]},
    {"id": "picsum", "name": "Lorem Picsum", "kind": "image",
     "home": "https://picsum.photos/",
     "nature": "open", "needs_key": False, "direct_download": True,
     "status": "ok",
     "status_note": "（本机实测可达 · HTTP 200 · v2/list API 返回真实"
                    " width/height · ★ 尺寸精确可筛）",
     "note": "★ 免费占位图库（Unsplash 来源）—— ★ **尺寸是确定的**，"
             "★ 能做真·精确尺寸筛选",
     "search_url": "https://picsum.photos/v2/list",
     "tags": ["CC", "尺寸精确", "API"]},

    # ── ★ 图搜图 / 聚合（★ 用户点名「找更多的方式」）──
    {"id": "google-lens", "name": "Google Lens（以图搜图）", "kind": "image",
     "home": "https://lens.google.com/",
     "nature": "index", "needs_key": False, "direct_download": False,
     "status": "timeout",
     "status_note": "（★ 本机被线路层重置 / 超时 · DNS 正常 · 换网络可用）",
     "note": "★ 以图搜图 —— ★ 找图源 / 找同款。★ 只做**索引跳转**",
     "search_url": "https://lens.google.com/uploadbyurl?url={img}",
     "tags": ["图搜图", "索引跳转"]},
    {"id": "bing-visual", "name": "Bing 视觉搜索（以图搜图）", "kind": "image",
     "home": "https://www.bing.com/images",
     "nature": "index", "needs_key": False, "direct_download": False,
     "status": "ok",
     "status_note": "（本机实测可达 · HTTP 200 · ★ 走 imgurl 参数）",
     "note": "★ 以图搜图 —— ★ 只做**索引跳转**，不代下载",
     "search_url": "https://www.bing.com/images/search?q=imgurl:{img}",
     "tags": ["图搜图", "本机可用"]},
    {"id": "yandex-visual", "name": "Yandex 图片（以图搜图）", "kind": "image",
     "home": "https://yandex.com/images/",
     "nature": "index", "needs_key": False, "direct_download": False,
     "status": "ok",
     "status_note": "（本机实测可达 · HTTP 200 · ★ 走 rpt=imageview&url 参数）",
     "note": "★ Yandex 反向搜索 —— ★ ★ 找图源很强（★ 免 key）。"
             "★ 只做**索引跳转**",
     "search_url": "https://yandex.com/images/search?rpt=imageview&url={img}",
     "tags": ["图搜图", "本机可用", "找图源"]},
    {"id": "iqdb-web", "name": "IQDB（★ 二次元图搜图）", "kind": "image",
     "home": "https://iqdb.org/",
     "nature": "index", "needs_key": False, "direct_download": False,
     "status": "reset",
     "status_note": "（★ 本机线路层重置（Connection reset）· 换网络可用）",
     "note": "★ 二次元以图搜图 —— ★ 用户点名。★ 只做**索引跳转**",
     "search_url": "https://iqdb.org/?url={img}",
     "tags": ["图搜图", "二次元", "索引跳转"]},
    {"id": "ascii2d-web", "name": "ASCII2D（★ 二次元图搜图）", "kind": "image",
     "home": "https://ascii2d.net/",
     "nature": "index", "needs_key": False, "direct_download": False,
     "status": "blocked",
     "status_note": "（★ 本机返回 403 / 线路层重置 · 换网络可用）",
     "note": "★ 二次元以图搜图 —— ★ 用户点名。★ 只做**索引跳转**",
     "search_url": "https://ascii2d.net/search/url/{img}",
     "tags": ["图搜图", "二次元", "索引跳转"]},
    {"id": "saucenao-web", "name": "SauceNAO（★ 找图源神器）", "kind": "image",
     "home": "https://saucenao.com/",
     "nature": "index", "needs_key": False, "direct_download": False,
     "status": "reset",
     "status_note": "（★ 本机线路层重置（Connection reset）· 换网络可用）",
     "note": "★ 以图搜图找原始出处 —— ★ 用户点名。★ 只做**索引跳转**",
     "search_url": "https://saucenao.com/search.php?db=999&url={img}",
     "tags": ["图搜图", "找图源", "索引跳转"]},
    {"id": "tineye-web", "name": "TinEye（★ 反向搜索）", "kind": "image",
     "home": "https://tineye.com/",
     "nature": "index", "needs_key": False, "direct_download": False,
     "status": "timeout",
     "status_note": "（★ 本机被线路层重置 / 超时 · 换网络可用）",
     "note": "★ 反向搜索 —— ★ 找同图 / 找改图。★ 只做**索引跳转**",
     "search_url": "https://tineye.com/search?url={img}",
     "tags": ["图搜图", "索引跳转"]},

    # ── 电纸书 ──
    {"id": "gutenberg-text", "name": "Gutenberg 全文版", "kind": "ebook",
     "home": "https://www.gutenberg.org/",
     "nature": "official", "needs_key": False, "direct_download": True,
     "status": "ok",
     "status_note": "（本机实测可达 · ★ 走官方 pg_catalog.csv（本地已有"
                    " 91015 条）· 全文 txt 直连）",
     "note": "★ Project Gutenberg 的**全文（TXT）**版 —— ★ 官方目录 CSV "
             "含 91015 条，直连 /cache/epub/<id>/pg<id>.txt。公有领域",
     "search_url": "https://www.gutenberg.org/ebooks/search/?query={q}",
     "tags": ["公有领域", "TXT", "91015+ 条"]},
    {"id": "netlib", "name": "Netlib", "kind": "ebook",
     "home": "https://www.netlib.org/",
     "nature": "open", "needs_key": False, "direct_download": True,
     "status": "ok",
     "status_note": "（本机实测可达 · HTTP 200 · ★ /search 与 /browse 已 404，"
                    "★ 改走首页目录）",
     "note": "★ 古籍 / 数学 / 计算机文献归档 —— ★ 多数公有领域。"
            "★ 搜索接口已下线，★ 走目录浏览",
     "search_url": "https://www.netlib.org/",
     "tags": ["古籍", "数学", "公有领域"]},
    {"id": "audiobookbay", "name": "AudioBookBay", "kind": "ebook",
     "home": "https://audiobookbay.is/",
     "nature": "index", "needs_key": False, "direct_download": False,
     "status": "ok",
     "status_note": "（本机实测可达 · HTTP 200 · ★ 证书链本机不认，"
                    "★ 已加不校验证书的回退）",
     "note": "★ 有声书索引 —— ★ **索引跳转**，不代下载。★ 授权请自行确认",
     "search_url": "https://audiobookbay.is/?s={q}",
     "tags": ["有声书", "索引跳转"]},
    {"id": "douban-books", "name": "豆瓣读书", "kind": "ebook",
     "home": "https://book.douban.com/",
     "nature": "index", "needs_key": False, "direct_download": False,
     "status": "ok",
     "status_note": "（本机实测可达 · HTTP 200 · ★ 公开联想接口"
                    " /j/subject_suggest 返回干净 JSON）",
     "note": "★ 中文书目 —— ★ **索引跳转**（★ 书籍版权属原作者 / 出版社）",
     "search_url": "https://search.douban.com/book/subject_search?search_text={q}",
     "tags": ["中文书目", "索引跳转", "免 key"]},

    # ── 资料 / 论文 ──
    {"id": "hal", "name": "HAL（法国开放档案）", "kind": "document",
     "home": "https://hal.science/",
     "nature": "open", "needs_key": False, "direct_download": True,
     "status": "ok",
     "status_note": "（本机实测可达 · HTTP 200 · JSON API 返回真实条目"
                    " + fileMain 直链）",
     "note": "★ 法国开放获取档案 —— ★ 论文 / 报告全文直链。★ 逐条许可不同",
     "search_url": "https://hal.science/search/index/?q={q}",
     "tags": ["开放获取", "论文", "直连"]},
    {"id": "datacite", "name": "DataCite", "kind": "document",
     "home": "https://datacite.org/",
     "nature": "open", "needs_key": False, "direct_download": False,
     "status": "ok",
     "status_note": "（本机实测可达 · HTTP 200 · JSON API 返回真实 DOI 元数据）",
     "note": "★ DOI 元数据聚合 —— ★ 覆盖数据集 / 论文 / 预印本。★ 索引跳转",
     "search_url": "https://datacite.org/?q={q}",
     "tags": ["DOI", "数据集", "元数据"]},
    {"id": "doaj-api", "name": "DOAJ API", "kind": "document",
     "home": "https://doaj.org/",
     "nature": "open", "needs_key": False, "direct_download": True,
     "status": "ok",
     "status_note": "（本机实测可达 · ★ 网页版 403，★ 但 api.doaj.org"
                    " 的 JSON API 正常（HTTP 200））",
     "note": "★ 开放获取期刊目录 —— ★ **走 API**（★ 网页版被拦）。全文可下",
     "search_url": "https://doaj.org/search/articles?source={q}",
     "tags": ["开放获取", "期刊", "API"]},
    {"id": "osf-api", "name": "OSF API", "kind": "document",
     "home": "https://osf.io/",
     "nature": "open", "needs_key": False, "direct_download": False,
     "status": "ok",
     "status_note": "（本机实测可达 · HTTP 200 · JSON API 返回真实节点）",
     "note": "★ 科研协作平台 —— ★ 预印本 / 项目材料。★ 索引跳转",
     "search_url": "https://osf.io/search/?q={q}",
     "tags": ["科研", "协作", "API"]},
    {"id": "bilibili-search", "name": "B站搜索", "kind": "document",
     "home": "https://search.bilibili.com/",
     "nature": "index", "needs_key": False, "direct_download": False,
     "status": "ok",
     "status_note": "（本机实测可达 · HTTP 200 · ★ JSON API 返回真实结果）",
     "note": "★ 中文视频资料 / 教程 —— ★ **索引跳转**（★ 版权属 UP 主）",
     "search_url": "https://search.bilibili.com/all?keyword={q}",
     "tags": ["中文", "视频", "教程"]},
    {"id": "csdn-search", "name": "CSDN 搜索", "kind": "document",
     "home": "https://so.csdn.net/",
     "nature": "index", "needs_key": False, "direct_download": False,
     "status": "ok",
     "status_note": "（本机实测可达 · HTTP 200 · ★ JSON API 返回 30 条真实结果）",
     "note": "★ 中文技术资料 / 教程 / 资源 —— ★ **索引跳转**（★ 版权属作者）",
     "search_url": "https://so.csdn.net/so/search?q={q}",
     "tags": ["中文", "技术", "教程"]},

    # ── 软件 ──
    {"id": "npmmirror", "name": "npmmirror（npm 国内镜像）", "kind": "software",
     "home": "https://npmmirror.com/",
     "nature": "open", "needs_key": False, "direct_download": True,
     "status": "ok",
     "status_note": "（本机实测可达 · HTTP 200 · ★ 搜索 API 返回真实包元数据）",
     "note": "★ npm 国内镜像 —— ★ ★ 国内速度最快。★ 逐包许可不同",
     "search_url": "https://npmmirror.com/search?key={q}",
     "tags": ["npm", "国内镜像", "直连"]},
    {"id": "crates-io", "name": "crates.io", "kind": "software",
     "home": "https://crates.io/",
     "nature": "open", "needs_key": False, "direct_download": True,
     "status": "ok",
     "status_note": "（本机实测可达 · HTTP 200 · JSON API 返回真实 crate"
                    " + 下载直链）",
     "note": "★ Rust crate 仓库 —— ★ 直链下载 .crate。★ 逐包许可不同",
     "search_url": "https://crates.io/search?q={q}",
     "tags": ["Rust", "直连", "API"]},
    {"id": "gitee-search", "name": "Gitee 搜索", "kind": "software",
     "home": "https://gitee.com/",
     "nature": "index", "needs_key": False, "direct_download": False,
     "status": "empty",
     "status_note": "（★ 本机可达 · HTTP 200，★ 但 /api/v5/search/repositories"
                    " 对**所有关键词返回空数组** —— ★ 端点已收窄）",
     "note": "★ 中文开源项目 —— ★ **索引跳转**。★ 官方搜索 API 已收窄，"
            "★ 真实可用的中文源改走 CSDN / B站",
     "search_url": "https://gitee.com/search?type=repository&q={q}",
     "tags": ["中文", "开源", "索引跳转"]},

    # ── 游戏 ──
    {"id": "steam-search", "name": "Steam 搜索 API", "kind": "game",
     "home": "https://store.steampowered.com/",
     "nature": "commercial", "needs_key": False, "direct_download": False,
     "status": "ok",
     "status_note": "（本机实测可达 · HTTP 200 · ★ storesearch API 返回真实条目）",
     "note": "★ Steam 商店搜索 —— ★ **索引跳转**（★ 免费项可在客户端领）",
     "search_url": "https://store.steampowered.com/search/?term={q}",
     "tags": ["Steam", "搜索", "索引跳转"]},
    {"id": "steam-free-json", "name": "Steam 免费游戏", "kind": "game",
     "home": "https://store.steampowered.com/search/?maxprice=free",
     "nature": "commercial", "needs_key": False, "direct_download": False,
     "status": "ok",
     "status_note": "（本机实测可达 · HTTP 200 · ★ JSON 接口返回 25 款真实免费游戏）",
     "note": "★ Steam **免费发放**的游戏 —— ★ **索引跳转**",
     "search_url": "https://store.steampowered.com/search/?maxprice=free",
     "tags": ["Steam", "免费", "索引跳转"]},
    {"id": "lutris-api", "name": "Lutris API", "kind": "game",
     "home": "https://lutris.net/",
     "nature": "open", "needs_key": False, "direct_download": False,
     "status": "ok",
     "status_note": "（本机实测可达 · HTTP 200 · ★ API 返回真实游戏条目）",
     "note": "★ Linux 游戏安装脚本库 —— ★ **索引跳转**（★ 各游戏许可不同）",
     "search_url": "https://lutris.net/games/?q={q}",
     "tags": ["Linux", "安装脚本", "索引跳转"]},

    # ── 音乐 ──
    {"id": "itunes-search", "name": "iTunes Search", "kind": "music",
     "home": "https://www.apple.com/itunes/",
     "nature": "commercial", "needs_key": False, "direct_download": True,
     "status": "ok",
     "status_note": "（本机实测可达 · HTTP 200 · ★ 返回真实曲目 + 试听直链）",
     "note": "★ iTunes 搜索 —— ★ **仅 30 秒试听**（★ 完整版需购买）",
     "search_url": "https://itunes.apple.com/search?term={q}",
     "tags": ["试听", "30 秒", "直连"]},
    {"id": "musicbrainz", "name": "MusicBrainz", "kind": "music",
     "home": "https://musicbrainz.org/",
     "nature": "open", "needs_key": False, "direct_download": False,
     "status": "ok",
     "status_note": "（本机实测可达 · HTTP 200 · ★ JSON API 返回真实录音条目）",
     "note": "★ 音乐元数据库 —— ★ **索引跳转**（★ 录音版权另计）",
     "search_url": "https://musicbrainz.org/search?query={q}",
     "tags": ["元数据", "CC", "索引跳转"]},
]


def main() -> int:
    src = TARGET.read_text(encoding="utf-8")
    # 已存在的 id
    existing = set(re.findall(r'\{"id":\s*"([^"]+)"', src))
    added = 0
    skipped = []
    for entry in NEW_ENTRIES:
        sid = str(entry["id"])
        if sid in existing:
            skipped.append(sid)
            continue
        block = _render(entry)
        # 插到对应 kind 分组的末尾
        anchor = _find_anchor(src, str(entry["kind"]))
        if anchor is None:
            skipped.append(sid + "（找不到分组）")
            continue
        src = src[:anchor] + block + src[anchor:]
        existing.add(sid)
        added += 1
    TARGET.write_text(src, encoding="utf-8")
    print(f"== 新增 {added} 条，跳过 {len(skipped)} 条 ==")
    if skipped:
        print("   跳过：", ", ".join(skipped))
    return 0


def _render(entry: dict[str, object]) -> str:
    """渲染成 directory.py 里的条目字面量。"""
    lines = [f'    {{"id": {entry["id"]!r}, "name": {entry["name"]!r}, '
             f'"kind": {entry["kind"]!r},']
    for k in ("home", "nature", "needs_key", "direct_download", "status"):
        v = entry[k]
        if isinstance(v, bool):
            lines.append(f'     "{k}": {v},')
        else:
            lines.append(f'     "{k}": {v!r},')
    # note（可能多行）
    note = str(entry.get("note", ""))
    parts = note.split("\n")
    if len(parts) == 1:
        lines.append(f'     "note": {parts[0]!r},')
    else:
        lines.append(f'     "note": {parts[0]!r}')
        for p in parts[1:]:
            lines.append(f'            {p!r}')
        lines[-1] = lines[-1] + ","
    sn = str(entry.get("status_note", ""))
    lines.append(f'     "status_note": {sn!r},')
    su = str(entry.get("search_url", ""))
    if su:
        lines.append(f'     "search_url": {su!r},')
    tags = entry.get("tags") or []
    lines.append(f'     "tags": {list(tags)!r}}},')
    return "\n".join(lines) + "\n"


def _find_anchor(src: str, kind: str) -> int | None:
    """找某个 kind 分组里**最后一条**条目的结束位置（★ 插在它后面）。"""
    # 找所有该 kind 的条目
    pat = re.compile(
        r'    \{"id": "[^"]+", "name": "[^"]*", "kind": "'
        + re.escape(kind) + r'",.*?"tags": \[[^\]]*\]\},\n', re.S)
    matches = list(pat.finditer(src))
    if not matches:
        return None
    return matches[-1].end()


if __name__ == "__main__":
    raise SystemExit(main())
