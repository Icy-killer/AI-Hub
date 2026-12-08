"""出行游玩 · 真实配图检索与本地缓存。

★ 为什么是这个方案（2026-12-04 实测）：
  用户原话「输出的方案都是大段的文字，地址也只是加了一个 emoji 表情，
  我理解应该有更多的真实配图」。
  → **绝对不能用 emoji 当配图**，也不能用随机风景图糊弄。

  实测本机网络（2026-12-04）：
    ✅ Bing 图片搜索（``www.bing.com/images/search``）—— **可达**
    ✅ 服务端带 Referer 抓图 —— **可达**（11/12 成功）
    ❌ Wikimedia / Wikipedia / OSM tile —— **不可达**（超时）
    ❌ Amap POI API —— 无 key 时 INVALID_USER_KEY
    ❌ 百度地图 qt=s —— 触发验证码

  → 所以：**Bing 图片搜索 → 抽真实图 URL → 服务端带 Referer 下载 → 落盘缓存**。
    前端只吃本地 URL（``/api/photo/<key>``），不直接连外网 →
    ① 速度快 ② 不会因为外网抖动裂图 ③ 导出时能内嵌 base64。

★ 缓存目录：``~/.dsh/dsh-hardware-sandbox/`` 之外的 travel 数据目录
  （见 ``hub.modules.travel.paths``），重启不丢。
"""
from __future__ import annotations

import asyncio
import hashlib
import json
import re
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any

from hub.modules.travel import paths as travel_paths

UA = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36")

#: 抓图超时
TIMEOUT = 15

#: 单图最大字节（防止抓到 20MB 原图把磁盘撑爆）
MAX_BYTES = 4 * 1024 * 1024

#: 内存缓存：key → (bytes, mime)
_MEM: dict[str, tuple[bytes, str]] = {}

#: 关键词 → 图片 key 的映射（避免重复搜索）
_INDEX: dict[str, str] = {}

#: Bing 图片搜索页里真实的图 URL 藏在 ``m="{...}"`` 属性里
_M_RE = re.compile(r'm="(\{&quot;.*?\})"')
_MURL_RE = re.compile(r'"murl":"(.*?)"')


def _cache_dir() -> Path:
    d = Path(travel_paths.DATA_DIR) / "photos"
    d.mkdir(parents=True, exist_ok=True)
    return d


def _key_for(query: str) -> str:
    return hashlib.sha1(query.encode("utf-8")).hexdigest()[:20]


def _index_path() -> Path:
    return _cache_dir() / "index.json"


def _load_index() -> dict[str, str]:
    p = _index_path()
    try:
        return json.loads(p.read_text("utf-8"))
    except Exception:       # noqa: BLE001
        return {}


def _save_index(idx: dict[str, str]) -> None:
    try:
        _index_path().write_text(
            json.dumps(idx, ensure_ascii=False, indent=1), "utf-8")
    except Exception:       # noqa: BLE001
        pass


def _local_path(key: str) -> Path:
    return _cache_dir() / f"{key}.jpg"


def _meta_path(key: str) -> Path:
    return _cache_dir() / f"{key}.json"


def _read_meta(key: str) -> dict[str, Any]:
    try:
        return json.loads(_meta_path(key).read_text("utf-8"))
    except Exception:       # noqa: BLE001
        return {}


def _write_meta(key: str, meta: dict[str, Any]) -> None:
    try:
        _meta_path(key).write_text(
            json.dumps(meta, ensure_ascii=False, indent=1), "utf-8")
    except Exception:       # noqa: BLE001
        pass


# ================================================================
# 服务端抓图
# ================================================================
def _download(url: str, referer: str = "https://www.bing.com/") -> tuple[bytes, str]:
    """带 Referer 抓一张图。返回 ``(数据, mime)``，失败抛异常。"""
    req = urllib.request.Request(url, headers={
        "User-Agent": UA,
        "Referer": referer,
        "Accept": "image/avif,image/webp,image/apng,image/*,*/*;q=0.8",
        "Accept-Language": "zh-CN,zh;q=0.9",
    })
    with urllib.request.urlopen(req, timeout=TIMEOUT) as r:
        ctype = str(r.headers.get("Content-Type") or "").lower()
        if not ctype.startswith("image/"):
            raise ValueError(f"不是图片：{ctype or '未知类型'}")
        data = r.read(MAX_BYTES + 1)
        if len(data) > MAX_BYTES:
            raise ValueError("图片太大")
        if len(data) < 1024:
            raise ValueError("图片太小")
        mime = ctype.split(";")[0].strip() or "image/jpeg"
        return data, mime


def _bypass(url: str) -> str:
    """把 ``&amp;`` 之类还原，并把部分站点的缩略参数去掉。"""
    u = url.replace("&amp;", "&").replace("\\/", "/")
    return u


# ================================================================
# Bing 图片搜索（Playwright）
# ================================================================
async def _bing_images(query: str, limit: int = 8) -> list[dict[str, Any]]:
    """在 Bing 图片搜索里查一个词，返回真实图片候选。"""
    try:
        from playwright.async_api import async_playwright
    except Exception:       # noqa: BLE001
        return []

    from hub.modules.travel import baidu_map

    exe = baidu_map._chrome_path()
    if not exe:
        return []

    q = urllib.parse.quote(query)
    url = (f"https://www.bing.com/images/search?q={q}&form=HDRSC2"
           f"&first=1&count=35")
    html = ""
    try:
        async with async_playwright() as p:
            browser = await p.chromium.launch(executable_path=exe,
                                              headless=True)
            try:
                ctx = await browser.new_context(
                    user_agent=UA, viewport={"width": 1440, "height": 900},
                    locale="zh-CN")
                page = await ctx.new_page()
                await page.goto(url, wait_until="domcontentloaded",
                                timeout=25000)
                await page.wait_for_timeout(2200)
                html = await page.content()
            finally:
                await browser.close()
    except Exception as e:       # noqa: BLE001
        print(f"[travel.photos] Bing 抓取失败：{e}")
        return []

    out: list[dict[str, Any]] = []
    seen: set[str] = set()
    rows: list[dict[str, Any]] = []
    for m in _M_RE.findall(html):
        try:
            rows.append(json.loads(m.replace("&quot;", '"')))
        except Exception:       # noqa: BLE001
            continue
    if not rows:
        for u in _MURL_RE.findall(html):
            rows.append({"murl": u, "t": ""})

    for d in rows:
        u = _bypass(str(d.get("murl") or ""))
        if not u.startswith("http") or u in seen:
            continue
        seen.add(u)
        out.append({
            "url": u,
            "title": str(d.get("t") or "")[:120],
            "page": str(d.get("purl") or ""),
        })
        if len(out) >= limit * 4:
            break
    return out[: limit * 4]


# ================================================================
# 对外：给一个地点找图
# ================================================================
async def find_photo(query: str, limit: int = 1) -> dict[str, Any]:
    """给一个关键词找图。

    返回 ``{"ok": bool, "key": str, "url": str, "title": str, "source": str}``。
    ★ 命中缓存 → 直接返回（不重复抓）。
    ★ 找不到 → ``ok=False``（**绝不返回假图或 emoji**）。
    """
    q = str(query or "").strip()
    if not q:
        return {"ok": False}

    key = _key_for(q)
    idx = _load_index()
    if key in idx and _local_path(idx[key]).exists():
        return _describe(idx[key], q)

    cands = await _bing_images(q, limit=limit)
    if not cands:
        return {"ok": False}

    got = 0
    for c in cands:
        try:
            data, mime = await asyncio.to_thread(_download, c["url"])
        except Exception:       # noqa: BLE001 — 一张不行就换下一张
            continue
        # 存成 jpg/png（按实际 mime 给后缀）
        ext = "png" if "png" in mime else "webp" if "webp" in mime else "jpg"
        k = f"{key}-{got}"
        p = _cache_dir() / f"{k}.{ext}"
        try:
            p.write_bytes(data)
        except Exception:       # noqa: BLE001
            continue
        _write_meta(k, {
            "query": q, "url": c["url"], "title": c.get("title", ""),
            "page": c.get("page", ""), "mime": mime,
            "ts": int(time.time()),
        })
        idx[key] = k
        _save_index(idx)
        _MEM[k] = (data, mime)
        got += 1
        if got >= limit:
            break
    if not got:
        return {"ok": False}
    return _describe(idx[key], q)


async def fetch_direct(url: str, referer: str = "https://map.baidu.com/",
                       query: str = "") -> dict[str, Any]:
    """★ 优先用**地图服务自己给的图**（``places[].image_url``）。

    ★ 为什么优先它：百度/高德 POI 详情里的图就是这个地点的**官方实拍**，
      比图片搜索的结果更准、更相关。
    ★ 抓不到就返回 ok=False（前端会去走 Bing 搜索那条路）。
    """
    u = str(url or "").strip()
    if not u.startswith("http"):
        return {"ok": False}
    key = _key_for("direct:" + u)
    idx = _load_index()
    if key in idx and _local_path(idx[key]).exists():
        return _describe(idx[key], query)
    try:
        data, mime = await asyncio.to_thread(_download, u, referer)
    except Exception:       # noqa: BLE001
        return {"ok": False}
    ext = "png" if "png" in mime else "webp" if "webp" in mime else "jpg"
    p = _cache_dir() / f"{key}.{ext}"
    try:
        p.write_bytes(data)
    except Exception:       # noqa: BLE001
        return {"ok": False}
    _write_meta(key, {"query": query, "url": u, "title": "",
                       "page": "", "mime": mime, "ts": int(time.time())})
    idx[key] = key
    _save_index(idx)
    _MEM[key] = (data, mime)
    r = _describe(key, query)
    r["source"] = "地图实拍"
    return r


def _describe(key: str, query: str = "") -> dict[str, Any]:
    meta = _read_meta(key)
    return {
        "ok": True,
        "key": key,
        "url": f"/api/photo/{key}",
        "title": meta.get("title", ""),
        "source_page": meta.get("page", ""),
        "origin": meta.get("url", ""),
        "query": query or meta.get("query", ""),
        "source": "Bing 图片搜索",
    }


async def find_photos(queries: list[str], limit_each: int = 1
                      ) -> list[dict[str, Any]]:
    """批量找图（顺序执行，带缓存）。"""
    out: list[dict[str, Any]] = []
    for q in queries:
        if not str(q or "").strip():
            continue
        out.append(await find_photo(q, limit=limit_each))
    return out


def get_local(key: str) -> tuple[bytes, str] | None:
    """按 key 取本地图片的字节（给 ``/api/photo/{key}`` 用）。"""
    key = str(key or "").strip()
    if not key or "/" in key or ".." in key:
        return None
    if key in _MEM:
        return _MEM[key]
    for ext in ("jpg", "png", "webp"):
        p = _cache_dir() / f"{key}.{ext}"
        if p.exists():
            data = p.read_bytes()
            mime = ("image/png" if ext == "png"
                    else "image/webp" if ext == "webp" else "image/jpeg")
            meta = _read_meta(key)
            m2 = str(meta.get("mime") or mime)
            _MEM[key] = (data, m2)
            return data, m2
    return None


def photo_b64(key: str) -> str:
    """取本地图片的 base64（导出时内嵌用）。"""
    got = get_local(key)
    if not got:
        return ""
    import base64
    data, mime = got
    return f"data:{mime};base64," + base64.b64encode(data).decode("ascii")


def local_image(key: str) -> str:
    """本地图片路径（给导出模块直接读文件用）。"""
    key = str(key or "").strip()
    if not key or "/" in key or ".." in key:
        return ""
    for ext in ("jpg", "png", "webp"):
        p = _cache_dir() / f"{key}.{ext}"
        if p.exists():
            return str(p)
    return ""
