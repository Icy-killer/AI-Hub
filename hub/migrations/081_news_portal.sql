-- 081_news_portal.sql —— 新闻讯息「信息门户」数据表
--
-- ★ 定位转变（2026-12-10）：从「一张报纸」升级成「信息门户网站」。
--   报纸版式保留为**导出/分享**功能（news_issues.news_html 不动），
--   门户另起一套表来支撑「类目 / 来源 / 关注 / AI 剖析」。
--
-- 表名沿用 news_ 前缀（工作台统一库 data/hub.db）。

-- ---------------------------------------------------------------- 关注（订阅）
-- ★ 「关注」= 订阅某个类目（section）或某个来源（source site）。
--   关注后该类目的新条目自动出现在「我的关注流」里，并可推到首页头条位。
--
-- kind 取值：
--   section —— 按栏目/类目关注（category / section）
--   source  —— 按新闻来源关注（具体站点）
--   keyword —— 按关键词关注（title 包含即命中）
CREATE TABLE IF NOT EXISTS news_subscriptions (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    kind          TEXT NOT NULL DEFAULT 'section',  -- section / source / keyword
    target        TEXT NOT NULL,                   -- 类目名 / 站点名 / 关键词
    display_name  TEXT,                            -- 展示名（默认取 target）
    enabled       INTEGER NOT NULL DEFAULT 1,      -- 1 关注中 / 0 暂停
    push_home     INTEGER NOT NULL DEFAULT 0,      -- 1 推到首页头条位
    hit_count     INTEGER NOT NULL DEFAULT 0,      -- 累计命中条数
    last_hit_at   TEXT,                            -- 最近一次命中时间
    created_at    TEXT NOT NULL DEFAULT (datetime('now','localtime')),
    updated_at    TEXT NOT NULL DEFAULT (datetime('now','localtime')),
    UNIQUE (kind, target)
);

CREATE INDEX IF NOT EXISTS idx_news_subscriptions_kind
    ON news_subscriptions (kind, enabled);

-- ---------------------------------------------------------------- AI 新闻剖析
-- ★ 鼠标选中一条新闻 ⇒ 右侧实时用大白话分析「这意味着什么、对生活/工作有什么影响」。
--   结果落库做**缓存**，同一条新闻不重复分析（按 item_id 唯一）。
--
-- ★ 表结构里同时存「结构化段落」和「原文」：
--   - meaning  ：这条新闻意味着什么
--   - life     ：对生活有什么影响
--   - work     ：对工作有什么影响
--   - text     ：整段大白话原文（前端直接显示，保证语感连贯）
CREATE TABLE IF NOT EXISTS news_analyses (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    item_id       INTEGER NOT NULL,               -- news_items.id
    title         TEXT,                            -- 冗余标题（item 被删也能读）
    meaning       TEXT,                            -- 意味着什么
    life          TEXT,                            -- 对生活的影响
    work          TEXT,                            -- 对工作的影响
    text          TEXT,                            -- 整段大白话
    provider      TEXT,                            -- 用的引擎
    model         TEXT,
    elapsed_ms    INTEGER,                         -- 实测耗时（毫秒）
    cached        INTEGER NOT NULL DEFAULT 0,      -- 1 = 命中缓存（不是本次新算的）
    created_at    TEXT NOT NULL DEFAULT (datetime('now','localtime')),
    UNIQUE (item_id)
);

CREATE INDEX IF NOT EXISTS idx_news_analyses_created
    ON news_analyses (created_at DESC);
