-- ============================================================
-- 会议录音模块 · 数据迁移
--
-- 模块：hub/modules/meeting/
-- 源数据（老项目，全部导入）：
--   ~/Documents/会议纪要/_meta/*.data.json     → meeting_sessions + meeting_transcripts
--   ~/Documents/会议纪要/_meta/*.people.json   → meeting_speakers
--   ~/Documents/会议纪要/_meta/library.json    → meeting_sessions 的 star/pin/tags
--   模块内置 dictionary.py（专业词典/地名词典） → meeting_terms
--   ~/Library/Application Support/MeetingRecorder/voiceprints → meeting_speakers 声纹向量
--
-- 设计：
--   - 会议主表 meeting_sessions 一行 = 一场会议
--   - 转写分段落在 meeting_transcripts（一行一段，带 session_id 外键）
--   - 提炼要点落在 meeting_highlights（一行一条：要点/决策/待办/风险/时间线/模块）
--   - 说话人落在 meeting_speakers（含声纹向量 JSON、权重、观点）
--   - 地名/专业词典落在 meeting_terms（词条 + 分组 + 来源）
--   - 结构化 JSON 全文另存 meeting_sessions.payload_json，换版式不必重跑 LLM
-- ============================================================

-- ------------------------------------------------------------ 会议
CREATE TABLE IF NOT EXISTS meeting_sessions (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    base            TEXT NOT NULL UNIQUE,      -- 文件名主干（日期 + 标题）
    title           TEXT NOT NULL DEFAULT '',
    meta_date       TEXT NOT NULL DEFAULT '',   -- 会议日期
    meeting_type    TEXT NOT NULL DEFAULT '',   -- 决策会/复盘会/周会…
    topic           TEXT NOT NULL DEFAULT '',
    summary         TEXT NOT NULL DEFAULT '',
    asr_provider    TEXT NOT NULL DEFAULT '',   -- MiniMax ASR / 本地 Whisper
    asr_model       TEXT NOT NULL DEFAULT '',
    style           TEXT NOT NULL DEFAULT '',   -- HTML 版式
    variant         INTEGER NOT NULL DEFAULT 0,
    duration_sec    REAL NOT NULL DEFAULT 0,
    speaker_count   INTEGER NOT NULL DEFAULT 0,
    html_path       TEXT NOT NULL DEFAULT '',
    md_path         TEXT NOT NULL DEFAULT '',
    txt_path        TEXT NOT NULL DEFAULT '',
    audio_path      TEXT NOT NULL DEFAULT '',
    payload_json    TEXT NOT NULL DEFAULT '',   -- 结构化数据全文（换版式用）
    transcript_text TEXT NOT NULL DEFAULT '',   -- 纯文本转写
    star            INTEGER NOT NULL DEFAULT 0,
    pin             INTEGER NOT NULL DEFAULT 0,
    tags            TEXT NOT NULL DEFAULT '',   -- 逗号分隔
    note            TEXT NOT NULL DEFAULT '',
    source          TEXT NOT NULL DEFAULT 'legacy',  -- legacy | module
    archived        INTEGER NOT NULL DEFAULT 0,
    trashed         INTEGER NOT NULL DEFAULT 0,
    created_at      TEXT NOT NULL DEFAULT (datetime('now')),
    updated_at      TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE INDEX IF NOT EXISTS idx_meeting_sessions_date
    ON meeting_sessions(meta_date);
CREATE INDEX IF NOT EXISTS idx_meeting_sessions_star
    ON meeting_sessions(star, pin);

-- ------------------------------------------------------------ 转写分段
CREATE TABLE IF NOT EXISTS meeting_transcripts (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    session_id      INTEGER NOT NULL,
    seq             INTEGER NOT NULL DEFAULT 0,   -- 段序号
    start_sec       REAL NOT NULL DEFAULT 0,
    end_sec         REAL NOT NULL DEFAULT 0,
    speaker         TEXT NOT NULL DEFAULT '',     -- S1 / S2 …
    speaker_name    TEXT NOT NULL DEFAULT '',     -- 标注后的真人名
    text            TEXT NOT NULL DEFAULT '',
    created_at      TEXT NOT NULL DEFAULT (datetime('now')),
    FOREIGN KEY (session_id) REFERENCES meeting_sessions(id) ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS idx_meeting_transcripts_session
    ON meeting_transcripts(session_id, seq);

-- ------------------------------------------------------------ 提炼要点
CREATE TABLE IF NOT EXISTS meeting_highlights (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    session_id      INTEGER NOT NULL,
    kind            TEXT NOT NULL DEFAULT 'key_point',
    -- key_point | decision | todo | risk | metric | module | timeline | diagram
    group_name      TEXT NOT NULL DEFAULT '',   -- module.name / diagram.title
    ord             INTEGER NOT NULL DEFAULT 0,
    title           TEXT NOT NULL DEFAULT '',   -- 要点标题
    content         TEXT NOT NULL DEFAULT '',   -- 正文（可能是长文本）
    owner           TEXT NOT NULL DEFAULT '',   -- 待办责任人
    deadline        TEXT NOT NULL DEFAULT '',   -- 待办截止
    priority        TEXT NOT NULL DEFAULT '',   -- 待办优先级
    label           TEXT NOT NULL DEFAULT '',   -- 图表项标签
    value           REAL,                       -- 图表项数值
    unit            TEXT NOT NULL DEFAULT '',   -- 图表项单位
    note            TEXT NOT NULL DEFAULT '',
    created_at      TEXT NOT NULL DEFAULT (datetime('now')),
    FOREIGN KEY (session_id) REFERENCES meeting_sessions(id) ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS idx_meeting_highlights_session
    ON meeting_highlights(session_id, kind, ord);

-- ------------------------------------------------------------ 说话人 / 声纹
CREATE TABLE IF NOT EXISTS meeting_speakers (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    session_id      INTEGER,                     -- NULL = 声纹库里的全局人
    speaker         TEXT NOT NULL DEFAULT '',   -- S1 / S2 …
    name            TEXT NOT NULL DEFAULT '',   -- 真人名
    weight          REAL NOT NULL DEFAULT 0,    -- 话语权重
    viewpoint_count INTEGER NOT NULL DEFAULT 0,
    viewpoints      TEXT NOT NULL DEFAULT '',   -- JSON 数组：观点
    evidence        TEXT NOT NULL DEFAULT '',   -- 原文证据
    engine          TEXT NOT NULL DEFAULT '',   -- onnx / mfcc
    embed_dim       INTEGER NOT NULL DEFAULT 0,
    vectors         TEXT NOT NULL DEFAULT '',   -- JSON 数组：声纹向量
    radius          REAL NOT NULL DEFAULT 0,    -- 库半径
    sample_count    INTEGER NOT NULL DEFAULT 0,
    source          TEXT NOT NULL DEFAULT 'legacy',
    created_at      TEXT NOT NULL DEFAULT (datetime('now')),
    updated_at      TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE INDEX IF NOT EXISTS idx_meeting_speakers_session
    ON meeting_speakers(session_id);
CREATE INDEX IF NOT EXISTS idx_meeting_speakers_name
    ON meeting_speakers(name);

-- ------------------------------------------------------------ 地名 / 专业词典
CREATE TABLE IF NOT EXISTS meeting_terms (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    term            TEXT NOT NULL,
    group_name      TEXT NOT NULL DEFAULT '内置',
    category        TEXT NOT NULL DEFAULT '',    -- 产品/型号/渠道/地名…
    source          TEXT NOT NULL DEFAULT 'builtin',  -- builtin | custom
    note            TEXT NOT NULL DEFAULT '',
    created_at      TEXT NOT NULL DEFAULT (datetime('now')),
    UNIQUE (term, group_name)
);

CREATE INDEX IF NOT EXISTS idx_meeting_terms_group
    ON meeting_terms(group_name);
CREATE INDEX IF NOT EXISTS idx_meeting_terms_term
    ON meeting_terms(term);
