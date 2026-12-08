#!/usr/bin/env python3
"""
虎量化 AI-Trader Pro · 端到端自检脚本

覆盖：注册 → 登录 → 自选股CRUD → 行情 → 模拟委托 → 持仓 → 账户总览 → AI分析 → 历史推演
用法：python3 test_e2e.py [base_url]
"""

import json
import sys
import time

import httpx

BASE = sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:8000"
TOKEN = ""
PASSED, FAILED = 0, 0


def check(name, ok, detail=""):
    global PASSED, FAILED
    if ok:
        PASSED += 1
        print(f"  ✅ {name}" + (f"  → {detail}" if detail else ""))
    else:
        FAILED += 1
        print(f"  ❌ {name}" + (f"  → {detail}" if detail else ""))


def api(method, path, **kw):
    headers = kw.pop("headers", {})
    if TOKEN:
        headers["Authorization"] = f"Bearer {TOKEN}"
    with httpx.Client(timeout=120) as c:
        r = c.request(method, BASE + path, headers=headers, **kw)
        try:
            return r.json()
        except Exception:
            return {"code": -1, "message": r.text[:300]}


def main():
    print("=" * 62)
    print("🐯 虎量化 AI-Trader Pro · 端到端自检")
    print(f"   目标: {BASE}")
    print("=" * 62)

    # ---------- 1. 健康检查 ----------
    print("\n【1】系统健康")
    h = api("GET", "/health")
    check("健康检查", h.get("status") == "healthy", h.get("status"))

    eng = api("GET", "/llm/health")
    check("LLM 双引擎探活", "local" in eng and "cloud" in eng,
          f"local={eng.get('local',{}).get('available')} cloud={eng.get('cloud',{}).get('available')}")

    # ---------- 2. 免登录（本地单用户模式） ----------
    print("\n【2】免登录模式")
    # 不带任何 token 直接访问受保护接口
    wl = api("GET", "/api/v1/watchlist?with_quote=true")
    check("免登录访问自选股", wl.get("code") == 0,
          f"{len((wl.get('data') or {}).get('items') or [])} 只")

    me = api("GET", "/api/v1/auth/me")
    check("自动识别默认用户", me.get("code") == 0, (me.get("data") or {}).get("username"))

    # 搜索联想（自选股录入的关键路径）
    s = api("GET", "/api/v1/search/stocks?q=gzmt&limit=3")
    items = (s.get("data") or {}).get("items") or []
    check("模糊搜索（拼音首字母）", len(items) > 0,
          " / ".join(f"{i.get('code')}" for i in items[:3]))

    # 归一化：无法识别的输入必须返回空（防止脏代码入库）
    bad = api("GET", "/api/v1/search/normalize?code=NDSD")
    check("无效代码被拒绝", not ((bad.get("data") or {}).get("valid")),
          f"valid={(bad.get('data') or {}).get('valid')}")

    good = api("GET", "/api/v1/search/normalize?code=600519")
    check("有效代码归一化", (good.get("data") or {}).get("valid"),
          f"{(good.get('data') or {}).get('code')}")

    # ---------- 2.5 切换到独立测试账户（避免污染默认账户的持仓/资金） ----------
    global TOKEN
    uname = f"selftest_{int(time.time())}"
    reg = api("POST", "/api/v1/auth/register",
              json={"username": uname, "password": "selftest2026",
                    "email": f"{uname}@tq.com", "simulated_capital": 1000000})
    check("测试账户注册", reg.get("code") == 0, reg.get("message"))
    login = api("POST", "/api/v1/auth/login",
                json={"username": uname, "password": "selftest2026"})
    TOKEN = (login.get("data") or {}).get("access_token", "")
    check("测试账户登录（JWT 仍可用）", bool(TOKEN), f"len={len(TOKEN)}")

    # ---------- 3. 行情 ----------
    print("\n【3】行情数据")
    q = api("GET", "/api/v1/market/quote/600519.SH")
    qd = q.get("data") or {}
    check("实时行情", q.get("code") == 0 and qd.get("close", 0) > 0,
          f"{qd.get('stock_name')} {qd.get('close')} ({qd.get('change_pct')}%)")

    idx = api("GET", "/api/v1/market/indices")
    ids = (idx.get("data") or {}).get("indices") or []
    check("大盘指数", len(ids) > 0,
          " / ".join(f"{i['index_name']} {i['current']}" for i in ids[:3]))

    hist = api("GET", "/api/v1/market/quote/history?stock_code=600519.SH&limit=30")
    hd = hist.get("data") or []
    check("历史K线", len(hd) >= 20, f"{len(hd)} 条")

    # ---------- 4. 自选股（用临时代码，测完即删，不动用户数据） ----------
    print("\n【4】自选股管理")
    existing = {i["stock_code"] for i in ((api("GET", "/api/v1/watchlist?with_quote=true").get("data") or {}).get("items") or [])}
    probe = "601398.SH"   # 工商银行（测试探针）
    probe_added = False

    if probe not in existing:
        add = api("POST", "/api/v1/watchlist",
                  json={"stock_code": probe, "industry": "银行",
                        "cost_basis": 6.0, "quantity": 100})
        check("添加自选股", add.get("code") == 0, (add.get("data") or {}).get("stock_name"))
        probe_added = True
    else:
        check("添加自选股", True, "探针已存在，跳过添加")

    dup = api("POST", "/api/v1/watchlist", json={"stock_code": probe})
    check("重复添加被拦截", dup.get("code") != 0, dup.get("message"))

    wl = api("GET", "/api/v1/watchlist?with_quote=true")
    items = (wl.get("data") or {}).get("items") or []
    check("自选股列表(含行情)", len(items) >= 1, f"{len(items)} 只")
    priced = [i for i in items if i.get("current_price")]
    check("行情填充", len(priced) > 0,
          f"{priced[0]['stock_code']}={priced[0].get('current_price')}" if priced else "无")

    target = next((i for i in items if i["stock_code"] == probe), None)
    if target:
        upd = api("PUT", f"/api/v1/watchlist/{target['id']}",
                  json={"industry": "银行", "cost_basis": 6.5})
        check("更新自选股", upd.get("code") == 0, (upd.get("data") or {}).get("industry"))

    ind = api("GET", "/api/v1/watchlist/industry-summary")
    check("行业分布统计", len(ind.get("data") or []) > 0,
          ", ".join(f"{d['industry']}×{d['count']}" for d in ind.get("data") or []))

    # ---------- 5. 模拟交易 ----------
    print("\n【5】模拟交易")
    px = qd.get("close", 1439.1)
    order = api("POST", "/api/v1/trade/orders",
                json={"stock_code": "600519.SH", "direction": "buy", "price": px,
                      "quantity": 100, "order_type": "limit", "strategy_name": "自检策略"})
    check("创建委托", order.get("code") == 0, (order.get("data") or {}).get("status"))
    check("自动撮合成交", (order.get("data") or {}).get("status") == "filled",
          f"成交价 {(order.get('data') or {}).get('filled_price')}")

    bad = api("POST", "/api/v1/trade/orders",
              json={"stock_code": "600519.SH", "direction": "buy", "price": px, "quantity": 50})
    check("非整手委托被拦截", bad.get("code") != 0, bad.get("message"))

    over = api("POST", "/api/v1/trade/orders",
               json={"stock_code": "600519.SH", "direction": "buy", "price": px, "quantity": 100000})
    check("资金不足被拦截", over.get("code") != 0, str(over.get("message"))[:60])

    pos = api("GET", "/api/v1/trade/positions")
    pd = pos.get("data") or {}
    plist = pd.get("positions") or []
    check("持仓查询", len(plist) > 0,
          f"{plist[0]['stock_code']} {plist[0]['quantity']}股 成本{plist[0]['avg_cost']}" if plist else "无")

    acct = api("GET", "/api/v1/trade/account/overview")
    ad = acct.get("data") or {}
    check("账户总览", ad.get("total_asset", 0) > 0,
          f"总资产 ¥{ad.get('total_asset')} 可用 ¥{ad.get('available_cash')} 仓位 {ad.get('position_ratio')}%")

    # ---------- 6. AI 决策 ----------
    print("\n【6】AI 决策中枢（7维雷达）")
    t0 = time.time()
    an = api("POST", "/api/v1/llm/analyze/600519.SH")
    el = time.time() - t0
    ad2 = an.get("data") or {}
    check("AI 分析", an.get("code") == 0, f"{el:.1f}s 引擎={ad2.get('engine')} 决策={ad2.get('decision')}")
    dims = ad2.get("dimension_scores") or {}
    check("7维评分完整", len(dims) == 7, ", ".join(f"{k}={v}" for k, v in list(dims.items())[:4]))
    check("置信度输出", ad2.get("confidence") is not None,
          f"{ad2.get('confidence')} (修正后, 原始 {ad2.get('raw_confidence')})")
    check("反面证据", bool(ad2.get("opposite_evidence")),
          str(ad2.get("opposite_evidence"))[:50])

    ded = api("GET", "/api/v1/llm/deduction/600519.SH")
    dd = ded.get("data") or {}
    check("推演记录入库", (dd.get("total") or 0) > 0, f"{dd.get('total')} 条")

    # ---------- 7. 历史推演 ----------
    print("\n【7】历史情景推演")
    scenes = api("GET", "/api/v1/backtest/scenes")
    check("情景预设", len(scenes.get("data") or []) >= 4,
          ", ".join(s["name"] for s in scenes.get("data") or []))

    rep = api("POST", "/api/v1/backtest/replay",
              json={"stock_code": "600519.SH", "start_date": "2015-06-12",
                    "end_date": "2015-08-26", "scene": "2015", "use_llm": True})
    rd = rep.get("data") or {}
    check("历史推演执行", rep.get("code") == 0,
          f"数据{rd.get('data_points')}条 涨跌{rd.get('period_return')}% 回撤{rd.get('max_drawdown')}%")

    # ---------- 7.5 深度研判（9维框架） ----------
    print("\n【7.5】深度研判（9维框架）")
    fw = api("GET", "/api/v1/analysis/framework")
    fwd = fw.get("data") or {}
    check("方法论框架", fw.get("code") == 0,
          f"估值方法{len(fwd.get('valuation_methods') or {})}种 "
          f"危险信号{len(fwd.get('financial_health_signals') or {})}条 "
          f"操纵手法{len(fwd.get('accounting_manipulation') or [])}种")

    tech = api("GET", "/api/v1/analysis/technical/600519.SH")
    td = tech.get("data") or {}
    tind = td.get("indicators") or {}
    check("技术指标计算", tech.get("code") == 0,
          f"MA5={tind.get('ma5')} RSI={tind.get('rsi14')} K线{tind.get('data_points')}条")

    t0 = time.time()
    deep = api("POST", "/api/v1/analysis/deep/600519.SH?engine=cloud")
    el = time.time() - t0
    dd = deep.get("data") or {}
    check("深度研判执行", deep.get("code") == 0, f"{el:.1f}s 引擎={dd.get('engine')}")
    check("9维评分完整", len(dd.get("dimension_scores") or {}) == 9,
          " ".join(f"{k}:{v}" for k, v in list((dd.get("dimension_scores") or {}).items())[:5]))
    drs = dd.get("reasoning") or {}
    check("LLM 九维拆解", len(drs.get("dimension_analysis") or {}) >= 9,
          f"{len(drs.get('dimension_analysis') or {})} 维")
    check("风险清单+操作纪律",
          len(drs.get("risks") or []) >= 1 and bool(drs.get("trading_plan")),
          f"{len(drs.get('risks') or [])}条风险, 仓位{drs.get('trading_plan',{}).get('position_pct')}%")
    check("反面证据", bool(dd.get("opposite_evidence")), str(dd.get("opposite_evidence"))[:45])
    kline_n = len((dd.get("charts") or {}).get("kline", {}).get("data") or [])
    check("图表数据", kline_n > 50,
          f"K线{kline_n}点, 图表{list((dd.get('charts') or {}).keys())}")

    # ---------- 8. 情报事件流 ----------
    print("\n【8】情报与风控")
    ev = api("GET", "/api/v1/intelligence/events")
    check("事件流接口", ev.get("code") == 0, f"{len(ev.get('data') or [])} 条")

    risk = api("GET", "/api/v1/risk/status")
    rd2 = risk.get("data") or {}
    check("风控状态", risk.get("code") == 0,
          f"熔断={rd2.get('is_trading_halted')} 单股上限={rd2.get('position_limits',{}).get('single_stock_ratio')}")

    # ---------- 9. 清理（只删测试探针，保留用户自己的自选股） ----------
    print("\n【9】清理测试探针")
    d = {"code": 0}
    if probe_added and target:
        d = api("DELETE", f"/api/v1/watchlist/{target['id']}")
    check("删除测试探针", d.get("code") == 0, "已清理，用户自选股保留")
    left = (api("GET", "/api/v1/watchlist").get("data") or {}).get("items") or []
    check("用户自选股未被误删", len(left) >= len(existing),
          f"保留 {len(left)} 只（原 {len(existing)} 只）")

    # 清理测试账户（不留垃圾用户）
    try:
        import sqlite3
        _c = sqlite3.connect("ai_trader.db")
        _rows = [r[0] for r in _c.execute("select id from users where username like 'selftest_%'")]
        for _uid in _rows:
            for _t in ("watchlists", "trade_positions", "trade_orders", "llm_decisions"):
                _c.execute(f"delete from {_t} where user_id=?", (_uid,))
            _c.execute("delete from users where id=?", (_uid,))
        _c.commit(); _c.close()
        check("清理测试账户", True, f"已删除 {len(_rows)} 个")
    except Exception as _e:
        check("清理测试账户", False, str(_e)[:60])

    # ---------- 汇总 ----------
    print("\n" + "=" * 62)
    print(f"🎯 自检结果：通过 {PASSED} 项，失败 {FAILED} 项")
    print("=" * 62)
    return 0 if FAILED == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
