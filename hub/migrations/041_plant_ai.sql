-- 植物看台（plant）· 智能录入扩展
--
-- 新增两张表：
--   plant_profiles          用户档案（住址 / 气候偏好 / 养护风格）
--   plant_ai_recognitions   AI 智能识别记录（识别元数据 + 建议 + 天气快照）
--
-- 同时给 plant_specimens 补两个字段：
--   fert_freq    施肥周期（天）
--   ai_recog_id  最近一次 AI 识别的记录 id
--
-- 说明：ALTER TABLE ADD COLUMN 在 SQLite 里是幂等的友好写法，
--      但迁移脚本只执行一次，所以这里直接加，不做条件判断。

-- ============================================================
-- 1. 用户档案（住址等）
-- ============================================================
CREATE TABLE IF NOT EXISTS plant_profiles (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    name            TEXT DEFAULT '',               -- 称呼
    address         TEXT DEFAULT '',               -- 住址（城市/区/街道）
    city            TEXT DEFAULT '',               -- 城市（用于查天气）
    latitude        REAL DEFAULT 0,                -- 纬度（可选，优先于城市）
    longitude       REAL DEFAULT 0,                -- 经度（可选，优先于城市）
    climate         TEXT DEFAULT '',               -- 气候偏好（耐寒/怕冻/喜湿…）
    care_style      TEXT DEFAULT '',               -- 养护风格（懒人/精细/自动提醒）
    watering_style  TEXT DEFAULT '',               -- 浇水风格（见干见湿/固定周期）
    note            TEXT DEFAULT '',               -- 备注
    created_at      TEXT NOT NULL,
    updated_at      TEXT NOT NULL
);

-- ============================================================
-- 2. AI 识别记录
-- ============================================================
CREATE TABLE IF NOT EXISTS plant_ai_recognitions (
    id                INTEGER PRIMARY KEY AUTOINCREMENT,
    specimen_id       INTEGER DEFAULT NULL,        -- 采纳后关联的植物档案
    photo             TEXT DEFAULT '',             -- 识别用的照片（相对 UPLOAD_DIR）
    plant_name        TEXT DEFAULT '',             -- 识别出的植物名
    scientific_name   TEXT DEFAULT '',             -- 学名
    family            TEXT DEFAULT '',             -- 科属
    confidence        REAL DEFAULT 0,              -- 置信度 0-1
    soil_status       TEXT DEFAULT '',             -- 土壤状态
    pot_type          TEXT DEFAULT '',             -- 花盆类型
    light_advice      TEXT DEFAULT '',             -- 光照建议
    water_freq_days   INTEGER DEFAULT 0,           -- 浇水频率（天）
    fert_freq_days    INTEGER DEFAULT 0,           -- 施肥频率（天）
    humidity_need     TEXT DEFAULT '',             -- 湿度要求
    diseases          TEXT DEFAULT '',             -- 常见病害
    location_advice   TEXT DEFAULT '',             -- 摆放位置建议
    recognize_note    TEXT DEFAULT '',             -- 识别说明
    weather           TEXT DEFAULT '',             -- 天气快照（JSON）
    address_used      TEXT DEFAULT '',             -- 识别时用的住址
    suggestion        TEXT DEFAULT '',             -- 整体养护建议（文字）
    raw               TEXT DEFAULT '',             -- 模型原始返回（JSON，排查用）
    provider          TEXT DEFAULT '',             -- 用了哪个引擎
    model             TEXT DEFAULT '',
    degraded          INTEGER DEFAULT 0,           -- 1 = 走了降级引擎
    created_at        TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_plant_ai_rec_specimen
    ON plant_ai_recognitions(specimen_id);
CREATE INDEX IF NOT EXISTS idx_plant_ai_rec_created
    ON plant_ai_recognitions(created_at);

-- ============================================================
-- 3. plant_specimens 补字段
-- ============================================================
ALTER TABLE plant_specimens ADD COLUMN fert_freq INTEGER DEFAULT 0;
ALTER TABLE plant_specimens ADD COLUMN ai_recog_id INTEGER DEFAULT 0;
