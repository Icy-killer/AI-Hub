-- 044_schedule_due_at.sql
--
-- 个人行程日历补字段（2026-11-30）
--
-- 为什么单独一个迁移：
--   043 建表时漏了三个字段，但服务代码已经在用了 ——
--   `due_at`        待办的**截止日**（会议纪要里说「11月月底经营分析会前」，
--                   系统日历里全天待办只有 09:00 占位时间，没有真正的截止日）
--   `people`        涉及的人（会议纪要里的「贾虎、GTM」这类多人）
--   `ai_confidence` AI 解析的可信度（0~1），AI 猜的要标出来让人能核对）
--
-- 043 已经跑过了，所以这里用 ALTER TABLE 补列而不是改 043。

-- 截止日（YYYY-MM-DD）
ALTER TABLE schedule_events ADD COLUMN due_at TEXT DEFAULT '';

-- 涉及的人（逗号分隔）
ALTER TABLE schedule_events ADD COLUMN people TEXT DEFAULT '';

-- AI 解析可信度：1=AI 明确解析出，0.5=靠规则猜的，0=人工录入
ALTER TABLE schedule_events ADD COLUMN ai_confidence REAL DEFAULT 0;

CREATE INDEX IF NOT EXISTS idx_schedule_events_due ON schedule_events(due_at);
