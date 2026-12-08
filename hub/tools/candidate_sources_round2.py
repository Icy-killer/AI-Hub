#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""★ 新增源候选清单（★ 2026-12-07 第二轮扩充）。

★ 目标：**用户要「再扩充一些新的网站」** ⇒ ★ 重点补：
   - 电纸书（★ 用户最想要）—— ★ 优先**国内可直连** + **GitHub**
   - 图片 / 壁纸（★ 要能传尺寸/类别筛选）
   - 软件 / 游戏 / 音乐 / 资料 / 网盘加速

★ 本清单是**候选**，★ **实测后才写进 directory.py**。
★ 实测走 ``hub/tools/probe_sources.py`` 的三层诊断：
   DNS 污染 → 出口阻断 → 服务端抖动（★ **复测 ≥2 次**）。
"""
from __future__ import annotations

#: 每条：host / path / kind / name / 备注（★ 实测后写进 status_note）
CANDIDATES: list[dict[str, str]] = [
    # ── ★★ 电纸书：★ GitHub 系（★ 上一轮实测 GitHub 本机可达）──
    {"host": "api.github.com", "path": "/search/repositories?q=epub+books&per_page=3",
     "kind": "ebook", "name": "GitHub 搜索（epub 书库）", "note": "★ 无需鉴权的公开搜索 API"},
    {"host": "raw.githubusercontent.com", "path": "/GITenberg/GITenberg/master/README.md",
     "kind": "ebook", "name": "GitHub Raw（直链下载）", "note": "★ 任意仓库文件直链"},
    {"host": "ghproxy.net", "path": "/https://raw.githubusercontent.com/GITenberg/GITenberg/master/README.md",
     "kind": "netdisk", "name": "GH-Proxy 加速", "note": "★ GitHub 加速代理"},
    {"host": "cdn.jsdelivr.net", "path": "/gh/GITenberg/GITenberg@master/README.md",
     "kind": "netdisk", "name": "jsDelivr CDN", "note": "★ GitHub 文件 CDN"},
    {"host": "gutenberg.pglaf.org", "path": "/",
     "kind": "ebook", "name": "Gutenberg（pglaf 镜像）", "note": "★ PG 官方镜像站"},
    {"host": "aleph.mirror.gutenberg.org", "path": "/",
     "kind": "ebook", "name": "Gutenberg（aleph 镜像）", "note": "★ PG 官方镜像站"},
    {"host": "gutenberg.org", "path": "/",
     "kind": "ebook", "name": "Gutenberg 主站", "note": "★ PG 主站"},
    {"host": "gutendex.com", "path": "/books/?search=python",
     "kind": "ebook", "name": "Gutendex API", "note": "★ PG 的 JSON 索引"},
    {"host": "standardebooks.org", "path": "/",
     "kind": "ebook", "name": "Standard Ebooks", "note": "★ 精校版 PG"},
    {"host": "www.nlc.cn", "path": "/",
     "kind": "ebook", "name": "中国国家图书馆", "note": "★ 国内：公开目录"},
    {"host": "find.nlc.cn", "path": "/",
     "kind": "ebook", "name": "国家图书馆检索", "note": "★ 国内：联合目录"},
    {"host": "book.ucdrs.superlib.net", "path": "/",
     "kind": "ebook", "name": "读秀学术搜索", "note": "★ 国内高校联合目录"},
    {"host": "www.ssap.com.cn", "path": "/",
     "kind": "ebook", "name": "国家哲学社会科学文献中心", "note": "★ 国内：免费全文"},
    {"host": "www.yuntu.io", "path": "/",
     "kind": "ebook", "name": "芸台（图书）", "note": "★ 国内图书聚合"},
    {"host": "www.zhangyuewei.com", "path": "/",
     "kind": "ebook", "name": "书悦（图书）", "note": "★ 国内图书聚合"},

    # ── 图片 / 壁纸：★ 尺寸与类别筛选必须能传给源 ──
    {"host": "wallhaven.cc", "path": "/api/v1/search?q=landscape&page=1",
     "kind": "image", "name": "Wallhaven API（复测）"},
    {"host": "images.pexels.com", "path": "/photos/1409899/pexels-photo-1409899.jpeg",
     "kind": "image", "name": "Pexels 图床直链", "note": "★ 图床域名（★ 不需要 API key）"},
    {"host": "pixabay.com", "path": "/api/?key=test&q=mountain",
     "kind": "image", "name": "Pixabay API（复测）"},
    {"host": "cn.bing.com", "path": "/images/search?q=landscape&FORM=IRFLTR",
     "kind": "image", "name": "Bing 中国图片（复测）", "note": "★ 支持尺寸过滤 qft"},
    {"host": "pic.sogou.com", "path": "/",
     "kind": "image", "name": "搜狗图片（复测）"},
    {"host": "image.so.com", "path": "/",
     "kind": "image", "name": "360 图片（复测）"},
    {"host": "www.dongmanwang.com", "path": "/",
     "kind": "image", "name": "动漫之家壁纸", "note": "★ 国内动漫壁纸"},
    {"host": "www.photophoto.cn", "path": "/",
     "kind": "image", "name": "图行天下（摄影）", "note": "★ 国内免 key 图库"},
    {"host": "588ku.com", "path": "/",
     "kind": "image", "name": "千图网", "note": "★ 国内免 key 图库"},
    {"host": "www.cursc.com", "path": "/",
     "kind": "image", "name": "摄图网", "note": "★ 国内免 key 图库"},
    {"host": "api.pexels.com", "path": "/v1/search?query=mountain",
     "kind": "image", "name": "Pexels API（需 key）", "note": "★ 验证是否真需 key"},
    {"host": "commons.wikimedia.org",
     "path": "/w/api.php?action=query&list=search&srsearch=mountain&format=json",
     "kind": "image", "name": "Wikimedia Commons（复测）"},
    {"host": "upload.wikimedia.org", "path": "/",
     "kind": "image", "name": "Wikimedia 上传域", "note": "★ 图床直链（★ 免 key）"},
    {"host": "images-api.nasa.gov", "path": "/search?q=earth&media_type=image",
     "kind": "image", "name": "NASA 影像 API（复测）"},

    # ── 软件 / 游戏 ──
    {"host": "github.com", "path": "/torvalds/linux/releases",
     "kind": "software", "name": "GitHub Releases", "note": "★ ★ 本机可达"},
    {"host": "objects.githubusercontent.com", "path": "/",
     "kind": "software", "name": "GitHub 附件域", "note": "★ release 资产直链域"},
    {"host": "mirrors.tuna.tsinghua.edu.cn", "path": "/",
     "kind": "software", "name": "清华 TUNA 镜像", "note": "★ 国内高校镜像"},
    {"host": "mirrors.aliyun.com", "path": "/",
     "kind": "software", "name": "阿里云镜像", "note": "★ 国内镜像"},
    {"host": "mirror.nju.edu.cn", "path": "/",
     "kind": "software", "name": "南京大学镜像", "note": "★ 国内高校镜像"},
    {"host": "mirrors.ustc.edu.cn", "path": "/",
     "kind": "software", "name": "中科大镜像", "note": "★ 国内高校镜像"},
    {"host": "mirrors.bfsu.edu.cn", "path": "/",
     "kind": "software", "name": "北外镜像", "note": "★ 国内高校镜像"},
    {"host": "mirrors.cloud.tencent.com", "path": "/",
     "kind": "software", "name": "腾讯云镜像", "note": "★ 国内镜像"},
    {"host": "repo.huaweicloud.com", "path": "/",
     "kind": "software", "name": "华为云镜像", "note": "★ 国内镜像"},
    {"host": "conda.anaconda.org", "path": "/conda-forge/noarch/repodata.json",
     "kind": "software", "name": "conda-forge", "note": "★ Python 包索引"},
    {"host": "formulae.brew.sh", "path": "/api/formula.json",
     "kind": "software", "name": "Homebrew API", "note": "★ macOS 软件 cask"},
    {"host": "gitcode.com", "path": "/",
     "kind": "software", "name": "GitCode", "note": "★ 国内 Git 托管"},
    {"host": "modelscope.cn", "path": "/",
     "kind": "software", "name": "ModelScope", "note": "★ 国内模型/数据集"},
    {"host": "gitee.com", "path": "/",
     "kind": "software", "name": "Gitee", "note": "★ 国内 Git 托管"},
    {"host": "www.moddb.com", "path": "/",
     "kind": "game", "name": "ModDB（复测）"},
    {"host": "www.nexusmods.com", "path": "/",
     "kind": "game", "name": "Nexus Mods（复测）"},
    {"host": "archive.org", "path": "/advancedsearch.php?q=python&output=json&rows=2",
     "kind": "game", "name": "Internet Archive（复测）"},
    {"host": "lutris.net", "path": "/api/games?page_size=3",
     "kind": "game", "name": "Lutris（复测）"},

    # ── 音乐 ──
    {"host": "freepd.com", "path": "/", "kind": "music", "name": "FreePD（复测）"},
    {"host": "incompetech.com", "path": "/", "kind": "music", "name": "incompetech（复测）"},
    {"host": "ccmixter.org", "path": "/", "kind": "music", "name": "ccMixter（复测）"},
    {"host": "freemusicarchive.org", "path": "/", "kind": "music", "name": "FMA（复测）"},
    {"host": "music.163.com", "path": "/", "kind": "music", "name": "网易云音乐（索引）"},
    {"host": "y.qq.com", "path": "/", "kind": "music", "name": "QQ 音乐（索引）"},
    {"host": "www.jamendo.com", "path": "/", "kind": "music", "name": "Jamendo（复测）"},

    # ── 资料 / 论文 ──
    {"host": "api.crossref.org", "path": "/works?query=python&rows=2",
     "kind": "document", "name": "Crossref API（复测）"},
    {"host": "export.arxiv.org", "path": "/api/query?search_query=all:python&max_results=2",
     "kind": "document", "name": "ArXiv（复测）"},
    {"host": "api.semanticscholar.org", "path": "/graph/v1/paper/search?query=python&limit=2",
     "kind": "document", "name": "Semantic Scholar（复测）"},
    {"host": "zenodo.org", "path": "/api/records?q=python&size=2",
     "kind": "document", "name": "Zenodo（复测）"},
    {"host": "pubmed.ncbi.nlm.nih.gov", "path": "/",
     "kind": "document", "name": "PubMed", "note": "★ 上一轮实测可达"},
    {"host": "www.base-search.net", "path": "/",
     "kind": "document", "name": "BASE（学术搜索）"},
    {"host": "api.core.ac.uk", "path": "/v3/search/works?q=python",
     "kind": "document", "name": "CORE API（需 key）"},
    {"host": "www.paper.edu.cn", "path": "/",
     "kind": "document", "name": "国家哲学社会科学文献中心（复测）"},

    # ── 网盘 / 加速 ──
    {"host": "www.pansou.com", "path": "/",
     "kind": "netdisk", "name": "PanSou（网盘聚合）", "note": "★ 国内网盘搜索"},
    {"host": "pansearch.me", "path": "/",
     "kind": "netdisk", "name": "PanSearch（网盘搜索）", "note": "★ 国内网盘搜索"},
    {"host": "www.alist2.com", "path": "/",
     "kind": "netdisk", "name": "AList 公共实例", "note": "★ 网盘直链聚合"},
    {"host": "alist.nn.ci", "path": "/",
     "kind": "netdisk", "name": "AList 公共实例 2"},
    {"host": "gh-proxy.com", "path": "/",
     "kind": "netdisk", "name": "GH-Proxy 2"},
    {"host": "ghproxy.com", "path": "/",
     "kind": "netdisk", "name": "GH-Proxy 3"},
    {"host": "hub.gitmirror.com", "path": "/",
     "kind": "netdisk", "name": "GitMirror 加速"},
    {"host": "mirror.ghproxy.com", "path": "/",
     "kind": "netdisk", "name": "GH 镜像"},
    {"host": "www.mac-gm.com", "path": "/macgames/", "kind": "netdisk", "name": "mac-gm（复测）"},
]


if __name__ == "__main__":
    import json
    import sys
    print(json.dumps(CANDIDATES, ensure_ascii=False, indent=1))
    sys.exit(0)
