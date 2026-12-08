"""新闻讯息 · 内容组装（从采集结果拼底稿）。

把采集到的各站榜单，按报纸版式重新组织成一份 `content-<date>.json` 底稿。

**编排思路（v7 重做）**

旧版是「按来源分类」：国内 / 科技 / 财经 / 国际 / 生活 / 市场 / 热榜 /
数据 / 方法 / 来源索引……十来块平铺，读者不知道该先看哪儿。

新版按「版」组织，**一版一个功能，按内容重要度而不是按来源**：

    第 1 版 头版   头条主稿 + 3 条次头条 + 本期提要 + 电讯条 + 3 张图
    第 2 版 要闻   国内 + 国际合并，按重要度混排（不再分「国内 / 国际」两块）
    第 3 版 产经   财经 + 科技合并 + 市场行情表
    第 4 版 生活   生活文体 + 热榜 + 数据面板 + 方法与边界

所以底稿里除了兼容旧键（china/tech/finance/intl/life），还多了一层：

    headline    头条（含 deck 导语）
    secondary   次头条 3 条（带 desk 标签）
    desks       三个版的内容池：desk → items
    brief       本期提要（带来源，渲染成头版右栏）
    wire        电讯（带来源，渲染成头版右栏下部）
    market      市场行情表（名称 / 代码 / 市场 / 涨跌，按涨跌排序）

**任何一栏采不到就是空数组**，渲染层如实标「本期暂无」，不造假数据。
"""
from __future__ import annotations

import datetime as _dt
import re
from typing import Any

from .sources_map import NEWSNOW_SOURCES, PER_SOURCE_LIMIT   # noqa: F401

# 每栏最多放多少条（版面容量上限）
SECTION_CAP = {
    "china": 26,
    "tech": 24,
    "finance": 30,
    "intl": 18,
    "life": 16,
}

# ================================================================
# ★★ 内容质量门槛（2026-12-02）★★★
# 用户原话：
# > 「第三页虎头蛇尾的，内容很差，前后页的衔接也不好」
#
# 病根（实测 2026-12-02 期）：
#   · 第 1 版 16188 字符 → 第 2 版 1597 → 第 3 版 **769**（几乎空白）
#   · 「生活」版 15 条全是**抖音/B站短视频标题**，每条正文 **1 个字**
#   · AIHOT 18 条 / IT之家 13 条 / 澎湃 14 条 正文**全是 0 字**
#   → 后两页被"只有标题、没有内容"的条目撑起来了，
#     版面看着有东西，其实读者什么都没读到 → 虎头蛇尾。
#
# 解法：
#   1) **正文太短的条目直接不上版**（有标题无内容 = 占位垃圾）
#   2) **短视频/UGC 源不进「要闻」报纸的正经版块**
#      （抖音/B站的「让世界见识到中餐的厉害」这类热搜不属于新闻简报）
#   3) 各版**按正文充实度排序**，内容多的优先上版面
#      → 页与页之间内容量均衡，不会前厚后薄
# ================================================================

# 最低正文字数：低于这个值就是"只有标题"，不上版
# ★ 2026-12-02 从 28 调到 20：回源抓取增强后（meta → 正文首段），
#   能拿到摘要的条目明显变多；20 字是"真的没内容"与"有内容但短"的合理分界。
MIN_BODY_CHARS = 20

# 不进正经版块的源（短视频/UGC 热榜 —— 它们是热搜，不是新闻）
_EXCLUDE_SOURCES = {
    "抖音", "哔哩哔哩", "爱奇艺热播", "Steam",
    "微博", "知乎", "百度热搜",
}

# 短视频类源只能进的版块（要闻简报里做一个"热榜"小栏）
_LIFESTYLE_ONLY_SOURCES = {"抖音", "哔哩哔哩", "爱奇艺热播"}


def _body_len(it: dict[str, Any]) -> int:
    """正文长度（去掉空白后的实义字数）。

    ★ BUG 修复（2026-12-02）：原来只读 `body` 键，
      但**采集行里根本没有 body**（正文在 `summary`），
      → 所有条目的正文长度都是 0 → 被质量门槛全杀掉 →
      报纸只剩 30 条、栏目全是 0。
      现在两个键都认。
    """
    b = str(it.get("summary") or it.get("body") or "")
    return len("".join(b.split()))


def _source_of(it: dict[str, Any]) -> str:
    return str(it.get("source_name") or it.get("source") or "").strip()

# 各版最终上版面容量（比采集上限小，留白才够）
DESK_CAP = {
    "news": 24,        # 要闻：国内 + 国际
    "biz": 20,         # 产经：财经 + 科技
    "life": 10,        # 生活：生活 · 健康 · 文娱
}

# 三个版的定义：(key, 中文版名, 英文版名, 导读, 合并来源栏)
DESKS: tuple[tuple[str, str, str, str], ...] = (
    ("news", "要闻", "Top News", "国内 · 国际 · 政务 · 社会 · 地缘"),
    ("biz", "产经 · 科技", "Business & Tech", "财经 · 监管 · 算力 · 模型"),
    ("life", "生活 · 文体", "Life & Culture", "健康 · 文娱 · 日常 · 科普"),
)

# 版面配图版位（见 render.py 的 _pick_img）
SECTION_FIG_KEY = {
    "news": "domestic",
    "biz": "tech",
    "life": "life",
}


def _clean(s: Any) -> str:
    if s is None:
        return ""
    t = str(s).strip()
    t = re.sub(r"\s+", " ", t)
    return t


def _src_name(it: dict[str, Any]) -> str:
    """条目来源站名（用于稿条末尾的极小链接）。"""
    for ln in (it.get("src_links") or []):
        label = _clean(ln.get("label"))
        if label:
            return label
    name = _clean(it.get("source_name")) or _clean(it.get("src"))
    return name.split(" · ")[0] if name else "综合"


def _url(it: dict[str, Any]) -> str:
    for ln in (it.get("src_links") or []):
        u = _clean(ln.get("url"))
        if u.startswith("http"):
            return u
    return ""


def _mk_item(it: dict[str, Any], max_len: int = 120) -> dict[str, Any]:
    """一条采集条目 → 报纸稿条。"""
    title = _clean(it.get("title"))
    summary = _clean(it.get("summary"))
    if len(summary) > max_len:
        # 尽量在句号处截断，不留半句
        cut = summary[:max_len]
        m = max(cut.rfind("。"), cut.rfind("！"), cut.rfind("？"))
        summary = cut[:m + 1] if m >= 40 else cut.rstrip("，、；：") + "…"
    heat = _clean(it.get("heat"))
    links = it.get("src_links") or []
    if not links:
        # 采集行可能只有 source_name + url，补成标准的 src_links 结构，
        # 这样稿条末尾的极小来源链接、news_sources 表都不会缺
        label = _clean(it.get("source_name")) or _clean(it.get("source"))
        u = _clean(it.get("url"))
        if label or u:
            links = [{"label": label or "原文", "url": u}]
    return {
        "title": title,
        "body": summary,
        "obs": "",
        "source": _src_name({**it, "src_links": links}),
        "url": _url({**it, "src_links": links}),
        # 兼容旧渲染层的字段
        "src": (_src_name({**it, "src_links": links})
                + (f" · {heat}" if heat else "")),
        "src_links": links,
    }


def _interleave(groups: list[list[dict[str, Any]]],
                cap: int) -> list[dict[str, Any]]:
    """把几组条目**按顺序交替**排成一条流。

    为什么不直接按热度合并：不同站的热度字段口径不同（聚合站自带，未归一化），
    直接比大小会把某一站刷满整版。交替混排既保住了各来源的头条，
    又让版面读起来是「按重要度」而不是「按来源分块」。
    """
    out: list[dict[str, Any]] = []
    idx = [0] * len(groups)
    while len(out) < cap and any(idx[i] < len(g) for i, g in enumerate(groups)):
        for i, g in enumerate(groups):
            if idx[i] < len(g) and len(out) < cap:
                out.append(g[idx[i]])
                idx[i] += 1
    return out


def _first_sentence(text: str, limit: int = 60) -> str:
    t = _clean(text)
    if not t:
        return ""
    m = re.search(r"[。！？；]", t)
    s = t[:m.start() + 1] if m else t
    return s if len(s) <= limit else s[:limit].rstrip("，、；：") + "…"


def _paras(text: str, max_chars: int = 340) -> list[str]:
    """正文切段：优先按句号切成 2~3 段，总长控制在 max_chars 内。"""
    t = _clean(text)
    if not t:
        return []
    t = t[:max_chars]
    parts = [p.strip() for p in re.split(r"(?<=[。！？])", t) if p.strip()]
    if not parts:
        return [t]
    if len(parts) == 1:
        return parts
    # 两段：前 1/3 句号处断开
    take = max(1, len(parts) // 2)
    return ["".join(parts[:take]), "".join(parts[take:])]


# ================================================================
# ★ 2026-12-03：语义级去重
# ---------------------------------------------------------------
# 用户反馈：「有很多新闻持续反复出现，而且长期不迭代」
#
# 问题：标题前 40 字当指纹，对**流水账快讯**完全无效。
#   「财联社12月2日电，截至目前，南向资金净买入额达40亿港元。」
#   「财联社12月2日电，截至目前，南向资金净买入额达30亿港元。」
#   「财联社12月2日电，日本内阁批准新一轮经济刺激方案。」
# → 前 40 字几乎一样 → 指纹相同 → 全被判成「重复」，或全都被留下。
#
# 解法：**剥掉新闻腔模板**再比。
#   - 去掉「财联社12月2日电」这类「媒体+日期+电」前缀
#   - 去掉「截至目前」「数据显示」「业内人士表示」等引导语
#   - 去掉所有数字和标点
#   - 只留实词主体
# → 剥完之后：「南向资金净买入额达40亿港元」vs「…30亿港元」
#   数字被剥 → 变成同一件事 → 判成重复。
# ================================================================

#: 常见的「新闻腔」引导语/模板 —— 去重前先剥掉
_NOISE_PATTERNS = [
    r"^[一-龥]{2,6}\d{1,2}月\d{1,2}日[电讯消息]{0,2}[，,：:]\s*",
    r"^[一-龥]{2,6}(记者|通讯员)?\s*电\s*[，,：:]\s*",
    r"^(据|从|记者从|据报道)[^，,。]{0,12}[，,：:]\s*",
    r"^【[^】]{0,20}】\s*",
    r"^\[[^\]]{0,20}\]\s*",
    r"^(截至目前|截至今日|截至当地时间|近日|日前|今天|昨日|昨天|本周|上周|本月|上月)[，,：:]?\s*",
    r"^(数据显示|数据表明|报告显示|消息人士称|知情人士称|业内人士表示|专家表示|据外媒报道)\s*",
    r"^(快讯|独家|重磅|突发|关注|置顶|热榜)\s*[|｜:：]\s*",
]

#: 纯数字/字母的「壳」—— 剥完只剩这些说明没有实词主体，不可作指纹
_SHELL_RE = re.compile(r"^[0-9A-Za-z%\.\s\-—–·/、，,。:：;；!！?？()（）\[\]【】]+$")


def _semantic_key(title: str) -> str:
    """把标题压成「实词主体」指纹。

    流水账快讯（财联社/格隆汇那种）剥掉模板后只剩主干，
    于是「同一件事的不同数字版本」会得到同一个指纹 → 被正确判成重复。
    """
    t = str(title or "").strip()
    if not t:
        return ""
    for pat in _NOISE_PATTERNS:
        t = re.sub(pat, "", t)
    # 去掉所有数字（40亿 vs 30亿 → 同一件事）
    t = re.sub(r"\d+(?:\.\d+)?\s*(?:亿|万|千|百|元|股|吨|公里|%|个百分点|倍|人|家|台|款|项|条)?", "", t)
    # 去掉标点和空白
    t = re.sub(r"[^0-9A-Za-z\u4e00-\u9fa5]+", "", t)
    return t[:28]


def _is_shell_key(k: str) -> bool:
    """指纹剥完只剩数字/字母 → 没有实词主体，不能用来判重。"""
    return not k or bool(_SHELL_RE.match(k))


def _recent_seen_keys(days: int = 5, exclude_date: str = "") -> set[str]:
    """★ 2026-12-03：取最近 N 期已出现过的新闻指纹（跨期去重）。

    用户反馈：
    > 「有很多新闻持续反复出现，而且长期不迭代，说明获取和排版有问题的」

    聚合站的热榜变化慢，同一篇稿子会连续几天霸榜。
    → 采集时把最近 N 期已刊过的**标题 + URL** 拉出来，
      本期组装时直接跳过（除非它有新进展，见 DEDUP_KEEP_IF_NEW）。

    ★ 只看**最近几期**，不是全部历史 —— 否则老新闻会被永久封杀，
      真正的大新闻后续跟进反而发不出来。
    """
    try:
        from hub import db  # ★ 用 hub.db（news 包内没有 db 模块）
        rows = db.query(
            "SELECT i.header_date, it.title, it.url FROM news_items it "
            "JOIN news_issues i ON i.id = it.issue_id "
            "ORDER BY i.header_date DESC, it.id DESC LIMIT ?",
            (800,),
        )
    except Exception:
        return set()

    keys: set[str] = set()
    seen_dates: set[str] = set()
    for r in rows:
        # ★ db.query 返回 sqlite3.Row（不是 dict）→ 用 r["key"] 取
        d = str(r["header_date"] or "")
        # ★ 排除本期自己 —— 否则正在重出的那一期会把自己全判成「重复」
        if exclude_date and d == exclude_date:
            continue
        if d and d not in seen_dates:
            if len(seen_dates) >= days:
                break
            seen_dates.add(d)
        t = re.sub(r"\s+", "", str(r["title"] or ""))
        if t:
            keys.add(t[:40])
            # ★ 语义指纹（流水账快讯的救星）
            sk = _semantic_key(str(r["title"] or ""))
            if not _is_shell_key(sk):
                keys.add("sem:" + sk)
        u = str(r["url"] or "").strip()
        if u:
            keys.add(u)
    return keys


def _is_dup_of_recent(it: dict[str, Any], seen: set[str]) -> bool:
    """判断一条采集结果是否在最近几期出现过。"""
    if not seen:
        return False
    t = re.sub(r"\s+", "", str(it.get("title") or ""))
    if t and t[:40] in seen:
        return True
    u = str(it.get("url") or "").strip()
    if u and u in seen:
        return True
    # ★ 语义级判重（剥掉新闻腔模板后比实词主体）
    sk = _semantic_key(str(it.get("title") or ""))
    if not _is_shell_key(sk) and ("sem:" + sk) in seen:
        return True
    return False


def build_content(rows: list[dict[str, Any]],
                  header_date: str | None = None,
                  hot: dict[str, list[dict[str, Any]]] | None = None,
                  issue_no: str = "",
                  window: str = "",
                  ) -> dict[str, Any]:
    """把采集行组装成一份底稿 content JSON。"""
    today = header_date or _dt.date.today().isoformat()
    if not window:
        window = f"{today} 00:00 — {today} 23:59 CST"

    # ★ 2026-12-02：先按「正文充实度」排序 + 过滤掉没内容的条目
    by_sec: dict[str, list[dict[str, Any]]] = {}
    for it in rows:
        by_sec.setdefault(it.get("section") or "china", []).append(it)

    # 质量过滤 + 排序：内容多的优先上版面
    # ★ 2026-12-03：跨期去重 —— 同一篇稿子连续几天霸榜，
    #   用户反馈「有很多新闻持续反复出现，而且长期不迭代」。
    _seen_recent = _recent_seen_keys(days=5, exclude_date=today)
    # ★ 同期内去重 —— 聚合站（尤其多个源）会返回**同一篇稿子多次**
    #   （实测 145 条里唯一标题只有 125，同期重复 20 条）。
    _seen_in_issue: set[str] = set()

    def _fingerprint(x: dict[str, Any]) -> str:
        t = re.sub(r"\s+", "", str(x.get("title") or ""))
        fp = t[:40] or str(x.get("url") or "").strip()
        # ★ 语义指纹也进同期去重表（流水账的不同数字版本）
        sk = _semantic_key(str(x.get("title") or ""))
        if not _is_shell_key(sk):
            fp = fp + "\n" + sk
        return fp

    def _quality_pass(x: dict[str, Any]) -> bool:
        src = _source_of(x)
        if src in _EXCLUDE_SOURCES:
            return False
        # 正文太短 = 只有标题的占位条目
        if _body_len(x) < MIN_BODY_CHARS:
            return False
        # ★ 跨期重复
        if _is_dup_of_recent(x, _seen_recent):
            return False
        # ★ 同期重复
        fp = _fingerprint(x)
        if fp and fp in _seen_in_issue:
            return False
        if fp:
            _seen_in_issue.add(fp)
        return True

    for k in list(by_sec):
        keep = [x for x in by_sec[k] if _quality_pass(x)]
        keep.sort(key=_body_len, reverse=True)
        by_sec[k] = keep

    def take(section: str, cap: int) -> list[dict[str, Any]]:
        return [_mk_item(x) for x in by_sec.get(section, [])[:cap]]

    china = take("china", SECTION_CAP["china"])
    tech = take("tech", SECTION_CAP["tech"])
    finance = take("finance", SECTION_CAP["finance"])
    intl = take("world", SECTION_CAP["intl"])
    life = take("life", SECTION_CAP["life"])

    # ★ 2026-12-02：各版内容量**均衡** —— 避免前厚后薄（虎头蛇尾）。
    #   做法：算出所有版的平均字数，各版超出平均的部分匀给不足的版。
    #   短视频源被过滤后，「生活」版常常只剩 0~2 条 → 从「国内/国际」匀一些过来。
    def _total_chars(lst: list[dict[str, Any]]) -> int:
        return sum(len(str(x.get("body") or "")) for x in lst)

    secs = [("china", china), ("tech", tech), ("finance", finance),
            ("world", intl), ("life", life)]
    nonempty = [(k, l) for k, l in secs if l]
    if len(nonempty) >= 3:
        target = sum(_total_chars(l) for _, l in nonempty) / len(nonempty)
        # 先削超量的
        for k, lst in nonempty:
            cap = max(4, int(target * 1.35))
            if len(lst) > cap:
                del lst[cap:]
        # 再给不足的补（从最富的版借）
        for _ in range(3):
            for k, lst in secs:
                if not lst:
                    continue
                if _total_chars(lst) >= target * 0.85:
                    continue
                for src_key, src_lst in secs:
                    if src_key == k or len(src_lst) <= 6:
                        continue
                    # 借正文最长的几条
                    src_lst.sort(key=_body_len, reverse=True)
                    moved = 0
                    while src_lst and moved < 3 and _total_chars(lst) < target:
                        item = src_lst.pop(0)
                        if item.get("section") != k:
                            item = dict(item)
                            item["section"] = k
                        lst.append(item)
                        moved += 1
                    break

    used_titles: set[str] = set()

    # ── 头条：从财经 + 国内里挑「有摘要、有来源链接、标题完整」的一条 ──
    headline: dict[str, Any] = {}
    best = None
    for c in finance + china:
        if len(c.get("body", "")) >= 40 and c.get("url"):
            best = c
            break
    if best is None:
        pool = finance + china + tech + life
        best = pool[0] if pool else None
    if best:
        title = best["title"]
        used_titles.add(title)
        body = best.get("body", "")
        deck = _first_sentence(body, 52)
        paras = _paras(body, 380)
        if deck and paras and paras[0].startswith(deck[:12]):
            paras = paras[1:] or paras
        headline = {
            "kicker": "头 条 · HEADLINE",
            "title": title,
            "deck": deck,
            "body": paras[:3] or [title],
            "source": best.get("source", ""),
            "url": best.get("url", ""),
            "src": best.get("src", ""),
            "src_links": best.get("src_links", []),
        }

    # ── 三个版的内容池（合并同类项，交替混排）──
    desk_pools = {
        "news": [china, intl],
        "biz": [finance, tech],
        "life": [life],
    }

    # ── 次头条：三个版各挑一条（有摘要、有链接）──
    secondary: list[dict[str, Any]] = []
    desk_name = {k: zh for k, zh, _, _ in DESKS}
    for key, groups in desk_pools.items():
        cand = None
        for g in groups:
            for x in g:
                if x["title"] in used_titles:
                    continue
                body = x.get("body", "")
                if (len(body) >= 45 and x.get("url")
                        and body[:12] != x["title"][:12]):
                    cand = x
                    break
            if cand:
                break
        if cand is None:
            # 没有合格候选（正文太短/无链接）→ 挑标题最长的那条，
            # 至少不会把一条「76人111:104热火」这种一句快讯当成次头条
            pool = [x for g in groups for x in g if x["title"] not in used_titles]
            if pool:
                cand = max(pool, key=lambda x: len(x["title"]) + len(x.get("body", "")))
        if cand:
            used_titles.add(cand["title"])
            secondary.append({
                "desk": key,
                "label": f"{desk_name[key]} · FOCUS",
                "title": cand["title"],
                "body": _first_sentence(cand.get("body", ""), 84) or cand["title"],
                "source": cand.get("source", ""),
                "url": cand.get("url", ""),
                "src": cand.get("src", ""),
                "src_links": cand.get("src_links", []),
            })

    # ── 三版正文（去掉已被提到头版/次头条的条目）──
    desks: list[dict[str, Any]] = []
    for key, zh, en, rd in DESKS:
        merged = _interleave(desk_pools[key], DESK_CAP[key] + 6)
        picked = [x for x in merged
                  if x["title"] and x["title"] not in used_titles][:DESK_CAP[key]]
        desks.append({
            "key": key,
            "zh": zh,
            "en": en,
            "rd": rd,
            "items": picked,
        })

    # ── 本期提要：三版头条要点（8 条，带来源）──
    brief: list[dict[str, Any]] = []
    for d in desks:
        for x in d["items"][:3]:
            brief.append({"title": x["title"], "source": x["source"],
                          "url": x["url"]})
    brief = brief[:8]

    # ── 电讯：最新 6 条（按时间戳倒序优先；**不重复**版面上已有的稿子）──
    on_paper = set(used_titles)
    for d in desks:
        for x in d["items"]:
            on_paper.add(x["title"])
    for b in brief:
        on_paper.add(b["title"])
    wire_rows = sorted(rows, key=lambda r: str(r.get("pub_date") or ""),
                       reverse=True)
    wire: list[dict[str, Any]] = []
    seen_w: set[str] = set()
    for r in wire_rows:
        t = _clean(r.get("title"))
        if not t or t in seen_w or t in on_paper:
            continue
        seen_w.add(t)
        wire.append({"text": t, "source": _src_name(r), "url": _url(r)})
        if len(wire) >= 6:
            break

    # ── 市场行情表：从雪球热门股票合成（涨跌来自 extra.info）──
    xq = [r for r in rows if r.get("source_id") == "xueqiu-hotstock"]
    raw: list[tuple[float, list[str]]] = []
    for r in xq:
        info = _clean(r.get("summary"))
        chg = ""
        m = re.search(r"([+-]?\d+(?:\.\d+)?)%", info)
        if m:
            chg = f"{m.group(1)}%"
        name = _clean(r.get("title"))
        code = ""
        m2 = re.search(r"((?:SZ|SH|BJ|HK)?\d{6})", info)
        if m2:
            code = m2.group(1)
        mkt = ""
        m3 = re.search(r"\b(SZ|SH|BJ|HK)\b", info)
        if m3:
            mkt = m3.group(1)
        try:
            v = float(chg.rstrip("%")) if chg else 0.0
        except ValueError:
            v = 0.0
        raw.append((v, [name, code or "—", mkt or "—", chg or "—"]))
    raw.sort(key=lambda x: -x[0])         # 按涨跌幅排序（行情表的常规读法）
    market: dict[str, Any] = {
        "note": "雪球热门股票 · 采集时快照 · 按涨跌幅排序",
        "headers": ["名称", "代码", "市场", "涨跌"],
        "rows": [r for _, r in raw[:9]],
        "src_links": ([{"label": "雪球热门股票", "url": xq[0]["url"]}]
                      if xq and xq[0].get("url") else []),
        "source": "雪球",
        "url": (xq[0].get("url") if xq else ""),
    }

    # ── 数据面板：各版条目数 + 采集站数 ──
    site_set = {r.get("source_name") for r in rows if r.get("source_name")}
    figures: list[list[str]] = [
        ["本期条目", f"{len(rows)} 条"],
        ["采集站点", f"{len(site_set)} 个"],
        ["版面", "A3 横版 · 3 栏"],
        ["要闻", f"{len(desks[0]['items'])} 条"],
        ["产经科技", f"{len(desks[1]['items'])} 条"],
        ["生活文体", f"{len(desks[2]['items'])} 条"],
        ["提要", f"{len(brief)} 条"],
        ["电讯", f"{len(wire)} 条"],
        ["行情", f"{len(market['rows'])} 只"],
        ["热榜", "微博 / 知乎"],
    ]

    # ── 方法与边界：如实说明口径（压缩到 6 条）──
    method: list[list[str]] = [
        ["采集窗口", window],
        ["聚合站", f"newsnow.busiyi.world（{len(site_set)} 站直取）"],
        ["热度口径", "聚合站自带热度字段，未做跨站归一化"],
        ["摘要", "取聚合站摘要字段，原文不改写"],
        ["边界", "无摘要条目只留标题与来源链接"],
        ["配图", "新闻站公开分享图，标注来源；取不到留占位"],
    ]

    content: dict[str, Any] = {
        "header_date": today,
        "issue_no": issue_no,
        "window": window,
        "source_count": len(site_set),
        "headline": headline,
        "secondary": secondary,
        "desks": desks,
        "brief": brief,
        "wire": wire,
        # 兼容旧键（DB 入库、历史页面仍在用）
        "china": china,
        "tech": tech,
        "finance": finance,
        "intl": intl,
        "life": life,
        "market": market,
        "figures": figures,
        "method": method,
        "hot_note": "微博 / 知乎 各 10 条",
    }
    return content


# ---------------------------------------------------------------- 旧底稿转换
_SECTION_BACK = {"china": "china", "tech": "tech", "finance": "finance",
                 "intl": "world", "life": "life"}


def rows_from_content(content: dict[str, Any]) -> list[dict[str, Any]]:
    """把旧版（v6）底稿还原成「采集行」，用于重排版而**不重新采集**。

    旧底稿的每条稿条都还带着来源站名和原文链接，信息量够还原采集行；
    市场表也能反推回雪球行（涨跌 + 市场后缀）。
    这样重排版改的是版式，不是数据——不会凭空生出新闻。
    """
    rows: list[dict[str, Any]] = []
    for key, sec in _SECTION_BACK.items():
        for it in (content.get(key) or []):
            if not isinstance(it, dict):
                continue
            links = it.get("src_links") or []
            label = ""
            url = ""
            for ln in links:
                label = label or str(ln.get("label") or "")
                if not url and str(ln.get("url") or "").startswith("http"):
                    url = str(ln.get("url"))
            rows.append({
                "section": sec,
                "title": it.get("title", ""),
                "summary": it.get("body", ""),
                "source_name": label,
                "url": url,
                "src_links": links,
                "heat": "",
                "pub_date": "",
            })

    # 市场表 → 雪球行（compose 的 market 逻辑会再解析回表格）
    mk = content.get("market") or {}
    for r in (mk.get("rows") or []):
        if len(r) < 4:
            continue
        chg = str(r[2] or "")
        tail = str(r[3] or "").split()
        mkt = tail[-1] if tail and tail[-1] in ("SZ", "SH", "BJ", "HK") else ""
        rows.append({
            "section": "finance",
            "source_id": "xueqiu-hotstock",
            "title": r[0],
            "summary": f"{chg} {mkt}".strip(),
            "source_name": "雪球",
            "url": (mk.get("url") or ""),
            "heat": "",
            "pub_date": "",
        })
    return rows


def main() -> int:
    """从旧底稿重排一版新结构（不联网、不造假数据）。"""
    import argparse
    import json
    import shutil

    ap = argparse.ArgumentParser(description="新闻讯息 · 重排底稿")
    ap.add_argument("--date", required=True, help="报头日期 YYYY-MM-DD")
    ap.add_argument("--in-place", action="store_true",
                    help="直接把新结构写回 content-<date>.json（旧文件备份为 -v6）")
    ap.add_argument("--from", dest="src", default="",
                    help="指定旧底稿路径（默认 content-<date>.json）")
    args = ap.parse_args()

    from pathlib import Path as _P
    from .paths import ASSETS_DIR, DATA_DIR
    if args.src:
        src = _P(args.src)
    else:
        # 优先拿 v6 原始底稿：已经是新结构的文件再转一次会丢字段
        # （行情的代码/涨跌就在 summary 里，转两遍就成 "—" 了）
        bak = DATA_DIR / f"content-{args.date}-v6.json"
        src = bak if bak.exists() else DATA_DIR / f"content-{args.date}.json"
    if not src.exists():
        src = ASSETS_DIR / f"content-{args.date}.json"
    if not src.exists():
        print(f"❌ 找不到底稿 content-{args.date}.json")
        return 1

    old = json.loads(src.read_text(encoding="utf-8"))
    rows = rows_from_content(old)
    new = build_content(rows,
                        header_date=old.get("header_date") or args.date,
                        issue_no=old.get("issue_no", ""),
                        window=old.get("window", ""))
    out = DATA_DIR / f"content-{args.date}.json"
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    if out.exists() and args.in_place:
        bak = DATA_DIR / f"content-{args.date}-v6.json"
        if not bak.exists():
            shutil.copy2(out, bak)
    out.write_text(json.dumps(new, ensure_ascii=False, indent=1), encoding="utf-8")

    print(f"✅ 重排完成 → {out}")
    print(f"   头条：{new['headline'].get('title', '')[:40]}")
    print(f"   次头条 {len(new['secondary'])} 条 · 提要 {len(new['brief'])} 条 "
          f"· 电讯 {len(new['wire'])} 条 · 行情 {len(new['market']['rows'])} 只")
    for d in new["desks"]:
        print(f"   {d['zh']}：{len(d['items'])} 条")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())


def build_hot_content(hot: dict[str, list[dict[str, Any]]]) -> dict[str, Any]:
    """热榜存档 → 可入库的扁平列表（带 platform）。"""
    out: list[dict[str, Any]] = []
    for plat, lst in (hot or {}).items():
        for e in lst:
            out.append({
                "platform": plat,
                "position": e.get("position", 0),
                "title": e.get("title", ""),
                "url": e.get("url", ""),
                "heat": e.get("heat", "") or "",
                "heat_num": e.get("heat_num"),
            })
    return {"hot": out}
