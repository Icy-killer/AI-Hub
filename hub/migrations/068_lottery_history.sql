-- 068_lottery_history.sql
--
-- 彩票历史数据沉淀（2026-12-05）
--
-- 用户诉求：
--   「另外彩票预测，现在获取的历史数据太少了，怎么也得 10000 期打底吧，
--     把历史的数据都沉淀回来，用各种玩儿法的中奖情况进行保存，用做数据库」
--
-- 设计要点：
--   1. **历史是外部事实，必须可追溯** —— 归档表独立于运行表，
--      保留 source（哪个源抓的）与 source_url（抓取时的接口 URL），
--      任何一行都能回溯到它的出处。
--   2. **玩法中奖情况要单独成表** —— lottery_settlements 记录
--      「某期某玩法/奖级」的中奖注数、奖金、命中数与组合数学概率。
--      这是官方公告里的真实数据（福彩 prizegrades / 体彩 prizeLevelList），
--      **不是推算出来的**。
--   3. **断点续抓** —— lottery_fetch_state 记录每个彩种抓到哪一期，
--      中断后重跑不会重复也不会丢。
--   4. **失败可查** —— lottery_fetch_failures 记录抓取失败的期号及原因，
--      单期失败不中断整批，失败明细留痕以便重试。
--
-- 幂等：全部 CREATE TABLE IF NOT EXISTS，可重复执行。

-- ================================================================
-- 1. 历史开奖归档表（长期沉淀，主运行表的"底稿"）
-- ================================================================
-- ★ 与 lottery_draws 的分工：
--   lottery_draws          = 运行态（引擎读的、可能被种子兜底覆盖的）
--   lottery_draws_archive  = 历史底稿（只增不改，永远保留抓取时的原样）
CREATE TABLE IF NOT EXISTS lottery_draws_archive (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    game        TEXT NOT NULL,            -- ssq/dlt/3d/qlc/pl3/pl5/qxc
    issue       TEXT NOT NULL,            -- 期号，如 2026139
    draw_date   TEXT NOT NULL,            -- 开奖日期 YYYY-MM-DD
    numbers     TEXT NOT NULL DEFAULT '[]',  -- JSON 数组（按区顺序）
    zones       TEXT NOT NULL DEFAULT '{}',  -- JSON：{"red":[..],"blue":[..]}
    pool        REAL DEFAULT 0,           -- 奖池（元）
    sales       REAL DEFAULT 0,           -- 销售额（元）
    source      TEXT DEFAULT '',          -- ★ 数据来源（cwl/sporttery/500com/...）
    source_url  TEXT DEFAULT '',          -- ★ 抓取时的接口 URL（可追溯）
    fetched_at  TEXT NOT NULL,            -- 抓取时间
    created_at  TEXT NOT NULL,
    UNIQUE (game, issue)
);

CREATE INDEX IF NOT EXISTS idx_lottery_arch_game_issue
    ON lottery_draws_archive (game, issue DESC);
CREATE INDEX IF NOT EXISTS idx_lottery_arch_game_date
    ON lottery_draws_archive (game, draw_date DESC);
CREATE INDEX IF NOT EXISTS idx_lottery_arch_source
    ON lottery_draws_archive (game, source);

-- ================================================================
-- 2. 玩法中奖结算表（用户要的核心："用各种玩儿法的中奖情况进行保存"）
-- ================================================================
-- 一行 = 「某期 · 某玩法/奖级」的中奖情况。
--   play_type  玩法名（直选/组选3/组选6/一等奖/一等奖(追加)/...）
--   tier       奖级（一等奖/二等奖/... 或 玩法名本身）
--   hit_count  命中个数（数字彩用；摇奖类为 NULL）
--   prize_amount   单注奖金（元）
--   stake_count    中奖注数（官方公告的真实注数）
--   total_prize    该奖级奖金总额（元）
--   probability    该奖级的组合数学概率（精确值，非预测）
CREATE TABLE IF NOT EXISTS lottery_settlements (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    game          TEXT NOT NULL,
    issue         TEXT NOT NULL,
    play_type     TEXT NOT NULL,        -- 直选/组选3/组选6/一等奖/... 或 奖级名
    tier          TEXT DEFAULT '',      -- 一等奖/二等奖/... （玩法型玩法留空）
    hit_count     INTEGER,              -- 命中个数（可空）
    prize_amount  INTEGER,              -- 单注奖金（元，可空=浮动奖）
    stake_count   INTEGER,              -- ★ 中奖注数（官方公告真实数据）
    total_prize   INTEGER,              -- 该奖级奖金总额（元）
    probability   REAL DEFAULT 0,       -- 该奖级的组合数学概率
    source        TEXT DEFAULT '',      -- 数据来源
    note          TEXT DEFAULT '',      -- 备注（官方说明、浮动说明等）
    created_at    TEXT NOT NULL,
    UNIQUE (game, issue, play_type)
);

CREATE INDEX IF NOT EXISTS idx_lottery_settle_game_issue
    ON lottery_settlements (game, issue DESC);
CREATE INDEX IF NOT EXISTS idx_lottery_settle_play
    ON lottery_settlements (game, play_type);

-- ================================================================
-- 3. 抓取进度（断点续抓）
-- ================================================================
-- last_issue = 已成功抓到的**最早**一期（用于续抓时的下界判断）
-- total_fetched = 该彩种累计成功入库期数
-- status: idle / running / ok / failed / partial
CREATE TABLE IF NOT EXISTS lottery_fetch_state (
    game            TEXT PRIMARY KEY,
    last_issue      TEXT DEFAULT '',     -- 已抓到的最早一期（断点）
    last_fetched_at TEXT DEFAULT '',
    total_fetched   INTEGER DEFAULT 0,   -- 累计成功期数
    status          TEXT DEFAULT 'idle',
    last_error      TEXT DEFAULT '',
    updated_at      TEXT NOT NULL
);

-- ================================================================
-- 4. 抓取失败明细（单期失败不中断整批，失败留痕）
-- ================================================================
CREATE TABLE IF NOT EXISTS lottery_fetch_failures (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    game        TEXT NOT NULL,
    issue       TEXT NOT NULL,
    source      TEXT DEFAULT '',
    reason      TEXT DEFAULT '',
    attempts    INTEGER DEFAULT 0,
    created_at  TEXT NOT NULL,
    UNIQUE (game, issue, source)
);

CREATE INDEX IF NOT EXISTS idx_lottery_fail_game
    ON lottery_fetch_failures (game, issue);
