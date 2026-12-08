-- ================================================================
-- 080_long_term_memory.sql —— ★ 工作台级「长期记忆」表
-- ================================================================
-- ★ 2026-12-07 用户诉求：
--   「AI 工作台设置中的长期记忆最好可以自我沉淀下来，
--     就是通过沟通对话逐步学会一些知识进行记忆，提炼关键信息」
--
-- ★ 与 ``user_memories``（060_user_profile.sql）的区别：
--   - user_memories  = **用户手填**的档案记忆（健康 / 旅行 / 财务…）
--   - long_term_memories = ★ **从对话里自动沉淀**的事实（有溯源、会去重、
--     会标冲突、可停用、可置顶）
--
-- ★ 设计要点：
--   1. source_excerpt —— ★ **证据溯源**：每条记忆都能回看它是从哪句原话提炼的
--      （★ 没有溯源的记忆不可信，也不安全）
--   2. enabled        —— 停用后不再注入到 LLM 上下文
--   3. pinned         —— 置顶的**永远注入**（哪怕超出 top-K）
--   4. use_count / last_used_at —— 遗忘衰减的依据（★ 只降权，不自动删）
--   5. conflict_with  —— 与旧事实矛盾时**标记冲突**（★ 不静默覆盖），
--      由用户在界面上选保留哪个
--   6. norm_key       —— 归一化后的指纹（★ 去重用）

CREATE TABLE IF NOT EXISTS long_term_memories (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    content         TEXT NOT NULL,               -- 记忆正文（★ 概括，不是原文堆砌）
    category        TEXT NOT NULL DEFAULT '其他', -- 身份/偏好/约束/项目/其他
    norm_key        TEXT,                        -- 归一化指纹（★ 去重用）
    source_session  TEXT DEFAULT '',             -- 来源会话 id
    source_excerpt  TEXT DEFAULT '',             -- ★ 证据溯源：原文片段
    source_turn     INTEGER DEFAULT 0,           -- 来源是第几轮对话
    extractor       TEXT DEFAULT 'rule',         -- rule（规则） / llm（模型提炼）
    confidence      REAL DEFAULT 0.6,            -- 置信度 0~1
    created_at      TEXT NOT NULL,
    updated_at      TEXT NOT NULL,
    last_used_at    TEXT,                        -- ★ 最近一次被注入的时间
    use_count       INTEGER NOT NULL DEFAULT 0,  -- ★ 被注入过几次
    pinned          INTEGER NOT NULL DEFAULT 0,  -- ★ 置顶（永远注入）
    enabled         INTEGER NOT NULL DEFAULT 1,  -- ★ 启用/停用
    conflict_with   INTEGER,                     -- ★ 冲突指向另一条 id
    conflict_note   TEXT DEFAULT '',             -- ★ 冲突说明
    tags            TEXT DEFAULT ''             -- 逗号分隔
);

-- ★ 去重 / 查重
CREATE UNIQUE INDEX IF NOT EXISTS idx_ltm_norm_key
    ON long_term_memories(norm_key)
    WHERE norm_key IS NOT NULL AND norm_key <> '';

-- ★ 注入时按「置顶优先 + 置信度 + 最近使用」取 top-K
CREATE INDEX IF NOT EXISTS idx_ltm_enabled_pinned
    ON long_term_memories(enabled, pinned, confidence);

-- ★ 冲突查对方
CREATE INDEX IF NOT EXISTS idx_ltm_conflict
    ON long_term_memories(conflict_with);

-- ★ 会话维度统计（「本次对话提炼了什么」）
CREATE TABLE IF NOT EXISTS long_term_memory_sessions (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    session_id      TEXT NOT NULL,
    created_at      TEXT NOT NULL,
    message_count   INTEGER DEFAULT 0,
    extracted_count INTEGER DEFAULT 0,
    extractor       TEXT DEFAULT 'rule',
    note            TEXT DEFAULT ''
);

CREATE INDEX IF NOT EXISTS idx_ltms_session
    ON long_term_memory_sessions(session_id);
