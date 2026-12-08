-- 069_lottery_ledger.sql
--
-- 彩票预测台账（2026-12-05）
--
-- 用户诉求（原文）：
--   「抓取数据，结合排序方法，选择每周期的注数之后，给出不同注数下买的彩票信息」
--   —— 预测必须**先锁定、后开奖**，否则就是「事后诸葛亮」。
--
-- 设计要点（借鉴 IOI-LottoLab 的 dlt_prediction_audit.py，MIT）：
--   1. **开奖前锁定** —— 每个算法针对下一期的**完整票组**先写入台账，
--      开奖数据进来后才结算。这样长期比较用的是**真正样本外**的结果。
--   2. **首次预测不可覆盖** —— UNIQUE(game, target_issue, algorithm)
--      + INSERT OR IGNORE。同一期同一算法的**第一次**预测永久保留，
--      重复提交直接被拒（返回 False，不静默改写历史）。
--   3. **参数冻结** —— params_json 存下当时的算法参数与版本，
--      便于事后复现「当时到底用了什么」。
--   4. **结算留痕** —— result_json 存开奖后的命中情况与奖级。
--
-- ⚠️ 诚实性：这张表**不承诺**预测有效。它只是让「有没有效」这件事
--   可以被**长期、可复现、样本外**地检验 —— 而检验结果大概率是
--   「与随机无显著差异」。台账的价值在于**诚实**，不在于**准确**。
--
-- 幂等：CREATE TABLE IF NOT EXISTS，可重复执行。

CREATE TABLE IF NOT EXISTS lottery_prediction_ledger (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    game          TEXT NOT NULL,            -- ssq/dlt/3d/qlc/pl3/pl5/qxc
    target_issue  TEXT NOT NULL,            -- 目标期号，如 2026139
    algorithm     TEXT NOT NULL,            -- 算法标识+版本，如 "engine:comprehensive@v1.0"
    params_json   TEXT,                     -- ★ 参数冻结（JSON）
    tickets_json  TEXT NOT NULL,            -- ★ 候选号（完整票组 JSON）
    created_at    TEXT NOT NULL,            -- 锁定时间
    settled_at    TEXT,                     -- 结算时间（未结算为 NULL）
    result_json   TEXT,                     -- ★ 开奖后结算结果（JSON）
    -- ★★ 关键约束：同一期同一算法只允许**一条**首次预测
    UNIQUE (game, target_issue, algorithm)
);

-- 按期号查（结算时批量找）
CREATE INDEX IF NOT EXISTS idx_lottery_ledger_issue
    ON lottery_prediction_ledger (game, target_issue);

-- 按算法查（长期对比同一算法）
CREATE INDEX IF NOT EXISTS idx_lottery_ledger_algo
    ON lottery_prediction_ledger (algorithm, target_issue DESC);

-- 未结算的台账（等开奖）
CREATE INDEX IF NOT EXISTS idx_lottery_ledger_pending
    ON lottery_prediction_ledger (settled_at) WHERE settled_at IS NULL;
