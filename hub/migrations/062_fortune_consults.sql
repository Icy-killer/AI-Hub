-- 062_fortune_consults.sql —— 玄学命理：八字问诊记录表
--
-- 一行 = 一次「八字问诊」的完整记录（问题 + AI 结构化诊断）。
-- 供「八字问诊」专栏的多轮追问上下文、页面历史列表、一键导出使用。
--
-- 铁律：不建第二个数据库文件，全部落在 data/hub.db。
-- 兼容性：CREATE TABLE IF NOT EXISTS —— 老库直接补建，不动已有表。

CREATE TABLE IF NOT EXISTS fortune_consults (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    profile_id    INTEGER REFERENCES fortune_profiles(id) ON DELETE CASCADE,
    profile_name  TEXT,                 -- 命主姓名（冗余一份，档案改名不影响历史）
    question      TEXT NOT NULL,        -- 本次提问
    answer        TEXT,                 -- AI 诊断正文（Markdown 分区）
    sections      TEXT,                 -- JSON：{"conclusion":"","basis":[],"advice":[],"warning":""}
    context       TEXT,                 -- JSON：本次携带的上文（多轮追问）
    turn          INTEGER DEFAULT 1,    -- 第几轮追问
    source        TEXT DEFAULT 'ai',    -- ai/cache
    created_at    TEXT NOT NULL DEFAULT (datetime('now','localtime'))
);

CREATE INDEX IF NOT EXISTS idx_fortune_consults_profile
    ON fortune_consults (profile_id, created_at DESC);

CREATE INDEX IF NOT EXISTS idx_fortune_consults_created
    ON fortune_consults (created_at DESC);
