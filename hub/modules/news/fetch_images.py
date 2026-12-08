#!/usr/bin/env python3
"""新闻讯息 · 配图采集（真实新闻配图）。

从当期底稿里挑出若干**真实报道链接**，逐条抓 `og:image`，下载后做有效性校验
（尺寸 / 比例 / 体积 / 去重），落到 `assets/images/`，再写一份
`data/news/images-<date>.json` 供渲染层按版位取图。

设计取舍：
  · 只要**真图**：抓不到就跳过，不为凑数生成装饰图；渲染层有占位兜底。
  · 版位优先：头版主图 > 要闻 > 国际 > 科技 > 财经 > 生活 > 备用版位。
  · 有版权风险意识：只取新闻站公开的分享图，落本地仅用于本期内部版面，
    图说下面标注来源站名。
  · 不做网络代理/绕过：请求失败就换下一条候选，不重试同一主机超过 2 次。

用法：
    ~/AI-Hub/.venv/bin/python -m hub.modules.news.fetch_images --date 2026-11-26
    ~/AI-Hub/.venv/bin/python -m hub.modules.news.fetch_images        # 最新底稿
"""
from __future__ import annotations

import argparse
import hashlib
import io
import json
import re
import sys
from pathlib import Path
from typing import Any
from urllib.parse import urljoin, urlparse

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
    __package__ = "hub.modules.news"

from hub.modules.news import paths   # noqa: E402

UA = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
      "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36")

# 版位顺序：越靠前越重要（头版主图先取）
SLOT_ORDER = ["headline", "domestic", "world", "tech", "finance", "life",
              "extra1", "extra2"]

# 版位 → 底稿栏目（按此顺序取候选文章链接）
SLOT_SECTIONS: dict[str, tuple[str, ...]] = {
    "headline": ("headline", "china", "finance"),
    "domestic": ("china", "finance"),
    "world": ("intl",),
    "tech": ("tech", "china"),
    "finance": ("finance", "china"),
    "life": ("life", "china"),
    "extra1": ("china", "intl", "tech", "finance"),
    "extra2": ("life", "finance", "tech", "china"),
}

# 已知客户端渲染（服务端 HTML 里没有 og:image）的站：排到最后再试
JS_ONLY_HOSTS = {"www.ithome.com", "www.cls.cn", "www.douyin.com",
                 "search.bilibili.com", "www.toutiao.com"}

# 分享图不是新闻照片、而是「社交卡片截图」的站：直接不用（版面会像贴截图）
CARD_ONLY_HOSTS = {"aihot.news"}

# 主机 → 来源站名（图说标注用）
HOST_LABEL = {
    "view.inews.qq.com": "腾讯新闻",
    "inews.qq.com": "腾讯新闻",
    "www.thepaper.cn": "澎湃新闻",
    "www.ithome.com": "IT之家",
    "www.cls.cn": "财联社",
    "sputniknews.cn": "俄罗斯卫星通讯社",
    "aihot.news": "AI 热讯",
    "www.toutiao.com": "今日头条",
    "www.douyin.com": "抖音热点",
}

# 明显是站标 / 分享默认图，不要
_BAD_IMG_HINT = ("logo", "share-default", "focusnewssmall", "default.jpg",
                 "avatar", "icon", "qrcode", "placeholder")

MIN_BYTES = 18_000
MIN_W = 560
ASPECT_RANGE = (0.55, 2.9)


def _session():
    import requests
    s = requests.Session()
    s.headers.update({
        "User-Agent": UA,
        "Accept": "text/html,application/xhtml+xml,image/*,*/*;q=0.8",
        "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.6",
    })
    return s


def _candidates(content: dict[str, Any], slot: str) -> list[dict[str, str]]:
    """某个版位的候选文章（url + 标题 + 站名）。"""
    out: list[dict[str, str]] = []
    for sec in SLOT_SECTIONS.get(slot, ()):
        v = content.get(sec)
        items = [v] if isinstance(v, dict) else (v or [])
        for it in items:
            if not isinstance(it, dict):
                continue
            title = str(it.get("title") or "").strip()
            for ln in (it.get("src_links") or []):
                url = str(ln.get("url") or "").strip()
                if not url.startswith("http"):
                    continue
                host = urlparse(url).netloc
                out.append({
                    "url": url,
                    "title": title,
                    "host": host,
                    "label": HOST_LABEL.get(host, host.replace("www.", "")),
                })
    # 去重（同一 url 只留一次），保持栏目优先顺序
    seen: set[str] = set()
    uniq: list[dict[str, str]] = []
    for c in out:
        if c["url"] in seen:
            continue
        seen.add(c["url"])
        uniq.append(c)

    # 按主机轮转（round-robin）：避免开头全是同一个站的条目，
    # 一被 403 就把这一版位的候选全耗光。
    by_host: dict[str, list[dict[str, str]]] = {}
    for c in uniq:
        by_host.setdefault(c["host"], []).append(c)
    hosts = sorted(
        (h for h in by_host if h not in CARD_ONLY_HOSTS),
        key=lambda h: (h in JS_ONLY_HOSTS, h))
    rr: list[dict[str, str]] = []
    while any(by_host[h] for h in hosts):
        for h in hosts:
            if by_host[h]:
                rr.append(by_host[h].pop(0))
    return rr


_OG_PATTERNS = [
    re.compile(r'<meta[^>]+property=["\']og:image["\'][^>]+content=["\']([^"\']+)', re.I),
    re.compile(r'<meta[^>]+content=["\']([^"\']+)["\'][^>]+property=["\']og:image["\']', re.I),
    re.compile(r'<meta[^>]+name=["\']twitter:image["\'][^>]+content=["\']([^"\']+)', re.I),
]
_ALT_PATTERNS = [
    re.compile(r'<meta[^>]+property=["\']og:image:alt["\'][^>]+content=["\']([^"\']+)', re.I),
]


def _meta(html: str, pats: list[re.Pattern[str]]) -> str:
    for p in pats:
        m = p.search(html)
        if m:
            return m.group(1).strip()
    return ""


def _ok_image(data: bytes) -> tuple[bool, int, int, str]:
    """校验图片：真图、够大、比例正常。返回 (ok, w, h, why)。"""
    if len(data) < MIN_BYTES:
        return False, 0, 0, f"too small ({len(data)}B)"
    try:
        from PIL import Image
        im = Image.open(io.BytesIO(data))
        im.load()
        w, h = im.size
        fmt = im.format or ""
    except Exception as e:                      # noqa: BLE001
        return False, 0, 0, f"unreadable ({e})"
    if fmt not in ("JPEG", "PNG", "WEBP"):
        return False, w, h, f"format {fmt}"
    if w < MIN_W:
        return False, w, h, f"narrow {w}px"
    ar = w / max(h, 1)
    if not (ASPECT_RANGE[0] <= ar <= ASPECT_RANGE[1]):
        return False, w, h, f"aspect {ar:.2f}"
    return True, w, h, "ok"


def _save_jpg(data: bytes, dest: Path) -> tuple[int, int]:
    """统一压成 JPEG（限宽 1600），返回 (w, h)。"""
    from PIL import Image
    im = Image.open(io.BytesIO(data))
    if im.mode not in ("RGB", "L"):
        im = im.convert("RGB")
    if im.width > 1600:
        im = im.resize((1600, round(im.height * 1600 / im.width)), Image.LANCZOS)
    dest.parent.mkdir(parents=True, exist_ok=True)
    im.save(dest, "JPEG", quality=86, optimize=True, progressive=True)
    return im.size


def fetch_for_slot(s, content: dict[str, Any], slot: str,
                   used_hash: set[str], used_url: set[str],
                   blocked_hosts: set[str] | None = None,
                   max_try: int = 12) -> dict[str, Any] | None:
    """给一个版位抓一张真图。抓不到返回 None。"""
    blocked_hosts = blocked_hosts if blocked_hosts is not None else set()
    tries = 0
    for cand in _candidates(content, slot):
        if tries >= max_try:
            break
        if cand["url"] in used_url or cand["host"] in blocked_hosts:
            continue
        tries += 1
        try:
            r = s.get(cand["url"], timeout=14)
            if r.status_code != 200 or not r.text:
                blocked_hosts.add(cand["host"])
                continue
            page = r.text
            img = _meta(page, _OG_PATTERNS)
            alt = _meta(page, _ALT_PATTERNS)
            if not img:
                # 这个站的列表页/详情页没有分享图，后面的也不用试了
                blocked_hosts.add(cand["host"])
                continue
            img = urljoin(cand["url"], img)
            if any(h in img.lower() for h in _BAD_IMG_HINT):
                continue
            ir = s.get(img, timeout=20, headers={"Referer": cand["url"]})
            if ir.status_code != 200:
                continue
            data = ir.content
            ok, w, h, why = _ok_image(data)
            if not ok:
                continue
            h8 = hashlib.sha256(data).hexdigest()[:16]
            if h8 in used_hash:
                continue
            dest = paths.IMAGES_DIR / f"news-{slot}-{h8[:8]}.jpg"
            _save_jpg(data, dest)
            used_hash.add(h8)
            used_url.add(cand["url"])
            caption = (alt or cand["title"]).strip()
            caption = re.sub(r"\s+", " ", caption)[:120]
            return {
                "file": dest.name,
                "caption": caption,
                "source_label": cand["label"],
                "source_url": cand["url"],
                "width": w,
                "height": h,
                "credits": f"{cand['label']} · {ir.headers.get('Content-Type', 'image/jpeg')}",
            }
        except Exception:                       # noqa: BLE001
            continue
    return None


def build(date: str = "") -> dict[str, Any]:
    """跑一次配图采集，返回版位 → 配图 的映射，并落盘 JSON。"""
    content_path = paths.DATA_DIR / f"content-{date}.json"
    if not content_path.exists():
        content_path = paths.ASSETS_DIR / f"content-{date}.json"
    if not content_path.exists():
        cands = sorted(paths.DATA_DIR.glob("content-*.json"))
        if not cands:
            raise FileNotFoundError("找不到底稿 content-<date>.json")
        content_path = cands[-1]

    content = json.loads(content_path.read_text(encoding="utf-8"))
    hdate = str(content.get("header_date") or date or "")
    s = _session()
    used_hash: set[str] = set()
    used_url: set[str] = set()
    blocked: set[str] = set()

    out: dict[str, Any] = {}
    for slot in SLOT_ORDER:
        info = fetch_for_slot(s, content, slot, used_hash, used_url, blocked)
        if info:
            out[slot] = info
            print(f"  ✅ {slot:10s} {info['file']}  {info['source_label']}")
        else:
            print(f"  ⚠️  {slot:10s} 未取到可用配图")

    paths.DATA_DIR.mkdir(parents=True, exist_ok=True)
    dest = paths.DATA_DIR / f"images-{hdate}.json"
    dest.write_text(json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")
    return {"date": hdate, "images": out, "path": str(dest)}


def main() -> int:
    ap = argparse.ArgumentParser(description="新闻讯息 · 配图采集")
    ap.add_argument("--date", default="")
    args = ap.parse_args()
    paths.ensure_dirs()
    res = build(args.date)
    print(f"\n配图 {len(res['images'])} 张 → {res['path']}")
    return 0 if len(res["images"]) >= 6 else 1


if __name__ == "__main__":
    raise SystemExit(main())
