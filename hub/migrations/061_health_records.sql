-- 061_health_records.sql
--
-- 健康医疗 · 资料上传 / 连续指标记录 / 饮食识别（2026-12-01）
--
-- 用户诉求（逐条对应）：
--   「我无法上传病历、体检报告」        → health_documents（图片 / PDF / 文本）
--   「无法持续记录关键人信息」          → health_metrics_log（手动 + 自动，连续时序）
--   「无法拍照识别实物卡路里」          → health_meals（AI 识别食物与热量）
--
-- 设计要点：
--   1. **上传的文档不是死文件** —— 解析后 ocr_text（原文）与 parsed（结构化指标）
--      两份都要留：前者可追溯，后者直接进总览与趋势。
--   2. **指标日志与体检指标分开** —— health_metrics 是「一年一次体检」，
--      health_metrics_log 是「天天记」（体重、腰围、血压、步数、睡眠时长）。
--      两者在 API 层合并成同一条时间轴，但物理分表，语义不混。
--   3. **幂等** —— 全部 CREATE TABLE IF NOT EXISTS，可重复执行。

-- ================================================================
-- 1. 上传的医疗资料（病历 / 体检报告 / 化验单 / 影像报告 / 用药记录）
-- ================================================================
CREATE TABLE IF NOT EXISTS health_documents (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    member_id   INTEGER DEFAULT 1,
    doc_type    TEXT DEFAULT '',     -- 病历 / 体检报告 / 化验单 / 影像报告 / 用药记录
    title       TEXT DEFAULT '',
    file_name   TEXT DEFAULT '',
    file_path   TEXT DEFAULT '',     -- 存的路径（相对 data/health/docs）
    mime        TEXT DEFAULT '',
    size        INTEGER DEFAULT 0,
    ocr_text    TEXT DEFAULT '',     -- AI 解析出来的文字
    parsed      TEXT DEFAULT '{}',   -- 解析出的指标（值/单位/参考范围/异常标记）
    status      TEXT DEFAULT 'new',  -- new / parsed / reviewed
    created_at  TEXT,
    updated_at  TEXT
);

CREATE INDEX IF NOT EXISTS idx_hdoc_member ON health_documents(member_id, created_at);

-- ================================================================
-- 2. 连续指标日志（手动记录 / 拍照识别 / 设备同步）
-- ================================================================
CREATE TABLE IF NOT EXISTS health_metrics_log (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    member_id   INTEGER NOT NULL DEFAULT 1,
    metric_key  TEXT NOT NULL,       -- weight / waist / sbp / sleep_hours / steps / water_ml ...
    value       REAL DEFAULT 0,
    unit        TEXT DEFAULT '',
    measured_at TEXT NOT NULL,       -- YYYY-MM-DD（时间戳也接受）
    source      TEXT DEFAULT 'manual', -- manual / photo / device / import
    note        TEXT DEFAULT '',
    created_at  TEXT,
    updated_at  TEXT
);

CREATE INDEX IF NOT EXISTS idx_hml_member_key
    ON health_metrics_log(member_id, metric_key, measured_at);

-- ================================================================
-- 3. 饮食记录（拍照识别实物卡路里）
-- ================================================================
CREATE TABLE IF NOT EXISTS health_meals (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    member_id    INTEGER NOT NULL DEFAULT 1,
    eaten_at     TEXT NOT NULL,      -- YYYY-MM-DD
    meal_type    TEXT DEFAULT '',    -- 早餐 / 午餐 / 晚餐 / 加餐
    description  TEXT DEFAULT '',    -- 用户描述
    photo_path   TEXT DEFAULT '',    -- 照片路径（相对 data/health/photos）
    foods        TEXT DEFAULT '[]',  -- JSON：[{name, amount, kcal, protein, carb, fat}]
    kcal         REAL DEFAULT 0,     -- 总热量 kcal
    protein      REAL DEFAULT 0,     -- 蛋白 g
    carb         REAL DEFAULT 0,     -- 碳水 g
    fat          REAL DEFAULT 0,     -- 脂肪 g
    confidence   TEXT DEFAULT '',    -- AI 自评置信度 high/medium/low
    note         TEXT DEFAULT '',
    created_at   TEXT,
    updated_at   TEXT
);

CREATE INDEX IF NOT EXISTS idx_hmeal_member ON health_meals(member_id, eaten_at);

-- ================================================================
-- 4. 生活化总览的每日快照（睡眠/饮食/运动/情绪 四象限的每日结论）
--    —— 规则层算出来缓存，AI 只负责把结论说清楚。
-- ================================================================
CREATE TABLE IF NOT EXISTS health_daily_lifestyle (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    member_id   INTEGER NOT NULL DEFAULT 1,
    day         TEXT NOT NULL,       -- YYYY-MM-DD
    quadrant    TEXT NOT NULL,       -- sleep / diet / activity / mood
    score       REAL DEFAULT 0,      -- 0-100 达标分
    payload     TEXT DEFAULT '{}',    -- JSON：细节 + 具体建议
    created_at  TEXT,
    updated_at  TEXT,
    UNIQUE(member_id, day, quadrant)
);

CREATE INDEX IF NOT EXISTS idx_hdl_member_day
    ON health_daily_lifestyle(member_id, day);
