-- 010_news.sql —— 新闻讯息模块数据表
--
-- 表名带 news_ 前缀。历史日报（output/2026/ 里的 day-*.html）也入库：
-- news_issues 存每期日报的元数据 + HTML 正文，news_items 存拆解出的条目。

-- ---------------------------------------------------------------- 每期日报
CREATE TABLE IF NOT EXISTS news_issues (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    issue_no      TEXT,                        -- 期号，如「第 41 期」
    header_date   TEXT NOT NULL,               -- 报头日 YYYY-MM-DD
    window        TEXT,                        -- 采集窗口
    title         TEXT NOT NULL,               -- 报头标题（中性：「新闻讯息」）
    subtitle      TEXT,                        -- 英文副标题
    source_count  INTEGER DEFAULT 0,           -- 信源数
    html          TEXT,                        -- 渲染后的 HTML 正文（完整页面）
    html_bytes    INTEGER DEFAULT 0,
    png_path      TEXT,                        -- 长图 PNG（若有）
    png_bytes     INTEGER DEFAULT 0,
    layout        TEXT DEFAULT 'a3-landscape', -- 版式标识
    status        TEXT DEFAULT 'published',    -- published / draft
    created_at    TEXT NOT NULL DEFAULT (datetime('now','localtime')),
    updated_at    TEXT NOT NULL DEFAULT (datetime('now','localtime')),
    UNIQUE (header_date)
);

CREATE INDEX IF NOT EXISTS idx_news_issues_date
    ON news_issues (header_date DESC);

-- ---------------------------------------------------------------- 条目
-- 一期日报里的每条内容：头条、焦点、栏目稿、提要、电讯。
CREATE TABLE IF NOT EXISTS news_items (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    issue_id      INTEGER NOT NULL REFERENCES news_issues(id) ON DELETE CASCADE,
    section       TEXT NOT NULL,               -- headline/brief/wire/focus/industry/local/ai/intl/affairs
    slot          INTEGER NOT NULL DEFAULT 0,  -- 同 section 内的序号
    kicker        TEXT,                        -- 眉题（如「头 条 · HEADLINE」）
    title         TEXT NOT NULL,
    subtitle      TEXT,                        -- 副标题
    body          TEXT,                        -- 正文（多段用 \n\n 分隔）
    observation   TEXT,                        -- 观察/点评（旧的「董通观察」）
    note          TEXT,                        -- 附注
    source_text   TEXT,                        -- 来源行原文
    source_links  TEXT,                        -- JSON: [{label,url}]
    image_file    TEXT,                        -- 配图相对路径
    image_caption TEXT,
    url           TEXT,                        -- 原文链接
    created_at    TEXT NOT NULL DEFAULT (datetime('now','localtime')),
    UNIQUE (issue_id, section, slot)
);

CREATE INDEX IF NOT EXISTS idx_news_items_issue
    ON news_items (issue_id, section, slot);

-- ---------------------------------------------------------------- 来源
-- 抓取到的来源链接，按站点归集，用于「来源库」。
CREATE TABLE IF NOT EXISTS news_sources (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    issue_id      INTEGER REFERENCES news_issues(id) ON DELETE CASCADE,
    site          TEXT NOT NULL,               -- 站点名，如 知乎 / 微博 / 新华社
    grade         TEXT,                        -- 官 / 权威 / 二手
    title         TEXT,
    url           TEXT NOT NULL,
    section       TEXT,                        -- 归属栏目
    published_at  TEXT,                        -- 原文发布时间
    created_at    TEXT NOT NULL DEFAULT (datetime('now','localtime')),
    UNIQUE (url, issue_id)
);

CREATE INDEX IF NOT EXISTS idx_news_sources_site
    ON news_sources (site);

-- ---------------------------------------------------------------- 热榜快照
-- 微博 / 知乎热榜的时点快照。
CREATE TABLE IF NOT EXISTS news_hotlist (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    issue_id      INTEGER REFERENCES news_issues(id) ON DELETE CASCADE,
    captured_date TEXT NOT NULL,               -- 快照日期 YYYY-MM-DD
    platform      TEXT NOT NULL,               -- weibo / zhihu
    position      INTEGER NOT NULL,
    title         TEXT NOT NULL,
    url           TEXT,
    heat          TEXT,                        -- 展示用热度文本（如 303.1万）
    heat_num      REAL,                        -- 数值热度（知乎为空）
    created_at    TEXT NOT NULL DEFAULT (datetime('now','localtime')),
    UNIQUE (captured_date, platform, position)
);

CREATE INDEX IF NOT EXISTS idx_news_hotlist_date
    ON news_hotlist (captured_date DESC, platform, position);

-- ---------------------------------------------------------------- 采集运行日志
-- 每次生成跑批的记录，便于排查「为什么今天没出报」。
CREATE TABLE IF NOT EXISTS news_runs (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    started_at    TEXT NOT NULL DEFAULT (datetime('now','localtime')),
    finished_at   TEXT,
    status        TEXT NOT NULL DEFAULT 'running',  -- running / ok / failed
    issue_id      INTEGER REFERENCES news_issues(id) ON DELETE SET NULL,
    items_count   INTEGER DEFAULT 0,
    hot_count     INTEGER DEFAULT 0,
    sources_count INTEGER DEFAULT 0,
    ai_provider   TEXT,                        -- 用了哪个 AI 引擎
    ai_model      TEXT,
    error         TEXT,
    note          TEXT
);
