-- ============================================================
-- 010 · 炒股策略（trading）
--
-- 从 AI-Trader（原 ~/WorkBuddy/股票/AI-Trader）迁入工作台。
-- 老库：~/Library/Application Support/老虎炒股/ai_trader.db
-- 新表：hub.db 里的 trading_* （表名带模块前缀，不与其它模块撞名）
--
-- ★ 本脚本只建**表结构**（不导数据）。
--   数据导入由 tools/import_trading_data.py 负责（幂等、可重复跑）。
--
-- 老库 → 新表对应：
--   users              → trading_users
--   trade_positions    → trading_trade_positions
--   trade_orders       → trading_trade_orders
--   watchlists         → trading_watchlists
--   llm_decisions      → trading_llm_decisions
--   llm_providers      → trading_llm_providers
--   stock_quotes       → trading_stock_quotes
--   app_settings       → trading_app_settings
--   conditional_orders → trading_conditional_orders
--   intelligence_events → trading_intelligence_events
-- ============================================================

-- ---------------- 用户（单用户模式，默认用户 tiger） ----------------
CREATE TABLE IF NOT EXISTS trading_users (
    id                  INTEGER NOT NULL,
    username            VARCHAR(50) NOT NULL,
    email               VARCHAR(120),
    hashed_password     VARCHAR(255),
    risk_profile        JSON NOT NULL,
    simulated_capital   FLOAT NOT NULL,
    real_cash           FLOAT DEFAULT 0,
    real_capital_base   FLOAT DEFAULT 0,
    created_at          DATETIME NOT NULL,
    PRIMARY KEY (id)
);
CREATE UNIQUE INDEX IF NOT EXISTS ix_trading_users_username ON trading_users (username);

-- ---------------- 持仓 ----------------
CREATE TABLE IF NOT EXISTS trading_trade_positions (
    id                  INTEGER NOT NULL,
    user_id             INTEGER NOT NULL,
    stock_code          VARCHAR(20) NOT NULL,
    quantity            INTEGER NOT NULL,
    avg_cost            FLOAT NOT NULL,
    current_price       FLOAT,
    market_value        FLOAT,
    cost_currency       VARCHAR(8) NOT NULL DEFAULT 'CNY',
    cost_fx_rate        FLOAT,
    cost_price_native   FLOAT,
    account_type        VARCHAR(10) NOT NULL DEFAULT 'virtual',
    unrealized_pnl      FLOAT NOT NULL DEFAULT 0,
    unrealized_pnl_pct  FLOAT,
    extra_info          JSON,
    created_at          DATETIME,
    updated_at          DATETIME,
    PRIMARY KEY (id),
    CONSTRAINT uq_user_stock_account_position
        UNIQUE (user_id, stock_code, account_type),
    FOREIGN KEY(user_id) REFERENCES trading_users (id) ON DELETE CASCADE
);
CREATE INDEX IF NOT EXISTS ix_trading_trade_positions_user_id
    ON trading_trade_positions (user_id);
CREATE INDEX IF NOT EXISTS ix_trading_trade_positions_account_type
    ON trading_trade_positions (account_type);

-- ---------------- 委托订单 ----------------
CREATE TABLE IF NOT EXISTS trading_trade_orders (
    id                  INTEGER NOT NULL,
    user_id             INTEGER NOT NULL,
    stock_code          VARCHAR(20) NOT NULL,
    direction           VARCHAR(4) NOT NULL,
    quantity            INTEGER NOT NULL,
    price               FLOAT,
    order_type          VARCHAR(12) NOT NULL,
    status              VARCHAR(12) NOT NULL,
    filled_quantity     INTEGER NOT NULL DEFAULT 0,
    filled_price        FLOAT,
    commission          FLOAT,
    strategy_name       VARCHAR(50),
    extra_info          JSON NOT NULL,
    created_at          DATETIME NOT NULL,
    updated_at          DATETIME NOT NULL,
    PRIMARY KEY (id),
    FOREIGN KEY(user_id) REFERENCES trading_users (id) ON DELETE CASCADE
);
CREATE INDEX IF NOT EXISTS ix_trading_trade_orders_user_id
    ON trading_trade_orders (user_id);
CREATE INDEX IF NOT EXISTS ix_trading_trade_orders_status
    ON trading_trade_orders (status);

-- ---------------- 自选股 ----------------
CREATE TABLE IF NOT EXISTS trading_watchlists (
    id                  INTEGER NOT NULL,
    user_id             INTEGER NOT NULL,
    stock_code          VARCHAR(20) NOT NULL,
    stock_name          VARCHAR(100),
    industry            VARCHAR(50),
    cost_basis          FLOAT,
    quantity            INTEGER NOT NULL DEFAULT 0,
    created_at          DATETIME NOT NULL,
    PRIMARY KEY (id),
    CONSTRAINT uq_watchlist_user_code UNIQUE (user_id, stock_code),
    FOREIGN KEY(user_id) REFERENCES trading_users (id) ON DELETE CASCADE
);
CREATE INDEX IF NOT EXISTS ix_trading_watchlists_user_id
    ON trading_watchlists (user_id);
CREATE INDEX IF NOT EXISTS idx_watchlist_user_code
    ON trading_watchlists (user_id, stock_code);

-- ---------------- LLM 决策记录 ----------------
CREATE TABLE IF NOT EXISTS trading_llm_decisions (
    id                  INTEGER NOT NULL,
    stock_code          VARCHAR(20) NOT NULL,
    round_number        INTEGER NOT NULL,
    dimension_scores    JSON NOT NULL,
    decision            VARCHAR(10) NOT NULL,
    confidence          FLOAT NOT NULL,
    reasoning           JSON NOT NULL,
    opposite_evidence   TEXT,
    engine              VARCHAR(20),
    user_id             INTEGER,
    created_at          DATETIME NOT NULL,
    PRIMARY KEY (id),
    CONSTRAINT uq_stock_round UNIQUE (stock_code, round_number),
    FOREIGN KEY(user_id) REFERENCES trading_users (id) ON DELETE SET NULL
);
CREATE INDEX IF NOT EXISTS ix_trading_llm_decisions_stock_code
    ON trading_llm_decisions (stock_code);
CREATE INDEX IF NOT EXISTS ix_trading_llm_decisions_user_id
    ON trading_llm_decisions (user_id);

-- ---------------- LLM 引擎登记 ----------------
-- ★ 迁入工作台后**不再往这里存明文密钥**：引擎与密钥由工作台维护
--   （工作台的 data/.env + hub_settings 里的 ai 配置）。
--   这张表保留只为兼容老数据（老库里是 0 行）。
CREATE TABLE IF NOT EXISTS trading_llm_providers (
    id                  INTEGER NOT NULL,
    name                VARCHAR(60) NOT NULL,
    provider            VARCHAR(20) NOT NULL,
    base_url            VARCHAR(255),
    model               VARCHAR(80) NOT NULL,
    api_key             VARCHAR(255),
    enabled             BOOLEAN,
    priority            INTEGER,
    extra               TEXT,
    created_at          DATETIME,
    updated_at          DATETIME,
    PRIMARY KEY (id)
);

-- ---------------- 行情快照 ----------------
CREATE TABLE IF NOT EXISTS trading_stock_quotes (
    id                  INTEGER NOT NULL,
    stock_code          VARCHAR(20) NOT NULL,
    open                FLOAT NOT NULL,
    high                FLOAT NOT NULL,
    low                 FLOAT NOT NULL,
    close               FLOAT NOT NULL,
    volume              INTEGER NOT NULL,
    timestamp           DATETIME NOT NULL,
    amplitude           FLOAT,
    turnover_rate       FLOAT,
    amount              FLOAT,
    PRIMARY KEY (id)
);
CREATE INDEX IF NOT EXISTS ix_trading_stock_quotes_stock_code
    ON trading_stock_quotes (stock_code);
CREATE INDEX IF NOT EXISTS ix_trading_stock_quotes_timestamp
    ON trading_stock_quotes (timestamp);
CREATE INDEX IF NOT EXISTS idx_stock_time
    ON trading_stock_quotes (stock_code, timestamp);

-- ---------------- 通用设置（KV） ----------------
CREATE TABLE IF NOT EXISTS trading_app_settings (
    id                  INTEGER NOT NULL,
    "key"               VARCHAR(100) NOT NULL,
    value               JSON NOT NULL,
    user_id             INTEGER,
    description         TEXT,
    updated_at          DATETIME,
    PRIMARY KEY (id)
);
CREATE INDEX IF NOT EXISTS ix_trading_app_settings_key
    ON trading_app_settings ("key");
CREATE INDEX IF NOT EXISTS ix_trading_app_settings_user_id
    ON trading_app_settings (user_id);
CREATE UNIQUE INDEX IF NOT EXISTS ix_app_settings_key_user
    ON trading_app_settings ("key", user_id);

-- ---------------- 条件单 ----------------
CREATE TABLE IF NOT EXISTS trading_conditional_orders (
    id                  INTEGER NOT NULL,
    user_id             INTEGER NOT NULL,
    stock_code          VARCHAR(20) NOT NULL,
    stock_name          VARCHAR(40),
    direction           VARCHAR(8) NOT NULL,
    quantity            INTEGER NOT NULL,
    condition_type      VARCHAR(24) NOT NULL,
    trigger_value       FLOAT NOT NULL,
    limit_price         FLOAT,
    status              VARCHAR(16) NOT NULL,
    triggered_at        DATETIME,
    triggered_price     FLOAT,
    order_id            INTEGER,
    note                TEXT,
    expires_at          DATETIME,
    created_at          DATETIME NOT NULL,
    updated_at          DATETIME NOT NULL,
    extra_info          JSON,
    PRIMARY KEY (id),
    FOREIGN KEY(user_id) REFERENCES trading_users (id) ON DELETE CASCADE
);
CREATE INDEX IF NOT EXISTS ix_trading_conditional_orders_user_id
    ON trading_conditional_orders (user_id);
CREATE INDEX IF NOT EXISTS ix_trading_conditional_orders_stock_code
    ON trading_conditional_orders (stock_code);
CREATE INDEX IF NOT EXISTS ix_trading_conditional_orders_status
    ON trading_conditional_orders (status);

-- ---------------- 情报事件 ----------------
CREATE TABLE IF NOT EXISTS trading_intelligence_events (
    id                  INTEGER NOT NULL,
    source_type         VARCHAR(12) NOT NULL,
    title               VARCHAR(500) NOT NULL,
    content             JSON NOT NULL,
    sentiment_score     FLOAT,
    impact_score        FLOAT,
    created_at          DATETIME NOT NULL,
    extra_info          JSON NOT NULL,
    PRIMARY KEY (id)
);
CREATE INDEX IF NOT EXISTS ix_trading_intelligence_events_source_type
    ON trading_intelligence_events (source_type);
