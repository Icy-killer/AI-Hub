"""新闻讯息 · 采集源登记表。

**一条源一行**：聚合站 id → 栏目归属 + 中文站名 + 来源链接。
采集层只认这张表；新增源只改这里，不用动采集代码。

聚合站说明：
    - `newsnow`（newsnow.busiyi.world）：一次请求拿一站榜单，字段最全
      （title / url / extra.info 热度 / extra.hover 摘要 / pubDate）。
      **必须带浏览器 UA**，否则 403。
    - `dataxapi`（dataxapi.com/zh/tools/hot-search/zhihu/{date}/）：知乎热榜历史存档，
      按日期取，需要 Playwright 渲染（前端渲染 + JSON-LD）。
    - `weibotop`（weibotop.cn/daily/{date}）：微博热搜历史存档，同样要渲染。

栏目归属（section）决定条目落在报纸哪一版：
    china / world / tech / finance / sports / life
"""
from __future__ import annotations

from typing import Any

# ---------------------------------------------------------------- 聚合站

AGGR = "newsnow"
ARCH = "dataxapi"
WEIBO_ARCH = "weibotop"

# newsnow 站 id → (栏目归属, 中文站名, 首页)
NEWSNOW_SOURCES: dict[str, tuple[str, str, str]] = {
    # ── 国内要闻 ──
    "thepaper":        ("china", "澎湃新闻", "https://www.thepaper.cn"),
    "tencent-hot":     ("china", "腾讯新闻", "https://news.qq.com"),
    "toutiao":         ("china", "今日头条", "https://www.toutiao.com"),
    "freebuf":         ("china", "Freebuf", "https://www.freebuf.com"),
    # ★ 生活版需要有**有正文**的源（实测有效的 newsnow id）。
    #   「cls 财联社全站」有电报以外的深度/生活稿；其余短视频源只有标题。
    "cls":             ("life", "财联社", "https://www.cls.cn"),

    # ── 国际 ──
    "sputniknewscn":   ("world", "卫星通讯社", "https://sputniknews.cn"),
    "kaopu":           ("world", "环球网", "https://www.huanqiu.com"),
    # ── 科技 / AI ──
    "ithome":          ("tech", "IT之家", "https://www.ithome.com"),
    "aihot":           ("tech", "AIHOT", "https://aihot.news"),
    "solidot":         ("tech", "Solidot", "https://solidot.org"),
    "hackernews":      ("tech", "Hacker News", "https://news.ycombinator.com"),
    "pcbeta-windows11": ("tech", "远景论坛", "https://bbs.pcbeta.com"),
    "v2ex":            ("tech", "V2EX", "https://www.v2ex.com"),
    # ── 财经 / 市场 / 政策 ──
    "cls-telegraph":   ("finance", "财联社电报", "https://www.cls.cn/telegraph"),
    "cls-depth":       ("finance", "财联社深度", "https://www.cls.cn/depth"),
    "cls-hot":         ("finance", "财联社热榜", "https://www.cls.cn"),
    "wallstreetcn-hot": ("finance", "华尔街见闻热榜", "https://wallstreetcn.com"),
    "wallstreetcn-quick": ("finance", "华尔街见闻快讯", "https://wallstreetcn.com/live/global"),
    "jin10":           ("finance", "金十数据", "https://www.jin10.com"),
    "fastbull-express": ("finance", "法布财经快讯", "https://www.fastbull.cn"),
    "xueqiu-hotstock": ("finance", "雪球热门股票", "https://xueqiu.com"),
    # ── 生活 / 健康 / 文化 ──
    # ★ 2026-12-02 大改：原来「生活」版只有抖音/B站/爱奇艺三个**短视频**源，
    #   每条只有标题没有正文 → 撑起一整版但内容全空（用户说的"虎头蛇尾"）。
    #   现在把有真内容的源调进来；短视频源移到 hot（热搜）板块，
    #   由 compose 的 _EXCLUDE_SOURCES 统一拦掉，不进正经版面。
    "baidu":           ("hot", "百度热搜", "https://top.baidu.com"),
    "zhihu":           ("hot", "知乎热榜", "https://www.zhihu.com/hot"),
    "douyin":          ("hot", "抖音", "https://www.douyin.com"),
    "bilibili":        ("hot", "哔哩哔哩", "https://www.bilibili.com"),
    "bilibili-hot-search": ("hot", "哔哩哔哩热搜", "https://www.bilibili.com"),
    "iqiyi-hot-ranklist": ("hot", "爱奇艺热播", "https://www.iqiyi.com"),
    "steam":           ("hot", "Steam", "https://store.steampowered.com"),
}

# 采集时每站最多取几条（防止某站刷屏）
PER_SOURCE_LIMIT = 12


def site_name(source_id: str) -> str:
    """源 id → 中文站名。"""
    for sid, (_sec, name, _home) in NEWSNOW_SOURCES.items():
        if sid == source_id:
            return name
    return source_id


def source_home(source_id: str) -> str:
    for sid, (_sec, _name, home) in NEWSNOW_SOURCES.items():
        if sid == source_id:
            return home
    return ""


def sources_for_section(section: str) -> list[str]:
    """某栏目要用哪些源（按登记表顺序）。"""
    return [sid for sid, (sec, _n, _h) in NEWSNOW_SOURCES.items()
            if sec == section]


def describe() -> list[dict[str, Any]]:
    """登记表自述（给 /api/sources 用）。"""
    return [
        {"id": sid, "section": sec, "name": name, "home": home}
        for sid, (sec, name, home) in NEWSNOW_SOURCES.items()
    ]
