-- 060_docbeautify.sql
--
-- 文档美化（2026-12-01）
--
-- 用户诉求：
--   「再额外新增一个工作程序，文档美化，能力是上传 PPT、Word、Excel 甚至是文字后，
--     能够输出更加美观的 PPT、Word 或者 Excel、HTML，而且风格多样可以选择设计，
--     并且输出之后还可以选择是不是让 AI 追加检验（检验的流程就是 AI 逐个截图，
--     识别看有没有问题，比如 PPT 文字相互挤占等），同时文件还可以选择对象，
--     如果是对领导的要更多的将目标、节奏、投入产出，更多图表发现阅读和理解；
--     对平级的要讲目标、规划，关键时间节点（如甘特图）和主要输出物；
--     对下级的要讲目标，节奏，关键注意项和规则；
--     不同 PPT 汇报对象的 PPT 整体逻辑不同，要严格执行，
--     而且有反 AI 痕迹的 skill 进去。」
--
-- 设计要点：
--   1. **任务是主表** —— 一次上传+生成 = 一条 docbeautify_tasks。
--      原文件、输出文件、风格、对象、AI 检验结果都挂在它下面，
--      这样「历史」页就是这张表的倒序视图。
--   2. **原文快照**（source_json）必须存 —— 美化是基于结构化内容重排，
--      不是基于文件路径重读。源文件丢了也要能重现。
--   3. **提纲快照**（outline_json）—— 对象 → 内容提纲规则跑出来的结果，
--      对象不同提纲结构完全不同，这一层是「严格执行对象逻辑」的证据。
--   4. **AI 检验**独立成表 docbeautify_reviews，一页一条，
--      因为「逐个截图识别」天然是一页一记录。
--   5. **AI 味检测**独立成表 docbeautify_style_scores，
--      记录 0-100 打分 + 命中的黑名单词 + 改写前后对比。

-- ================================================================
-- 1. 任务主表
-- ================================================================
CREATE TABLE IF NOT EXISTS docbeautify_tasks (
    id               INTEGER PRIMARY KEY AUTOINCREMENT,
    title            TEXT NOT NULL DEFAULT '',
    -- 输入
    source_name      TEXT NOT NULL DEFAULT '',
    source_ext       TEXT NOT NULL DEFAULT '',   -- pptx/docx/xlsx/txt/md/csv
    source_path      TEXT NOT NULL DEFAULT '',   -- 原文件落盘路径
    source_size      INTEGER NOT NULL DEFAULT 0,
    source_kind      TEXT NOT NULL DEFAULT '',   -- pptx|docx|xlsx|text
    -- 输出
    out_format       TEXT NOT NULL DEFAULT 'pptx',
    out_path         TEXT NOT NULL DEFAULT '',
    out_name         TEXT NOT NULL DEFAULT '',
    out_size         INTEGER NOT NULL DEFAULT 0,
    -- 设计参数
    style_key        TEXT NOT NULL DEFAULT 'business',
    audience         TEXT NOT NULL DEFAULT 'leader',  -- leader|peer|team
    anti_ai          INTEGER NOT NULL DEFAULT 1,      -- 是否执行反 AI 痕迹改写
    -- 过程快照
    source_json      TEXT NOT NULL DEFAULT '{}',   -- 解析出的结构化原文
    outline_json     TEXT NOT NULL DEFAULT '{}',   -- 按对象重组后的提纲
    -- 状态：pending|running|done|failed
    status           TEXT NOT NULL DEFAULT 'pending',
    error            TEXT NOT NULL DEFAULT '',
    -- AI 用量与耗时
    ai_used          INTEGER NOT NULL DEFAULT 0,
    ai_fallback      INTEGER NOT NULL DEFAULT 0,   -- 1 = AI 不可用走了规则兜底
    duration_ms      INTEGER NOT NULL DEFAULT 0,
    created_at       TEXT NOT NULL DEFAULT '',
    updated_at       TEXT NOT NULL DEFAULT ''
);

CREATE INDEX IF NOT EXISTS idx_docbeautify_tasks_created
    ON docbeautify_tasks(created_at DESC);

-- ================================================================
-- 2. AI 逐页检验结果（一页一条）
-- ================================================================
CREATE TABLE IF NOT EXISTS docbeautify_reviews (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    task_id         INTEGER NOT NULL,
    page_index      INTEGER NOT NULL DEFAULT 0,   -- 第几页（从 1 开始）
    page_title      TEXT NOT NULL DEFAULT '',
    thumb_path      TEXT NOT NULL DEFAULT '',      -- 缩略图 PNG
    shot_path       TEXT NOT NULL DEFAULT '',      -- 原尺寸截图 PNG
    -- 状态：ok|issues|failed|skipped
    status          TEXT NOT NULL DEFAULT 'ok',
    -- 问题清单 JSON：[{id,severity,category,problem,fix,box:{x,y,w,h}}]
    issues_json     TEXT NOT NULL DEFAULT '[]',
    issue_count     INTEGER NOT NULL DEFAULT 0,
    -- AI 的一句话结论
    verdict         TEXT NOT NULL DEFAULT '',
    ai_used         INTEGER NOT NULL DEFAULT 0,
    error           TEXT NOT NULL DEFAULT '',
    created_at      TEXT NOT NULL DEFAULT '',
    FOREIGN KEY(task_id) REFERENCES docbeautify_tasks(id) ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS idx_docbeautify_reviews_task
    ON docbeautify_reviews(task_id, page_index);

-- ================================================================
-- 3. AI 味检测报告
-- ================================================================
CREATE TABLE IF NOT EXISTS docbeautify_style_scores (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    task_id         INTEGER NOT NULL,
    score           INTEGER NOT NULL DEFAULT 100,   -- 0-100，越高越像人写的
    hits_json       TEXT NOT NULL DEFAULT '[]',     -- 命中黑名单的词与位置
    rewrite_json    TEXT NOT NULL DEFAULT '[]',    -- 改写前后对比 [{before,after}]
    report          TEXT NOT NULL DEFAULT '',      -- 检测报告正文
    created_at      TEXT NOT NULL DEFAULT '',
    FOREIGN KEY(task_id) REFERENCES docbeautify_tasks(id) ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS idx_docbeautify_scores_task
    ON docbeautify_style_scores(task_id);

-- ================================================================
-- 4. 风格预设表（可在界面里扩展，代码里也有内置兜底）
-- ================================================================
CREATE TABLE IF NOT EXISTS docbeautify_styles (
    key             TEXT PRIMARY KEY,
    name            TEXT NOT NULL,
    summary         TEXT NOT NULL DEFAULT '',
    audience_hint   TEXT NOT NULL DEFAULT '',
    palette_json    TEXT NOT NULL DEFAULT '{}',   -- 配色
    layout_json     TEXT NOT NULL DEFAULT '{}',   -- 版式参数
    font_json       TEXT NOT NULL DEFAULT '{}',   -- 字体
    sort_order      INTEGER NOT NULL DEFAULT 0,
    enabled         INTEGER NOT NULL DEFAULT 1,
    created_at      TEXT NOT NULL DEFAULT ''
);
