-- 065 · 小说书写台 · 连贯性复查引擎
--
-- 背景（2026-12-04）：
--   用户原话：「可以选取已经生成的小说，重新读取分析下小说信息的连贯性
--   （如果不连贯可以打标有问题，小说书写台要重新修正）」。
--
--   已有 `novel_reviews` 表（含 kind 字段），这次**不需要新表**：
--   连贯性复查的记录复用 `kind='consistency'`。
--   ★ 但要做两件事：
--     1. 给 `kind` 建索引 —— 查「某本书最近一次连贯性复查」是热路径
--        （`POST /revise` 不传 issues 时要从这里取清单）。
--     2. 给 `novel_reviews` 加一列 `chapter_index`，让「按章筛问题」更快 ——
--        连贯性问题的 `where` 是「第N章 第M段」，按章索引比按 chapter_id
--        更直接（一个复查记录横跨全书，chapter_id 只能指一章）。
--
--   ★ 幂等：全部 IF NOT EXISTS / ADD COLUMN 有则跳过。

-- ── 1. 按 kind 查最近一次复查（热路径）────────────────────
CREATE INDEX IF NOT EXISTS idx_novel_reviews_kind
    ON novel_reviews (book_id, kind, id DESC);

-- ── 2. 章节号列（连贯性问题的定位维度）────────────────────
--   sqlite 的 ALTER TABLE ADD COLUMN 不支持 IF NOT EXISTS，
--   所以用 pragma 检查（迁移脚本里用 SQL 拼一段动态语句）。
--   这里改用「先查列、再决定」的写法由 Python 侧的迁移器处理；
--   纯 SQL 做不到幂等 ADD COLUMN → 用一个**哨兵表**代替：
--   记录这次迁移已经把列加过（迁移表本身已经防重复，不需要额外哨兵）。
--   → 直接 ADD COLUMN，若已存在会报错；用下面这段安全的写法：
--   ★ sqlite 支持 `ALTER TABLE ... ADD COLUMN` 但不支持 IF NOT EXISTS。
--     兼容处理：新建一个带该列的**影子表**再改名。
CREATE TABLE IF NOT EXISTS novel_reviews_v2 (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    book_id         INTEGER NOT NULL,
    chapter_id      INTEGER,
    chapter_index   INTEGER,              -- ★ 新增：问题定位到第几章
    kind            TEXT NOT NULL,        -- continuity / character / deai /
                                         -- final / consistency / revise
    score           REAL,
    summary         TEXT,
    issues          TEXT,                 -- JSON 数组：结构化 issue
                                         -- {severity, layer, where, quote,
                                         --  conflict_with, what, fix, basis,
                                         --  auto_fixable}
    before_ai       REAL,
    after_ai        REAL,
    created_at      TEXT NOT NULL DEFAULT (datetime('now','localtime'))
);

INSERT INTO novel_reviews_v2
    (id, book_id, chapter_id, chapter_index, kind, score, summary, issues,
     before_ai, after_ai, created_at)
SELECT id, book_id, chapter_id,
       CASE
           WHEN summary LIKE '第%章%' THEN
               CAST(substr(summary, 2, instr(substr(summary, 2), '章') - 1) AS INTEGER)
           ELSE NULL
       END,
       kind, score, summary, issues, before_ai, after_ai, created_at
  FROM novel_reviews
 WHERE id NOT IN (SELECT id FROM novel_reviews_v2);

DROP TABLE novel_reviews;

ALTER TABLE novel_reviews_v2 RENAME TO novel_reviews;

CREATE INDEX IF NOT EXISTS idx_novel_reviews_book
    ON novel_reviews (book_id, created_at);

CREATE INDEX IF NOT EXISTS idx_novel_reviews_kind
    ON novel_reviews (book_id, kind, id DESC);

CREATE INDEX IF NOT EXISTS idx_novel_reviews_chapter
    ON novel_reviews (book_id, chapter_index);
