#!/usr/bin/env python3
"""造虚拟仓演示数据（只动 virtual，绝不碰实仓）"""
import os, sqlite3, sys

DB = os.path.expanduser("~/Library/Application Support/老虎炒股/ai_trader.db")
# 标的、数量、成本价（≠现价 → 有盈亏）
DEMO = [
    ("600519.SH", 100, 1650.0),
    ("00700.HK", 1200, 450.0),
    ("300251.SZ", 2000, 14.5),
    ("600036.SH", 400, 48.0),
    ("000538.SZ", 300, 50.0),
    ("003816.SZ", 1000, 5.5),
]

def main():
    c = sqlite3.connect(DB)
    # ★ 安全检查：确认实仓 id 范围（用户真实数据在前面）
    real = list(c.execute(
        "select id, stock_code, quantity from trade_positions where account_type='real' order by id"))
    print(f"  实仓 {len(real)} 只（不动）: {[(r[1], r[2]) for r in real]}")
    # 清虚仓
    c.execute("delete from trade_positions where account_type='virtual'")
    c.commit()
    # 造虚仓（account_type='virtual'）
    for code, qty, cost in DEMO:
        c.execute(
            "insert into trade_positions (user_id, stock_code, quantity, avg_cost, current_price, "
            "market_value, unrealized_pnl, unrealized_pnl_pct, cost_currency, account_type, "
            "extra_info, created_at, updated_at) "
            "values (4,?,?,?,NULL,NULL,0,0,'CNY','virtual','{}',datetime('now'),datetime('now'))",
            (code, qty, cost))
    c.commit()
    print(f"  ✅ 已造虚仓 {len(DEMO)} 只")
    for r in c.execute("select stock_code, quantity, avg_cost from trade_positions where account_type='virtual'"):
        print("   ", r)
    # 复核实仓没变
    after = list(c.execute(
        "select id, stock_code, quantity from trade_positions where account_type='real' order by id"))
    if after != real:
        print("  ⚠️ 实仓被改动了！")
        sys.exit(1)
    print("  ✅ 实仓未被改动")

if __name__ == "__main__":
    main()
