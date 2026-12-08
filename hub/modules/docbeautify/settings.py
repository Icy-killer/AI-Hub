"""文档美化 · 生成设置（篇幅长度 / 追加配图）。

**为什么单独一个模块**
----------------------
用户诉求里明确了两件事：
  1. 各类文档要能设置**长度**（pptx 页数 / docx 字数 / xlsx 数据行 / html 章节数）
  2. 要能选择**是否追加配图**，配图走**本地模型**（imagegen 模块）

这两件事横跨「前端参数 → 服务端校验 → 引擎裁剪 → 配图落盘」四层，
散在 server.py / engine.py 里会互相纠缠，所以单独放一个模块，
只做三件事：
  - **规范化**：把前端传来的任意值夹到合法范围（默认值 + 上限保护）
  - **裁剪**：按格式把 ``pages`` 裁到目标长度
  - **配图**：调用本地出图模型，给页面插图

★ 上限保护是这个模块存在的主要理由：不能让用户选 500 页把机器跑死。
"""
from __future__ import annotations

import asyncio
import json
import os
import re
import shutil
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

from . import paths as db_paths


# ================================================================
# 一、默认值与上限
# ================================================================
# ★ 每种格式一套「长度档位」。key 是前端传的短名，value 是参数。
#   min/max 是**硬边界** —— 超出的一律夹回边界，不是报错。
LENGTH_PRESETS: dict[str, dict[str, Any]] = {
    "pptx": {
        # 页数
        "default": "p10",
        "options": [
            {"key": "p6",  "label": "精简 6 页",  "pages": 6},
            {"key": "p10", "label": "标准 10 页", "pages": 10},
            {"key": "p15", "label": "详版 15 页", "pages": 15},
            {"key": "p20", "label": "完整 20 页", "pages": 20},
        ],
        "min": 3, "max": 30,
    },
    "docx": {
        # 字数区间（上下界）
        "default": "w1500",
        "options": [
            {"key": "w800",  "label": "精简 800–1500 字", "min_words": 800,  "max_words": 1500},
            {"key": "w1500", "label": "标准 1500–3000 字", "min_words": 1500, "max_words": 3000},
            {"key": "w3000", "label": "详版 3000 字以上",  "min_words": 3000, "max_words": 6000},
        ],
        "min": 300, "max": 20000,
    },
    "xlsx": {
        # 数据行数
        "default": "r50",
        "options": [
            {"key": "r20",  "label": "精简 20 行",  "rows": 20},
            {"key": "r50",  "label": "标准 50 行",  "rows": 50},
            {"key": "r200", "label": "详版 200 行", "rows": 200},
            {"key": "r500", "label": "全量 500 行", "rows": 500},
        ],
        "min": 5, "max": 1000,
    },
    "html": {
        # 章节数
        "default": "s6",
        "options": [
            {"key": "s3", "label": "精简 3 章", "sections": 3},
            {"key": "s6", "label": "标准 6 章", "sections": 6},
            {"key": "s10", "label": "详版 10 章", "sections": 10},
        ],
        "min": 1, "max": 30,
    },
}

# 配图风格（写实 / 简约 / 图解）
ILLUSTRATION_STYLES: dict[str, dict[str, str]] = {
    "realistic": {"label": "写实", "suffix": "photorealistic, realistic lighting, high detail, professional photography"},
    "simple":    {"label": "简约", "suffix": "minimal flat illustration, clean vector-like shapes, lots of negative space, soft palette"},
    "diagram":   {"label": "图解", "suffix": "infographic style diagram, isometric elements, labeled shapes, clean layout, explanatory"},
}

# 配图数量（每个「单元」几张：pptx=每页 / docx=每章 / xlsx=每表 / html=每章）
ILLUSTRATION_COUNTS = [
    {"key": 0, "label": "不配图"},
    {"key": 1, "label": "1 张"},
    {"key": 2, "label": "2 张"},
]

# 配图引擎档位（imagegen 的 tier）
# ★ "swift" = Z-Image Turbo 8 步（本机实测 1024² 约 198 秒）
#   "standard" = FLUX 24 步（约 8 分钟）。文档场景要的是「有张图就行」，
#   所以默认走 swift —— 但仍然给用户选。
ILLUSTRATION_TIERS = [
    {"key": "swift",    "label": "极速（Z-Image）", "engine": "zimage", "steps": 8,  "cfg": 4.0},
    {"key": "standard", "label": "标准（FLUX）",     "engine": "flux",   "steps": 24, "cfg": 1.0},
]

# imagegen 模块端口
IMAGEGEN_PORT = 8916
# 单张配图最长等待（秒）。超过就降级。
# ★ 2026-12-02：从 420 提高到 900。
#   实测：Z-Image Turbo 要加载 6.2GB 的 unet + qwen clip，
#   本机首次加载 + 8 步采样，**单张就要 3~5 分钟**；
#   队列里有别的任务时更慢。420 秒会频繁超时 → 全部降级成占位块。
IMAGE_TIMEOUT = 900
# 整个配图环节最长等待（秒）—— 防止 20 页 × 2 张把请求拖到天荒地老
IMAGE_BUDGET = 900


# ================================================================
# 二、规范化（默认值 + 上限保护）
# ================================================================
def _clamp(v: float, lo: float, hi: float) -> float:
    return max(lo, min(hi, v))


def normalize_length(fmt: str, raw: Any) -> dict[str, Any]:
    """把前端传来的长度参数规范化成一个「目标值 + 档位」。

    返回 ``{"preset": key, "target": int, "label": str, ...}``
    """
    spec = LENGTH_PRESETS.get(fmt) or LENGTH_PRESETS["pptx"]
    key = str(raw or spec["default"])
    opts = {o["key"]: o for o in spec["options"]}
    opt = opts.get(key)
    if opt is None:
        # 未知档位 → 回落到默认档
        key = spec["default"]
        opt = opts[key]
    out: dict[str, Any] = {"preset": key, "label": opt["label"]}
    if "pages" in opt:
        out["target"] = int(_clamp(opt["pages"], spec["min"], spec["max"]))
    elif "min_words" in opt:
        out["min_words"] = int(_clamp(opt["min_words"], spec["min"], spec["max"]))
        out["max_words"] = int(_clamp(opt["max_words"], spec["min"], spec["max"]))
        out["target"] = out["max_words"]
    elif "rows" in opt:
        out["target"] = int(_clamp(opt["rows"], spec["min"], spec["max"]))
    elif "sections" in opt:
        out["target"] = int(_clamp(opt["sections"], spec["min"], spec["max"]))
    return out


def normalize_illustrations(raw: Any) -> dict[str, Any]:
    """规范化配图设置。

    ``raw`` 形如 ``{"enabled": true, "count": 1, "style": "realistic",
    "tier": "swift"}``
    """
    raw = raw if isinstance(raw, dict) else {}
    enabled = bool(raw.get("enabled"))
    try:
        count = int(raw.get("count") or 0)
    except (TypeError, ValueError):
        count = 0
    count = max(0, min(2, count))
    style = str(raw.get("style") or "realistic")
    if style not in ILLUSTRATION_STYLES:
        style = "realistic"
    tier = str(raw.get("tier") or "swift")
    tiers = {t["key"]: t for t in ILLUSTRATION_TIERS}
    if tier not in tiers:
        tier = "swift"
    return {
        "enabled": enabled and count > 0,
        "count": count,
        "style": style,
        "style_label": ILLUSTRATION_STYLES[style]["label"],
        "tier": tier,
        "tier_label": tiers[tier]["label"],
        "engine": tiers[tier]["engine"],
        "steps": tiers[tier]["steps"],
        "cfg": tiers[tier]["cfg"],
    }


def normalize_settings(fmt: str, raw: Any) -> dict[str, Any]:
    """整体规范化（前端一次传两个键）。"""
    raw = raw if isinstance(raw, dict) else {}
    return {
        "length": normalize_length(fmt, raw.get("length")),
        "illustrations": normalize_illustrations(raw.get("illustrations")),
    }


def length_meta() -> dict[str, Any]:
    """给前端的元信息（有哪些格式、每种有哪些档位、配图怎么选）。"""
    return {
        "length": {
            fmt: {
                "default": spec["default"],
                "min": spec["min"],
                "max": spec["max"],
                "options": [
                    {"key": o["key"], "label": o["label"]} for o in spec["options"]
                ],
            }
            for fmt, spec in LENGTH_PRESETS.items()
        },
        "illustrations": {
            "styles": [
                {"key": k, "label": v["label"]} for k, v in ILLUSTRATION_STYLES.items()
            ],
            "counts": ILLUSTRATION_COUNTS,
            "tiers": [
                {"key": t["key"], "label": t["label"]} for t in ILLUSTRATION_TIERS
            ],
            "imagegen_port": IMAGEGEN_PORT,
            "note": "配图走本机 imagegen 的扩散模型（Z-Image / FLUX），"
                    "不出网、不消耗任何额度；模型不可用时自动降级为纯色占位块。",
        },
    }


# ================================================================
# 三、长度裁剪
# ================================================================
def _page_words(page: dict[str, Any]) -> int:
    """一页正文字数（只算真的有信息量的字段）。

    ★ 2026-12-02：表格和图表也计入。
      之前只统计 lead/bullets/steps/kpis，
      而 docx 的实际字数**大头在表格里** ——
      导致「精简 800 字」和「详版 3000 字」出来的文件几乎一样长
      （实测 1880 vs 1919）。
    """
    n = 0
    n += len(str(page.get("lead") or ""))
    for b in (page.get("bullets") or []):
        n += len(str(b.get("head") or "")) + len(str(b.get("text") or ""))
    for st in (page.get("steps") or []):
        n += len(str(st.get("text") or ""))
    for k in (page.get("kpis") or []):
        n += len(str(k.get("name") or "")) + len(str(k.get("value") or ""))
    # 表格
    for tb in (page.get("tables") or []):
        for row in (tb.get("rows") or []):
            for cell in (row if isinstance(row, list) else []):
                n += len(str(cell))
        n += len(str(tb.get("title") or ""))
    # 图表（分类名 + 系列名 + 数值）
    for ch in (page.get("charts") or []):
        n += len(str(ch.get("title") or ""))
        for c in (ch.get("categories") or []):
            n += len(str(c))
        for se in (ch.get("series") or []):
            n += len(str(se.get("name") or ""))
            n += len(str(se.get("values") or []))
    return n


def _trim_pages_to_count(pages: list[dict[str, Any]],
                          target: int) -> list[dict[str, Any]]:
    """把页面数裁到 target。

    ★ 裁剪策略：**永远保留封面页和结论页**（那是汇报的骨架），
      从中间裁。中间的页不足就少几页，不去编内容。
    """
    if not pages:
        return pages
    if len(pages) <= target:
        return pages
    if target <= 0:
        return []
    keep_idx: list[int] = []
    head = 1 if pages and pages[0].get("kind") == "cover" else 0
    tail = 1 if len(pages) > 1 and pages[-1].get("kind") == "conclusion" else 0
    middle = list(range(head, len(pages) - tail))
    budget = max(0, target - head - tail)
    if budget <= 0:
        return [pages[0]] if head else pages[:target]
    # 中间页按「均匀取」而不是「从头砍」—— 砍头部会丢掉背景章节
    step = len(middle) / budget
    picked = [middle[int(i * step)] for i in range(budget)]
    picked = sorted(set(picked))
    keep_idx = ([0] if head else []) + picked + ([len(pages) - 1] if tail else [])
    return [pages[i] for i in keep_idx]


def _trim_tables_to_rows(pages: list[dict[str, Any]],
                          max_rows: int) -> list[dict[str, Any]]:
    """把表格总行数裁到 max_rows（Excel 输出用）。

    ★ 2026-12-04 新增 —— 之前**被调用但从未定义**，
      导致 Excel（xlsx）生成 100% 抛 NameError → 接口 500。
      → 单元测试当时只测了 pptx/docx，没覆盖到。

    裁剪策略：
      · 逐页累加表格行数，超了就停（后面的页不再放表格）
      · 单页表格本身就超标的 → **只裁这一页的行**，不留半截
      · 没有表格的页原样保留（Excel 还会放结论/说明）
    """
    if not pages or max_rows <= 0:
        return pages
    out: list[dict[str, Any]] = []
    used = 0
    for page in pages:
        tb = page.get("table")
        if not isinstance(tb, dict):
            out.append(page)
            continue
        rows = tb.get("rows") or []
        header = tb.get("header") or []
        n = len(rows)
        if n == 0:
            out.append(page)
            continue
        left = max_rows - used
        if left <= 0:
            # 预算用完 → 这一页的表格留空表头（结构在，内容不超）
            new_tb = dict(tb)
            new_tb["rows"] = []
            new_page = dict(page)
            new_page["table"] = new_tb
            out.append(new_page)
            continue
        if n <= left:
            out.append(page)
            used += n
        else:
            new_tb = dict(tb)
            new_tb["rows"] = rows[:left]
            new_page = dict(page)
            new_page["table"] = new_tb
            out.append(new_page)
            used += left
    return out


def _shrink_pages_by_words(pages: list[dict[str, Any]],
                           min_words: int, max_words: int) -> list[dict[str, Any]]:
    """按字数区间裁剪正文。

    ★ 2026-12-02 重写。原来这版有三个问题（实测）：
      1. 预算被**前面的页吃光** → 后面的页正文全清空，
         档位越大反而越短（w800→1565 / w1500→1174 / w3000→1009）。
      2. 只统计 lead/bullets/steps/kpis，
         不含表格和图表 —— 而 docx 字数大头在表格里。
      3. 早退条件 `total <= max_words` 用的是「可裁内容」，
         和用户要的「最终字数」不是一回事。

    现在的做法：
      · 统计**每页的总字数**（含表格/图表/KPI/标题）
      · 按比例算出「每页该留多少字」
      · 每页**独立**按自己的额度裁（不会被前面的页吃光）
      · 尽量保留每页的骨架（标题、至少一条 bullet、一行表头）
    """
    if not pages:
        return pages

    # ---- 每页总字数 ----
    page_words = [max(1, _page_words(pg)) for pg in pages]
    total = sum(page_words)
    target = max(1, int(max_words))

    if total <= target:
        # 已经够短了 —— 但仍可能超上限（min_words 是下限不是上限，
        # 这里只看上限）。不裁。
        return pages

    # ---- 预算分配：每页按「字数占比」分，但设下限保证骨架 ----
    out: list[dict[str, Any]] = []
    # 每页至少保留的字数（骨架：标题 + 一条 bullet + 表头）
    MIN_PER_PAGE = 60

    for pg, pw in zip(pages, page_words):
        new_page = dict(pg)
        quota = max(MIN_PER_PAGE, int(target * pw / total))
        budget = quota

        # 1) lead
        lead = str(new_page.get("lead") or "")
        if lead:
            keep = min(len(lead), budget)
            new_page["lead"] = lead[:keep]
            budget -= keep

        # 2) bullets：head 优先，正文其次
        bullets = []
        for b in (new_page.get("bullets") or []):
            nb = dict(b)
            head = str(nb.get("head") or "")
            text = str(nb.get("text") or "")
            hk = min(len(head), max(0, budget))
            nb["head"] = head[:hk]
            budget -= hk
            tk = min(len(text), max(0, budget))
            nb["text"] = text[:tk]
            budget -= tk
            bullets.append(nb)
        if bullets:
            new_page["bullets"] = bullets

        # 3) 表格：按剩余预算砍行（表头一定留）
        tables = []
        for tb in (new_page.get("tables") or []):
            tb = dict(tb)
            rows = list(tb.get("rows") or [])
            kept = []
            for row in rows:
                cells = row if isinstance(row, list) else []
                cost = sum(len(str(c)) for c in cells)
                if kept and cost > budget:
                    break
                kept.append(row)
                budget -= cost
            tb["rows"] = kept or rows[:1]
            tables.append(tb)
        if tables:
            new_page["tables"] = tables

        # 4) steps
        steps = []
        for st in (new_page.get("steps") or []):
            ns = dict(st)
            t = str(ns.get("text") or "")
            k = min(len(t), max(0, budget))
            ns["text"] = t[:k]
            budget -= k
            steps.append(ns)
        if steps:
            new_page["steps"] = steps

        # 5) 图表：分类和数值同步裁
        charts = []
        for ch in (new_page.get("charts") or []):
            ch = dict(ch)
            cats = list(ch.get("categories") or [])
            if cats:
                cost = sum(len(str(c)) for c in cats)
                if cost > budget:
                    keep_n = max(1, int(len(cats) * budget / max(1, cost)))
                    ch["categories"] = cats[:keep_n]
                    new_series = []
                    for se in (ch.get("series") or []):
                        se = dict(se)
                        se["values"] = list(se.get("values") or [])[:keep_n]
                        new_series.append(se)
                    ch["series"] = new_series
                    budget = 0
            charts.append(ch)
        if charts:
            new_page["charts"] = charts

        out.append(new_page)

    return out


def apply_length(pages: list[dict[str, Any]], fmt: str,
                 length: dict[str, Any]) -> list[dict[str, Any]]:
    """按格式把 pages 裁到目标长度。"""
    if not pages:
        return pages
    fmt = (fmt or "pptx").lower()
    if fmt == "pptx":
        return _trim_pages_to_count(pages, int(length.get("target") or 10))
    if fmt == "html":
        # html 一个 section 一章 → 页数 = 章节数
        return _trim_pages_to_count(pages, int(length.get("target") or 6))
    if fmt == "docx":
        return _shrink_pages_by_words(pages,
                                      int(length.get("min_words") or 0),
                                      int(length.get("max_words") or 0))
    if fmt == "xlsx":
        return _trim_tables_to_rows(pages, int(length.get("target") or 50))
    return pages


# ================================================================
# 四、配图（本地扩散模型）
# ================================================================
def _imagegen_base() -> str:
    return f"http://127.0.0.1:{IMAGEGEN_PORT}"


def _http_json(url: str, payload: dict[str, Any],
               timeout: float = 30.0) -> dict[str, Any]:
    data = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(url, data=data,
                                 headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8"))


def _http_get_json(url: str, timeout: float = 15.0) -> dict[str, Any]:
    with urllib.request.urlopen(url, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8"))


def imagegen_available() -> bool:
    """imagegen 服务在不在。"""
    try:
        _http_get_json(_imagegen_base() + "/api/comfy", timeout=4.0)
        return True
    except Exception:       # noqa: BLE001
        return False


def _prompt_for_page(page: dict[str, Any], style: str, index: int) -> str:
    """给一页写一条出图提示词。

    ★ 只用**页面上真的有的信息**（标题 / 导语首句），
      不编造情节 —— 配图只是氛围，不能凭空造事实。
    """
    title = str(page.get("title") or "").strip()
    lead = str(page.get("lead") or "").strip()
    if lead == "原文未提及":
        lead = ""
    head = lead[:60] if lead else ""
    base = (f"A presentation illustration for a Chinese business report slide. "
            f"Subject: {title}. {head}. "
            f"Style: {ILLUSTRATION_STYLES.get(style, ILLUSTRATION_STYLES['realistic'])['suffix']}. "
            f"Composition: 16:9, single clear focal subject, no text, no words, no letters, "
            f"no watermark, generic corporate illustration.")
    return base


def _placeholder_png(path: Path, label: str = "") -> int:
    """降级用的纯色占位块（不依赖 PIL 也能写出一个合法 PNG）。"""
    try:
        from PIL import Image, ImageDraw
        w, h = 1024, 576
        im = Image.new("RGB", (w, h), (238, 241, 244))
        d = ImageDraw.Draw(im)
        # 斜纹 + 一条主色带，视觉上是个「有意的占位」而不是坏图
        for x in range(-h, w, 46):
            d.line([(x, h), (x + h, 0)], fill=(228, 233, 238), width=18)
        d.rectangle([0, h - 58, w, h], fill=(18, 185, 106))
        if label:
            try:
                d.text((28, h - 44), label[:60], fill=(255, 255, 255))
            except Exception:       # noqa: BLE001 —— 默认字体可能没有中文字形
                pass
        path.parent.mkdir(parents=True, exist_ok=True)
        im.save(path)
        return path.stat().st_size
    except Exception:       # noqa: BLE001
        # 连 PIL 都没有 → 写一个 1x1 的最小合法 PNG
        import base64
        png = base64.b64decode(
            "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg==")
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(png)
        return len(png)


def _download_image(url: str, dest: Path) -> int:
    with urllib.request.urlopen(url, timeout=120) as r:
        data = r.read()
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_bytes(data)
    return len(data)


async def _generate_one(base: str, prompt: str, ill: dict[str, Any],
                         dest: Path, timeout: float) -> tuple[bool, str]:
    """出一张图。返回 (成功?, 说明)。"""
    payload = {
        "mode": "t2i",
        "prompt": prompt,
        "negative": "text, watermark, logo, blurry, distorted, extra fingers, "
                   "lowres, jpeg artifacts, signature, chinese characters",
        "engine": ill["engine"],
        "steps": ill["steps"],
        "cfg": ill["cfg"],
        "width": 1024,
        "height": 576,
        "seed": 0,
        "style_id": "",
    }
    # ★ 2026-12-02：改用**异步 job 接口**（/api/generate/job + 轮询）。
    #   原因：同步 /api/generate 会一直挂到出图完成，本机 Z-Image 要 3~5 分钟，
    #   加上队列积压很容易超过 HTTP 超时 → 全部降级成占位块。
    #   异步接口立刻返回 job_id，能拿到真实进度，也不会把连接吊死。
    try:
        res = await asyncio.to_thread(_http_json, base + "/api/generate/job",
                                      payload, 60)
    except Exception as e:       # noqa: BLE001
        return False, f"出图接口不可用：{e}"[:120]
    if not res.get("ok"):
        return False, str(res.get("error") or "出图失败")[:120]
    job_id = res.get("job_id") or res.get("id")
    if not job_id:
        # 老接口没有 job_id → 退回同步
        try:
            res = await asyncio.to_thread(_http_json, base + "/api/generate",
                                          payload, timeout + 60)
        except Exception as e:   # noqa: BLE001
            return False, f"出图接口不可用：{e}"[:120]
        if not res.get("ok"):
            return False, str(res.get("error") or "出图失败")[:120]
        src = (res.get("file_path") or res.get("path") or
               res.get("output") or res.get("file") or "")
        if not src:
            return False, "出图没有返回产物路径"
        src_path = Path(src)
        if not src_path.exists():
            return False, f"出图产物不存在：{src}"
        try:
            shutil.copyfile(src_path, dest)
        except Exception as e:   # noqa: BLE001
            return False, f"复制产物失败：{e}"[:120]
        return True, src_path.name

    # ---- 轮询 job ----
    deadline = time.time() + timeout
    src = ""
    while time.time() < deadline:
        await asyncio.sleep(3)
        try:
            j = await asyncio.to_thread(
                _http_get_json, base + f"/api/job?id={job_id}", 20)
        except Exception:       # noqa: BLE001
            continue
        # imagegen 的 /api/job 返回 {"job": {...}}
        # ★ 实际结构（读 hub/modules/imagegen/jobs.py 确认）：
        #   status: queued / running / ok / error / cancelled
        #   result: {..., "file_path": "本地路径"}
        jj = j.get("job") if isinstance(j.get("job"), dict) else j
        st = str(jj.get("status") or "").lower()
        if st == "ok":
            res_j = jj.get("result") if isinstance(jj.get("result"), dict) else {}
            src = (res_j.get("file_path") or res_j.get("path") or
                   res_j.get("output") or res_j.get("file") or "")
            if not src:
                return False, "出图完成但没有返回产物路径"
            break
        if st in ("error", "failed", "fail", "cancelled"):
            return False, str(jj.get("error") or jj.get("stage")
                              or "出图失败")[:120]
    else:
        return False, f"出图超时（{int(timeout)}s）"

    src_path = Path(src)
    if not src_path.exists():
        return False, f"出图产物不存在：{src}"
    try:
        shutil.copyfile(src_path, dest)
    except Exception as e:       # noqa: BLE001
        return False, f"复制产物失败：{e}"[:120]
    return True, src_path.name


async def generate_illustrations(pages: list[dict[str, Any]],
                                 ill: dict[str, Any],
                                 out_dir: Path,
                                 on_step: Any = None) -> dict[str, Any]:
    """给页面配图。

    ★ 降级链：
      1. 本地扩散模型（imagegen / ComfyUI）
      2. 出图失败 → 纯色占位块（不阻塞流程）
      3. imagegen 服务整个不在 → 全用占位块，并在结果里标注

    返回 ``{"ok": bool, "count": int, "degraded": bool, "note": str,
    "files": [...]}``
    """
    out_dir.mkdir(parents=True, exist_ok=True)
    res: dict[str, Any] = {"ok": True, "count": 0, "degraded": False,
                           "note": "", "files": [], "failed": 0}
    if not ill.get("enabled") or not pages:
        return res

    base = _imagegen_base()
    alive = await asyncio.to_thread(imagegen_available)
    if not alive:
        res["degraded"] = True
        res["note"] = (f"本机出图服务（imagegen, 端口 {IMAGEGEN_PORT}）没在运行，"
                       "已用纯色占位块代替。")
        count = ill.get("count") or 0
        for i, page in enumerate(pages):
            for k in range(count):
                fn = out_dir / f"illus_{i + 1:02d}_{k + 1}.png"
                try:
                    _placeholder_png(fn, str(page.get("title") or "配图"))
                    res["files"].append(str(fn))
                    res["count"] += 1
                except Exception:       # noqa: BLE001
                    pass
        return res

    # 只给「值得配图」的页配：封面和纯标题页不配
    targets = [(i, p) for i, p in enumerate(pages)
               if p.get("kind") not in ("cover", "conclusion")]
    if not targets:
        targets = list(enumerate(pages))
    count = ill.get("count") or 0
    per_page = max(1, min(count, 2))
    # 总数封顶：每页 2 张 × 30 页 = 60 张，本机太慢 → 封到 8 张
    max_total = 8
    total = 0

    for idx, (pi, page) in enumerate(targets):
        if total >= max_total:
            res["note"] = (f"配图数量达到本机安全上限 {max_total} 张，"
                           "其余页面按纯文字排版。")
            break
        for k in range(per_page):
            if total >= max_total:
                break
            fn = out_dir / f"illus_{pi + 1:02d}_{k + 1}.png"
            prompt = _prompt_for_page(page, ill.get("style", "realistic"), idx)
            if on_step:
                on_step(f"第 {pi + 1} 页配图 {k + 1}/{per_page}", total, max_total)
            try:
                ok, note = await asyncio.wait_for(
                    _generate_one(base, prompt, ill, fn, IMAGE_TIMEOUT),
                    timeout=IMAGE_TIMEOUT)
            except asyncio.TimeoutError:
                ok, note = False, "出图超时"
            except Exception as e:       # noqa: BLE001
                ok, note = False, str(e)[:120]
            if ok:
                res["files"].append(str(fn))
                res["count"] += 1
                total += 1
            else:
                # 单张失败 → 占位块，不中断整批
                res["failed"] += 1
                res["degraded"] = True
                try:
                    _placeholder_png(fn, str(page.get("title") or "配图"))
                    res["files"].append(str(fn))
                except Exception:       # noqa: BLE001
                    pass
                if not res["note"]:
                    res["note"] = f"部分配图生成失败（{note}），已用占位块代替。"

    if res["degraded"] and not res["note"]:
        res["note"] = "部分配图生成失败，已用占位块代替。"
    return res


# ================================================================
# 五、把配图挂到页面上（供引擎渲染）
# ================================================================
def attach_illustrations(pages: list[dict[str, Any]],
                          files: list[str]) -> list[dict[str, Any]]:
    """把生成的图片按页挂上去（``page["images"] = [路径, …]``）。"""
    by_page: dict[int, list[str]] = {}
    for f in files:
        m = re.search(r"illus_(\d+)_", os.path.basename(f))
        if not m:
            continue
        by_page.setdefault(int(m.group(1)), []).append(f)
    out: list[dict[str, Any]] = []
    for i, page in enumerate(pages, start=1):
        p = dict(page)
        imgs = by_page.get(i) or []
        if imgs:
            p["images"] = imgs
        out.append(p)
    return out
