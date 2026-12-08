"""
🔧 轻量数据库迁移（SQLite）

为什么需要：
    `Base.metadata.create_all()` 只能**建新表**，**不会给已有表加列**。
    所以模型里新增字段后，老用户的库里没这列 → 查询报
    "no such column: trade_positions.cost_currency"。

    这里做一层补列迁移：
    · 启动时检查每个表的列
    · 缺的列用 ALTER TABLE ADD COLUMN 补上
    · 幂等（已有列就跳过），可反复执行

只支持 SQLite（个人版是 SQLite 部署）。
"""
from typing import Dict, List, Tuple

from app.core.table_prefix import tbl

# (表名, 列名, 列定义)
# 新增字段时在这里加一行即可
MIGRATIONS: List[Tuple[str, str, str]] = [
    # v3.3 持仓：成本币种 + 锁定汇率 + 原币成本价
    ("{trade_positions}", "cost_currency", "VARCHAR(8) NOT NULL DEFAULT 'CNY'"),
    ("{trade_positions}", "cost_fx_rate", "FLOAT"),
    ("{trade_positions}", "cost_price_native", "FLOAT"),

    # v3.4 账户分离：实仓 vs 虚拟仓
    ("{trade_positions}", "account_type", "VARCHAR(10) NOT NULL DEFAULT 'virtual'"),
    ("{users}", "real_cash", "FLOAT DEFAULT 0"),
    ("{users}", "real_capital_base", "FLOAT DEFAULT 0"),
]


async def run_migrations(conn) -> List[str]:
    """
    执行补列迁移

    Args:
        conn: SQLAlchemy 同步连接（engine.begin() 里的那个）

    Returns:
        实际执行的变更描述列表
    """
    from sqlalchemy import text

    applied: List[str] = []

    for table, column, ddl in MIGRATIONS:
        table = tbl(table.strip("{}"))
        # 表不存在 → 跳过（create_all 会建）
        exists = await conn.run_sync(
            lambda c: _table_exists(c, table)
        )
        if not exists:
            continue
        has = await conn.run_sync(
            lambda c, t=table, col=column: _column_exists(c, t, col)
        )
        if has:
            continue
        await conn.execute(
            text(f'ALTER TABLE "{table}" ADD COLUMN "{column}" {ddl}')
        )
        applied.append(f"{table}.{column}")

    if applied:
        print(f"[Migration] 已补列 {len(applied)} 个: {', '.join(applied)}")

    # ★★ v3.6.6 唯一约束重建：trade_positions 的 UNIQUE 约束必须含 account_type
    #   SQLite 不能直接 ALTER 约束，得重建表（保留数据）。
    #   原来：(user_id, stock_code) → 同一只票实仓+虚仓各一条时插入第二条会撞约束。
    _uq_fixed = await _fix_position_unique_constraint(conn)
    if _uq_fixed:
        applied.append(_uq_fixed)

    if applied:
        print(f"[Migration] 已补列 {len(applied)} 个: {', '.join(applied)}")
    return applied


async def _fix_position_unique_constraint(conn) -> str:
    """重建 trade_positions 表，把唯一约束改成 (user_id, stock_code, account_type)"""
    from sqlalchemy import text

    # 表不存在 → 跳过
    if not await conn.run_sync(lambda c: _table_exists(c, tbl("trade_positions"))):
        return ""

    # ★ 约束名在**表定义 SQL** 里（CONSTRAINT uq_user_stock_position UNIQUE (...)），
    #   不在 sqlite_master 的 index 记录里（那个是 sqlite_autoindex_*，sql 为 NULL）
    tbl_sql = await conn.run_sync(
        lambda c: [
            (row[0] or "")
            for row in c.exec_driver_sql(
                "SELECT sql FROM sqlite_master WHERE type='table' AND name=?"
                , (tbl("trade_positions"),)
            ).fetchall()
        ]
    )
    blob = " ".join(tbl_sql).lower()
    # 已含 account_type 且没有旧约束名 → 无需处理
    if "account_type" in blob and "uq_user_stock_position" not in blob:
        return ""
    # 旧约束还在 → 需要重建
    if "uq_user_stock_position" not in blob:
        return ""

    print("[Migration] 重建 trade_positions 唯一约束（含 account_type）…")

    # ★★ 用**纯 SQL** 建表，不用 SQLAlchemy 的 __table__.create()
    #   原因：create 会带上索引定义（ix_trade_positions_user_id），
    #   而旧表 rename 后该索引仍存在 → "index already exists"
    #   → 整个迁移回滚 → 数据丢失！（踩过：记录数从 7 变 0，靠备份救回来）
    await conn.execute(text("PRAGMA foreign_keys=OFF"))
    await conn.execute(text(f"DROP INDEX IF EXISTS ix_{tbl('trade_positions')}_user_id"))
    await conn.execute(text(f"DROP INDEX IF EXISTS ix_{tbl('trade_positions')}_stock_code"))
    await conn.execute(
        text(f"ALTER TABLE {tbl('trade_positions')} RENAME TO {tbl('trade_positions')}_old")
    )

    cols_ddl = (
        "id INTEGER NOT NULL, "
        "user_id INTEGER NOT NULL, "
        "stock_code VARCHAR(20) NOT NULL, "
        "quantity INTEGER NOT NULL, "
        "avg_cost FLOAT NOT NULL, "
        "current_price FLOAT, "
        "market_value FLOAT, "
        "unrealized_pnl FLOAT NOT NULL DEFAULT 0, "
        "unrealized_pnl_pct FLOAT, "
        "cost_currency VARCHAR(8) NOT NULL DEFAULT 'CNY', "
        "cost_fx_rate FLOAT, "
        "cost_price_native FLOAT, "
        "account_type VARCHAR(10) NOT NULL DEFAULT 'virtual', "
        "extra_info JSON, "
        "created_at DATETIME, "
        "updated_at DATETIME, "
        "PRIMARY KEY (id), "
        "CONSTRAINT uq_user_stock_account_position UNIQUE (user_id, stock_code, account_type), "
        f"FOREIGN KEY(user_id) REFERENCES {tbl('users')} (id) ON DELETE CASCADE"
    )
    await conn.execute(text(f"CREATE TABLE {tbl('trade_positions')} (" + cols_ddl + ")"))

    # 复制数据（只复制旧表里真实存在的列）
    cols = await conn.run_sync(
        lambda c: [
            row[1]
            for row in c.exec_driver_sql(
                f"PRAGMA table_info({tbl('trade_positions')}_old)"
            ).fetchall()
        ]
    )
    col_list = ", ".join('"' + x + '"' for x in cols)
    await conn.execute(
        text(
            f"INSERT INTO {tbl('trade_positions')} ({col_list}) "
            f"SELECT {col_list} FROM {tbl('trade_positions')}_old"
        )
    )
    await conn.execute(text(f"DROP TABLE {tbl('trade_positions')}_old"))
    await conn.execute(
        text(
            f"CREATE INDEX IF NOT EXISTS ix_{tbl('trade_positions')}_user_id "
            f"ON {tbl('trade_positions')} (user_id)"
        )
    )
    await conn.execute(text("PRAGMA foreign_keys=ON"))
    return "trade_positions 唯一约束重建（含 account_type）"


def _table_exists(conn, table: str) -> bool:
    """表是否存在"""
    from sqlalchemy import inspect

    return table in inspect(conn).get_table_names()


def _column_exists(conn, table: str, column: str) -> bool:
    """列是否存在"""
    from sqlalchemy import inspect

    insp = inspect(conn)
    if table not in insp.get_table_names():
        return False
    cols = [c["name"] for c in insp.get_columns(table)]
    return column in cols
