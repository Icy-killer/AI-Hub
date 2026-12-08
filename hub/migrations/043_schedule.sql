-- 043_schedule.sql
--
-- 个人行程日历（2026-11-30）
--
-- 用户诉求：
--   「获取本地日历 APP 的同时，结合会议纪要分析（调取会议录音 APP）
--     + 和我沟通的信息（比如我会同步一些会议情况或者截图，里面包含日程与待办），
--     然后加上一些直接指令、亲戚信息等，给我输出一个直观、强大的日程与待办事项，
--     最好还能看到执行点等等，智能提醒，智能关联（比如开会前帮我准备个 PPT）」
--
-- 数据来自四个方向，所以模型要能**记住每一条是从哪来的**：
--   1. 本地日历 App（EventKit）      → source='calendar'
--   2. 会议纪要里的待办（会议录音）  → source='meeting'
--   3. 我口述/截图同步的（AI 解析）  → source='inbox'
--   4. 直接指令 + 联系人/亲戚        → source='manual'
--
-- 只有 1、3、4 需要落库；2（会议待办）是**实时从 meeting_highlights 推导**的，
-- 不重复存 —— 但要记下「哪些会议待办已经被我采纳/合并到日程里」，所以有 sync_log。

CREATE TABLE IF NOT EXISTS schedule_events (
    id             INTEGER PRIMARY KEY AUTOINCREMENT,
    uid            TEXT DEFAULT '',            -- 外部唯一键（EventKit 的 uid / 合成 id）
    title          TEXT NOT NULL,
    note           TEXT DEFAULT '',            -- 备注 / 会议说明
    location       TEXT DEFAULT '',            -- 地点
    start_at       TEXT DEFAULT '',            -- ISO 本地时间 YYYY-MM-DDTHH:MM
    end_at         TEXT DEFAULT '',
    all_day        INTEGER DEFAULT 0,
    kind           TEXT DEFAULT 'event',      -- event 行程 / todo 待办 / reminder 提醒
    priority       TEXT DEFAULT '中',          -- 高/中/低
    status         TEXT DEFAULT 'active',      -- active / done / cancelled / merged
    owner          TEXT DEFAULT '',            -- 负责人（会议待办里是「虎哥」这类）
    source         TEXT DEFAULT 'manual',      -- calendar / meeting / inbox / manual
    source_ref     TEXT DEFAULT '',            -- 来源引用（meeting session_id 等）
    tags           TEXT DEFAULT '',            -- 逗号分隔
    remind_before  INTEGER DEFAULT 0,          -- 提前多少分钟提醒
    prep_items     TEXT DEFAULT '',            -- JSON：准备项（PPT/材料/数据…）
    link_refs      TEXT DEFAULT '',            -- JSON：关联（日程 id 列表）
    created_at     TEXT NOT NULL,
    updated_at     TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_schedule_events_start ON schedule_events(start_at);
CREATE INDEX IF NOT EXISTS idx_schedule_events_kind  ON schedule_events(kind, status);
CREATE INDEX IF NOT EXISTS idx_schedule_events_src   ON schedule_events(source);

-- 联系人 / 亲戚：日程里出现的「谁」，带关系与偏好
CREATE TABLE IF NOT EXISTS schedule_contacts (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    name        TEXT NOT NULL UNIQUE,
    relation    TEXT DEFAULT '',              -- 母亲/同事/客户/领导…
    phone       TEXT DEFAULT '',
    org         TEXT DEFAULT '',
    note        TEXT DEFAULT '',              -- 忌口/习惯/重要纪念日…
    birthdays   TEXT DEFAULT '',              -- MM-DD
    likes       TEXT DEFAULT '',              -- 喜好（送什么、吃什么）
    created_at  TEXT NOT NULL,
    updated_at  TEXT NOT NULL
);

-- 智能提醒：什么时候该提醒我什么
CREATE TABLE IF NOT EXISTS schedule_reminders (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    event_id    INTEGER REFERENCES schedule_events(id) ON DELETE CASCADE,
    fire_at     TEXT DEFAULT '',              -- 何时提醒（ISO）
    offset_min  INTEGER DEFAULT 0,           -- 相对开始时间的提前量（分钟）
    reason      TEXT DEFAULT '',              -- 为什么提醒（可解释）
    kind        TEXT DEFAULT 'pre',           -- pre 提前 / due 到点 / post 事后
    status      TEXT DEFAULT 'pending',       -- pending / fired / dismissed
    created_at  TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_schedule_reminders_fire ON schedule_reminders(fire_at, status);

-- 智能关联：日程之间的因果/准备关系
--   prep  = 要为这件事先准备（开会前做 PPT）
--   follow= 这件事之后要接着做（会后发纪要）
CREATE TABLE IF NOT EXISTS schedule_links (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    from_id     INTEGER NOT NULL REFERENCES schedule_events(id) ON DELETE CASCADE,
    to_id       INTEGER NOT NULL REFERENCES schedule_events(id) ON DELETE CASCADE,
    kind        TEXT DEFAULT 'prep',          -- prep / follow / related
    reason      TEXT DEFAULT '',
    confidence  REAL DEFAULT 0.5,
    status      TEXT DEFAULT 'active',        -- active / dismissed
    created_at  TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_schedule_links_from ON schedule_links(from_id);

-- 同步日志：本地日历 / 会议纪要每次同步的结果，便于回溯
CREATE TABLE IF NOT EXISTS schedule_sync_log (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    source      TEXT NOT NULL,                -- calendar / meeting / inbox
    started_at  TEXT NOT NULL,
    finished_at TEXT DEFAULT '',
    added       INTEGER DEFAULT 0,
    updated     INTEGER DEFAULT 0,
    skipped     INTEGER DEFAULT 0,
    message     TEXT DEFAULT '',
    created_at  TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_schedule_sync ON schedule_sync_log(source, started_at);

-- 指令流水：我直接说的/贴的，原文留着，方便回溯 AI 怎么理解的
CREATE TABLE IF NOT EXISTS schedule_inbox (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    kind        TEXT DEFAULT 'text',          -- text 文字 / image 截图 / voice 语音
    content     TEXT DEFAULT '',              -- 原文
    photo       TEXT DEFAULT '',              -- 截图路径
    parsed      TEXT DEFAULT '',              -- JSON：AI 解析出的事件
    status      TEXT DEFAULT 'new',           -- new / applied / ignored
    created_at  TEXT NOT NULL
);
