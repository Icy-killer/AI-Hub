#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""★ 第二轮精调：把「可达但参数不对」的源调对。

★ 目标：
  1. safebooru / gelbooru 系 —— 用正确的 dapi 参数
  2. wallpapers.com —— 找出稳定的 JSON / 搜索接口
  3. mac-gm —— 摸清登录后能拿到什么
  4. 中文镜像站 / 国内可达的替代源
"""
from __future__ import annotations

import json
import ssl
import sys
import urllib.error
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

UA = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36")
CTX = ssl.create_default_context()
CTX.check_hostname = False
CTX.verify_mode = ssl.CERT_NONE


def get(url, referer=None):
    h = {"User-Agent": UA, "Accept": "*/*", "Accept-Language": "en-US,en;q=0.9"}
    if referer:
        h["Referer"] = referer
    req = urllib.request.Request(url, headers=h)
    with urllib.request.urlopen(req, timeout=20, context=CTX) as r:
        return r.status, r.read(600000).decode("utf-8", "replace")


def try_json(url, referer=None, label=""):
    try:
        code, t = get(url, referer)
        try:
            d = json.loads(t)
        except Exception as e:   # noqa: BLE001
            print(f"  ✗ {label or url[:60]:60s} JSON失败({code}) {str(e)[:40]}")
            return None
        if isinstance(d, list):
            n = len(d)
            print(f"  ✓ {label or url[:60]:60s} list len={n}")
            if d and isinstance(d[0], dict):
                print(f"      keys={list(d[0].keys())[:10]}")
                print(f"      sample={json.dumps(d[0], ensure_ascii=False)[:220]}")
            return d
        print(f"  ✓ {label or url[:60]:60s} dict keys={list(d.keys())[:10]}")
        return d
    except Exception as e:   # noqa: BLE001
        print(f"  ✗ {label or url[:60]:60s} {type(e).__name__}: {str(e)[:60]}")
        return None


print("=== 1. booru 系 ===")
try_json("https://safebooru.org/index.php?page=dapi&s=post&q=cyberpunk&limit=5&json=1",
         label="safebooru json=1")
try_json("https://safebooru.org/index.php?page=dapi&s=post&q=cyberpunk&limit=5",
         label="safebooru (no json flag)")
try_json("https://safebooru.org/post.json?tags=cyberpunk&limit=5",
         label="safebooru post.json")
try_json("https://safebooru.org/index.php?page=dapi&s=post&q=cyberpunk&limit=5&json=1",
         referer="https://safebooru.org/", label="safebooru +Referer")

print("\n=== 2. wallpapers.com 接口摸底 ===")
for u, lab in [
    ("https://wallpapers.com/api/search?q=cyberpunk", "wallpapers api/search"),
    ("https://wallpapers.com/search?q=cyberpunk&format=json", "wallpapers ?format=json"),
    ("https://wallpapers.com/search/cyberpunk", "wallpapers /search/cyberpunk"),
]:
    try:
        code, t = get(u)
        print(f"  · {lab:34s} HTTP {code} len={len(t)} head={t[:110]!r}")
    except Exception as e:   # noqa: BLE001
        print(f"  ✗ {lab:34s} {type(e).__name__}: {str(e)[:60]}")

print("\n=== 3. 中文/国内可达替代源 ===")
for u, lab in [
    ("https://www.gutenberg.org/ebooks/search/?query=dune&submit_search=Go%21", "gutenberg search"),
    ("https://www.gutenberg.org/cache/epub/1342/pg1342.txt", "gutenberg 原文直链"),
    ("https://standardebooks.org/ebooks?query=dune", "standardebooks"),
    ("https://mirrors.aliyun.com/", "aliyun 镜像"),
    ("https://mirrors.tuna.tsinghua.edu.cn/help/", "tuna help"),
    ("https://mirror.nju.edu.cn/", "nju 镜像"),
    ("https://mirrors.cloud.tencent.com/", "腾讯镜像"),
    ("https://mirrors.huaweicloud.com/", "华为镜像"),
    ("https://registry.npmmirror.com/react", "npmmirror"),
    ("https://gitee.com/explore", "gitee explore"),
    ("https://www.modelscope.cn/models", "modelscope"),
    ("https://modelscope.cn/api/v1/models?page=1&page_size=2", "modelscope api v1"),
    ("https://www.zhihu.com/search?type=content&q=ebook", "zhihu"),
    ("https://search.gitee.com/?q=ebook", "gitee search"),
    ("https://www.douban.com/search?q=ebook", "douban"),
    ("https://book.douban.com/", "douban book"),
    ("https://www.nicovideo.jp/", "nicovideo"),
    ("https://www.bilibili.com/", "bilibili"),
]:
    try:
        code, t = get(u)
        print(f"  ✓ {lab:26s} HTTP {code} len={len(t)}")
    except urllib.error.HTTPError as e:
        print(f"  ~ {lab:26s} HTTP {e.code}")
    except Exception as e:   # noqa: BLE001
        print(f"  ✗ {lab:26s} {type(e).__name__}: {str(e)[:52]}")

print("\n=== 4. mac-gm 页面结构摸底（只读，不登录）===")
try:
    code, t = get("https://www.mac-gm.com/macgames/")
    import re
    # 找游戏条目链接
    links = re.findall(r'href="(https://www\.mac-gm\.com/[^"]+)"', t)
    uniq = []
    for l in links:
        if l not in uniq:
            uniq.append(l)
    print(f"  唯一链接 {len(uniq)} 条，前 25：")
    for l in uniq[:25]:
        print(f"    {l}")
    # 找下载相关
    for kw in ("磁力", "magnet", "百度网盘", "pan.baidu", "阿里云盘", "密码", "down", "下载"):
        c = t.count(kw)
        if c:
            print(f"  关键字 {kw!r}: {c} 次")
except Exception as e:   # noqa: BLE001
    print(f"  ✗ {type(e).__name__}: {e}")

print("\n=== 5. mac-gm 搜索页 ===")
try:
    code, t = get("https://www.mac-gm.com/search.php?keyword=dune")
    import re
    links = re.findall(r'href="(https://www\.mac-gm\.com/[^"]+)"', t)
    uniq = []
    for l in links:
        if l not in uniq:
            uniq.append(l)
    print(f"  搜索页唯一链接 {len(uniq)} 条，前 20：")
    for l in uniq[:20]:
        print(f"    {l}")
except Exception as e:   # noqa: BLE001
    print(f"  ✗ {type(e).__name__}: {e}")
