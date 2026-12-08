-- 021_fortune_interpretations.sql —— 玄学命理：解读缓存表
--
-- 一行 = 一份已生成的详细解答。
-- key = 解读缓存键（kind + 输入内容的 sha1），同输入命中同一条，不再重复生成。
--
-- 背景：解读由工作台统一模型层异步生成（可能几十秒），
--   所以必须有持久缓存，否则同一个卦每次点都要重新等。
--
-- 铁律：不建第二个数据库文件，全部落在 data/hub.db。

CREATE TABLE IF NOT EXISTS fortune_interpretations (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    key           TEXT NOT NULL UNIQUE,  -- 缓存键
    kind          TEXT,                 -- reading/divination
    text          TEXT NOT NULL,        -- 解答正文
    meta          TEXT,                 -- JSON：附加信息（profile_id/体系等）
    created_at    TEXT NOT NULL DEFAULT (datetime('now','localtime')),
    updated_at    TEXT NOT NULL DEFAULT (datetime('now','localtime'))
);

CREATE INDEX IF NOT EXISTS idx_fortune_interpretations_kind
    ON fortune_interpretations (kind, updated_at DESC);
