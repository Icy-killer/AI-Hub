-- 植物看台（plant）· 数据表
--
-- 八模块植物养护台。所有表带 plant_ 前缀，数据并入工作台统一库 data/hub.db。
--
-- 八张表：
--   plant_specimens           植物档案（花园）
--   plant_care_logs           养护记录（浇水/施肥/换盆/修剪/喷药）
--   plant_health_observations 健康观察（健康/亚健康/病态 + 照片）
--   plant_diaries             成长日记（正文 + 照片）
--   plant_tasks               养护待办 / 日历计划
--   plant_issues              问题记录（病虫害 + 处理方案）
--   plant_knowledge           知识卡
--   plant_reports             养花报告（周期统计 + AI 文字分析）

-- ============================================================
-- 1. 植物档案
-- ============================================================
CREATE TABLE IF NOT EXISTS plant_specimens (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    name            TEXT NOT NULL,                 -- 名称（如「龟背竹·一号」）
    species         TEXT DEFAULT '',               -- 品种（Monstera deliciosa）
    category        TEXT DEFAULT '观叶',           -- 观叶/多肉/开花/香草/水生
    purchase_date   TEXT DEFAULT '',               -- 购入日期 YYYY-MM-DD
    location        TEXT DEFAULT '',               -- 摆放位置
    light           TEXT DEFAULT '',               -- 光照需求
    water_freq      INTEGER DEFAULT 7,            -- 浇水周期（天）
    status          TEXT DEFAULT '健康',           -- 健康/亚健康/病态/休眠
    height_cm       REAL DEFAULT 0,                -- 当前高度（厘米）
    pot_size        TEXT DEFAULT '',               -- 盆径
    note            TEXT DEFAULT '',               -- 备注
    photo           TEXT DEFAULT '',               -- 封面照（相对 UPLOAD_DIR）
    last_watered    TEXT DEFAULT '',               -- 最近浇水日期
    last_fertilized TEXT DEFAULT '',               -- 最近施肥日期
    archived        INTEGER DEFAULT 0,             -- 1 = 已移出花园
    created_at      TEXT NOT NULL,
    updated_at      TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_plant_specimens_status ON plant_specimens(status);
CREATE INDEX IF NOT EXISTS idx_plant_specimens_name   ON plant_specimens(name);

-- ============================================================
-- 2. 养护记录
-- ============================================================
CREATE TABLE IF NOT EXISTS plant_care_logs (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    specimen_id INTEGER REFERENCES plant_specimens(id) ON DELETE CASCADE,
    type        TEXT NOT NULL DEFAULT '浇水',      -- 浇水/施肥/换盆/修剪/喷药/松土
    happened_on TEXT NOT NULL,                     -- YYYY-MM-DD
    amount      TEXT DEFAULT '',                   -- 用量描述（200ml / 半勺缓释肥）
    note        TEXT DEFAULT '',
    created_at  TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_plant_care_logs_spec ON plant_care_logs(specimen_id);
CREATE INDEX IF NOT EXISTS idx_plant_care_logs_date ON plant_care_logs(happened_on);

-- ============================================================
-- 3. 健康观察
-- ============================================================
CREATE TABLE IF NOT EXISTS plant_health_observations (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    specimen_id INTEGER REFERENCES plant_specimens(id) ON DELETE CASCADE,
    observed_on TEXT NOT NULL,                     -- YYYY-MM-DD
    level       TEXT NOT NULL DEFAULT '健康',      -- 健康/亚健康/病态
    score       INTEGER DEFAULT 100,               -- 0-100 健康分
    symptoms    TEXT DEFAULT '',                   -- 症状描述
    photo       TEXT DEFAULT '',                   -- 照片（相对 UPLOAD_DIR）
    advice      TEXT DEFAULT '',                   -- AI 给的建议
    created_at  TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_plant_health_spec ON plant_health_observations(specimen_id);
CREATE INDEX IF NOT EXISTS idx_plant_health_date ON plant_health_observations(observed_on);

-- ============================================================
-- 4. 成长日记
-- ============================================================
CREATE TABLE IF NOT EXISTS plant_diaries (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    specimen_id INTEGER REFERENCES plant_specimens(id) ON DELETE CASCADE,
    written_on  TEXT NOT NULL,                     -- YYYY-MM-DD
    title       TEXT DEFAULT '',
    body        TEXT DEFAULT '',                   -- 正文
    photo       TEXT DEFAULT '',                   -- 照片
    mood        TEXT DEFAULT '',                   -- 心情/标签
    created_at  TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_plant_diaries_spec ON plant_diaries(specimen_id);
CREATE INDEX IF NOT EXISTS idx_plant_diaries_date ON plant_diaries(written_on);

-- ============================================================
-- 5. 待办 / 养护日历计划
-- ============================================================
CREATE TABLE IF NOT EXISTS plant_tasks (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    specimen_id INTEGER REFERENCES plant_specimens(id) ON DELETE SET NULL,
    title       TEXT NOT NULL,                     -- 待办标题
    kind        TEXT NOT NULL DEFAULT '浇水',      -- 浇水/施肥/换盆/修剪/喷药/其它
    planned_on  TEXT NOT NULL,                     -- 计划日期 YYYY-MM-DD
    status      TEXT NOT NULL DEFAULT '待办',      -- 待办/已完成/已跳过
    done_at     TEXT DEFAULT '',                   -- 完成时间
    note        TEXT DEFAULT '',
    created_at  TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_plant_tasks_date   ON plant_tasks(planned_on);
CREATE INDEX IF NOT EXISTS idx_plant_tasks_status ON plant_tasks(status);
CREATE INDEX IF NOT EXISTS idx_plant_tasks_spec   ON plant_tasks(specimen_id);

-- ============================================================
-- 6. 问题记录（病虫害 / 异常）
-- ============================================================
CREATE TABLE IF NOT EXISTS plant_issues (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    specimen_id INTEGER REFERENCES plant_specimens(id) ON DELETE CASCADE,
    title       TEXT NOT NULL,
    pest        TEXT DEFAULT '',                   -- 病虫害类型（红蜘蛛/蚜虫/黑斑病…）
    part        TEXT DEFAULT '',                   -- 部位（叶片/茎/根部）
    severity    TEXT DEFAULT '轻微',               -- 轻微/中等/严重
    symptom     TEXT DEFAULT '',                   -- 症状描述
    plan        TEXT DEFAULT '',                   -- 处理方案
    status      TEXT NOT NULL DEFAULT '待处理',     -- 待处理/处理中/已解决
    photo       TEXT DEFAULT '',
    resolved_on TEXT DEFAULT '',
    created_at  TEXT NOT NULL,
    updated_at  TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_plant_issues_spec   ON plant_issues(specimen_id);
CREATE INDEX IF NOT EXISTS idx_plant_issues_status ON plant_issues(status);

-- ============================================================
-- 7. 知识卡
-- ============================================================
CREATE TABLE IF NOT EXISTS plant_knowledge (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    title      TEXT NOT NULL,
    category   TEXT DEFAULT '基础',                -- 基础/光照/浇水/土壤/施肥/病虫/繁殖
    body       TEXT DEFAULT '',
    tags       TEXT DEFAULT '',                    -- 逗号分隔标签
    source     TEXT DEFAULT '',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_plant_knowledge_cat  ON plant_knowledge(category);
CREATE INDEX IF NOT EXISTS idx_plant_knowledge_tags ON plant_knowledge(tags);

-- ============================================================
-- 8. 养花报告
-- ============================================================
CREATE TABLE IF NOT EXISTS plant_reports (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    period     TEXT NOT NULL,                      -- 周期（本周/本月/最近30天）
    start_on   TEXT DEFAULT '',                    -- YYYY-MM-DD
    end_on     TEXT DEFAULT '',                    -- YYYY-MM-DD
    stats      TEXT DEFAULT '{}',                  -- 统计 JSON
    analysis   TEXT DEFAULT '',                    -- AI 文字分析
    provider   TEXT DEFAULT '',                    -- 生成用的引擎
    model      TEXT DEFAULT '',
    created_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_plant_reports_created ON plant_reports(created_at);

-- ============================================================
-- 种子数据 —— 5 株示例植物 + 配套记录
-- ============================================================
INSERT INTO plant_specimens
    (name, species, category, purchase_date, location, light, water_freq,
     status, height_cm, pot_size, note, photo, last_watered, last_fertilized, created_at, updated_at)
SELECT
    '龟背竹·一号', 'Monstera deliciosa', '观叶', '2025-03-12', '客厅南窗',
    '明亮散射光，忌直晒', 7, '健康', 82, '24cm', '新叶已开裂三片，爬藤正常',
    '', date('now','localtime','-2 day'), date('now','localtime','-12 day'),
    datetime('now'), datetime('now')
WHERE NOT EXISTS (SELECT 1 FROM plant_specimens WHERE name='龟背竹·一号');

INSERT INTO plant_specimens
    (name, species, category, purchase_date, location, light, water_freq,
     status, height_cm, pot_size, note, photo, last_watered, last_fertilized, created_at, updated_at)
SELECT
    '琴叶榕', 'Ficus lyrata', '观叶', '2025-06-02', '书房窗边',
    '直射光 + 通风', 9, '亚健康', 145, '30cm', '下部叶片发黄脱落，注意浇水过量',
    '', date('now','localtime','-5 day'), date('now','localtime','-30 day'),
    datetime('now'), datetime('now')
WHERE NOT EXISTS (SELECT 1 FROM plant_specimens WHERE name='琴叶榕');

INSERT INTO plant_specimens
    (name, species, category, purchase_date, location, light, water_freq,
     status, height_cm, pot_size, note, photo, last_watered, last_fertilized, created_at, updated_at)
SELECT
    '多肉·桃蛋', 'Echeveria gracilis', '多肉', '2025-09-20', '阳台多肉架',
    '全日照', 18, '健康', 9, '10cm', '春秋生长期，冬季控水',
    '', date('now','localtime','-9 day'), date('now','localtime','-20 day'),
    datetime('now'), datetime('now')
WHERE NOT EXISTS (SELECT 1 FROM plant_specimens WHERE name='多肉·桃蛋');

INSERT INTO plant_specimens
    (name, species, category, purchase_date, location, light, water_freq,
     status, height_cm, pot_size, note, photo, last_watered, last_fertilized, created_at, updated_at)
SELECT
    '薄荷', 'Mentha spicata', '香草', '2026-04-08', '厨房窗台',
    '半阴', 3, '健康', 24, '12cm', '长得太猛，需要经常修剪',
    '', date('now','localtime','-1 day'), date('now','localtime','-8 day'),
    datetime('now'), datetime('now')
WHERE NOT EXISTS (SELECT 1 FROM plant_specimens WHERE name='薄荷');

INSERT INTO plant_specimens
    (name, species, category, purchase_date, location, light, water_freq,
     status, height_cm, pot_size, note, photo, last_watered, last_fertilized, created_at, updated_at)
SELECT
    '铜钱草', 'Hydrocotyle vulgaris', '水生', '2026-07-14', '卫生间窗台',
    '弱光耐荫', 4, '病态', 15, '12cm 陶盆', '叶缘焦枯，水质偏碱',
    '', date('now','localtime','-3 day'), date('now','localtime','-40 day'),
    datetime('now'), datetime('now')
WHERE NOT EXISTS (SELECT 1 FROM plant_specimens WHERE name='铜钱草');

-- 养护记录
INSERT INTO plant_care_logs (specimen_id, type, happened_on, amount, note, created_at)
SELECT id, '浇水', date('now','localtime','-2 day'), '300ml', '土干透了才浇，浇透到底',
       datetime('now') FROM plant_specimens WHERE name='龟背竹·一号'
  AND NOT EXISTS (SELECT 1 FROM plant_care_logs WHERE note='土干透了才浇，浇透到底');

INSERT INTO plant_care_logs (specimen_id, type, happened_on, amount, note, created_at)
SELECT id, '施肥', date('now','localtime','-12 day'), '缓释肥 5 粒', '换盆后缓苗期，薄肥',
       datetime('now') FROM plant_specimens WHERE name='龟背竹·一号'
  AND NOT EXISTS (SELECT 1 FROM plant_care_logs WHERE amount='缓释肥 5 粒');

INSERT INTO plant_care_logs (specimen_id, type, happened_on, amount, note, created_at)
SELECT id, '修剪', date('now','localtime','-4 day'), '剪 3 支', '剪掉徒长的老叶，剪口晾干',
       datetime('now') FROM plant_specimens WHERE name='薄荷'
  AND NOT EXISTS (SELECT 1 FROM plant_care_logs WHERE note='剪掉徒长的老叶，剪口晾干');

INSERT INTO plant_care_logs (specimen_id, type, happened_on, amount, note, created_at)
SELECT id, '换盆', date('now','localtime','-40 day'), '24cm 陶盆', '换成颗粒土配方，底垫陶粒',
       datetime('now') FROM plant_specimens WHERE name='龟背竹·一号'
  AND NOT EXISTS (SELECT 1 FROM plant_care_logs WHERE amount='24cm 陶盆');

-- 健康观察
INSERT INTO plant_health_observations (specimen_id, observed_on, level, score, symptoms, advice, created_at)
SELECT id, date('now','localtime','-2 day'), '健康', 92,
       '叶色浓绿，新叶展开正常，无虫',
       '状态良好，继续保持当前浇水节奏', datetime('now')
  FROM plant_specimens WHERE name='龟背竹·一号'
  AND NOT EXISTS (SELECT 1 FROM plant_health_observations WHERE score=92);

INSERT INTO plant_health_observations (specimen_id, observed_on, level, score, symptoms, advice, created_at)
SELECT id, date('now','localtime','-5 day'), '亚健康', 68,
       '底部两片老叶发黄脱落，盆土偏湿',
       '控水并移到通风处，检查是否有烂根', datetime('now')
  FROM plant_specimens WHERE name='琴叶榕'
  AND NOT EXISTS (SELECT 1 FROM plant_health_observations WHERE score=68);

INSERT INTO plant_health_observations (specimen_id, observed_on, level, score, symptoms, advice, created_at)
SELECT id, date('now','localtime','-3 day'), '病态', 42,
       '叶缘焦枯发褐，盆土表面泛白（碱化）',
       '换水并加硫酸亚铁调酸，避开强光', datetime('now')
  FROM plant_specimens WHERE name='铜钱草'
  AND NOT EXISTS (SELECT 1 FROM plant_health_observations WHERE score=42);

-- 成长日记
INSERT INTO plant_diaries (specimen_id, written_on, title, body, mood, created_at)
SELECT id, date('now','localtime','-2 day'), '新叶终于开裂',
       '今天发现龟背竹顶芽展开了一片新叶，边缘裂了三道，裂口很规整，比上一片好看。换盆之后整株明显精神了。',
       '期待', datetime('now') FROM plant_specimens WHERE name='龟背竹·一号'
  AND NOT EXISTS (SELECT 1 FROM plant_diaries WHERE title='新叶终于开裂');

INSERT INTO plant_diaries (specimen_id, written_on, title, body, mood, created_at)
SELECT id, date('now','localtime','-6 day'), '薄荷长得太猛',
       '两周没剪，已经窜到 24 公分，掐尖之后侧芽应该会更多。摘了一把泡水喝，凉凉的。',
       '忙碌', datetime('now') FROM plant_specimens WHERE name='薄荷'
  AND NOT EXISTS (SELECT 1 FROM plant_diaries WHERE title='薄荷长得太猛');

INSERT INTO plant_diaries (specimen_id, written_on, title, body, mood, created_at)
SELECT id, date('now','localtime','-15 day'), '琴叶榕的警讯',
       '发现底部老叶发黄，怀疑是浇多了。查了一下盆底排水孔好像有点堵，清理一下试试。',
       '担心', datetime('now') FROM plant_specimens WHERE name='琴叶榕'
  AND NOT EXISTS (SELECT 1 FROM plant_diaries WHERE title='琴叶榕的警讯');

-- 待办 / 日历
INSERT INTO plant_tasks (specimen_id, title, kind, planned_on, status, done_at, note, created_at)
SELECT id, '给龟背竹浇水', '浇水', date('now','localtime'), '待办', '', '约 300ml，浇透到底',
       datetime('now') FROM plant_specimens WHERE name='龟背竹·一号'
  AND NOT EXISTS (SELECT 1 FROM plant_tasks WHERE title='给龟背竹浇水');

INSERT INTO plant_tasks (specimen_id, title, kind, planned_on, status, done_at, note, created_at)
SELECT id, '薄荷掐尖修剪', '修剪', date('now','localtime'), '待办', '', '摘心促分枝',
       datetime('now') FROM plant_specimens WHERE name='薄荷'
  AND NOT EXISTS (SELECT 1 FROM plant_tasks WHERE title='薄荷掐尖修剪');

INSERT INTO plant_tasks (specimen_id, title, kind, planned_on, status, done_at, note, created_at)
SELECT id, '琴叶榕控水观察', '浇水', date('now','localtime'), '待办', '', '推迟 3 天，先观察叶色',
       datetime('now') FROM plant_specimens WHERE name='琴叶榕'
  AND NOT EXISTS (SELECT 1 FROM plant_tasks WHERE title='琴叶榕控水观察');

INSERT INTO plant_tasks (specimen_id, title, kind, planned_on, status, done_at, note, created_at)
SELECT id, '给多肉换个大盆', '换盆', date('now','localtime','+3 day'), '待办', '', '换 12cm 陶盆',
       datetime('now') FROM plant_specimens WHERE name='多肉·桃蛋'
  AND NOT EXISTS (SELECT 1 FROM plant_tasks WHERE title='给多肉换个大盆');

INSERT INTO plant_tasks (specimen_id, title, kind, planned_on, status, done_at, note, created_at)
SELECT id, '铜钱草换水调酸', '换盆', date('now','localtime','+1 day'), '待办', '', '加硫酸亚铁',
       datetime('now') FROM plant_specimens WHERE name='铜钱草'
  AND NOT EXISTS (SELECT 1 FROM plant_tasks WHERE title='铜钱草换水调酸');

INSERT INTO plant_tasks (specimen_id, title, kind, planned_on, status, done_at, note, created_at)
SELECT id, '龟背竹追肥', '施肥', date('now','localtime','-6 day'), '已完成',
       datetime('now','localtime','-6 day'), '缓释肥 5 粒', datetime('now')
  FROM plant_specimens WHERE name='龟背竹·一号'
  AND NOT EXISTS (SELECT 1 FROM plant_tasks WHERE title='龟背竹追肥');

-- 问题记录
INSERT INTO plant_issues (specimen_id, title, pest, part, severity, symptom, plan, status, resolved_on, created_at, updated_at)
SELECT id, '琴叶榕老叶发黄', '沤根', '根部 / 老叶', '中等',
       '底部叶片发黄脱落，盆土长期潮湿，疑有烂根',
       '停水 5 天，撬盆检查根系，剪除黑根并换疏松土', '处理中', '',
       datetime('now'), datetime('now')
  FROM plant_specimens WHERE name='琴叶榕'
  AND NOT EXISTS (SELECT 1 FROM plant_issues WHERE title='琴叶榕老叶发黄');

INSERT INTO plant_issues (specimen_id, title, pest, part, severity, symptom, plan, status, resolved_on, created_at, updated_at)
SELECT id, '铜钱草叶缘焦枯', '水质碱化', '叶缘', '轻微',
       '叶尖叶缘发褐干枯，盆土表面结白霜',
       '换成雨水或静置自来水，加少量硫酸亚铁调酸', '待处理', '',
       datetime('now'), datetime('now')
  FROM plant_specimens WHERE name='铜钱草'
  AND NOT EXISTS (SELECT 1 FROM plant_issues WHERE title='铜钱草叶缘焦枯');

INSERT INTO plant_issues (specimen_id, title, pest, part, severity, symptom, plan, status, resolved_on, created_at, updated_at)
SELECT id, '龟背竹叶背小虫', '红蜘蛛', '叶背', '轻微',
       '叶背有细小黄点和丝网，怀疑红蜘蛛',
       '用棉签蘸酒精擦叶背，连续三次并隔离其它植物', '已解决',
       date('now','localtime','-10 day'),
       datetime('now','localtime','-12 day'), datetime('now')
  FROM plant_specimens WHERE name='龟背竹·一号'
  AND NOT EXISTS (SELECT 1 FROM plant_issues WHERE title='龟背竹叶背小虫');

-- 知识卡（正文里的换行用 char(10) 拼接，避免 SQL 字符串里出现真换行）
INSERT INTO plant_knowledge (title, category, body, tags, source, created_at, updated_at)
SELECT '龟背竹叶片不开裂怎么办', '基础',
       '龟背竹幼株不开裂是正常的，需要足够的养分与空间。' || char(10) ||
       '1. 每年春季换一次大一号的花盆，让根系有空间；' || char(10) ||
       '2. 散射光充足，每天 4 小时以上的柔和直射；' || char(10) ||
       '3. 生长期每月一次氮磷钾均衡的液肥；' || char(10) ||
       '4. 不要频繁挪动位置，否则新叶会犹豫。',
       '龟背竹,开裂,观叶', '养护手册', datetime('now'), datetime('now')
WHERE NOT EXISTS (SELECT 1 FROM plant_knowledge WHERE title='龟背竹叶片不开裂怎么办');

INSERT INTO plant_knowledge (title, category, body, tags, source, created_at, updated_at)
SELECT '多肉度夏三要素', '光照',
       '多肉最难的是夏天：' || char(10) ||
       '1. 断水，但不能干到缩叶；' || char(10) ||
       '2. 遮阴 50%，避开正午西晒；' || char(10) ||
       '3. 通风比遮阴更重要，闷着必死。' || char(10) ||
       '入秋后恢复正常浇水，一周一次，逐步唤醒。',
       '多肉,度夏,遮阴', '养护手册', datetime('now'), datetime('now')
WHERE NOT EXISTS (SELECT 1 FROM plant_knowledge WHERE title='多肉度夏三要素');

INSERT INTO plant_knowledge (title, category, body, tags, source, created_at, updated_at)
SELECT '浇水只看两个信号', '浇水',
       '别看日历，看根和土：' || char(10) ||
       '1. 盆重：掂一下，变轻了才浇；' || char(10) ||
       '2. 插指：手指探进 2-3 厘米，湿的就不浇。' || char(10) ||
       '浇就浇透，浇到底孔出水；半吊子水最容易烂根。',
       '浇水,判断,原则', '养护手册', datetime('now'), datetime('now')
WHERE NOT EXISTS (SELECT 1 FROM plant_knowledge WHERE title='浇水只看两个信号');

INSERT INTO plant_knowledge (title, category, body, tags, source, created_at, updated_at)
SELECT '红蜘蛛的处理与预防', '病虫',
       '症状：叶背有细密黄点、丝网，叶面失绿。' || char(10) ||
       '处理：' || char(10) ||
       '1. 隔离病株；' || char(10) ||
       '2. 棉签蘸 75% 酒精逐叶擦叶背；' || char(10) ||
       '3. 每周一次，连续三次；' || char(10) ||
       '4. 严重时用阿维菌素。' || char(10) ||
       '预防：每月冲洗一次叶片，常通风。',
       '红蜘蛛,叶背,虫害', '养护手册', datetime('now'), datetime('now')
WHERE NOT EXISTS (SELECT 1 FROM plant_knowledge WHERE title='红蜘蛛的处理与预防');

INSERT INTO plant_knowledge (title, category, body, tags, source, created_at, updated_at)
SELECT '香草盆栽采收的讲究', '繁殖',
       '薄荷、迷迭香、罗勒这类香草要「掐尖采收」：' || char(10) ||
       '1. 采顶部 3-5 节的嫩芽，别齐根砍；' || char(10) ||
       '2. 剪口下方的两个节点会分枝；' || char(10) ||
       '3. 采下来的直接插水里生根，两周后转土；' || char(10) ||
       '4. 薄荷要常采，越剪越密。',
       '香草,采收,扦插', '养护手册', datetime('now'), datetime('now')
WHERE NOT EXISTS (SELECT 1 FROM plant_knowledge WHERE title='香草盆栽采收的讲究');

INSERT INTO plant_knowledge (title, category, body, tags, source, created_at, updated_at)
SELECT '水生植物的换水与改酸', '土壤',
       '铜钱草、碗莲这类水生：' || char(10) ||
       '1. 每两周换三分之一水，别一次全倒；' || char(10) ||
       '2. 自来水要静置 24 小时或用雨水；' || char(10) ||
       '3. 盆土表面发白是碱化，撒一点硫酸亚铁；' || char(10) ||
       '4. 缺铁时叶脉发黄，补铁肥。',
       '水生,换水,硫酸亚铁', '养护手册', datetime('now'), datetime('now')
WHERE NOT EXISTS (SELECT 1 FROM plant_knowledge WHERE title='水生植物的换水与改酸');
