-- 047_health.sql
--
-- 健康医疗（2026-11-30）
--
-- 用户诉求：
--   「健康的跟进，内置若干个健康、医疗、用药、食补、药膳、养身等方面的 skill
--     （这些 skill 一定要精准，毕竟涉及到医疗），
--     然后整个对话框逻辑就是一个非常强大的医疗团队，包括健康师、医师、药剂师、护士等角色，
--     然后关联模型和我的信息（当然也可以补充一些更多人的信息），
--     然后我可以跟他们沟通交流，并且给出完善的诊断方案、健康建议等」
--
-- 设计要点：
--   1. **指标是时序的** —— 一次体检不是一个数，是一条线。表用 member_id + code，
--      value 带 unit + ref_low/ref_high（参考区间）+ flag（正常/偏高/偏低/关注）。
--   2. **skill 是知识资产** —— 用药、食补、药膳、养身、体检解读各成一个 skill，
--      内容必须是「可核对的」（带指南出处、剂量、禁忌、证据等级），
--      不是模型现编的方子。
--   3. **诊断方案分层** —— P0（0-4周）/ P1（3个月）/ P2（6-12月）/ 长期，
--      每条动作带：依据、科室、复查点、为什么这条排这个位置。
--   4. **红旗症状独立成表** —— 出现即就医，不能等体检。这是最重要的安全网。
--   5. **对话按角色** —— 医疗团队每个角色有 system prompt 和职责边界，
--      顾问负责问诊与解释，医师负责诊断与方案，药师负责用药核对，
--      护士负责随访执行，营养师负责食补药膳。

-- ================================================================
-- 1. 健康档案成员
-- ================================================================
CREATE TABLE IF NOT EXISTS health_members (
    id             INTEGER PRIMARY KEY AUTOINCREMENT,
    name           TEXT NOT NULL UNIQUE,
    relation       TEXT DEFAULT '',           -- 本人/妻子/女儿/母亲/好友
    gender         TEXT DEFAULT '',           -- 男/女
    birthday       TEXT DEFAULT '',           -- YYYY-MM-DD
    height_cm      REAL DEFAULT 0,
    weight_kg      REAL DEFAULT 0,
    blood_type     TEXT DEFAULT '',
    allergies      TEXT DEFAULT '',           -- 药物/食物过敏（用药前必查）
    chronic       TEXT DEFAULT '',           -- 慢性病（逗号分隔）
    surgeries      TEXT DEFAULT '',           -- 手术史
    family_history TEXT DEFAULT '',           -- 家族史
    meds_current   TEXT DEFAULT '',           -- 正在吃的药
    lifestyle      TEXT DEFAULT '',           -- 烟/酒/运动/作息
    source         TEXT DEFAULT 'ima',        -- ima / manual
    note           TEXT DEFAULT '',
    created_at     TEXT NOT NULL,
    updated_at     TEXT NOT NULL
);

-- ================================================================
-- 2. 体检指标时序
-- ================================================================
CREATE TABLE IF NOT EXISTS health_metrics (
    id             INTEGER PRIMARY KEY AUTOINCREMENT,
    member_id      INTEGER NOT NULL REFERENCES health_members(id) ON DELETE CASCADE,
    date           TEXT NOT NULL,              -- YYYY-MM-DD 体检日期
    category       TEXT DEFAULT '',            -- 人体测量/血脂/血糖/肝功/肾功能/血常规/影像/心电图...
    code           TEXT NOT NULL,              -- 指标代码 bmi / ldl_c / ua / alt ...
    name           TEXT NOT NULL,              -- 显示名 低密度脂蛋白
    value          REAL DEFAULT 0,
    text_value     TEXT DEFAULT '',            -- 影像/结论类（文本）
    unit           TEXT DEFAULT '',
    ref_low        REAL DEFAULT 0,
    ref_high       REAL DEFAULT 0,
    ref_text       TEXT DEFAULT '',            -- 参考区间文字（如「男 208-428」）
    flag           TEXT DEFAULT 'normal',      -- high / low / normal / watch / abnormal
    note           TEXT DEFAULT '',
    source         TEXT DEFAULT 'ima',
    created_at     TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_hm_member_code ON health_metrics(member_id, code, date);
CREATE INDEX IF NOT EXISTS idx_hm_member_date ON health_metrics(member_id, date);

-- ================================================================
-- 3. 体检报告（整次体检的元信息）
-- ================================================================
CREATE TABLE IF NOT EXISTS health_exams (
    id             INTEGER PRIMARY KEY AUTOINCREMENT,
    member_id      INTEGER NOT NULL REFERENCES health_members(id) ON DELETE CASCADE,
    date           TEXT NOT NULL,
    hospital       TEXT DEFAULT '',
    conclusion     TEXT DEFAULT '',            -- 总体结论
    key_findings   TEXT DEFAULT '',            -- JSON：本次重点发现
    source_ref     TEXT DEFAULT '',            -- IMA 文件名
    created_at     TEXT NOT NULL,
    UNIQUE(member_id, date)
);

-- ================================================================
-- 4. 医疗团队角色
-- ================================================================
CREATE TABLE IF NOT EXISTS health_roles (
    id             INTEGER PRIMARY KEY AUTOINCREMENT,
    key            TEXT NOT NULL UNIQUE,       -- advisor / physician / pharmacist / nurse / nutritionist
    name           TEXT NOT NULL,              -- 健康顾问 / 主诊医师 / 临床药师 / 专科护士 / 注册营养师
    emoji          TEXT DEFAULT '',
    title          TEXT DEFAULT '',            -- 职称
    duties         TEXT DEFAULT '',            -- 职责（逗号分隔）
    scope          TEXT DEFAULT '',            -- 边界：能做什么/不能做什么
    system_prompt  TEXT DEFAULT '',            -- 对话时的 system prompt
    sort           INTEGER DEFAULT 0,
    is_active      INTEGER DEFAULT 1,
    created_at     TEXT NOT NULL
);

-- ================================================================
-- 5. Skill（精准的医疗知识单元）
-- ================================================================
CREATE TABLE IF NOT EXISTS health_skills (
    id             INTEGER PRIMARY KEY AUTOINCREMENT,
    code           TEXT NOT NULL UNIQUE,       -- hp_eradication / hyperuricemia / fatty_liver ...
    name           TEXT NOT NULL,              -- 幽门螺杆菌根除
    category       TEXT NOT NULL,              -- 用药/食补/药膳/养身/体检解读/疾病管理/红旗
    role_key       TEXT DEFAULT '',            -- 归属哪个角色（可空 = 全团队）
    summary        TEXT DEFAULT '',            -- 一句话是什么
    -- ★ 内容分块，每块带类型（规则/用药/食疗/运动/检查/随访），AI 检索时按块给
    content        TEXT DEFAULT '',            -- JSON 数组 [{kind, title, text, source}]
    -- 触发关键词：命中就优先调用
    keywords       TEXT DEFAULT '',
    evidence_level TEXT DEFAULT '',            -- 指南/共识/循证/经验
    guideline      TEXT DEFAULT '',            -- 指南出处
    warning        TEXT DEFAULT '',            -- 重要警示（红旗/禁忌）
    sort           INTEGER DEFAULT 0,
    is_active      INTEGER DEFAULT 1,
    created_at     TEXT NOT NULL,
    updated_at     TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_hs_cat ON health_skills(category);

-- ================================================================
-- 6. 对话（与医疗团队）
-- ================================================================
CREATE TABLE IF NOT EXISTS health_chats (
    id             INTEGER PRIMARY KEY AUTOINCREMENT,
    session_id     TEXT NOT NULL,
    member_id      INTEGER REFERENCES health_members(id) ON DELETE SET NULL,
    role_key       TEXT DEFAULT 'advisor',    -- 哪个角色说的话
    role_name      TEXT DEFAULT '',
    user_msg       TEXT DEFAULT '',
    reply          TEXT DEFAULT '',
    skills_used    TEXT DEFAULT '',            -- JSON：调用了哪些 skill
    provider       TEXT DEFAULT '',
    model          TEXT DEFAULT '',
    needs_human    INTEGER DEFAULT 0,          -- 是否建议面诊
    created_at     TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_hc_session ON health_chats(session_id, id);

-- ================================================================
-- 7. 诊断方案
-- ================================================================
CREATE TABLE IF NOT EXISTS health_plans (
    id             INTEGER PRIMARY KEY AUTOINCREMENT,
    member_id      INTEGER NOT NULL REFERENCES health_members(id) ON DELETE CASCADE,
    title          TEXT NOT NULL,
    tier           TEXT DEFAULT 'P1',          -- P0 / P1 / P2 / LIFETIME
    risk_level     TEXT DEFAULT '',            -- high / mid / low
    summary        TEXT DEFAULT '',
    actions        TEXT DEFAULT '',            -- JSON：动作清单
    evidence       TEXT DEFAULT '',            -- JSON：数据依据
    created_at     TEXT NOT NULL,
    updated_at     TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_hp_member ON health_plans(member_id, id);

-- ================================================================
-- 8. 用药记录
-- ================================================================
CREATE TABLE IF NOT EXISTS health_medications (
    id             INTEGER PRIMARY KEY AUTOINCREMENT,
    member_id      INTEGER NOT NULL REFERENCES health_members(id) ON DELETE CASCADE,
    name           TEXT NOT NULL,
    purpose        TEXT DEFAULT '',            -- 治什么
    dose           TEXT DEFAULT '',            -- 剂量 + 频次
    duration       TEXT DEFAULT '',            -- 疗程
    started_at     TEXT DEFAULT '',
    ended_at       TEXT DEFAULT '',
    status         TEXT DEFAULT 'planned',     -- planned / active / stopped
    interaction    TEXT DEFAULT '',            -- 相互作用 / 禁忌
    precheck       TEXT DEFAULT '',            -- 用药前必查（如 HLA-B*5801）
    note           TEXT DEFAULT '',
    created_at     TEXT NOT NULL,
    updated_at     TEXT NOT NULL
);

-- ================================================================
-- 9. 红旗症状（出现即就医）
-- ================================================================
CREATE TABLE IF NOT EXISTS health_red_flags (
    id             INTEGER PRIMARY KEY AUTOINCREMENT,
    symptom        TEXT NOT NULL,
    points_to      TEXT DEFAULT '',            -- 可能指向
    department     TEXT DEFAULT '',            -- 去哪个科
    urgency        TEXT DEFAULT 'emergency',   -- emergency / urgent / soon
    note           TEXT DEFAULT '',
    keywords       TEXT DEFAULT '',
    is_active      INTEGER DEFAULT 1,
    created_at     TEXT NOT NULL
);

-- ================================================================
-- 10. 随访任务（执行追踪）
-- ================================================================
CREATE TABLE IF NOT EXISTS health_tasks (
    id             INTEGER PRIMARY KEY AUTOINCREMENT,
    member_id      INTEGER NOT NULL REFERENCES health_members(id) ON DELETE CASCADE,
    title          TEXT NOT NULL,
    category       TEXT DEFAULT '',            -- 检查/用药/饮食/运动/口腔/其他
    due_at         TEXT DEFAULT '',            -- YYYY-MM-DD
    tier           TEXT DEFAULT 'P1',
    department     TEXT DEFAULT '',            -- 就诊科室
    why            TEXT DEFAULT '',            -- 为什么要做
    status         TEXT DEFAULT 'pending',     -- pending / done / skipped
    result         TEXT DEFAULT '',
    created_at     TEXT NOT NULL,
    updated_at     TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_ht_member ON health_tasks(member_id, status, due_at);

-- ================================================================
-- 11. 生活方式处方（可量化的日常目标）
-- ================================================================
CREATE TABLE IF NOT EXISTS health_prescriptions (
    id             INTEGER PRIMARY KEY AUTOINCREMENT,
    member_id      INTEGER NOT NULL REFERENCES health_members(id) ON DELETE CASCADE,
    dimension      TEXT NOT NULL,              -- 饮食/运动/酒精/睡眠/体重/烟
    target         TEXT DEFAULT '',            -- 具体目标
    target_value   REAL DEFAULT 0,             -- 数值目标（便于追踪）
    current_value  REAL DEFAULT 0,
    unit           TEXT DEFAULT '',
    detail         TEXT DEFAULT '',            -- 详细处方
    skill_code     TEXT DEFAULT '',            -- 来源 skill
    status         TEXT DEFAULT 'active',
    created_at     TEXT NOT NULL,
    updated_at     TEXT NOT NULL
);
