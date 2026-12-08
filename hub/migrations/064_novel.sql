-- 064 · 小说书写台
--
-- 背景（2026-12-04）：
--   新服务「小说书写台」。用户给：主人公 / 剧情 / 转折点 / 伏笔 / 解伏笔 / 类型，
--   选风格预设（或上传一本书/链接蒸馏风格）→ AI 补全人物 → 写正文 →
--   角色 AI 校验（衔接度 / 人物一致性）→ 去 AI 味 → 导出 txt / EPUB。
--
--   设计要点：
--     1. 所有表 CREATE TABLE IF NOT EXISTS，可重复执行（幂等）。
--     2. 正文按「章节」分行存储，一部小说 = 一行 novel_books，
--        章节 = novel_chapters（便于分段重写/流式追加/单章校验）。
--     3. 伏笔/解伏笔用 JSON 存在 novel_books 上（结构简单、查询需求低）。

-- ── 小说项目 ────────────────────────────────────────────
CREATE TABLE IF NOT EXISTS novel_books (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    slug            TEXT NOT NULL,              -- 唯一目录名/标识
    title           TEXT NOT NULL,
    genre           TEXT,                       -- 类型：悬疑/科幻/言情…
    logline         TEXT,                       -- 一句话梗概
    theme           TEXT,                       -- 主题
    protagonist     TEXT,                       -- 主人公原始设定
    protagonist_ai  TEXT,                       -- AI 补全后的人物卡（JSON）
    plot            TEXT,                       -- 主线剧情
    turning_points  TEXT,                       -- 转折点（JSON 数组）
    foreshadows     TEXT,                       -- 伏笔（JSON 数组）
    resolutions     TEXT,                       -- 解伏笔（JSON 数组）
    style_id        TEXT,                       -- 风格预设 id
    style_distilled TEXT,                       -- 蒸馏出的风格说明书（JSON）
    target_words    INTEGER DEFAULT 0,          -- 目标总字数
    status          TEXT NOT NULL DEFAULT 'draft',
        -- draft / outlining / writing / reviewing / polishing / done / failed
    stage           TEXT NOT NULL DEFAULT 'outline',
        -- outline / characters / writing / review / deai / export
    progress        TEXT,                       -- JSON 进度 {stage: bool}
    word_count      INTEGER DEFAULT 0,          -- 已写字数
    chapter_count   INTEGER DEFAULT 0,
    cover_path      TEXT,                       -- 封面图路径
    epub_path       TEXT,                       -- 导出的 EPUB
    txt_path        TEXT,                       -- 导出的 TXT
    source_root     TEXT,                       -- 项目目录
    note            TEXT,
    created_at      TEXT NOT NULL DEFAULT (datetime('now','localtime')),
    updated_at      TEXT NOT NULL DEFAULT (datetime('now','localtime')),
    UNIQUE (slug)
);

CREATE INDEX IF NOT EXISTS idx_novel_books_status
    ON novel_books (status, updated_at);

-- ── 章节 ────────────────────────────────────────────────
CREATE TABLE IF NOT EXISTS novel_chapters (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    book_id         INTEGER NOT NULL,
    chapter_index   INTEGER NOT NULL,           -- 第几章（从 1 开始）
    title           TEXT,                       -- 章节标题
    summary         TEXT,                       -- 本章梗概（写作前先定）
    content         TEXT,                       -- 正文
    word_count      INTEGER DEFAULT 0,
    status          TEXT NOT NULL DEFAULT 'draft',
        -- draft / writing / written / reviewed / finalized
    review_notes    TEXT,                       -- 角色 AI 的校验意见（JSON）
    continuity      TEXT,                       -- 前后衔接摘要（JSON，供下一章参考）
    created_at      TEXT NOT NULL DEFAULT (datetime('now','localtime')),
    updated_at      TEXT NOT NULL DEFAULT (datetime('now','localtime')),
    UNIQUE (book_id, chapter_index)
);

CREATE INDEX IF NOT EXISTS idx_novel_chapters_book
    ON novel_chapters (book_id, chapter_index);

-- ── 风格库（预设 + 用户蒸馏）────────────────────────────
CREATE TABLE IF NOT EXISTS novel_styles (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    key             TEXT NOT NULL,              -- 预设 key 或 user-xxx
    name            TEXT NOT NULL,
    kind            TEXT NOT NULL DEFAULT 'preset',
        -- preset（内置预设）/ distilled（从书/链接蒸馏）/ custom（用户手写）
    description     TEXT,
    fingerprint     TEXT,                       -- JSON：统计特征（句长/对话率/…）
    guidelines      TEXT,                       -- JSON：给 LLM 的风格说明书
    sample_source   TEXT,                       -- 来源书名 / 链接
    sample_path     TEXT,                       -- 蒸馏用的样本文件路径
    word_count      INTEGER DEFAULT 0,
    builtin         INTEGER DEFAULT 0,
    created_at      TEXT NOT NULL DEFAULT (datetime('now','localtime')),
    updated_at      TEXT NOT NULL DEFAULT (datetime('now','localtime')),
    UNIQUE (key)
);

-- ── 蒸馏任务（上传书/链接 → 读 → 抽特征 → LLM 总结）────
CREATE TABLE IF NOT EXISTS novel_distills (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    style_key       TEXT,
    source_kind     TEXT NOT NULL,              -- file / url
    source_name     TEXT,
    source_path     TEXT,
    source_url      TEXT,
    status          TEXT NOT NULL DEFAULT 'running',
        -- running / done / failed
    step            TEXT,                       -- 当前步骤（读入/抽特征/蒸馏/完成）
    message         TEXT,
    fingerprint     TEXT,                       -- JSON 统计特征
    guidelines      TEXT,                       -- JSON 风格说明书
    word_count      INTEGER DEFAULT 0,
    created_at      TEXT NOT NULL DEFAULT (datetime('now','localtime')),
    finished_at     TEXT
);

-- ── 质检报告（角色 AI 校验 + 去 AI 味）──────────────────
CREATE TABLE IF NOT EXISTS novel_reviews (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    book_id         INTEGER NOT NULL,
    chapter_id      INTEGER,
    kind            TEXT NOT NULL,              -- continuity / character / deai / final
    score           REAL,
    summary         TEXT,
    issues          TEXT,                       -- JSON 数组：{kind, severity, where, text, fix}
    before_ai       REAL,                       -- 去 AI 味：处理前 AI 味分数
    after_ai        REAL,                       -- 去 AI 味：处理后 AI 味分数
    created_at      TEXT NOT NULL DEFAULT (datetime('now','localtime'))
);

CREATE INDEX IF NOT EXISTS idx_novel_reviews_book
    ON novel_reviews (book_id, created_at);
