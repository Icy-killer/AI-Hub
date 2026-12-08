-- 051_lottery.sql
--
-- 彩票预判（2026-12-01）
--
-- 用户诉求：
--   「新增一个小程序，是彩票预判，就是针对福利彩票和体育彩票近 200 期的中奖号码，
--     推测下一周期的中奖号码，推测逻辑分为"长周期下数字出现概率趋同"
--     + "短周期下数据出现频率趋势"的综合判断，
--     这个程序也要借助玄学系统」
--
-- 设计要点：
--   1. **开奖数据是外部事实** —— 每期一条记录，带 source 字段标明
--      是「真实抓取」还是「种子兜底」，响应里也要告诉调用方。
--   2. **每期都要可检索** —— 按玩法、按期号、按日期区间、按号码（号码存 JSON，
--      检索走 lottery_draw_numbers 展开表，避免 LIKE 扫全表）。
--   3. **号码分两区（红/蓝、前/后）** —— 不同玩法的红蓝区规则不同，
--      用 lottery_draw_numbers.zone 区分（red/blue/front/back/digit）。
--   4. **预测留档** —— 每次预测存一条 lottery_predictions，方便事后回测
--      「当时模型给了什么、实际开了什么」，这是评估模型有没有用的唯一办法。
--   5. **玄学映射做成表** —— 不是硬编码在引擎里，方便以后调整权重而不动算法。

-- ================================================================
-- 1. 开奖记录（每期一行）
-- ================================================================
CREATE TABLE IF NOT EXISTS lottery_draws (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    game        TEXT NOT NULL,            -- 玩法代码：ssq/dlt/3d/qlc/pl3/pl5/qxc
    issue       TEXT NOT NULL,            -- 期号，如 2026137
    draw_date   TEXT NOT NULL,            -- 开奖日期 YYYY-MM-DD
    numbers     TEXT NOT NULL DEFAULT '[]',  -- JSON 数组（按区顺序）
    zones       TEXT NOT NULL DEFAULT '{}',  -- JSON：{"red":[..],"blue":[..]}
    pool        REAL DEFAULT 0,           -- 奖池（元）
    sales       REAL DEFAULT 0,           -- 销售额（元）
    source      TEXT NOT NULL DEFAULT 'cwl', -- 数据来源标识（cwl/sporttery/seed）
    source_url  TEXT DEFAULT '',          -- 抓取时的接口 URL（可追溯）
    created_at  TEXT NOT NULL,
    updated_at  TEXT NOT NULL,
    UNIQUE (game, issue)
);

-- 期号倒序是最常用的查询方向（要「最近 N 期」）
CREATE INDEX IF NOT EXISTS idx_lottery_draws_game_issue
    ON lottery_draws (game, issue DESC);
CREATE INDEX IF NOT EXISTS idx_lottery_draws_game_date
    ON lottery_draws (game, draw_date DESC);
CREATE INDEX IF NOT EXISTS idx_lottery_draws_source
    ON lottery_draws (game, source);

-- ================================================================
-- 2. 开奖号码展开表（按号码检索靠它）
-- ================================================================
CREATE TABLE IF NOT EXISTS lottery_draw_numbers (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    game        TEXT NOT NULL,
    issue       TEXT NOT NULL,
    draw_date   TEXT NOT NULL,
    zone        TEXT NOT NULL,            -- red/blue/front/back/digit
    number      INTEGER NOT NULL,
    position    INTEGER DEFAULT 0,        -- 位序（排列3/5、七星彩用）
    UNIQUE (game, issue, zone, number)
);

CREATE INDEX IF NOT EXISTS idx_lottery_dn_lookup
    ON lottery_draw_numbers (game, zone, number, issue DESC);

-- ================================================================
-- 3. 预测留档（用于回测）
-- ================================================================
CREATE TABLE IF NOT EXISTS lottery_predictions (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    game        TEXT NOT NULL,
    target_issue TEXT DEFAULT '',         -- 预测的目标期号（能推出来就填）
    method      TEXT NOT NULL,            -- comprehensive/long/short/mystic
    picks       TEXT NOT NULL DEFAULT '[]',   -- JSON：{"red":[..],"blue":[..]}
    detail      TEXT NOT NULL DEFAULT '[]',  -- JSON：每个号码的完整依据
    confidence  REAL DEFAULT 0,           -- 模型强度 0-1（不是中奖概率）
    data_source TEXT DEFAULT '',          -- 本次预测所依据数据的来源
    draw_count  INTEGER DEFAULT 0,        -- 依据了多少期
    created_at  TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_lottery_pred_game
    ON lottery_predictions (game, created_at DESC);

-- ================================================================
-- 4. 玄学映射表（号码 → 五行/卦象/河图数）
-- ================================================================
CREATE TABLE IF NOT EXISTS lottery_mystic_map (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    number      INTEGER NOT NULL,
    scope       TEXT NOT NULL DEFAULT 'universal', -- universal/red/blue/front/back
    wuxing      TEXT DEFAULT '',          -- 五行
    yin_yang    TEXT DEFAULT '',          -- 阴阳
    gan         TEXT DEFAULT '',          -- 天干
    zhi         TEXT DEFAULT '',          -- 地支
    bagua       TEXT DEFAULT '',          -- 八卦
    hou_tian    INTEGER DEFAULT 0,        -- 后天八卦数（洛书）
    xian_tian   INTEGER DEFAULT 0,        -- 先天八卦数
    gua_name    TEXT DEFAULT '',          -- 六十四卦名
    gua_judge   TEXT DEFAULT '',          -- 卦辞
    gua_advice  TEXT DEFAULT '',          -- 断语
    weight      REAL DEFAULT 1.0,         -- 该映射的权重
    note        TEXT DEFAULT '',
    UNIQUE (number, scope)
);

-- ================================================================
-- 5. 抓取日志（数据可追溯）
-- ================================================================
CREATE TABLE IF NOT EXISTS lottery_fetch_log (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    game        TEXT NOT NULL,
    ok          INTEGER DEFAULT 0,
    rows        INTEGER DEFAULT 0,
    source      TEXT DEFAULT '',
    url         TEXT DEFAULT '',
    message     TEXT DEFAULT '',
    elapsed_ms  INTEGER DEFAULT 0,
    created_at  TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_lottery_fetch_log
    ON lottery_fetch_log (game, created_at DESC);
