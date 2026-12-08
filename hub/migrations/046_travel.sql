-- 046_travel.sql
--
-- 出行游玩（2026-11-30）
--
-- 用户诉求：
--   「选择游玩的人员、游玩目标后，自动匹配整个外出游玩的方案，
--     比如我选择了我和雪宝，周末自驾 2 日游，然后后台爬取附近的信息
--     （景点、餐饮、娱乐等），然后结合我们的出行工具（这些信息 ima 里面有，
--     爬取之后写入后台），然后就生成了一个佛山附近 2 日自驾游方案；
--     又比如我选择了我和雪宝，晚上 6 点-10 点找点儿事儿做，
--     可能就自动推荐了去按摩或者 KTV 等娱乐方式」
--
-- 设计要点：
--   1. **人是一等公民** —— 同行人档案带偏好（忌口、节奏、体力），
--      方案生成时逐条匹配，不是随便凑。
--   2. **出行工具是硬约束** —— 极氪 7X（市内/近郊）/ 问界 M9（长途）/ 台铃（短程）。
--      IMA 明确写「禁止擅自假设车型（曾被打回）」，所以车辆是查表来的，不是猜的。
--   3. **地点库要能长大** —— 爬取到的景点/餐饮/娱乐写进同一张表，
--      带上来源标记，下次不用重复爬。
--   4. **时间窗驱动匹配** —— 「18:00-22:00」这种时段只能匹配
--      该时段营业、且节奏适配的品类（按摩/KTV/夜宵/酒吧），不匹配早市/博物馆。

-- ================================================================
-- 1. 同行人（核心人员）
-- ================================================================
CREATE TABLE IF NOT EXISTS travel_companions (
    id             INTEGER PRIMARY KEY AUTOINCREMENT,
    name           TEXT NOT NULL UNIQUE,
    relation       TEXT DEFAULT '',           -- 本人/妻子/好友/同事/家人
    phone          TEXT DEFAULT '',
    city           TEXT DEFAULT '',           -- 常住城市（雷嘉诚夫妇=广州）
    -- 偏好与约束（方案匹配时逐条对照）
    dietary        TEXT DEFAULT '',           -- 忌口/忌辣/不吃辣/素食
    drinks         TEXT DEFAULT '',           -- 喝什么
    pace           TEXT DEFAULT '',           -- 慢/中/快 —— 决定一天塞几个点
    bedtime        TEXT DEFAULT '',           -- 睡觉时间（决定夜场要不要收尾）
    budget_level   TEXT DEFAULT '中',         -- 实惠/中/高档
    interests      TEXT DEFAULT '',           -- 逗号分隔：自驾/美食/KTV/按摩/自然/购物/亲子
    energy_limit   REAL DEFAULT 0,            -- 体力上限（小时），0=不限
    notes          TEXT DEFAULT '',
    is_core        INTEGER DEFAULT 0,         -- 核心人员（常一起玩的）
    is_default     INTEGER DEFAULT 0,         -- 默认同行（出行规划必问的人）
    status         TEXT DEFAULT 'active',
    created_at     TEXT NOT NULL,
    updated_at     TEXT NOT NULL
);

-- ================================================================
-- 2. 出行工具（车辆 / 交通）
-- ================================================================
CREATE TABLE IF NOT EXISTS travel_vehicles (
    id             INTEGER PRIMARY KEY AUTOINCREMENT,
    name           TEXT NOT NULL,             -- 极氪 7X
    plate          TEXT DEFAULT '',           -- 极氪 7X
    kind           TEXT DEFAULT 'car',        -- car / ebike / flight / train
    color          TEXT DEFAULT '',
    seats          INTEGER DEFAULT 5,
    range_km       REAL DEFAULT 0,            -- 续航
    energy         TEXT DEFAULT '',           -- 纯电 / 混动 / 燃油
    -- 使用规则（IMA 明确：市内/近郊→7X，长途→M9，短程→台铃）
    use_for        TEXT DEFAULT '',           -- 市内/近郊, 长途, 短程代步
    max_trip_km    REAL DEFAULT 0,            -- 单次建议最远（7X=300，M9=800）
    daily_cost     REAL DEFAULT 0,            -- 日均成本（油+电+过路）
    notes          TEXT DEFAULT '',
    source         TEXT DEFAULT 'ima',        -- ima / manual
    created_at     TEXT NOT NULL,
    updated_at     TEXT NOT NULL
);

-- ================================================================
-- 3. 地点库（景点 / 餐饮 / 娱乐 / 酒店 / 其他）
-- ================================================================
CREATE TABLE IF NOT EXISTS travel_places (
    id             INTEGER PRIMARY KEY AUTOINCREMENT,
    name           TEXT NOT NULL,
    category       TEXT NOT NULL,             -- 景点/餐饮/娱乐/酒店/夜宵/酒吧/KTV/按摩/咖啡/商圈
    city           TEXT DEFAULT '',
    district       TEXT DEFAULT '',
    address        TEXT DEFAULT '',
    lat            REAL DEFAULT 0,
    lng            REAL DEFAULT 0,
    -- 时间窗（小时，0-24，跨夜用 end<start 表示）
    open_from      REAL DEFAULT 0,
    open_to        REAL DEFAULT 24,
    avg_cost       REAL DEFAULT 0,            -- 人均
    duration_min   INTEGER DEFAULT 0,         -- 建议停留时长
    score          REAL DEFAULT 0,            -- 评分
    tags           TEXT DEFAULT '',           -- 逗号分隔
    suitable_for   TEXT DEFAULT '',           -- 逗号分隔：约会/亲子/朋友/独处/长辈
    best_pace      TEXT DEFAULT '',           -- 慢/中/快
    distance_km    REAL DEFAULT 0,            -- 距出发地
    drive_min      INTEGER DEFAULT 0,         -- 车程（分钟）
    phone          TEXT DEFAULT '',
    booking_needed INTEGER DEFAULT 0,        -- 是否要提前订
    source         TEXT DEFAULT 'manual',     -- manual / crawler / ima
    source_url     TEXT DEFAULT '',
    note           TEXT DEFAULT '',
    status         TEXT DEFAULT 'active',
    created_at     TEXT NOT NULL,
    updated_at     TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_travel_places_cat  ON travel_places(category, city);
CREATE INDEX IF NOT EXISTS idx_travel_places_time ON travel_places(category, open_from);

-- ================================================================
-- 4. 玩法目标（用户勾选的那个「想干嘛」）
-- ================================================================
CREATE TABLE IF NOT EXISTS travel_goals (
    id             INTEGER PRIMARY KEY AUTOINCREMENT,
    name           TEXT NOT NULL,             -- 周末自驾 2 日游
    code           TEXT DEFAULT '',           -- weekend_drive_2d
    duration_hours REAL DEFAULT 0,           -- 总时长（小时）
    days           INTEGER DEFAULT 1,
    -- 时段（0-24）；夜间娱乐填 18-22
    start_hour     REAL DEFAULT 0,
    end_hour       REAL DEFAULT 24,
    categories     TEXT DEFAULT '',           -- 逗号分隔：景点,餐饮,娱乐
    needs_car      INTEGER DEFAULT 0,
    needs_hotel    INTEGER DEFAULT 0,
    pace           TEXT DEFAULT '中',
    budget_level   TEXT DEFAULT '中',
    template       TEXT DEFAULT '',           -- JSON：模板化的时间线骨架
    desc           TEXT DEFAULT '',
    icon           TEXT DEFAULT '🎯',
    status         TEXT DEFAULT 'active',
    created_at     TEXT NOT NULL,
    updated_at     TEXT NOT NULL
);

-- ================================================================
-- 5. 生成好的方案
-- ================================================================
CREATE TABLE IF NOT EXISTS travel_plans (
    id             INTEGER PRIMARY KEY AUTOINCREMENT,
    title          TEXT NOT NULL,
    goal_id        INTEGER REFERENCES travel_goals(id) ON DELETE SET NULL,
    date_from      TEXT DEFAULT '',
    date_to        TEXT DEFAULT '',
    companions     TEXT DEFAULT '',           -- 逗号分隔的人名
    vehicle_id     INTEGER REFERENCES travel_vehicles(id) ON DELETE SET NULL,
    timeline       TEXT DEFAULT '',           -- JSON：时间线
    total_cost     REAL DEFAULT 0,
    total_drive_km REAL DEFAULT 0,
    total_drive_min INTEGER DEFAULT 0,
    summary        TEXT DEFAULT '',
    ai_comment     TEXT DEFAULT '',
    status         TEXT DEFAULT 'draft',      -- draft / confirmed / done / cancelled
    created_at     TEXT NOT NULL,
    updated_at     TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_travel_plans_date ON travel_plans(date_from);

-- ================================================================
-- 6. 方案里的每一站
-- ================================================================
CREATE TABLE IF NOT EXISTS travel_plan_items (
    id             INTEGER PRIMARY KEY AUTOINCREMENT,
    plan_id        INTEGER NOT NULL REFERENCES travel_plans(id) ON DELETE CASCADE,
    place_id       INTEGER REFERENCES travel_places(id) ON DELETE SET NULL,
    seq            INTEGER DEFAULT 0,
    start_at       TEXT DEFAULT '',           -- HH:MM
    duration_min   INTEGER DEFAULT 0,
    title          TEXT NOT NULL,
    category       TEXT DEFAULT '',
    why            TEXT DEFAULT '',           -- 为什么安排这一站（匹配了谁的什么偏好）
    cost           REAL DEFAULT 0,
    drive_min      INTEGER DEFAULT 0,
    note           TEXT DEFAULT ''
);

CREATE INDEX IF NOT EXISTS idx_travel_items_plan ON travel_plan_items(plan_id, seq);

-- ================================================================
-- 7. 爬取日志
-- ================================================================
CREATE TABLE IF NOT EXISTS travel_crawl_log (
    id             INTEGER PRIMARY KEY AUTOINCREMENT,
    city           TEXT DEFAULT '',
    categories     TEXT DEFAULT '',
    keyword        TEXT DEFAULT '',
    source         TEXT DEFAULT '',           -- 高德/大众点评/百度…
    status         TEXT DEFAULT 'ok',        -- ok / failed / skipped
    found          INTEGER DEFAULT 0,
    saved          INTEGER DEFAULT 0,
    message        TEXT DEFAULT '',
    started_at     TEXT NOT NULL,
    finished_at    TEXT DEFAULT ''
);

-- ================================================================
-- 8. 收藏 / 去过
-- ================================================================
CREATE TABLE IF NOT EXISTS travel_wishlist (
    id             INTEGER PRIMARY KEY AUTOINCREMENT,
    place_id       INTEGER REFERENCES travel_places(id) ON DELETE CASCADE,
    companion_id   INTEGER REFERENCES travel_companions(id) ON DELETE CASCADE,
    status         TEXT DEFAULT 'want',      -- want / been / disliked
    rating         REAL DEFAULT 0,
    note           TEXT DEFAULT '',
    created_at     TEXT NOT NULL,
    updated_at     TEXT NOT NULL,
    UNIQUE(place_id, companion_id)
);
