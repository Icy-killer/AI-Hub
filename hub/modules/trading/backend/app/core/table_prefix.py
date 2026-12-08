"""
表名前缀机制（迁入工作台后新增）

迁入贾虎 AI 工作台后，本模块的数据表统一加 ``trading_`` 前缀，
落在工作台统一库 ``data/hub.db`` 里：

    trade_positions   → trading_positions
    watchlists        → trading_watchlists
    trade_orders      → trading_trade_orders
    llm_decisions     → trading_llm_decisions
    ...

**为什么加前缀**：工作台的 ``hub.db`` 是所有模块共用的一个库，
表名必须带模块前缀才能避免和其它模块撞名（见 `docs/模块迁移规范.md` 铁律 2）。

**怎么用**：
- ORM 模型：``__tablename__ = tbl("trade_positions")``
- 裸 SQL：``text("select ... from " + tbl("watchlists"))``
  或用 :func:`t` 拼字符串。

前缀本身可以由环境变量 ``TRADING_TABLE_PREFIX`` 覆盖（默认 ``trading_``），
这样在需要跑老库（``~/Library/Application Support/老虎炒股/ai_trader.db``）
做对照时也能用同一份代码。
"""
from __future__ import annotations

import os

DEFAULT_PREFIX = "trading_"


def table_prefix() -> str:
    """当前使用的表名前缀。"""
    return os.environ.get("TRADING_TABLE_PREFIX", DEFAULT_PREFIX)


def tbl(name: str) -> str:
    """给逻辑表名加前缀。

    >>> tbl("trade_positions")
    'trading_trade_positions'
    """
    p = table_prefix()
    if p and name.startswith(p):
        return name          # 幂等：别加两遍
    return f"{p}{name}"


def unprefixed(name: str) -> str:
    """去掉前缀，拿到逻辑表名（用于比对老库表名）。"""
    p = table_prefix()
    if p and name.startswith(p):
        return name[len(p):]
    return name


def t(sql: str) -> str:
    """把 SQL 里的 ``{trade_positions}`` 占位替换成带前缀的表名。

    用法::

        conn.execute(t("select * from {trade_positions} where id=?", (i,)))
    """
    p = table_prefix()

    def repl(m):
        key = m.group(1)
        return f"{p}{key}" if p else key

    return _PLACEHOLDER_RE.sub(repl, sql)


import re as _re

_PLACEHOLDER_RE = _re.compile(r"\{([a-z_][a-z0-9_]*)\}")
