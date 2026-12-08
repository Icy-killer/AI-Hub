-- ★ 个人档案（全局唯一，各模块共享）
--
-- 设计要点：
--   1. 单人使用，但保留 id 便于将来多用户（is_default 标记当前使用的那份）
--   2. 结构化字段放列（基本信息、工作生活），半结构化的放 JSON（偏好/画像/记忆）
--   3. 不改动任何已有表 —— 只新建
--   4. JSON 字段统一存 TEXT（SQLite 的 JSON 类型只是 JSON1 函数的别名，
--      存 TEXT 更兼容老版本 sqlite3）

-- 我的档案（单人使用，但留 id 便于将来多用户）
CREATE TABLE IF NOT EXISTS user_profiles (
    id INTEGER PRIMARY KEY,
    is_default INTEGER NOT NULL DEFAULT 1,
    -- 基本信息
    nickname TEXT, gender TEXT, birth_date TEXT, height_cm REAL, weight_kg REAL,
    -- 工作与生活
    occupation TEXT, city TEXT, work_schedule TEXT,   -- 如「制造业管理者」「9:00-18:00」
    -- 偏好（JSON）
    preferences JSON,     -- 饮食/出行/作息/口味/忌口/预算偏好…
    health_focus JSON,    -- 关注指标与病史
    travel_style JSON,    -- 出行偏好、节奏、预算、同行人偏好
    finance_profile JSON, -- 收入结构、资产偏好、风险偏好
    -- 长期记忆
    memory_notes JSON,    -- AI 累积的事实（"对海鲜过敏"「不喜欢早场」…）
    -- 元信息
    extra JSON,
    created_at TEXT, updated_at TEXT
);

-- AI 记忆（跨模块累积）
CREATE TABLE IF NOT EXISTS user_memories (
    id INTEGER PRIMARY KEY,
    profile_id INTEGER NOT NULL,
    domain TEXT,          -- health / travel / finance / schedule / lottery / general
    content TEXT NOT NULL,
    source TEXT,          -- 用户手填 / AI 提取 / 系统
    confidence REAL DEFAULT 1.0,
    created_at TEXT, updated_at TEXT
);

-- 记忆查询很频繁（每次对话都要注入），建个索引
CREATE INDEX IF NOT EXISTS idx_user_memories_profile
    ON user_memories(profile_id, domain);
