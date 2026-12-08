-- 020_fortune.sql —— 玄学命理模块数据表
--
-- 表名带 fortune_ 前缀。数据来源：
--   * 原项目 ~/WorkBuddy/AI综合办公台/projects/玄学推测
--       - proj/_meta/profile.json      → fortune_profiles / fortune_bazi
--       - proj/_meta/daily_cast/*.json → fortune_casts
--       - proj/_meta/history_daily.jsonl → fortune_readings（历史日运）
--       - proj/output/2026/*.html      → fortune_readings（历史 HTML 归档）
--
-- 铁律：不建第二个数据库文件，全部落在 data/hub.db。

-- ---------------------------------------------------------------- 命主档案
CREATE TABLE IF NOT EXISTS fortune_profiles (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    name          TEXT NOT NULL DEFAULT '命主',   -- 姓名
    gender        TEXT DEFAULT '男',               -- 男/女
    birth_date    TEXT,                            -- 阳历出生 YYYY-MM-DD
    birth_time    TEXT,                            -- 阳历出生时刻 HH:MM
    birth_lunar   TEXT,                            -- 农历出生（文本）
    shichen       TEXT,                            -- 时辰（子丑寅卯…）
    birth_place   TEXT,                            -- 出生地
    longitude     REAL,                            -- 经度（真太阳时校正用）
    timezone      TEXT DEFAULT 'Asia/Shanghai',
    is_default    INTEGER NOT NULL DEFAULT 0,      -- 是否默认档案
    note          TEXT,                            -- 备注
    -- 八字主盘（由出生信息或手工录入确定）
    bazi_year     TEXT,                            -- 年柱 干支
    bazi_month    TEXT,                            -- 月柱
    bazi_day      TEXT,                            -- 日柱
    bazi_hour     TEXT,                            -- 时柱
    day_master    TEXT,                            -- 日主（天干）
    day_element   TEXT,                            -- 日主五行
    strength      TEXT,                            -- 身强/身弱/中和
    season        TEXT,                            -- 月令（如 子月）
    xi            TEXT,                            -- 喜用神（逗号分隔）
    ji            TEXT,                            -- 忌神（逗号分隔）
    true_solar    TEXT,                            -- 真太阳时校正结果
    calibration   TEXT,                            -- JSON：评分标定值
    source        TEXT DEFAULT 'import',           -- import/manual
    created_at    TEXT NOT NULL DEFAULT (datetime('now','localtime')),
    updated_at    TEXT NOT NULL DEFAULT (datetime('now','localtime'))
);

CREATE INDEX IF NOT EXISTS idx_fortune_profiles_default
    ON fortune_profiles (is_default, id);

-- ---------------------------------------------------------------- 八字详情
-- 一行 = 一个命主的完整八字盘（干支/五行/大运/流年）
CREATE TABLE IF NOT EXISTS fortune_bazi (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    profile_id    INTEGER NOT NULL REFERENCES fortune_profiles(id) ON DELETE CASCADE,
    pillars       TEXT NOT NULL,        -- 四柱 JSON：{"year":"辛未","month":...}
    day_master    TEXT,
    day_element   TEXT,
    strength      TEXT,
    season        TEXT,
    wuxing        TEXT,                 -- 五行分布 JSON：{"木":0.18,...}
    wuxing_rank   TEXT,                 -- 旺衰排行 JSON：["土","金",...]
    dayun         TEXT,                 -- 大运 JSON：{"start_year":..,"list":[...]}
    dayun_start_year  INTEGER,
    dayun_start_month INTEGER,
    liunian       TEXT,                 -- 流年 JSON：{"2026":{"ganzhi":"丙午",...}}
    shishen       TEXT,                 -- 十神 JSON：{"year":"七杀",...}
    note          TEXT,
    created_at    TEXT NOT NULL DEFAULT (datetime('now','localtime')),
    updated_at    TEXT NOT NULL DEFAULT (datetime('now','localtime')),
    UNIQUE (profile_id)
);

-- ---------------------------------------------------------------- 推演结果
-- 一行 = 某个周期（day/week/month/quarter/year）的一次推演
CREATE TABLE IF NOT EXISTS fortune_readings (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    profile_id    INTEGER REFERENCES fortune_profiles(id) ON DELETE CASCADE,
    cycle         TEXT NOT NULL,        -- day/week/month/quarter/year
    anchor_date   TEXT NOT NULL,        -- 周期锚点日 YYYY-MM-DD
    period_start  TEXT,                 -- 周期起
    period_end    TEXT,                 -- 周期止
    period_label  TEXT,                 -- 展示用标签（如「2026 年第 4 季度」）
    total_score   REAL,
    strongest     TEXT,
    weakest       TEXT,
    dimensions    TEXT,                 -- JSON：六维分数
    score_detail  TEXT,                 -- JSON：各维评分构成
    calendar      TEXT,                 -- JSON：万年历推算
    bazi_flow     TEXT,                 -- JSON：流年/流月/流日/大运
    cast          TEXT,                 -- JSON：大六壬课
    tarot         TEXT,                 -- JSON：塔罗牌
    interpretation TEXT,                -- AI 解读文案
    html          TEXT,                 -- 渲染好的 HTML 片段
    source        TEXT DEFAULT 'compute', -- compute/import/history
    created_at    TEXT NOT NULL DEFAULT (datetime('now','localtime')),
    UNIQUE (profile_id, cycle, anchor_date)
);

CREATE INDEX IF NOT EXISTS idx_fortune_readings_lookup
    ON fortune_readings (cycle, anchor_date DESC);

-- ---------------------------------------------------------------- 占卜记录
-- 一行 = 一次占卜（八卦/易经/六壬/梅花/塔罗/星象）
CREATE TABLE IF NOT EXISTS fortune_divinations (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    profile_id    INTEGER REFERENCES fortune_profiles(id) ON DELETE CASCADE,
    system        TEXT NOT NULL,        -- bagua/yijing/liuren/meihua/tarot/astro
    question      TEXT,                 -- 所问之事
    query         TEXT,                 -- 起卦参数 JSON（数字/时间/牌阵…）
    result        TEXT,                 -- 推算结果 JSON（卦象/课体/牌面…）
    interpretation TEXT,                -- AI 解读文案
    asked_at      TEXT NOT NULL DEFAULT (datetime('now','localtime')),
    created_at    TEXT NOT NULL DEFAULT (datetime('now','localtime'))
);

CREATE INDEX IF NOT EXISTS idx_fortune_divinations_system
    ON fortune_divinations (system, asked_at DESC);

-- ---------------------------------------------------------------- 每日缓存
-- 原项目 proj/_meta/daily_cast/*.json 的内容（一事一课的大六壬课）
CREATE TABLE IF NOT EXISTS fortune_casts (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    cast_date     TEXT NOT NULL,        -- 起课日期 YYYY-MM-DD
    jieqi         TEXT,                 -- 节气
    cmonth        TEXT,                 -- 农历月
    day_ganzhi    TEXT,
    hour_ganzhi   TEXT,
    hour_used     INTEGER,
    geju          TEXT,                 -- 格局 JSON
    ri_ma         TEXT,
    san_chuan     TEXT,                 -- 三传 JSON
    si_ke         TEXT,                 -- 四课 JSON
    tian_di_pan   TEXT,                 -- 天地盘 JSON
    di_zhuan      TEXT,                 -- 地转天盘 JSON
    xiaoliuren    TEXT,                 -- 小六壬简断
    raw           TEXT,                 -- 原始 JSON
    created_at    TEXT NOT NULL DEFAULT (datetime('now','localtime')),
    UNIQUE (cast_date)
);

CREATE INDEX IF NOT EXISTS idx_fortune_casts_date
    ON fortune_casts (cast_date DESC);
