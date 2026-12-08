"""新闻讯息 · 出报流水线。

流程：
    读底稿 → 清洗旧品牌字样 → 渲染 A3 横版 HTML → 存工作台统一库 → 落盘

底稿来源优先级：
    1. `data/news/content-<date>.json`（工作台自己的，本次跑批写在这里）
    2. `hub/modules/news/assets/content-*.json`（迁入的存量底稿）

热榜优先读库（`news_hotlist`），没有再读 `hot-<date>.json`。
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from hub import db

from . import paths, store
from .render import neutralize_deep, render_html, save_html


def _first_url(links: list[dict[str, Any]] | None, fallback: str = "") -> str:
    """从来源链接列表里取第一个 http 链接（作为稿条的原文地址）。"""
    for ln in (links or []):
        if not isinstance(ln, dict):
            continue
        u = str(ln.get("url") or "").strip()
        if u.startswith("http"):
            return u
    f = str(fallback or "").strip()
    return f if f.startswith("http") else ""


def _find_content(header_date: str) -> Path | None:
    """按报头日找底稿 JSON。"""
    cands = [
        paths.DATA_DIR / f"content-{header_date}.json",
        paths.ASSETS_DIR / f"content-{header_date}.json",
    ]
    for c in cands:
        if c.exists():
            return c
    # 兜底：assets 里任意一份 content-*.json
    alls = sorted(paths.ASSETS_DIR.glob("content-*.json"))
    return alls[0] if alls else None


def _find_hot(header_date: str) -> dict[str, Any]:
    """热榜：先读库，再退回 JSON 文件。"""
    rows = store.hotlist_of(header_date)
    if rows:
        out: dict[str, Any] = {"weibo": [], "zhihu": []}
        for r in rows:
            out.setdefault(r["platform"], []).append({
                "position": r["position"],
                "title": r["title"],
                "url": r["url"],
                "heat": r["heat"] or "",
                "heat_num": r["heat_num"],
            })
        return out
    p = paths.LEGACY_DIR / f"hot-{header_date}.json"
    if not p.exists():
        p = paths.ASSETS_DIR / f"hot-{header_date}.json"
    if p.exists():
        h = json.loads(p.read_text(encoding="utf-8"))
        return {"weibo": h.get("weibo", []), "zhihu": h.get("zhihu", [])}
    return {"weibo": [], "zhihu": []}


# 底稿栏目 → 版面版位（老素材池用的是栏目名，新版面用版位名）
_IMG_SLOT_ALIAS = {
    "china": "domestic",
    "intl": "world",
    "affairs": "affairs",
    "market": "extra1",
}


def _read_json(p: Path) -> dict[str, Any]:
    try:
        return json.loads(p.read_text(encoding="utf-8")) or {}
    except (OSError, json.JSONDecodeError):
        return {}


def _find_images(header_date: str) -> dict[str, Any]:
    """配图表 = 兜底素材池 + 当期抓取的真实新闻配图（后者优先）。

    兜底池是老素材里挑出来的真实照片（标注「资料图」），保证每个版位都有图；
    当期抓到的新闻分享图按版位覆盖上去，这样既不会缺图，也不会全是旧图。
    """
    merged: dict[str, Any] = {}
    for p in (paths.DATA_DIR / "images-default.json",):
        for k, v in _read_json(p).items():
            if not isinstance(v, dict) or not v.get("file"):
                continue
            info = dict(v)
            info.setdefault("source_label", "资料图")
            merged[_IMG_SLOT_ALIAS.get(k, k)] = info

    for p in (paths.DATA_DIR / f"images-{header_date}.json",
              paths.ASSETS_DIR / f"images-{header_date}.json"):
        for k, v in _read_json(p).items():
            if isinstance(v, dict) and v.get("file"):
                merged[k] = dict(v)
    return merged


def build_ticker(content: dict[str, Any]) -> dict[str, Any]:
    """已停用：报头不再放股票行情条。

    行情数据现在只在「市场行情」版位用正规表格呈现（按涨跌幅排序）。
    这个函数保留为空壳，避免外部脚本 import 时报错。
    """
    return {"rows": [], "weather": {}}


def items_from_content(content: dict[str, Any]) -> list[dict[str, Any]]:
    """把底稿拆成 news_items 的行。"""
    out: list[dict[str, Any]] = []
    imgs = content.get("_images") or {}

    def add(section: str, slot: int, it: dict[str, Any], **extra: Any) -> None:
        out.append({
            "section": section,
            "slot": slot,
            "kicker": extra.get("kicker", ""),
            "title": it.get("title", ""),
            "subtitle": "",
            "body": extra.get("body", it.get("body", "")),
            "observation": it.get("obs", ""),
            "note": it.get("note", ""),
            "source_text": it.get("src", ""),
            "source_links": it.get("src_links") or [],
            "image_file": extra.get("image_file", ""),
            "image_caption": extra.get("image_caption", ""),
            # ★ 顶层 url 必须从 src_links 里取第一个可用的原文链接 ——
            #   之前硬编码成 ""，导致渲染层 `_src_line()` 拿不到 url，
            #   稿条末尾的来源只能渲染成纯文本，**点不进原文**。
            "url": _first_url(it.get("src_links") or [], it.get("url") or ""),
        })

    hl = content.get("headline") or {}
    if hl:
        add("headline", 0, hl, kicker=hl.get("kicker", ""),
            body="\n\n".join(hl.get("body", [])))
    for i, t in enumerate(content.get("brief") or []):
        add("brief", i, _as_item(t))
    for i, t in enumerate(content.get("wire") or []):
        add("wire", i, _as_item(t))
    for i, f in enumerate(content.get("secondary") or content.get("focus") or []):
        add("secondary", i, f)
    for sec in ("china", "tech", "finance", "intl", "life"):
        for i, it in enumerate(content.get(sec) or []):
            add(sec, i, it)
    for i, (a, b) in enumerate(content.get("figures") or []):
        add("figures", i, {"title": a, "body": b})
    for i, (a, b) in enumerate(content.get("method") or []):
        add("method", i, {"title": a, "body": b})
    mk = content.get("market") or {}
    for i, r in enumerate(mk.get("rows") or []):
        add("market", i, {"title": r[0], "body": f"{r[1]}  {r[2]}  {r[3]}"
                          if len(r) >= 4 else " ".join(map(str, r))})
    return out


def generate(header_date: str | None = None, *,
             hot_n: int = 12,
             note: str = "") -> dict[str, Any]:
    """跑一次出报。返回结果摘要。"""
    paths.ensure_dirs()
    run_id = store.start_run()
    try:
        content_path = _find_content(header_date or "")
        if content_path is None:
            raise FileNotFoundError("找不到采集底稿 content-<date>.json")

        content = neutralize_deep(
            json.loads(content_path.read_text(encoding="utf-8")))
        hdate = str(content.get("header_date") or header_date or "")

        content["_hot"] = _find_hot(hdate)
        images_map = _find_images(hdate)
        # 来源不再单独成块：每条新闻末尾自带极小来源链接，
        # news_sources 表仍写入（供检索/统计用），但版面不渲染来源索引。
        sources = _from_links(content)

        html = render_html(content, hot_n=hot_n, images_map=images_map)

        out_html = paths.issue_html_path(hdate)
        save_html(html, out_html)

        # 版面出图（PNG + A3 PDF）；失败不影响出报本身
        png_path = ""
        png_bytes = 0
        try:
            from .make_shots import render as _render_shots
            png = paths.SHOTS_DIR / f"day-{hdate}-a3.png"
            pdf = paths.SHOTS_DIR / f"day-{hdate}-a3.pdf"
            _render_shots(out_html, png, pdf)
            if png.exists():
                png_path = str(png)
                png_bytes = png.stat().st_size
        except Exception as e:          # noqa: BLE001
            print(f"[news] ⚠️  出图失败（不影响出报）：{e}")

        issue_id = store.upsert_issue(
            header_date=hdate,
            title="新闻讯息",
            html=html,
            issue_no=str(content.get("issue_no", "")),
            window=str(content.get("window", "")),
            subtitle="",
            source_count=int(content.get("source_count", 0)),
            png_path=png_path,
            png_bytes=png_bytes,
            layout="a3-landscape",
            status="published",
        )

        n_items = store.replace_items(issue_id, build_items(content, images_map))
        n_src = store.replace_sources(issue_id, sources)

        hot_rows = content["_hot"].get("weibo", []) + content["_hot"].get("zhihu", [])
        for plat in ("weibo", "zhihu"):
            rows = content["_hot"].get(plat) or []
            # 采不到就**保留库里已有的热榜**，绝不拿空列表去覆盖（会误删历史数据）
            if rows:
                store.replace_hotlist(hdate, plat, rows, issue_id)

        provider, model = "", ""
        try:
            from .ai_helper import last_ai_info
            provider, model = last_ai_info()
        except Exception:               # noqa: BLE001
            pass

        store.finish_run(run_id, status="ok", issue_id=issue_id,
                         items_count=n_items, hot_count=len(hot_rows),
                         sources_count=n_src, ai_provider=provider, ai_model=model,
                         note=note or f"底稿 {content_path.name}")

        db.log_event(f"新闻讯息出报：{hdate}（{n_items} 条目 / {n_src} 来源）",
                     category="news")

        return {
            "ok": True,
            "issue_id": issue_id,
            "date": hdate,
            "html_path": str(out_html),
            "html_bytes": out_html.stat().st_size,
            "items": n_items,
            "sources": n_src,
            "hot": len(hot_rows),
            "layout": "a3-landscape",
        }
    except Exception as e:              # noqa: BLE001
        store.finish_run(run_id, status="failed", error=str(e))
        db.log_event(f"新闻讯息出报失败：{e}", level="error", category="news")
        raise


def _as_item(x: Any) -> dict[str, Any]:
    """brief / wire 的条目可能是纯字符串，也可能是带来源的 dict。"""
    if isinstance(x, dict):
        return {
            "title": x.get("title") or x.get("text") or "",
            "body": "",
            "src": x.get("source", ""),
            "src_links": ([{"label": x.get("source", ""), "url": x.get("url", "")}]
                          if x.get("url") else []),
        }
    return {"title": str(x), "body": ""}


def build_items(content: dict[str, Any],
                images_map: dict[str, Any]) -> list[dict[str, Any]]:
    items = build_items_from_content(content)
    # 给每类条目挂上该栏配图
    for it in items:
        sec = it["section"]
        info = (images_map or {}).get(sec) or {}
        if info.get("file"):
            it["image_file"] = info["file"]
            it["image_caption"] = info.get("caption", "")
    return items


def build_items_from_content(content: dict[str, Any]) -> list[dict[str, Any]]:
    return items_from_content(content)


def _from_links(content: dict[str, Any]) -> list[dict[str, Any]]:
    """从底稿的 src_links 汇总来源清单。"""
    from .collector import collect_sources
    return collect_sources(content)
