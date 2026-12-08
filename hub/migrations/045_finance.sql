-- 045_finance.sql
--
-- 家庭理财系统（2026-11-30）
--
-- 用户诉求：
--   「结合收入、支出等情况，制定家庭月度的支出预算，并且把资金沉淀，
--     灵活分配到股市、债券、基金、黄金、现金、外汇等不同资产里面，
--     做家庭的全天候资产管理，力求年度收益达到 5% 以上的年化；
--     收入也灵活拆分一些预算，比如吃饭、租房、外出、游玩，
--     甚至包括家庭成员可自由分配资金」
--
-- 设计要点：
--   1. **人**是一等公民 —— 每个家庭成员有「可自由分配」的额度，
--      月度预算算完先分给成员，剩下的才是家庭共同开支。
--   2. **收支是流水，资产是存量** —— 收支决定「每月能沉淀多少」，
--      沉淀的钱进资产池，资产池按配置比例分配到六大类。
--   3. **目标是硬约束** —— 年化 5% 是配置比例的求解目标，
--      不是事后统计出来的。系统反推「要达到 5% 需要多少权益/黄金/现金配比」。
--   4. **每个数字都要能解释** —— 配置建议、预算超支、再平衡都带理由。

-- ================================================================
-- 1. 家庭成员
-- ================================================================
CREATE TABLE IF NOT EXISTS finance_members (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    name          TEXT NOT NULL UNIQUE,
    relation      TEXT DEFAULT '',            -- 本人/妻子/女儿/母亲/…
    birthday      TEXT DEFAULT '',            -- MM-DD 或 YYYY-MM-DD
    phone         TEXT DEFAULT '',
    note          TEXT DEFAULT '',
    -- 可自由分配额度：每月从家庭收入里切给本人的「零花/自由支配」钱
    monthly_free   REAL DEFAULT 0,            -- 元/月
    savings_ratio  REAL DEFAULT 0,            -- 0~1，本成员结余的储蓄比例
    is_primary   INTEGER DEFAULT 0,           -- 主账户持有人
    status       TEXT DEFAULT 'active',
    created_at   TEXT NOT NULL,
    updated_at   TEXT NOT NULL
);

-- ================================================================
-- 2. 收入（可多来源、可拆分）
-- ================================================================
CREATE TABLE IF NOT EXISTS finance_income (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    month        TEXT NOT NULL,               -- YYYY-MM
    member_id    INTEGER REFERENCES finance_members(id) ON DELETE SET NULL,
    source       TEXT DEFAULT '',             -- 工资/奖金/分红/副业/理财收益…
    amount       REAL DEFAULT 0,
    is_stable    INTEGER DEFAULT 1,           -- 稳定收入 vs 波动收入
    note         TEXT DEFAULT '',
    created_at   TEXT NOT NULL,
    updated_at   TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_finance_income_month ON finance_income(month);

-- ================================================================
-- 3. 支出流水
-- ================================================================
CREATE TABLE IF NOT EXISTS finance_expense (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    month        TEXT NOT NULL,               -- YYYY-MM
    member_id    INTEGER REFERENCES finance_members(id) ON DELETE SET NULL,
    category     TEXT DEFAULT '其他',          -- 吃饭/租房/交通/外出/游玩/医疗/教育/人情/其他
    item         TEXT DEFAULT '',             -- 具体是什么
    amount       REAL DEFAULT 0,
    is_fixed     INTEGER DEFAULT 0,           -- 固定支出（房租/房贷/保险）
    is_necessary INTEGER DEFAULT 1,           -- 必要支出 vs 可选
    note         TEXT DEFAULT '',
    created_at   TEXT NOT NULL,
    updated_at   TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_finance_expense_month ON finance_expense(month);
CREATE INDEX IF NOT EXISTS idx_finance_expense_cat   ON finance_expense(category);

-- ================================================================
-- 4. 月度预算（分两类：家庭共同 + 成员自由）
-- ================================================================
CREATE TABLE IF NOT EXISTS finance_budget (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    month         TEXT NOT NULL,              -- YYYY-MM
    category      TEXT DEFAULT '',            -- 预算分类；空 = 家庭总预算
    member_id     INTEGER REFERENCES finance_members(id) ON DELETE CASCADE,
    amount        REAL DEFAULT 0,
    -- 规则预算：50/30/20 这类比例算出来的
    is_auto       INTEGER DEFAULT 0,
    rule_name     TEXT DEFAULT '',            -- 50/30/20 / Envelope / ...
    note          TEXT DEFAULT '',
    created_at    TEXT NOT NULL,
    updated_at    TEXT NOT NULL,
    UNIQUE(month, category, member_id)
);

CREATE INDEX IF NOT EXISTS idx_finance_budget_month ON finance_budget(month);

-- ================================================================
-- 5. 资产池（存量：六大类）
-- ================================================================
CREATE TABLE IF NOT EXISTS finance_asset (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    category     TEXT NOT NULL,               -- 现金/债券/基金/股市/黄金/外汇
    name         TEXT DEFAULT '',             -- 具体标的（沪深300ETF / 招商银行(China Merchants Bank) / 美元)
    amount       REAL DEFAULT 0,              -- 当前市值（本币）
    currency     TEXT DEFAULT 'CNY',
    fx_rate      REAL DEFAULT 1.0,           -- 折人民币汇率
    cost_basis   REAL DEFAULT 0,              -- 成本（元）
    daily_change REAL DEFAULT 0,              -- 当日涨跌 %
    note         TEXT DEFAULT '',
    source       TEXT DEFAULT 'manual',       -- manual / trading / auto
    created_at   TEXT NOT NULL,
    updated_at   TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_finance_asset_cat ON finance_asset(category);

-- ================================================================
-- 6. 配置目标（求解目标：年化 5%）
-- ================================================================
CREATE TABLE IF NOT EXISTS finance_allocation (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    month         TEXT NOT NULL,              -- YYYY-MM（当前生效）
    category      TEXT NOT NULL,              -- 六大类
    target_pct    REAL DEFAULT 0,             -- 目标占比 %（六类合计 100）
    current_pct   REAL DEFAULT 0,             -- 当前占比 %（算出来的）
    target_amount REAL DEFAULT 0,             -- 目标金额（元）
    current_amount REAL DEFAULT 0,
    drift         REAL DEFAULT 0,             -- 偏离百分点（正=超配）
    action        TEXT DEFAULT '',            -- 买入/卖出/保持
    reason        TEXT DEFAULT '',            -- 为什么这么配（可解释）
    created_at    TEXT NOT NULL,
    updated_at    TEXT NOT NULL,
    UNIQUE(month, category)
);

-- ================================================================
-- 7. 收益记录（算年化用）
-- ================================================================
CREATE TABLE IF NOT EXISTS finance_performance (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    month        TEXT NOT NULL,               -- YYYY-MM
    total_value  REAL DEFAULT 0,              -- 月末总资产
    invested     REAL DEFAULT 0,              -- 当月净投入
    pnl          REAL DEFAULT 0,              -- 当月盈亏
    return_pct   REAL DEFAULT 0,              -- 当月收益率 %
    cumulative_return REAL DEFAULT 0,         -- 累计收益率 %
    annualized   REAL DEFAULT 0,              -- 年化 %
    benchmark    REAL DEFAULT 0,              -- 对比基准年化
    note         TEXT DEFAULT '',
    created_at   TEXT NOT NULL,
    updated_at   TEXT NOT NULL,
    UNIQUE(month)
);

CREATE INDEX IF NOT EXISTS idx_finance_perf_month ON finance_performance(month);

-- ================================================================
-- 8. 目标（年度收益 5% / 购房 / 教育金…）
-- ================================================================
CREATE TABLE IF NOT EXISTS finance_goals (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    name         TEXT NOT NULL,
    kind         TEXT DEFAULT 'annual_return', -- annual_return / savings / purchase / education
    target_amount REAL DEFAULT 0,
    current_amount REAL DEFAULT 0,
    target_date  TEXT DEFAULT '',             -- YYYY-MM-DD
    annual_rate  REAL DEFAULT 0,              -- 期望年化 %（annual_return 型）
    status       TEXT DEFAULT 'active',
    note         TEXT DEFAULT '',
    created_at   TEXT NOT NULL,
    updated_at   TEXT NOT NULL
);

-- ================================================================
-- 9. 沉淀流水（收入 - 支出 = 本月可投入资产池的钱）
-- ================================================================
CREATE TABLE IF NOT EXISTS finance_savings (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    month        TEXT NOT NULL,               -- YYYY-MM
    income       REAL DEFAULT 0,
    expense      REAL DEFAULT 0,
    free_allocated REAL DEFAULT 0,           -- 已切给成员的自由额度
    net_saved    REAL DEFAULT 0,              -- 本月沉淀
    invested     REAL DEFAULT 0,              -- 已投入资产池
    created_at   TEXT NOT NULL,
    updated_at   TEXT NOT NULL,
    UNIQUE(month)
);

-- ================================================================
-- 10. AI 建议留档（可追溯）
-- ================================================================
CREATE TABLE IF NOT EXISTS finance_advice (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    month        TEXT NOT NULL,
    kind         TEXT DEFAULT '',             -- budget / allocation / risk / saving
    title        TEXT DEFAULT '',
    body         TEXT DEFAULT '',
    data         TEXT DEFAULT '',             -- JSON：支撑这个建议的数
    provider     TEXT DEFAULT '',
    model        TEXT DEFAULT '',
    accepted     INTEGER DEFAULT 0,           -- 用户是否采纳
    created_at   TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_finance_advice_month ON finance_advice(month);
