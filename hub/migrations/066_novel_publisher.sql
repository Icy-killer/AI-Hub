-- 066 · 小说发布工具
--
-- 背景（2026-12-04）：
--   新服务「小说发布工具」。用户要：
--     在小说书写台里**选取已经生成的小说** →
--     可选地做连贯性复查（有问题的打标回去让书写台修正）→
--     可选地生成封面 / 摘要漫画图 / 视频 / 配乐 →
--     可选地打标进本地漫剧流程 →
--     最后可选地发到知乎 / 小红书 / 抖音。
--
-- ★★★ 核心设计原则（用户反复强调）：
--   1. **一切都是「可选择型」** —— 一篇小说**不跑**全部任务。
--      → 用 `steps_json` 记录用户勾选了哪些步骤，缺省的步一律不执行。
--   2. **本地模型很贵**（FLUX 一张 5-6 分钟）→ 默认不要全量跑图。
--   3. **发布前必须人工确认**（外部副作用：发到公开平台）。
--
-- 设计要点：
--   1. 所有表 CREATE TABLE IF NOT EXISTS，可重复执行（幂等）。
--   2. 一个「发布任务」= 一本小说 × 一个平台 × 一组选中的动作。
--      → `novel_pub_tasks` 一行搞定，不拆太多表（前端要按卡片展示）。
--   3. 步骤执行状态与结果**逐步落库**（`novel_pub_step_runs`），
--      → 中断能续跑、已完成的步骤不重跑、单步能重跑。
--   4. `steps_json` 是**用户勾选清单**（不是执行状态）；
--      执行状态在 step_runs 表里，两者分开才不会互相污染。

-- ── 发布任务（一本小说 × 一个平台 × 一组勾选的步骤）──────
CREATE TABLE IF NOT EXISTS novel_pub_tasks (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    book_slug       TEXT NOT NULL,              -- 关联 novel_books.slug
    platform        TEXT NOT NULL,              -- xhs / zhihu / douyin
    status          TEXT NOT NULL DEFAULT 'draft',
        -- draft（刚建） / running（有步骤在跑）
        -- preview（素材齐了，待人工确认）
        -- ready（确认过，可以发）
        -- published（已发布）
        -- failed（某步失败）
        -- skipped（用户跳过 / 不适用）
    title           TEXT,                       -- 发布标题（用户可改）
    body            TEXT,                       -- 发布正文（用户可改）
    images_json     TEXT,                       -- JSON 数组：配图绝对路径
    video_path      TEXT,                       -- 视频产物路径
    steps_json      TEXT NOT NULL DEFAULT '{}', -- ★ 用户勾选的步骤清单
        -- {"consistency": true, "cover": false, "summary_plan": true,
        --  "summary_images": false, "video": false, "music": false, "manju": false}
    options_json    TEXT,                       -- 平台特有选项（如知乎问题 URL）
    preview_path    TEXT,                       -- 预览产物（预览页 HTML）
    published_url   TEXT,                       -- 发布后回读的链接
    published_id    TEXT,                       -- 发布后回读的平台 ID（笔记 ID 等）
    publish_log     TEXT,                       -- 发布日志（平台原文错误也存这里）
    flagged         INTEGER NOT NULL DEFAULT 0, -- 1 = 连贯性复查发现有问题
    flag_reason     TEXT,                       -- 打标原因（交回小说书写台修正）
    created_at      TEXT NOT NULL DEFAULT (datetime('now','localtime')),
    updated_at      TEXT NOT NULL DEFAULT (datetime('now','localtime'))
);

CREATE INDEX IF NOT EXISTS idx_novel_pub_tasks_book
    ON novel_pub_tasks (book_slug, updated_at);
CREATE INDEX IF NOT EXISTS idx_novel_pub_tasks_platform
    ON novel_pub_tasks (platform, status);

-- ── 步骤执行记录（★ 续跑 / 单步重跑靠它）────────────────
CREATE TABLE IF NOT EXISTS novel_pub_step_runs (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    task_id         INTEGER NOT NULL,
    step            TEXT NOT NULL,              -- consistency / cover / summary_plan …
    status          TEXT NOT NULL DEFAULT 'pending',
        -- pending / running / done / failed / skipped
    started_at      TEXT,
    finished_at     TEXT,
    duration_ms     INTEGER DEFAULT 0,
    result_json     TEXT,                       -- JSON：这一步的产物
    error           TEXT,                       -- ★ 失败原文（如实报，不吞）
    message         TEXT,                       -- 给人看的说明
    updated_at      TEXT NOT NULL DEFAULT (datetime('now','localtime')),
    UNIQUE (task_id, step)
);

CREATE INDEX IF NOT EXISTS idx_novel_pub_step_runs_task
    ON novel_pub_step_runs (task_id);

-- ── 摘要漫画分镜方案（★ summary_plan 的产物，可反复重生成）──
CREATE TABLE IF NOT EXISTS novel_pub_comic_plans (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    task_id         INTEGER NOT NULL,
    panel_count     INTEGER NOT NULL DEFAULT 6,
    panels_json     TEXT NOT NULL DEFAULT '[]',  -- JSON 数组：每个分镜的提示词/台词/要点
    source_digest   TEXT,                       -- 用到的正文摘要指纹（防脏读）
    created_at      TEXT NOT NULL DEFAULT (datetime('now','localtime')),
    updated_at      TEXT NOT NULL DEFAULT (datetime('now','localtime')),
    UNIQUE (task_id)                            -- ★ 一个任务一份方案（可反复重生成）
);

CREATE INDEX IF NOT EXISTS idx_novel_pub_comic_plans_task
    ON novel_pub_comic_plans (task_id);
