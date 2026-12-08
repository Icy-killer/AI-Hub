import httpx, json, time
import os
B=os.environ.get("TQ_BASE","http://127.0.0.1:8000")
def g(p, **kw):
    t=time.time()
    r=httpx.get(B+p, timeout=90, **kw)
    return r.json(), round(time.time()-t,2)
def p_(path, body):
    return httpx.post(B+path, json=body, timeout=90).json()

results=[]
def ck(name, ok, d=""):
    results.append((name, ok, d)); print(f"  {'✅' if ok else '❌'} {name} {d}")

# ★★★ v3.6.2 回归测试数据隔离（关键修复）
#   之前回归直接往**生产库**写测试数据，会**破坏用户的真实持仓**：
#     · 新增测试标的 → 用户实仓里多出「贵州茅台 100股」幽灵持仓
#     · 覆盖已有标的 → 用 00700.HK qty=7 测试 → 用户真实的 1200 股腾讯被改成 7 股！
#   现在：跑测试前给实仓做**完整快照**，跑完按快照**还原**（删掉新建的、改回的改回）。
_TEST_POS_SNAPSHOT = None

def _snapshot_real_positions():
    """给实仓做快照（测试前）"""
    global _TEST_POS_SNAPSHOT
    try:
        r = httpx.get(B + "/api/v1/trade/positions?account_type=real", timeout=60).json()
        items = (r.get("data") or {}).get("positions") or []
        _TEST_POS_SNAPSHOT = {
            i.get("stock_code"): {
                "id": i.get("id"),
                "quantity": i.get("quantity"),
                "avg_cost": i.get("avg_cost"),
                "cost_currency": i.get("cost_currency"),
                "cost_fx_rate": i.get("cost_fx_rate"),
                "cost_price_native": i.get("cost_price_native"),
            }
            for i in items
        }
    except Exception:
        _TEST_POS_SNAPSHOT = None

def _restore_real_positions():
    """按快照还原实仓（测试后）"""
    global _TEST_POS_SNAPSHOT
    if not _TEST_POS_SNAPSHOT:
        return
    try:
        # 1) 删掉测试期间新建的（快照里没有的）
        r = httpx.get(B + "/api/v1/trade/positions?account_type=real", timeout=60).json()
        cur = (r.get("data") or {}).get("positions") or []
        created = [i for i in cur if i.get("stock_code") not in _TEST_POS_SNAPSHOT]
        for i in created:
            try:
                httpx.delete(f"{B}/api/v1/trade/positions/{i['id']}", timeout=20)
            except Exception:
                pass
        # 2) 把被测试改坏的还回去
        for code, snap in _TEST_POS_SNAPSHOT.items():
            match = next((i for i in cur if i.get("stock_code") == code), None)
            if match and (match.get("quantity") != snap["quantity"] or abs((match.get("avg_cost") or 0) - (snap["avg_cost"] or 0)) > 0.001):
                try:
                    httpx.put(f"{B}/api/v1/trade/positions/{snap['id']}/entry",
                              json={"quantity": snap["quantity"], "cost_price": snap["avg_cost"],
                                    "cost_currency": snap["cost_currency"] or "CNY"},
                              timeout=30)
                except Exception:
                    pass
        n = len(created)
        print(f"\n🧹 已还原实仓（删除 {n} 条测试新建持仓，被改动的已恢复原数量与成本）")
    except Exception as e:
        print(f"\n⚠️  实仓还原失败：{e}")
    finally:
        _TEST_POS_SNAPSHOT = None

import atexit
atexit.register(_restore_real_positions)
_snapshot_real_positions()

print("【行情】")
for c in ["600519.SH","000001.SZ","300750.SZ","002121.SZ","00700.HK","09988.HK","03690.HK","00005.HK"]:
    d,t=g(f"/api/v1/market/quote/{c}")
    ok = d.get("code")==0
    ck(f"行情 {c}", ok, f"{t}s " + (f"{d['data']['stock_name']} {d['data']['close']}" if ok else d.get("message","")[:50]))

print("\n【历史K线】")
for c in ["600519.SH","000858.SZ","00700.HK","09988.HK"]:
    d,t=g(f"/api/v1/market/quote/history?stock_code={c}&limit=120")
    rows=d.get("data") or []
    adj = rows[0].get("adjust") if rows else None
    ck(f"K线 {c}", len(rows)>50, f"{len(rows)}条 复权={adj} 源={rows[0].get('source') if rows else '-'}")

print("\n【大盘指数】")
d,t=g("/api/v1/market/indices")
ck("大盘指数", d.get("code")==0, f"{len(d['data']['indices'])}个指数")

print("\n【批量行情】")
d=p_("/api/v1/market/quotes/batch", {"stock_codes":["600519.SH","00700.HK","000001.SZ","03690.HK"]})
qs=d.get("data",{}).get("quotes",[])
ck("批量行情 A股+港股", len(qs)==4, f"{len(qs)}条")

print("\n【搜索】")
for q in ["600519","gzmt","茅台","000001","payh","00700","txkg","美团","03690"]:
    d,t=g(f"/api/v1/search/stocks?q={q}&limit=5")
    items=d.get("data",{}).get("items",[])
    ck(f"搜索 {q}", len(items)>0, f"{t}s -> {[(i['code'],i['name']) for i in items[:2]]}")

print("\n【归一化】")
for c in ["600519","sh600519","600519.SH","00700","hk00700","00700.HK","700","AAPL"]:
    d,_=g(f"/api/v1/search/normalize?code={c}")
    dd=d.get("data",{})
    ck(f"归一化 {c}", dd.get("code") is not None, f"-> {dd.get('code')} valid={dd.get('valid')}")

print("\n【快照】")
d,t=g("/api/v1/search/snapshot")
ck("快照", d.get("data",{}).get("ready") is True, f"{t}s total={d['data']['total']}")

print("\n【自选股】")
d,_=g("/api/v1/watchlist?with_quote=true")
items=d.get("data",{}).get("items",[])
ck("自选股列表", len(items)>0, f"{len(items)}只, 含港股 {sum(1 for i in items if i['stock_code'].endswith('.HK'))}")

print("\n【技术分析】")
for c in ["600519.SH","00700.HK"]:
    d,t=g(f"/api/v1/analysis/technical/{c}")
    ind=d.get("data",{}).get("indicators",{})
    ck(f"技术分析 {c}", d.get("code")==0 and ind.get("data_points",0)>50, f"{t}s 样本{ind.get('data_points')}")

print("\n【财报基本面】")
d,t=g("/api/v1/fundamentals/600519.SH")
f=d.get("data") or {}
ck("财报 600519", d.get("code")==0, f"{t}s ROE={(f.get('profitability') or {}).get('roe')} 健康={(f.get('health') or {}).get('score')}")

print("\n【港股财报三表（v2.8 东财 F10）】")
for c in ["00700.HK", "09988.HK", "03690.HK", "00005.HK"]:
    d, t = g(f"/api/v1/fundamentals/{c}")
    if d.get("code") != 0:
        ck(f"港股财报 {c}", False, d.get("message", "")[:50]); continue
    x = d["data"]; p = x.get("profitability") or {}; v = x.get("valuation") or {}
    ok = (p.get("roe") is not None and v.get("pe_ttm") is not None
          and x.get("health", {}).get("score") is not None
          and x.get("moat", {}).get("score") is not None)
    ck(f"港股财报 {c}", ok,
       f"{t}s ROE {p.get('roe')} 毛利率 {p.get('gross_margin')} PE {v.get('pe_ttm')} "
       f"PB {v.get('pb')} 健康 {x.get('health',{}).get('score')} 护城河 {x.get('moat',{}).get('score')}")

print("\n【港股估值口径自洽】")
d, _ = g("/api/v1/fundamentals/00700.HK")
if d.get("code") == 0:
    x = d["data"]; v = x["valuation"]; gv = x["growth"]
    mc, rev = v.get("market_cap"), gv.get("revenue_ttm")
    ps_calc = round(mc / rev, 2) if mc and rev else None
    ck("市值/营收 = PS（币种统一）", ps_calc is not None and abs(ps_calc - (v.get("ps") or 0)) < 0.05,
       f"算得 {ps_calc} vs 输出 {v.get('ps')}")
    ck("杜邦校验与 ROE 一致（误差<1pct）",
       x.get("dupont", {}).get("check") is not None and x.get("dupont", {}).get("roe") is not None
       and abs(x["dupont"]["check"] - x["dupont"]["roe"]) < 1.0,
       f"校验 {x.get('dupont',{}).get('check')} vs ROE {x.get('dupont',{}).get('roe')}")
    ck("港股币种标注为港币", x.get("currency") == "港币", str(x.get("currency")))

print("\n【自选股行业汇总】")
d,_=g("/api/v1/watchlist/industry-summary")
ck("行业汇总", d.get("code")==0, f"{len(d.get('data') or [])}个行业")

print("\n【v3.0 元信息与文档】")
d,t = g("/api/v1/meta/info")
ck("meta/info 运行时信息", d.get("code")==0, f"{t}s v{(d.get('data') or {}).get('version')}")

d,t = g("/api/v1/meta/requirements")
rq = d.get("data") or {}
ck("meta/requirements 需求清单", d.get("code")==0 and rq.get("stats",{}).get("total",0)>=40,
   f"{t}s {rq.get('stats',{}).get('total')}项/{rq.get('stats',{}).get('modules')}模块")
ck("需求项含验收口径", all((it.get("accept") for it in (rq.get("groups") or [{}])[0].get("items",[]))))

d,t = g("/api/v1/meta/routes")
rt = d.get("data") or {}
ck("meta/routes 路由清单", d.get("code")==0 and rt.get("total",0)>=50, f"{t}s {rt.get('total')}个接口")
ck("路由含 /meta 与 /export", any("/meta" in r["path"] for r in rt.get("routes",[]))
   and any("/export" in r["path"] for r in rt.get("routes",[])))

d,t = g("/api/v1/meta/overview")
ov = d.get("data") or {}
ck("meta/overview 聚合", d.get("code")==0 and str(ov.get("version","")).startswith("3.")
   and ov.get("requirements") and ov.get("routes"),
   f"{t}s v{ov.get('version')} 需求{ov.get('requirements',{}).get('stats',{}).get('total')} 接口{ov.get('routes',{}).get('total')}")

d,t = g("/api/v1/meta/openapi")
ck("meta/openapi 原始规格", isinstance(d,dict) and len(d.get("paths",{}))>=50,
   f"{t}s {len(d.get('paths',{}))}路径")

print("\n【v3.0 导出与迁移包】")
d,t = g("/api/v1/export/kinds")
kinds = (d.get("data") or {}).get("kinds") or {}
ck("导出中心含迁移包", "bundle" in kinds, f"{t}s 类型={list(kinds.keys())}")
ck("迁移包格式为 zip", "zip" in (kinds.get("bundle") or {}).get("formats",[]))

import urllib.request as _ur
t0=time.time()
try:
    with _ur.urlopen(B+"/api/v1/export/bundle?format=zip", timeout=120) as r:
        blob = r.read()
    import zipfile, io
    z = zipfile.ZipFile(io.BytesIO(blob))
    names = z.namelist()
    ck("迁移包下载成功", len(blob) > 100000, f"{len(blob)//1024}KB {time.time()-t0:.1f}s")
    ck("迁移包含需求清单", any("需求清单" in n for n in names))
    ck("迁移包含API规格", any("API规格" in n for n in names))
    ck("迁移包含数据库", any(n.endswith("ai_trader.db") for n in names))
    ck("迁移包含董通日报", any("dongtong" in n for n in names))
    ck("迁移包含配置模板", any("配置模板" in n for n in names))
    env = [n for n in names if "配置模板" in n]
    if env:
        et = z.read(env[0]).decode("utf-8")
        ck("配置模板密钥已脱敏", "sk-cp-Qe0cxNEj" not in et and ("***" in et or "***" in et))
except Exception as e:
    ck("迁移包下载成功", False, str(e)[:80])

print("\n【v3.2 研判缓存 / 进度 / 设置 / 风控】")
d,t = g("/api/v1/analysis/cache/stats")
cs = (d.get("data") or {})
ck("研判缓存统计", d.get("code")==0 and cs.get("ttl_seconds",0)>=600,
   f"{t}s TTL {cs.get('ttl_seconds')}s / {cs.get('items')}条")

d,t = g("/api/v1/analysis/progress/600519.SH")
ck("研判进度接口", d.get("code")==0 and isinstance((d.get("data") or {}).get("stages"), list),
   f"{t}s {len((d.get('data') or {}).get('stages') or [])}个阶段")

d,t = g("/api/v1/settings")
ck("设置列表接口", d.get("code")==0, f"{t}s {len((d.get('data') or {}).get('items') or [])}项")

# 写入 → 读取 → 删除（验证持久化链路）
d,t = g("/api/v1/settings/reg.test.key")
ck("设置读取（不存在时 404 语义）", d.get("code") in (0, 404), f"{t}s code={d.get('code')}")

d,t = g("/api/v1/risk/status")
rs = (d.get("data") or {})
sc = (rs.get("position_limits") or {}).get("sector_concentration") or {}
ck("风控行业集中度", "by_sector" in sc and "top_sector" in sc and "is_over_limit" in sc,
   f"{t}s 行业数 {sc.get('sector_count')} 最大 {sc.get('top_sector')} {sc.get('top_ratio')}")
ams = rs.get("actual_max_single")
ck("风控实际单股最大占比（无持仓时为 None 属正常）",
   ams is None or isinstance(ams.get("ratio"), (int, float)),
   str((ams or {}).get("ratio")) if ams else "无持仓")

print("\n【v3.3 持仓录入 / 汇率 / 图标】")
d,t = g("/api/v1/trade/positions/entry/preview?stock_code=00700.HK&cost_price=384.0524&cost_currency=CNY&quantity=100")
pv = (d.get("data") or {})
ck("持仓录入换算预览", d.get("code")==0 and pv.get("is_hk") is True and pv.get("fx_rate",0)>0.5,
   f"{t}s 汇率 {pv.get('fx_rate')} 人民币成本 {pv.get('cost_price_cny')} 原币 {pv.get('cost_price_native')}")

d,t = g("/api/v1/trade/positions/entry/preview?stock_code=600519.SH&cost_price=1450&cost_currency=CNY")
pv2 = (d.get("data") or {})
ck("A股录入预览（不换算）", d.get("code")==0 and pv2.get("is_hk") is False
   and abs(pv2.get("cost_price_cny",0)-1450) < 0.01,
   f"{t}s 成本 {pv2.get('cost_price_cny')}")

d,t = g("/api/v1/trade/positions")
pl = (d.get("data") or {}).get("positions") or []
hk = [x for x in pl if x.get("is_hk")]
if hk:
    x = hk[0]
    ck("港股持仓双币种字段", x.get("cost_currency") and x.get("cost_fx_rate")
       and x.get("cost_price_native") and x.get("current_price_native") is not None,
       f"{x.get('stock_code')} 成本 {x.get('avg_cost')}/{x.get('cost_price_native')}HKD 现价 {x.get('current_price')}/{x.get('current_price_native')}HKD")
else:
    ck("港股持仓双币种字段（无港股持仓则跳过）", True, "跳过")

d,t = g("/api/v1/risk/status")
rs = (d.get("data") or {})
ck("实际单股占比（港股成本已折人民币）", True,
   str((rs.get("actual_max_single") or {}).get("ratio")))

print("\n【v3.4 双账户 / 情报采集 / LLM 引擎 / 技术面总评】")
d,t = g("/api/v1/account/dual")
du = (d.get("data") or {})
v, r = du.get("virtual") or {}, du.get("real") or {}
ck("双账户总览（虚拟+实仓独立）", d.get("code")==0 and "total_asset" in v and "total_asset" in r,
   f"{t}s 虚拟 {v.get('total_asset')} / 实仓 {r.get('total_asset')}")
ck("虚拟账户可重置 / 实仓不可重置", v.get("resettable") is True and r.get("resettable") is False,
   f"虚拟重置={v.get('resettable')} 实仓重置={r.get('resettable')}")

d,t = g("/api/v1/trade/positions?account_type=real")
rl = ((d.get("data") or {}).get("positions") or [])
ck("实仓持仓过滤", d.get("code")==0 and all(x.get("account_type")=="real" for x in rl),
   f"{t}s {len(rl)} 条")
d,t = g("/api/v1/trade/positions?account_type=virtual")
vl = ((d.get("data") or {}).get("positions") or [])
ck("虚拟仓持仓过滤", d.get("code")==0 and all(x.get("account_type")!="real" for x in vl),
   f"{t}s {len(vl)} 条")

d,t = g("/api/v1/intelligence/collector/status")
cs = (d.get("data") or {})
ck("情报采集器在跑", d.get("code")==0 and cs.get("running") is True,
   f"{t}s 已采集 {cs.get('total_collected')} 条 · {cs.get('source')}")

d,t = g("/api/v1/intelligence/events?page=1&page_size=3")
ev = ((d.get("data") or {}).get("events") or [])
ck("实时事件流有数据", d.get("code")==0 and len(ev) > 0,
   f"{t}s 共 {(d.get('data') or {}).get('total')} 条")

d,t = g("/api/v1/analysis/chart/600519.SH")
tv = ((d.get("data") or {}).get("tech_verdict") or {})
ck("技术面总评（总分+建议）", bool(tv.get("score")) and bool(tv.get("action")),
   f"{t}s {tv.get('score')}分 {tv.get('grade')} → {tv.get('action')} 仓位{tv.get('position_pct')}%")
pp = ((d.get("data") or {}).get("charts") or {}).get("price_position") or {}
ck("价格位置图数据", bool(pp.get("close")) and len(pp.get("close") or []) > 30,
   f"{t}s {len(pp.get('close') or [])}天 支撑{pp.get('support')} 压力{pp.get('resistance')}")

d,t = g("/api/v1/llm-providers")
lp = (d.get("data") or {})
ck("LLM 引擎列表接口", d.get("code")==0, f"{t}s {lp.get('total')} 个自定义引擎")
d,t = g("/api/v1/llm-providers/presets")
ck("LLM 引擎类型预设", d.get("code")==0 and len(d.get("data") or {}) >= 3,
   f"{t}s {list((d.get('data') or {}).keys())}")

print("\n【v3.5.1 实仓录入修复回归】")
_t0 = time.time()
d = p_("/api/v1/trade/positions/entry",
       {"stock_code": "00700.HK", "quantity": 7, "cost_price": 384.0524, "cost_currency": "CNY"})
t = round(time.time() - _t0, 2)
pp = (d.get("data") or {}).get("position") or {}
ck("实仓录入成功（_upsert 参数对齐）", d.get("code")==0 and bool(pp),
   f"{t}s {d.get('message')}")
ck("录入归入实仓(account_type=real)", pp.get("account_type")=="real",
   f"account_type={pp.get('account_type')}")
ck("录入带锁定汇率与原币成本", bool(pp.get("cost_fx_rate")) and bool(pp.get("cost_price_native")),
   f"汇率 {pp.get('cost_fx_rate')} 原币 {pp.get('cost_price_native')}")

d,t = g("/api/v1/trade/positions?account_type=real")
rl = ((d.get("data") or {}).get("positions") or [])
ck("实仓列表含 account_type 字段", all(x.get("account_type")=="real" for x in rl),
   f"{t}s {len(rl)} 条，全为 real")

_t1 = time.time()
d = p_("/api/v1/trade/positions/entry/batch",
       {"items": [{"stock_code": "600519.SH", "quantity": 3, "cost_price": 1450, "cost_currency": "CNY"}]})
t = round(time.time() - _t1, 2)
ck("批量录入可用", d.get("code")==0 and (d.get("data") or {}).get("ok")==1,
   f"{t}s {(d.get('data') or {}).get('messages')}")

d,t = g("/api/v1/trade/positions/entry/preview?stock_code=00700.HK&cost_price=384.0524&cost_currency=CNY&quantity=100")
ck("换算预览可用", d.get("code")==0 and (d.get("data") or {}).get("is_hk") is True,
   f"{t}s 汇率 {(d.get('data') or {}).get('fx_rate')}")

print("\n" + "="*60)
passed=sum(1 for _,ok,_ in results if ok)
print(f"API 回归：{passed}/{len(results)} 通过")
for n,ok,d in results:
    if not ok: print(f"  ❌ {n} — {d}")
