-- 070_lottery_review_rules.sql
--
-- 彩票统计模块：开票复盘 + 算法建议审批流（2026-12-06）
--
-- 用户诉求：
--   「其次对最近一次开票结果与上次测算结果做比对，分析差异原因做复盘，
--     并且总结新的算法和逻辑和玄学推测方式（新的总结直接给我生成建议，
--     我点击同意或拒绝，如果同意，就可以写入整个算法库，
--     让我们的算法越来越聪明和精准）」
--
-- 设计要点：
--   1. **复盘必须可复核** —— lottery_reviews 存「当时的预测 vs 实际开奖」
--      的完整快照（预测票组、命中明细、特征对比、归因结论），
--      任何一条复盘都能回看当时依据了什么。
--   2. **建议不自动生效** —— lottery_algorithm_suggestions 落库即「待审」，
--      status 只有 pending / approved / rejected 三态，
--      只有 approved 的规则才会被预测流程读取。
--   3. **版本化** —— 同意后写入 lottery_algorithm_rules，记录版本号、
--      来源建议 id、生效时间、是否启用（enabled）。
--      引擎按「最新启用版本」叠加权重/参数覆盖。
--   4. **诚实性** —— 建议表与规则表都带 disclaimer 字段，
--      强制写入「不改变负期望」的数学声明，防止用户产生
--      「算法能提高中奖率」的错觉。
--
-- 幂等：全部 CREATE TABLE IF NOT EXISTS，可重复执行。

-- ================================================================
-- 1. 开票复盘表
-- ================================================================
CREATE TABLE IF NOT EXISTS lottery_reviews (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    game          TEXT NOT NULL,            -- ssq/dlt/3d/qlc/pl3/pl5/qxc
    issue         TEXT NOT NULL,            -- 被复盘的开奖期号
    prediction_id INTEGER DEFAULT 0,        -- 对应的 lottery_predictions.id（0=按算法现算）
    algorithm     TEXT DEFAULT '',          -- 当时用的算法标识+版本
    method        TEXT DEFAULT '',          -- comprehensive/long/short/...
    -- ★ 快照：预测票组（JSON）与实际开奖（JSON），原样保留
    predicted_json TEXT NOT NULL DEFAULT '{}',
    actual_json    TEXT NOT NULL DEFAULT '{}',
    -- ★ 命中统计
    hit_json       TEXT NOT NULL DEFAULT '{}',   -- 各区命中数、每区命中明细
    accuracy_json  TEXT NOT NULL DEFAULT '{}',   -- 每个号码位的准确率
    features_json  TEXT NOT NULL DEFAULT '{}',   -- 和值/奇偶/大小/区间/连号/重号 实测 vs 预测
    attribution_json TEXT NOT NULL DEFAULT '{}', -- 偏差归因（结构化）
    summary_json   TEXT NOT NULL DEFAULT '{}',   -- 结论（结构化：结论/数字对比/归因/建议）
    confidence     REAL DEFAULT 0,              -- 当时的模型内部一致性（非中奖概率）
    -- ★ 诚实性红线：每条复盘都带这句
    disclaimer    TEXT NOT NULL DEFAULT '',
    created_at    TEXT NOT NULL,
    UNIQUE (game, issue, algorithm)
);
CREATE INDEX IF NOT EXISTS idx_lottery_reviews_game_issue
    ON lottery_reviews (game, issue DESC);
CREATE INDEX IF NOT EXISTS idx_lottery_reviews_created
    ON lottery_reviews (created_at DESC);

-- ================================================================
-- 2. 算法改进建议表（待审 / 已同意 / 已拒绝）
-- ================================================================
CREATE TABLE IF NOT EXISTS lottery_algorithm_suggestions (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    game          TEXT NOT NULL DEFAULT '',   -- 空 = 全玩法通用
    title         TEXT NOT NULL,
    -- ★ 三类：algorithm_logic 算法逻辑 / mystic 玄学推测 / param 参数调优
    kind          TEXT NOT NULL DEFAULT 'algorithm_logic',
    -- ★ 变更内容：具体到公式、权重、筛选条件
    change_json   TEXT NOT NULL DEFAULT '{}',
    -- ★ 依据：复盘证据 + 样本量 + 统计显著性说明
    evidence_json TEXT NOT NULL DEFAULT '{}',
    -- ★ 风险提示
    risk_text     TEXT NOT NULL DEFAULT '',
    -- ★ 诚实性：必须包含「不改变负期望」的声明
    disclaimer    TEXT NOT NULL DEFAULT '',
    status        TEXT NOT NULL DEFAULT 'pending',   -- pending/approved/rejected
    review_id     INTEGER DEFAULT 0,          -- 来源复盘 id
    source        TEXT NOT NULL DEFAULT 'ai',  -- ai/rule/manual
    decided_at    TEXT,                       -- 同意/拒绝时间
    decided_by    TEXT DEFAULT '',            -- 决策来源（如 ui）
    reject_reason TEXT DEFAULT '',            -- 拒绝原因
    rule_id       INTEGER DEFAULT 0,          -- 同意后生成的规则 id
    created_at    TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_lottery_sug_status
    ON lottery_algorithm_suggestions (status, created_at DESC);
CREATE INDEX IF NOT EXISTS idx_lottery_sug_game
    ON lottery_algorithm_suggestions (game, status);

-- ================================================================
-- 3. 算法库（已生效规则）
-- ================================================================
CREATE TABLE IF NOT EXISTS lottery_algorithm_rules (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    game          TEXT NOT NULL DEFAULT '',   -- 空 = 全玩法通用
    title         TEXT NOT NULL,
    kind          TEXT NOT NULL DEFAULT 'algorithm_logic',
    version       TEXT NOT NULL DEFAULT 'v1.0',
    -- ★ 规则载荷：引擎读取后叠加到打分里
    --   {"weights": {"long":0.6,"short":0.4}, "params": {...},
    --    "filters": [...], "note": "..."}
    rule_json     TEXT NOT NULL DEFAULT '{}',
    source        TEXT NOT NULL DEFAULT 'ai',
    source_suggestion_id INTEGER DEFAULT 0,
    source_review_id      INTEGER DEFAULT 0,
    disclaimer   TEXT NOT NULL DEFAULT '',
    enabled       INTEGER NOT NULL DEFAULT 1,  -- 0=停用（保留历史）
    effective_from TEXT NOT NULL,
    created_at    TEXT NOT NULL,
    updated_at    TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_lottery_rules_lookup
    ON lottery_algorithm_rules (game, enabled, effective_from DESC);

-- ================================================================
-- 4. 建议审核留痕（同意/拒绝的历史）
-- ================================================================
CREATE TABLE IF NOT EXISTS lottery_rule_decisions (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    suggestion_id INTEGER NOT NULL,
    game          TEXT NOT NULL DEFAULT '',
    title         TEXT NOT NULL DEFAULT '',
    decision      TEXT NOT NULL,             -- approved/rejected
    reason        TEXT DEFAULT '',
    rule_id       INTEGER DEFAULT 0,
    decided_by    TEXT DEFAULT '',
    created_at    TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_lottery_decisions_sug
    ON lottery_rule_decisions (suggestion_id, created_at DESC);
