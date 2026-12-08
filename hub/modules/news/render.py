"""新闻讯息 · 报纸版式渲染（A3 横版 · 多版）。

**v7 版式重做**

旧版是一张超长 A3（实测 4789px ≈ 4.3 张 A3）把所有板块一路往下堆，
左主栏堆到 8 屏、右栏三块塞在顶上，视觉上就是「乱」。

新版改成**真正的报纸**：一期多版，每版一张 A3 横版（420×297mm），
每版有版序、有版名、有页码，打印时按版分页。

    第 1 版  头版   报头 + 头条主稿（配主图）+ 3 条次头条 + 提要/电讯右栏 + 通栏图
    第 2 版  要闻   3 栏流：国内 + 国际按重要度混排
    第 3 版  产经   3 栏流：财经 + 科技 + 市场行情表
    第 4 版  生活   3 栏流：生活文体 + 数据面板 + 方法与边界 + 热榜

**分页机制**

在 Python 侧把「块」（栏头 / 稿条 / 配图 / 表格 / 热榜…）按估算高度算好，
先按「一页 = 3 栏 × 1015px」切页，再在页内按等高分栏（报纸的分栏平衡）。
所以每页都是固定高度、不会因为内容多寡把版式撑破；
打印时 `<section class="page">` 一个接一个 `page-break-after: always`。

**视觉层级**（五级字号阶梯）

    报头 60 ▸ 主稿 40 ▸ 次头条 19 ▸ 栏头 16.5 ▸ 条目标题 13.6 ▸ 正文 12.2
    ▸ 图说 10 ▸ 来源 9.4

**来源处理**

不再有「来源索引」板块。每一条新闻末尾挂一个**极小**的来源链接：
    腾讯新闻    ← 9.4px，浅灰 #A39A8A，无下划线，hover 才出现下划线
配图的图说后面同样挂极小的来源标注。
"""
from __future__ import annotations

import html as H
import math
import re
from typing import Any

from .paths import TEMPLATE_DIR

# 报头品牌：中性，不带任何特定视角的专名
BRAND_TITLE = "新闻讯息"
BRAND_EN = "News Briefing"

TEMPLATE_CSS = TEMPLATE_DIR / "a3-landscape.css"

# ---------------------------------------------------------------- 版面几何
# 下面这些数字**必须与 templates/a3-landscape.css 保持一致**，
# 否则估算出来的栏高与实际渲染不符（会溢出或留大片空白）。
PAPER_W = 1585                  # 纸面宽（略小于 A3 的 1587px，防打印溢出一页）
PAGE_H = 1120                   # 纸面高（略小于 A3 的 1123px）
PAD_X = 28
PAD_TOP = 14
PAD_BOT = 10
CONTENT_W = PAPER_W - 2 * PAD_X          # 1529
N_COLS = 3
COL_W = CONTENT_W / N_COLS               # ≈509.7
COL_INNER = COL_W - 23                   # ≈486.7（中间/右栏扣 padding + 栏线）
COL_CAP = 1025                           # 单栏可装高度（实测校准）
PAGE_BODY_H = PAGE_H - PAD_TOP - PAD_BOT - 34 - 26   # ≈1036

# 下面这些数字是**用 Playwright 实测校准**过的（不是拍脑袋估的）：
#   .item.mini 实测 35.4px（h4 17.6 + 来源行 14.8 + 内边距/边框 5）
#   .sechead 实测 36.6px + 底距 8 = 44.6
#   .rank 19px · .hh 22px+4 · .meth 行 20px · .tb 行 18.5px · .dl 行 19.3px
FS_BODY, LH_BODY = 12.2, 1.55
FS_TITLE, LH_TITLE = 13.6, 1.34
FS_MINI, LH_MINI = 12.6, 1.40
SRC_H = 14.8              # 稿条末尾的极小来源行（margin 3 + 行高 11.8）
MINI_EXTRA = 9.0          # 简讯：padding 4 + border 1 + margin 4
ITEM_EXTRA = 18.5         # 稿条：padding 7 + border 1 + margin 7 + 标题下距 3
HEAD_H = 45.0             # 栏头（上下线 + 底距）
SUB_GAP = 16.0            # 栏头在栏中段的额外上距


def esc(s: Any) -> str:
    return H.escape(str(s if s is not None else ""), quote=False)


def escq(s: Any) -> str:
    """属性值转义（双引号也要转）。"""
    return H.escape(str(s if s is not None else ""), quote=True)


def load_css() -> str:
    """读取 A3 横版样式表。"""
    return TEMPLATE_CSS.read_text(encoding="utf-8")


# ---------------------------------------------------------------- 文字度量
def _units(text: str) -> float:
    """把文本折算成「汉字宽度」数：ASCII 约半角，CJK 全角。"""
    u = 0.0
    for ch in text:
        u += 0.52 if ord(ch) < 128 else 1.0
    return u


def _lines(text: str, width: float, fs: float) -> int:
    """估算一段文字在给定栏宽下占几行。"""
    if not text:
        return 0
    cpl = max(4, int(width // fs))
    return max(1, math.ceil(_units(text) / cpl))


def _text_h(text: str, width: float, fs: float, lh: float) -> float:
    return _lines(text, width, fs) * fs * lh


# ---------------------------------------------------------------- 配图
def image_url(file_name: str) -> str:
    """配图文件 → 可访问的 URL（绝对路径，避免不同路由下相对路径 404）。"""
    if not file_name:
        return ""
    name = str(file_name).replace("\\", "/").rsplit("/", 1)[-1]
    return f"/img/{name}"


# 配图兜底：任何 <img> 加载失败 → 换成占位块，图说保留，绝不留破图图标。
# 注意：这段脚本必须放在 <head>（早于 <body> 里的图片解析），否则 error 事件会漏。
FALLBACK_JS = r"""
(function(){
  function broken(t){
    if(!t || t.tagName!=='IMG' || t.dataset.handled) return;
    t.dataset.handled='1';
    t.classList.add('img-fallback');
    var f=t.closest('figure');
    if(!f || f.querySelector('.fig-missing')) return;
    var box=t.parentNode;
    var d=document.createElement('div');
    d.className='fig-missing';
    d.textContent='配图暂不可用';
    if(box && box.classList && box.classList.contains('frame')){
      box.innerHTML='';
      box.appendChild(d);
      box.style.height='auto';
    } else {
      t.style.display='none';
      box.insertBefore(d,t);
    }
  }
  document.addEventListener('error',function(e){broken(e.target);},true);
  window.addEventListener('load',function(){
    Array.prototype.forEach.call(document.images,function(im){
      if(im.complete && im.naturalWidth===0) broken(im);
    });
  });
})();
"""


# 屏幕等比缩放：纸面是 A3 固定 1585px 宽，屏幕视口通常只有 1440~1512px。
# 屏幕上按视口宽度把纸面等比缩小（CSS zoom，排版级缩放，
# 内部栏宽/字号/分页全不变），打印时 @media print 复位成 1:1。
# 缩放比写进 CSS 变量 --paper-zoom，.page 用 zoom: var(--paper-zoom, 1)。
PAPER_ZOOM_JS = r"""
(function(){
  var PAPER_W = 1585;          /* 纸面宽（与 templates/a3-landscape.css 一致） */
  var MARGIN = 16;             /* 左右留白（.page 的 margin-left/right 各 8px） */
  function fit(){
    var vw = Math.max(document.documentElement.clientWidth || 0,
                      window.innerWidth || 0);
    if(!vw) return;
    var z = (vw - MARGIN) / PAPER_W;
    if(z > 1) z = 1;           /* 视口比纸还宽 → 不放大，保持 1:1 */
    if(z < 0.35) z = 0.35;     /* 再窄也不至于看不清 */
    document.documentElement.style.setProperty('--paper-zoom', String(z));
  }
  fit();
  window.addEventListener('resize', fit);
  window.addEventListener('orientationchange', fit);
  if(window.ResizeObserver){
    new ResizeObserver(fit).observe(document.documentElement);
  }
})();
"""


def _pick_img(images_map: dict[str, Any] | None, slot: str,
              used: set[str] | None = None) -> dict[str, Any] | None:
    """按版位取配图，取不到就顺着兜底链换一个版位。

    ``used`` 是已用过的文件名集合：优先挑**没用过**的图。
    ★ 2026-11-30：全都用过了就返回 None（**不再复用**）。
      原来会退回去重复用同一张 —— 版面上出现三遍一模一样的
      「活力之源·青年所向」节目截图，非常难看。
    """
    im = images_map or {}
    chain = {
        "headline": ("headline", "extra1", "domestic"),
        "domestic": ("domestic", "headline", "extra1"),
        "world": ("world", "extra2", "intl"),
        "tech": ("tech", "extra1", "extra2"),
        "finance": ("finance", "extra2", "extra1"),
        "life": ("life", "affairs", "extra2"),
        "banner": ("banner", "extra2", "extra1"),
    }.get(slot, (slot,))
    for k in chain:
        info = im.get(k) or {}
        fname = str(info.get("file") or "")
        if not fname:
            continue
        if used is not None and fname in used:
            continue
        return info
    return None


def _fig_html(info: dict[str, Any], cls: str = "fig-std") -> str:
    """配图（图框定高 + 图说 + 极小来源标注）。"""
    url = image_url(info.get("file", ""))
    cap = esc(info.get("caption", ""))
    src = esc(info.get("source_label", "") or info.get("source", ""))
    fig_src = f'<span class="figsrc">{src}</span>' if src else ""
    fig_txt = f'<span class="figtxt">{cap}</span>' if cap else ""
    return (
        f'<figure class="fig {cls}">'
        f'<div class="frame"><img src="{escq(url)}" '
        f'alt="{escq(cap or "新闻配图")}" loading="eager"></div>'
        f'<figcaption>{fig_txt}{fig_src}</figcaption>'
        f'</figure>'
    )


# 图框高度（与 CSS 保持一致）→ 块高 = 图框 + 边框 2 + 图说上距 4 + 图说行 + 底距 8
# ★ 2026-11-30：fig-std 132→190、fig-wide 132→224。
#   132px 出来是「压扁的横条」，看不出画面；190px 接近 16:9，图才有存在感。
FRAME_H = {"fig-hero": 296, "fig-std": 190, "fig-wide": 224}


def _blk_fig(images_map: dict[str, Any] | None, slot: str,
             cls: str = "fig-std",
             used: set[str] | None = None) -> dict[str, Any] | None:
    info = _pick_img(images_map, slot, used)
    if not info:
        return None
    cap_lines = max(1, _lines(str(info.get("caption") or ""), COL_INNER, 10))
    h = FRAME_H[cls] + 2 + 4 + cap_lines * 13.8 + 8
    if used is not None:
        used.add(str(info.get("file") or ""))
    return {"html": _fig_html(info, cls), "h": h, "kind": "fig"}


# ---------------------------------------------------------------- 块构造
def _blk(html: str, h: float, kind: str = "", head: bool = False) -> dict[str, Any]:
    return {"html": html, "h": h, "kind": kind, "head": head}


def sechead(no: str, zh: str, en: str, rd: str, on: bool = False) -> dict[str, Any]:
    h = HEAD_H + (SUB_GAP if on else 0)
    html = (f'<div class="sechead{" on" if on else ""}">'
            f'<span class="no">{esc(no)}</span><h2>{esc(zh)}</h2>'
            f'<span class="en">{esc(en)}</span>'
            f'<span class="rd">{esc(rd)}</span></div>')
    return _blk(html, h, "head", head=True)


def _src_line(it: dict[str, Any], cls: str = "src") -> str:
    """稿条末尾的**极小**来源链接（9.4px 浅灰、无下划线，hover 才出现下划线）。"""
    label = esc(it.get("source") or "")
    url = str(it.get("url") or "")
    if not label:
        return ""
    if url.startswith("http"):
        inner = (f'<a href="{escq(url)}" target="_blank" '
                 f'rel="noopener noreferrer">{label}</a>')
    else:
        inner = f"<span>{label}</span>"
    return f'<div class="{cls}">{inner}</div>'


def _item(it: dict[str, Any]) -> dict[str, Any]:
    title = str(it.get("title") or "")
    body = str(it.get("body") or "").strip()
    src = _src_line(it)

    if not body:
        # 无摘要 → 简讯式一行（标题 + 极小来源），节省版面也更像报纸
        h = (_text_h(title, COL_INNER, FS_MINI, LH_MINI)
             + (SRC_H if src else 0) + MINI_EXTRA)
        html = (f'<div class="item mini"><h4>{esc(title)}</h4>{src}</div>')
        return _blk(html, h, "item")

    h = (_text_h(title, COL_INNER, FS_TITLE, LH_TITLE)
         + 3
         + _text_h(body, COL_INNER, FS_BODY, LH_BODY)
         + (SRC_H if src else 0) + ITEM_EXTRA)
    html = (f'<div class="item"><h4>{esc(title)}</h4>'
            f'<p>{esc(body)}</p>{src}</div>')
    return _blk(html, h, "item")


def _market_table(mk: dict[str, Any]) -> dict[str, Any]:
    """行情表。

    空列自动隐藏（比如行情源没给代码，就只排「名称 / 市场 / 涨跌」），
    免得整列都是「—」看起来像坏了。
    """
    heads = list(mk.get("headers") or ["名称", "代码", "市场", "涨跌"])
    rows = [r for r in (mk.get("rows") or []) if len(r) >= 4]

    def col_empty(idx: int) -> bool:
        return all(str(r[idx]).strip() in ("", "—", "-") for r in rows)

    keep = [i for i in range(min(len(heads), 4)) if not col_empty(i)]
    if not keep:
        keep = [0]

    head = "".join(f"<th>{esc(heads[i])}</th>" for i in keep)
    body = ""
    for r in rows:
        cells = ""
        for i in keep:
            v = str(r[i])
            if i == len(keep) - 1 or heads[i] == "涨跌":
                cls = ("up" if v.startswith("+") or v[:1].isdigit()
                       else "down" if v.startswith("-") else "n")
            else:
                cls = "nw" if i == 0 else "n"
            cells += f'<td class="{cls}">{esc(v)}</td>'
        body += f"<tr>{cells}</tr>"

    note = str(mk.get("note") or "")
    src = esc(mk.get("source") or "")
    url = str(mk.get("url") or "")
    src_html = (f'<div class="src"><a href="{escq(url)}" target="_blank" '
                f'rel="noopener noreferrer">{src}</a>'
                f'<span class="dot">·</span>{esc(note)}</div>'
                if url else f'<div class="src"><span>{esc(note)}</span></div>')
    html = f'<table class="tb"><tr>{head}</tr>{body}</table>{src_html}'
    h = 23 + len(rows) * 18.5 + 18
    return _blk(html, h, "table")


def _dl_block(figures: list[list[str]]) -> dict[str, Any]:
    body = "".join(f'<dt>{esc(a)}</dt><dd>{esc(b)}</dd>' for a, b in figures)
    return _blk(f'<dl class="dl">{body}</dl>', len(figures) * 19.3 + 4, "dl")


def _meth_block(method: list[list[str]]) -> dict[str, Any]:
    body = "".join(f'<div class="mrow"><span>{esc(a)}</span>'
                   f'<span>{esc(b)}</span></div>' for a, b in method)
    return _blk(f'<div class="meth">{body}</div>', len(method) * 20 + 4, "meth")


def _hot_block(hot: dict[str, Any], platform: str, label: str,
               source: str, n: int) -> dict[str, Any]:
    lst = hot.get(platform) if isinstance(hot.get(platform), list) else []
    out = ""
    cnt = 0
    for x in lst[:n]:
        out += (f'<div class="rank"><i>{esc(x.get("position", ""))}</i>'
                f'<b>{esc(x.get("title", ""))}</b></div>')
        cnt += 1
    if not cnt:
        out = '<div class="rank"><i>—</i><b>窗口内未检索到</b></div>'
        cnt = 1
    html = (f'<div class="hh">{esc(label)}<em>{esc(source)}</em></div>{out}')
    return _blk(html, 26 + cnt * 19, "hot")


# ---------------------------------------------------------------- 分栏 / 分页
def _fill_cols(p: list[dict[str, Any]], hard: float,
               ncols: int) -> list[list[dict[str, Any]]]:
    """把一串块按顺序装进 ncols 栏，前 ncols-1 栏各装到 hard 为止。

    最后一栏吃余量（可能超 hard，由调用方决定是否把尾部块挪到下一页）。
    栏头不单独留在栏底：换栏判断时把「栏头 + 紧随的稿条」当成一组。
    """
    cols: list[list[dict[str, Any]]] = [[] for _ in range(ncols)]
    c = 0
    ch = 0.0
    for i, b in enumerate(p):
        group = b["h"]
        if b.get("head") and i + 1 < len(p):
            group += p[i + 1]["h"]
        if c < ncols - 1 and ch > 0 and (ch + b["h"] > hard or ch + group > hard):
            c += 1
            ch = 0.0
        cols[c].append(b)
        ch += b["h"]
    return cols


def _rebalance(cols: list[list[dict[str, Any]]], hard: float,
               target: float) -> None:
    """页内再平衡：把下一栏开头的块往前挪一栏，只要「更接近均分值且不超硬上限」。

    栏块高度参差不齐（热榜、行情表、配图都是大块），只按阈值切栏会留下
    「一栏半空、一栏顶满」的观感，这个后处理专门治它。
    """
    for i in range(len(cols) - 1):
        while cols[i + 1]:
            nxt = cols[i + 1][0]
            h_now = sum(x["h"] for x in cols[i])
            if (h_now + nxt["h"] <= hard
                    and abs(h_now + nxt["h"] - target) < abs(h_now - target)):
                cols[i].append(cols[i + 1].pop(0))
            else:
                break


def _paginate(blocks: list[dict[str, Any]],
              cap: float = COL_CAP,
              ncols: int = N_COLS) -> list[list[list[dict[str, Any]]]]:
    """块 → [[页1 的 3 栏], [页2 的 3 栏], …]。

    硬约束：**任何一栏的估算高度 ≤ cap**（否则内容会被纸面裁掉）。
    在这个前提下每页尽量装满，只有最后一页是半页。
    尾部栏超限时，把该页末尾的块挪到下一页（不会溢出，也不会留一栏空白）。
    """
    if not blocks:
        return [[[] for _ in range(ncols)]]

    hard = cap * 0.97                    # 单栏硬上限（留 3% 余量）
    n = len(blocks)
    # ★ 2026-11-30 改：分页数按「每页装满」算，而不是按总量均分。
    #   原来 npages = ceil(total / (hard*ncols))，再把 page_limit 压到
    #   total/npages*1.03 —— 结果最后几页只装了一半，页脚留一大片空白。
    #   现在 page_limit 直接用满栏容量：**页页装满**，最后页自然收尾。
    page_limit = hard * ncols
    out: list[list[list[dict[str, Any]]]] = []
    i = 0
    while i < n:
        # ① 本页最多能装到哪（按顺序累加）
        total = 0.0
        j = i
        while j < n and total + blocks[j]["h"] <= page_limit:
            total += blocks[j]["h"]
            j += 1
        j = max(j, i + 1)

        # ② 分栏：装满的页按硬上限铺满，最后一页按均分值平衡（不留半空栏）
        while True:
            total = sum(b["h"] for b in blocks[i:j])
            limit = min(hard, total / ncols * 1.05)
            cols = _fill_cols(blocks[i:j], limit, ncols)
            _rebalance(cols, hard, limit)
            heights = [sum(b["h"] for b in col) for col in cols]
            if heights[-1] <= hard or j - i <= 1:
                break
            overflow = heights[-1] - hard
            moved = 0.0
            while j - i > 1 and moved < overflow:
                moved += blocks[j - 1]["h"]
                j -= 1
        out.append(cols)
        i = j
    return out


# ---------------------------------------------------------------- 页
def _page_head(no: int, total: int, name: str, en: str,
               date: str, note: str = "") -> str:
    toc = f"{no} / {total}"
    return (
        '<div class="page-head">'
        f'<span class="pno">第 {no} 版</span>'
        f'<span class="pname">{esc(name)}</span>'
        f'<span class="pen">{esc(en)}</span>'
        f'<span class="ptoc">{esc(date)}{"  ·  " + esc(note) if note else ""}'
        f'  ·  {esc(toc)}</span>'
        '</div>'
    )


def _page_foot(date: str, no: int, total: int, window: str) -> str:
    return (
        '<div class="page-foot">'
        f'<span>{esc(BRAND_TITLE)} · {esc(date)} · 采集窗口 {esc(window)}</span>'
        f'<span class="r">第 {no} 版 / 共 {total} 版</span>'
        '</div>'
    )


def _masthead(c: dict[str, Any], total_pages: int) -> str:
    """报头：左日期 / 中大标题 / 右期号与信源。

    **刻意不放股票行情条**——报头是报头，行情属于「市场」版的正规表格。
    """
    date = str(c.get("header_date", ""))
    win = str(c.get("window", ""))
    return (
        '<div class="masthead">'
        '<div class="ml">'
        f'<div class="big">{esc(date)}</div>'
        f'<div>{esc(win)}</div>'
        '</div>'
        '<div class="brand">'
        f'<h1>{esc(BRAND_TITLE)}</h1>'
        f'<div class="en">{esc(BRAND_EN)} · A3 横版 · 本期 {total_pages} 版</div>'
        '</div>'
        '<div class="mr">'
        f'<div class="big">{esc(c.get("issue_no", ""))}</div>'
        f'<div>信源 <em>{esc(c.get("source_count", 0))}</em> 个 · 交叉验证</div>'
        f'<div>本期 {total_pages} 版 · 每日一报</div>'
        '</div>'
        '</div>'
    )


def _folio(c: dict[str, Any]) -> str:
    return (
        '<div class="folio">'
        '<span class="c">第 1 版 · 头版</span>'
        f'<span>{esc(c.get("hot_note", "微博 / 知乎"))}</span>'
        '<span>来源随每条新闻标注，不另设索引</span>'
        '<span class="right">版面 A3 横版 420×297mm · 打印按版分页</span>'
        '</div>'
    )


def _cover_page(c: dict[str, Any], total: int,
                images_map: dict[str, Any] | None,
                desk_page: dict[str, int] | None = None) -> str:
    """头版：报头 + 头条（通栏主图）+ 提要右栏 + 3 条次头条 + 电讯条 + 本期导读。"""
    desk_page = desk_page or {}
    date = str(c.get("header_date", ""))
    win = str(c.get("window", ""))
    P: list[str] = []
    P.append(_masthead(c, total))
    P.append(_folio(c))
    P.append('<div class="page-body page-body--cover">')

    # ── 头条 ──
    hl = c.get("headline") or {}
    P.append('<div class="cover-grid">')
    P.append('<div class="lead">')
    if hl:
        P.append(f'<div class="kicker">{esc(hl.get("kicker", "头 条"))}</div>')
        P.append(f'<h2>{esc(hl.get("title", ""))}</h2>')
        hero = _blk_fig(images_map, "headline", "fig-hero")
        if hero:
            P.append(hero["html"])
        if hl.get("deck"):
            P.append(f'<p class="deck">{esc(hl["deck"])}</p>')
        for para in (hl.get("body") or []):
            P.append(f'<p>{esc(para)}</p>')
        P.append(_src_line(hl))
    P.append('</div>')

    # ── 右栏：本期提要（等于头版的目录）──
    P.append('<div class="rail">')
    brief = c.get("brief") or []
    if brief:
        P.append('<h3>本 期 提 要</h3><ol>')
        for b in brief[:8]:
            t = b.get("title", "") if isinstance(b, dict) else str(b)
            src = b.get("source", "") if isinstance(b, dict) else ""
            tail = f'<span class="bsrc">{esc(src)}</span>' if src else ""
            P.append(f'<li>{esc(t)}{tail}</li>')
        P.append('</ol>')
    P.append('</div>')          # /rail
    P.append('</div>')          # /cover-grid

    # ── 次头条 ──
    secondary = [x for x in (c.get("secondary") or []) if x.get("title")][:3]
    if secondary:
        P.append(f'<div class="cover-sub" style="grid-template-columns:'
                 f'repeat({len(secondary)},1fr)">')
        for i, s in enumerate(secondary):
            sub = ['<div class="sub">']
            sub.append(f'<div class="lab">{esc(s.get("label", ""))}</div>')
            sub.append(f'<h4>{esc(s.get("title", ""))}</h4>')
            body = s.get("body", "")
            if body and body[:14] != s.get("title", "")[:14]:
                sub.append(f'<p>{esc(body)}</p>')
            sub.append(_src_line(s))
            sub.append('</div>')
            P.append("".join(sub))
        P.append('</div>')

    # ── 通栏电讯条 ──
    wire = c.get("wire") or []
    if wire:
        P.append('<div class="cover-wire">')
        for w in wire[:6]:
            t = w.get("text", "") if isinstance(w, dict) else str(w)
            src = w.get("source", "") if isinstance(w, dict) else ""
            url = w.get("url", "") if isinstance(w, dict) else ""
            tail = (f'<a class="wsrc" href="{escq(url)}" target="_blank" '
                    f'rel="noopener noreferrer">{esc(src)}</a>'
                    if url and src else (f'<span class="wsrc">{esc(src)}</span>'
                                         if src else ""))
            P.append(f'<div><span>快讯</span>{esc(t)}{tail}</div>')
        P.append('</div>')

    # ── 本期导读：四版导航（版序 + 版名 + 两条标题，标题带极小来源）──
    desks = [d for d in (c.get("desks") or [])
             if (d.get("items") or []) and d.get("zh")][:3]
    if desks:
        P.append('<div class="cover-nav">')
        P.append('<div class="navhead">本 期 导 读 　GUIDE</div>')
        P.append(f'<div class="navgrid" style="grid-template-columns:'
                 f'repeat({len(desks) + 1},1fr)">')
        for d in desks:
            no = desk_page.get(d.get("key", ""), 0)
            P.append('<div class="navcol">')
            P.append(f'<div class="navno">第 {no} 版</div>' if no
                     else '<div class="navno">内 版</div>')
            P.append(f'<div class="navname">{esc(d.get("zh", ""))}</div>')
            for it in (d.get("items") or [])[:2]:
                P.append('<div class="navitem">'
                         f'{esc(it.get("title", ""))}'
                         f'{_src_line(it, "src navsrc")}'
                         '</div>')
            P.append('</div>')
        # 第 4 栏：方法与来源说明（不设来源索引，这里只讲口径）
        P.append('<div class="navcol">'
                 '<div class="navno">本 期</div>'
                 '<div class="navname">方法与来源</div>'
                 '<div class="navnote">每条新闻末尾标注来源，点开可回原文；'
                 '配图取自新闻站公开分享图或资料图，图说下标注来源。'
                 '不另设索引板块。</div></div>')
        P.append('</div></div>')

    P.append('</div>')          # /page-body
    P.append(_page_foot(date, 1, total, win))
    return f'<section class="page page-cover">{"".join(P)}</section>'


def _flow_page(no: int, total: int, name: str, en: str,
               cols: list[list[dict[str, Any]]],
               c: dict[str, Any], note: str = "") -> str:
    date = str(c.get("header_date", ""))
    win = str(c.get("window", ""))
    P = [_page_head(no, total, name, en, date, note), '<div class="page-body">',
         '<div class="pg-cols">']
    for col in cols:
        P.append('<div class="pcol">')
        for b in col:
            P.append(b["html"])
        P.append('</div>')
    P.append('</div></div>')
    P.append(_page_foot(date, no, total, win))
    return f'<section class="page">{"".join(P)}</section>'


# ---------------------------------------------------------------- 各版内容块
def _desk_blocks(desk: dict[str, Any], c: dict[str, Any],
                 images_map: dict[str, Any] | None,
                 used_imgs: set[str] | None = None) -> list[dict[str, Any]]:
    """一个版的所有块（栏头 + 稿条 + 配图 + 该版独有的尾巴）。"""
    key = desk.get("key", "")
    items = desk.get("items") or []
    used = used_imgs if used_imgs is not None else set()
    B: list[dict[str, Any]] = []
    B.append(sechead({"news": "1", "biz": "2", "life": "3"}.get(key, "·"),
                     desk.get("zh", ""), desk.get("en", ""),
                     desk.get("rd", ""), on=False))

    # 配图插在这些「第 n 条之后」（n 从 1 起）
    # ★ 2026-11-30：每版配图从 2~3 张加到 3~4 张，且**跨版不重复**。
    plan: dict[int, list[dict[str, Any]]] = {}
    if key == "news":
        f1 = _blk_fig(images_map, "domestic", "fig-std", used)
        f2 = _blk_fig(images_map, "world", "fig-std", used)
        f3 = _blk_fig(images_map, "intl", "fig-std", used)
        f4 = _blk_fig(images_map, "extra1", "fig-std", used)
        if f1:
            plan[2] = [f1]
        if f2:
            plan[7] = [f2]
        if f3:
            plan[12] = [f3]
        if f4:
            plan[17] = [f4]
    elif key == "biz":
        f1 = _blk_fig(images_map, "tech", "fig-std", used)
        f2 = _blk_fig(images_map, "finance", "fig-std", used)
        f3 = _blk_fig(images_map, "banner", "fig-std", used)
        f4 = _blk_fig(images_map, "extra2", "fig-wide", used)
        if f1:
            plan[3] = [f1]
        if f2:
            plan[8] = [f2]
        if f3:
            plan[13] = [f3]
        if f4:
            plan[18] = [f4]
    else:
        f1 = _blk_fig(images_map, "life", "fig-std", used)
        f2 = _blk_fig(images_map, "affairs", "fig-std", used)
        f3 = _blk_fig(images_map, "extra2", "fig-wide", used)
        if f1:
            plan[3] = [f1]
        if f2:
            plan[8] = [f2]
        if f3:
            plan[13] = [f3]

    for i, it in enumerate(items, 1):
        B.append(_item(it))
        for extra in plan.get(i, []):
            B.append(extra)

    # ── 版尾专属块 ──
    # ★ 「市场行情」股票表**已从版面移除**（2026-11-30）。
    #   用户明确反馈：报头/版面里平铺几只股票看不懂、且破坏排版。
    #   行情数据仍保留在底稿与库里（供检索/统计），只是**不再上版面**。
    if key == "life":
        figures = c.get("figures") or []
        if figures:
            B.append(sechead("D", "数据面板", "Key Figures", "本期口径", on=True))
            B.append(_dl_block(figures))
        hot = c.get("_hot") or {}
        B.append(sechead("T", "热榜", "Trending",
                         c.get("hot_note", "微博 / 知乎"), on=True))
        B.append(_hot_block(hot, "weibo", "微博热搜", "weibotop.cn", 10))
        B.append(_hot_block(hot, "zhihu", "知乎热榜", "dataxapi.com", 10))
        method = c.get("method") or []
        if method:
            B.append(sechead("N", "本期方法与边界", "Method & Limits",
                             "口径声明", on=True))
            B.append(_meth_block(method))
    for b in B:
        b["desk"] = key
    return B


# ---------------------------------------------------------------- 旧底稿兜底
_LEGACY_DESKS: tuple[tuple[str, str, str, str, tuple[str, ...]], ...] = (
    ("news", "要闻", "Top News", "国内 · 国际 · 政务 · 社会 · 地缘",
     ("china", "intl")),
    ("biz", "产经 · 科技", "Business & Tech", "财经 · 监管 · 算力 · 模型",
     ("finance", "tech")),
    ("life", "生活 · 文体", "Life & Culture", "健康 · 文娱 · 日常 · 科普",
     ("life",)),
)


def _legacy_item(it: dict[str, Any]) -> dict[str, Any]:
    """旧版稿条 → 新版块需要的字段（来源 + 原文链接）。"""
    links = it.get("src_links") or []
    label = ""
    url = ""
    for ln in links:
        label = label or str(ln.get("label") or "")
        if not url and str(ln.get("url") or "").startswith("http"):
            url = str(ln.get("url"))
    src = str(it.get("src") or "")
    if not label and src:
        label = src.split(" · ")[0]
    return {
        "title": it.get("title", ""),
        "body": it.get("body", ""),
        "source": label,
        "url": url,
    }


def _synth_desks(c: dict[str, Any]) -> list[dict[str, Any]]:
    """老底稿（v6）没有 `desks` 字段时的兜底：按三个版合并同类项。

    这样历史存档也能用新版面重排，不会因为缺字段渲染成空报纸。
    """
    out: list[dict[str, Any]] = []
    for key, zh, en, rd, srcs in _LEGACY_DESKS:
        merged: list[dict[str, Any]] = []
        for k in srcs:
            for it in (c.get(k) or []):
                if isinstance(it, dict) and it.get("title"):
                    merged.append(_legacy_item(it))
        out.append({"key": key, "zh": zh, "en": en, "rd": rd,
                    "items": merged[:20]})
    return out


def _cut_sentence(text: str, limit: int) -> str:
    """按句号截断，不把句子砍成半句（截不到就补省略号）。"""
    t = text.strip()
    if len(t) <= limit:
        return t
    cut = t[:limit]
    m = max(cut.rfind("。"), cut.rfind("！"), cut.rfind("？"), cut.rfind("；"))
    if m >= limit * 0.5:
        return cut[:m + 1]
    return cut.rstrip("，、；：") + "…"


def _synth_secondary(c: dict[str, Any],
                     desks: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """老底稿没有 `secondary` 时，从三个版里各挑一条当次头条。

    优先挑「有正文、有原文链接」的，避免头版次头条全是光秃秃的标题。
    """
    out: list[dict[str, Any]] = []
    for d in desks:
        items = d.get("items") or []
        cand = None
        for x in items:
            body = str(x.get("body") or "")
            if len(body) >= 40 and x.get("url"):
                cand = x
                break
        if cand is None:
            cand = max(items, key=lambda x: len(str(x.get("title") or ""))) \
                if items else None
        if not cand:
            continue
        body = _cut_sentence(str(cand.get("body") or ""), 84)
        out.append({
            "label": f"{d.get('zh', '')} · FOCUS",
            "title": cand.get("title", ""),
            "body": body,
            "source": cand.get("source", ""),
            "url": cand.get("url", ""),
        })
    return out


# ---------------------------------------------------------------- 主渲染
def render_html(c: dict[str, Any], *,
                hot_n: int = 10,
                images_map: dict[str, Any] | None = None,
                ticker: dict[str, Any] | None = None,
                sources: list[dict[str, Any]] | None = None,
                css: str | None = None,
                toolbar: bool = False,
                quote: dict[str, Any] | None = None,
                pdf_url: str = "",
                download_url: str = "") -> str:
    """渲染一整期报纸的 HTML（A3 横版 · 多版）。

    `ticker` / `sources` / `quote` 三个参数只为兼容旧调用方保留：
    报头行情条、来源索引、每日一图**都不再出现在版面上**
    （行情并进「市场行情」表，来源改成每条新闻末尾的极小链接）。
    """
    c = dict(c)
    css = css if css is not None else load_css()

    # 各版的块汇成一条流再全局分页：
    # 一版一个块地翻页会留下大量空白（数据本身条目长短不齐），
    # 流式分页能让每页都装到九成满，只有最后一版是半页。
    desks = c.get("desks") or _synth_desks(c)
    # 老底稿补齐头版要用的字段（次头条 / 三个版），头版面不再留空白带
    c["desks"] = desks
    if not c.get("secondary"):
        c["secondary"] = _synth_secondary(c, desks)
    desk_name = {d.get("key", ""): d for d in desks}
    blocks: list[dict[str, Any]] = []
    # 跨版共享「已用过的配图」集合 → 每张图在一期里最多出现一次
    used_imgs: set[str] = set()
    # 头版主图先占位（它先渲染，内版就不能再用同一张）
    hero = _pick_img(images_map, "headline")
    if hero and hero.get("file"):
        used_imgs.add(str(hero["file"]))
    for desk in desks:
        blocks.extend(_desk_blocks(desk, c, images_map, used_imgs))

    body_pages = _paginate(blocks) if blocks else []
    total_pages = 1 + len(body_pages)

    # 每个版第一次出现在第几版（头版导读要用真实版序，不能瞎编号）
    desk_page: dict[str, int] = {}
    for i, cols in enumerate(body_pages):
        for col in cols:
            for b in col:
                k = b.get("desk", "")
                if k and k not in desk_page:
                    desk_page[k] = 2 + i

    P: list[str] = []
    if toolbar:
        P.append(render_toolbar(str(c.get("header_date", "")),
                                str(c.get("issue_no", "")),
                                pdf_url=pdf_url, download_url=download_url))

    P.append(_cover_page(c, total_pages, images_map, desk_page))

    for i, cols in enumerate(body_pages):
        # 版名按本页出现的版的**先后顺序**列出（一页可能横跨两个版）
        order: list[str] = []
        for col in cols:
            for b in col:
                k = b.get("desk", "")
                if k and k not in order:
                    order.append(k)
        zh = " · ".join(desk_name[k]["zh"] for k in order[:2] if k in desk_name)
        en = " / ".join(desk_name[k]["en"] for k in order[:2] if k in desk_name)
        cont = bool(cols and cols[0] and not cols[0][0].get("head"))
        P.append(_flow_page(2 + i, total_pages, zh or "内版", en,
                            cols, c, note="（承上版）" if cont else ""))

    return (
        '<!DOCTYPE html><html lang="zh-CN"><head><meta charset="utf-8">\n'
        # ★ 2026-12-03：viewport 改成 device-width。
        #   原来写死 width=1585（纸面宽），手机上浏览器会把视口拉到 1585px，
        #   屏幕缩放就完全失效了（用户看到的是被放大的纸面，还得手动缩）。
        #   改成跟随设备宽度后，脚本算出的 --paper-zoom 才有意义。
        '<meta name="viewport" content="width=device-width,initial-scale=1">\n'
        f'<title>{esc(BRAND_TITLE)} · {esc(c.get("header_date", ""))}</title>\n'
        f'<style>\n{css}\n</style>\n'
        f'<script>{FALLBACK_JS}</script>\n'
        f'<script>{PAPER_ZOOM_JS}</script>\n'
        '</head>\n<body>\n' + "\n".join(P) + '\n</body></html>'
    )


# ---------------------------------------------------------------- 工具条
def render_toolbar(header_date: str, issue_no: str = "",
                   pdf_url: str = "", download_url: str = "",
                   issues: list | None = None) -> str:
    """报纸页顶部的极简工具条（低调、打印隐藏）。

    ★ 2026-12-03：加**期次下拉** —— 之前只能点「历史期数」跳到列表页，
      现在工具条上直接选期次就切（配合 ``?date=YYYY-MM-DD``）。
    """
    links = [
        '<a href="/history">历史期数</a>',
        (f'<a href="{escq(pdf_url)}">下载 PDF</a>' if pdf_url else ""),
        (f'<a href="{escq(download_url)}">下载 HTML</a>' if download_url else ""),
        '<a href="#" onclick="window.print();return false;">打印</a>',
    ]
    links = [x for x in links if x]

    picker = ""
    if issues:
        opts = []
        for it in issues:
            d = str(it.get("header_date") or "")
            no = str(it.get("issue_no") or "")
            if not d:
                continue
            cur = " selected" if d == header_date else ""
            opts.append(f'<option value="{escq(d)}"{cur}>{esc(d)} {esc(no)}</option>')
        if opts:
            picker = (
                '<label class="tb-pick">期次 '
                f'<select onchange="if(this.value)location.href=\'/?date=\'+this.value">'
                f'{"".join(opts)}</select></label> · '
            )

    return ('<div class="toolbar no-print">'
            f'<span class="tb-date">{esc(header_date)}</span>'
            f'<span class="tb-links">{picker}{" · ".join(links)}</span>'
            # ★ 2026-12-07 统一「外观」按钮组（☾/☀ + 彩色板 + 粒子）
            #   —— 服务端直出 HTML 也要有同一套入口（位置/样式/行为与全站一致）
            '<span data-v5-appearance="news"></span>'
            '</div>')


# ---------------------------------------------------------------- 清洗
# 历史数据清洗用的替换规则（旧报头品牌与各视角标签 → 中性表述）
_OLD_BRAND = "董" + "通"

_DONG_TONG_PATTERNS = [
    (re.compile(_OLD_BRAND + r"日报"), "新闻讯息"),
    (re.compile(_OLD_BRAND + r"观察"), "编者观察"),
    (re.compile(_OLD_BRAND + r"\s*[·・]?\s*信息搜索(助手)?"), "工作台 · 新闻讯息"),
    (re.compile(r"Dongtong\s*Daily\s*Brief", re.I), "News Briefing"),
    (re.compile(_OLD_BRAND), "本栏目"),
]


def neutralize(text: str) -> str:
    """把残留的旧品牌字样换成中性表述（用于历史数据清洗）。"""
    if not text:
        return text
    out = text
    for pat, rep in _DONG_TONG_PATTERNS:
        out = pat.sub(rep, out)
    return out


def neutralize_deep(obj: Any) -> Any:
    """递归清洗嵌套结构（dict / list / str）。"""
    if isinstance(obj, str):
        return neutralize(obj)
    if isinstance(obj, dict):
        return {k: neutralize_deep(v) for k, v in obj.items()}
    if isinstance(obj, list):
        return [neutralize_deep(v) for v in obj]
    return obj


def save_html(html: str, out_path) -> "Any":
    from pathlib import Path
    out_path = Path(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(html, encoding="utf-8")
    return out_path
