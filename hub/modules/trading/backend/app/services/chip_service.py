"""
筹码分布 + 龙虎榜 服务（2026-12-10）

解决三件事：
    1. 深度研判要加「主力筹码动态」——★ 用 AKShare 的 stock_cyq_em（东财 CYQ 筹码分布）
    2. 自选股录入要「近期龙虎榜建议」——★ 用 AKShare 的 stock_lhb_detail_em
    3. 行业判断——★ 复用已有 industry_service

数据源说明（★ 诚实约束）：
    · CYQ 筹码分布由东财提供，东财对单 IP 有限流，
      所以一次只查一只票、并且做长缓存（筹码分布一天只变一次）。
    · 龙虎榜一次拉一段时间区间，本地缓存 6 小时。
    · 两者都可能因限流失败，★ 失败要降级而不是崩，★ 界面要能看到「数据暂不可用」。
"""
import asyncio
import math
import json
import os
import time
from typing import Any, Dict, List, Optional

from app.core.cache import cache_get, cache_set

# ── 缓存键与 TTL ──
CHIP_TTL = 3600 * 24          # 筹码分布：一天只变一次，缓存 24h
LHB_TTL = 3600 * 6            # 龙虎榜：缓存 6h
LHB_TTL_OK = 900              # 拉成功后的短 TTL（★ 数据新鲜一点）

CHIP_KEY = "chip:cyq:{code}"
LHB_KEY = "lhb:detail:{start}:{end}"

# ── 本地快照（★ 东财限流时的降级：上次拉到的数据先顶上）★ ──
_SNAP_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(
    os.path.abspath(__file__)))), "data", "chip_cache")
os.makedirs(_SNAP_DIR, exist_ok=True)


def _snap_path(code: str) -> str:
    return os.path.join(_SNAP_DIR, f"cyq_{code}.json")


def _snap_code(code: str) -> str:
    """★ ★ ★ 快照键归一化（★ 2026-12-10 修）★★ ★ ★

    ★ 坑：东财 CYQ 的 symbol 是**裸代码**（"600519"），
      而前端/API 传进来的是**带后缀**的（"600519.SH"）。
      ⇒ 快照按 "600519" 存，却按 "600519.SH" 找 ⇒ **永远找不到** ⇒
        东财限流时「本地快照降级」形同虚设（★ 用户看到的还是「拿不到」★）。
      ⇒ 这里统一去掉市场后缀，两边对上。 ★
    """
    c = (code or "").strip().upper()
    for suf in (".SH", ".SZ", ".BJ", ".HK"):
        if c.endswith(suf):
            return c[:-len(suf)]
    return c


def _write_snap(code: str, payload: Dict[str, Any]) -> None:
    try:
        with open(_snap_path(_snap_code(code)), "w", encoding="utf-8") as f:
            json.dump(payload, f, ensure_ascii=False)
    except OSError:
        pass


def _read_snap(code: str) -> Optional[Dict[str, Any]]:
    # ★ 先按归一化后的裸代码找 ★
    for key in (_snap_code(code), (code or "").strip().upper()):
        if not key:
            continue
        try:
            with open(_snap_path(key), encoding="utf-8") as f:
                return json.load(f)
        except (OSError, ValueError):
            continue
    return None


# ═══════════════════════════════════════════════════════════
# 筹码分布
# ═══════════════════════════════════════════════════════════

def _num(v: Any) -> float:
    try:
        f = float(v)
        # ★ nan / inf 一律当 0（★ akshare 的「上榜后N日」在未到日期时是 nan）
        if math.isnan(f) or math.isinf(f):
            return 0.0
        return f
    except (TypeError, ValueError):
        return 0.0


def _summarize_chip(df) -> Dict[str, Any]:
    """把 CYQ 筹码表压成前端能直接用的结构。

    东财 CYQ 字段（akshare stock_cyq_em）：
        日期 / 获利比例 / 成本_15p / 成本_50p / 成本_90p / 集中度
        （不同版本可能还有 成本_70p / 成本_95p，★ 有就一起带上）
    """
    cols = list(df.columns)
    # ★ 日期列名各版本不一，★ 找最像的 ★
    date_col = None
    for c in cols:
        if "日期" in str(c) or "date" in str(c).lower():
            date_col = c
            break
    rows = df.to_dict("records")
    if not rows:
        return {"ok": False, "error": "没有筹码数据"}

    last = rows[-1]
    out: Dict[str, Any] = {
        "ok": True,
        "date": str(last.get(date_col)) if date_col else "",
        "profit_ratio": None,
        "concentration": None,
        "costs": {},
        "history": [],
    }

    # 获利比例
    for c in cols:
        if "获利比例" in str(c):
            out["profit_ratio"] = _num(last.get(c))
            break

    # 集中度
    for c in cols:
        if "集中度" in str(c):
            out["concentration"] = _num(last.get(c))
            break

    # 各成本价（★ 15/50/70/90/95 百分比位）★ ★
    for c in cols:
        cs = str(c)
        if cs.startswith("成本_") or "成本" in cs:
            try:
                pct = int("".join(ch for ch in cs if ch.isdigit()) or 0)
            except ValueError:
                pct = 0
            if pct:
                out["costs"][str(pct)] = _num(last.get(c))

    # ★ 历史趋势（★ 取最近 60 个交易日）★ ★
    hist = []
    for r in rows[-60:]:
        item = {"date": str(r.get(date_col)) if date_col else ""}
        for c in cols:
            cs = str(c)
            if "获利比例" in cs:
                item["profit"] = _num(r.get(c))
            elif "集中度" in cs:
                item["conc"] = _num(r.get(c))
            elif cs.startswith("成本_"):
                try:
                    pct = int("".join(ch for ch in cs if ch.isdigit()) or 0)
                except ValueError:
                    pct = 0
                if pct:
                    item["c" + str(pct)] = _num(r.get(c))
        hist.append(item)
    out["history"] = hist

    # ★ ★ ★ 筹码动态判断（★ ★ ★ 这是「主力筹码动态」的核心）★★ ★ ★
    out["trend"] = _chip_trend(hist, out)
    return out


def _chip_trend(hist: List[Dict[str, Any]], latest: Dict[str, Any]) -> Dict[str, Any]:
    """★ ★ ★ 筹码动态：从最近 60 个交易日里读出趋势 ★ ★ ★

    判断依据（★ 都是确定性计算，★ ★ ★ 不是猜）：
        · 获利比例变化 → 浮筹在增还是在减
        · 90% 成本价变化 → 主力成本在抬高还是在下移
        · 集中度变化 → 筹码是集中还是分散
    """
    if not hist:
        return {"verdict": "数据不足", "notes": []}

    notes: List[str] = []
    first = hist[0]
    last = hist[-1]

    # 获利比例
    p0, p1 = first.get("profit"), last.get("profit")
    if p0 is not None and p1 is not None:
        delta = p1 - p0
        if delta > 8:
            notes.append(f"获利比例从 {p0:.0%} 升到 {p1:.0%}（+{delta:.0f}%），浮筹明显增加")
        elif delta < -8:
            notes.append(f"获利比例从 {p0:.0%} 降到 {p1:.0%}（{delta:.0f}%），上方套牢盘在增加")
        else:
            notes.append(f"获利比例在 {p1:.0%} 附近波动（{delta:+.0f}%），筹码结构没大变化")

    # 90% 成本价（★ 主力成本）★ ★
    k90 = "c90"
    if k90 in first and k90 in last and last[k90]:
        d = last[k90] - first[k90]
        pct = (d / first[k90] * 100) if first[k90] else 0
        if pct > 3:
            notes.append(f"90% 成本价从 {first[k90]:.2f} 抬到 {last[k90]:.2f}（{pct:+.1f}%），主力成本在抬高")
        elif pct < -3:
            notes.append(f"90% 成本价从 {first[k90]:.2f} 降到 {last[k90]:.2f}（{pct:.1f}%），主力成本在下移")
        else:
            notes.append(f"90% 成本价基本稳在 {last[k90]:.2f} 附近，主力成本没有明显移动")

    # 集中度
    c0, c1 = first.get("conc"), last.get("conc")
    if c0 is not None and c1 is not None and c0:
        d = (c1 - c0) / c0 * 100
        if d > 5:
            notes.append(f"集中度上升 {d:.0f}%，筹码在向少数人手里集中")
        elif d < -5:
            notes.append(f"集中度下降 {abs(d):.0f}%，筹码趋于分散")
        else:
            notes.append(f"集中度变化 {d:+.0f}%，筹码结构稳定")

    if not notes:
        notes.append("筹码数据有限，暂读不出明显变化")

    # 总体判断
    score = 0
    for n in notes:
        if "浮筹明显增加" in n or "抬高" in n or "集中" in n:
            score += 1
        if "套牢盘" in n or "下移" in n or "分散" in n:
            score -= 1
    verdict = "筹码趋于集中" if score >= 2 else ("筹码趋于分散" if score <= -2 else "筹码结构平稳")
    return {"verdict": verdict, "notes": notes, "score": score}


async def get_chip(stock_code: str, force: bool = False) -> Dict[str, Any]:
    """★ ★ ★ 拿一只票的筹码分布 + 动态判断 ★ ★ ★"""
    code = (stock_code or "").strip()
    if not code:
        return {"ok": False, "error": "缺少股票代码"}

    key = CHIP_KEY.format(code=code)
    if not force:
        hit = await cache_get(key)
        if hit:
            return hit

    # ★ ★ ★ 先用本地快照顶上（★ 东财限流时至少还能看）★ ★ ★
    snap = _read_snap(code)

    def _pull() -> Dict[str, Any]:
        import akshare as ak
        # ★ ★ ★ 2026-12-10 修：★ 东财 CYQ 的 symbol 要**裸代码** ★ ★ ★
        #   前端传 "600519.SH"，akshare 用它去查会拿不到数据 ⇒
        #   统一在 _snap_code() 里去掉市场后缀。
        sym = _snap_code(code)
        df = ak.stock_cyq_em(symbol=sym, adjust="qfq")
        if df is None or len(df) == 0:
            raise ValueError("没有拿到筹码数据")
        return _summarize_chip(df)

    try:
        data = await asyncio.to_thread(_pull)
        # ★ ★ ★ 现价（★ 用来算「现价相对主力成本区间的位置」）★★ ★ ★
        #   ★ 筹码表本身没有价格列 ⇒ 用行情源补一个 ★
        try:
            from app.services.market_service import MarketService

            quote = await MarketService().get_quote(code)
            if quote and quote.get("close") is not None:
                data["current_price"] = float(quote["close"])
        except Exception:      # noqa: BLE001
            pass
        await cache_set(key, data, CHIP_TTL)
        _write_snap(code, data)
        return data
    except Exception as e:      # noqa: BLE001
        msg = f"{type(e).__name__}: {str(e)[:160]}"
        # ★ ★ ★ 限流要给**人话**，★ 别把英文异常直接甩给用户 ★ ★ ★
        if "RateLimit" in type(e).__name__ or "限流" in str(e):
            msg = ("东方财富当前对本机限流（短时间内请求过多）。"
                   "筹码数据每天只变一次，**过几分钟再试即可**，"
                   "期间可以先看下面已有的缓存快照。")
        if snap:
            out = dict(snap)
            out["stale"] = True
            out["notice"] = "东财当前限流，下面是上次抓到的数据（可能不是最新）"
            # ★ 快照里也补上现价（★ 没有它算不了「现价相对成本区间的位置」★）
            if out.get("current_price") is None:
                try:
                    from app.services.market_service import MarketService

                    quote = await MarketService().get_quote(code)
                    if quote and quote.get("close") is not None:
                        out["current_price"] = float(quote["close"])
                except Exception:      # noqa: BLE001
                    pass
            return out
        return {"ok": False, "error": "筹码数据暂时拿不到：" + msg}


# ═══════════════════════════════════════════════════════════
# 龙虎榜
# ═══════════════════════════════════════════════════════════

def _lhb_rows(df) -> List[Dict[str, Any]]:
    """把龙虎榜表转成结构化行。"""
    rows = df.to_dict("records")
    out = []
    for r in rows:
        code = str(r.get("代码") or "").strip()
        if not code:
            continue
        out.append({
            "code": code,
            "name": str(r.get("名称") or "").strip(),
            "date": str(r.get("上榜日") or "").strip(),
            "reason": str(r.get("上榜原因") or "").strip(),
            "net_buy": _num(r.get("龙虎榜净买额")),
            "buy": _num(r.get("龙虎榜买入额")),
            "sell": _num(r.get("龙虎榜卖出额")),
            "turnover": _num(r.get("换手率")),
            "pct": _num(r.get("涨跌幅")),
            "close": _num(r.get("收盘价")),
            "net_ratio": _num(r.get("净买额占总成交比")),
            "after1": _num(r.get("上榜后1日")),
            "after2": _num(r.get("上榜后2日")),
            "after5": _num(r.get("上榜后5日")),
            "after10": _num(r.get("上榜后10日")),
        })
    return out


def _lhb_score(item: Dict[str, Any]) -> Dict[str, Any]:
    """★ ★ ★ 给一条龙虎榜记录打分（★ ★ ★ 确定性规则，★ ★ ★ 可解释）★ ★ ★

    维度：
        净买额（正=机构在买）
        净买额占总成交比（★ 占比例高说明筹码换手集中在少数席位）
        换手率（★ 适中最好，★ 太高说明已经充分博弈）
        上榜后表现（★ 上榜后还能涨说明有资金接力）
    """
    score = 0.0
    reasons: List[str] = []

    net_yi = item["net_buy"] / 1e8      # ★ 亿元
    if net_yi > 0:
        score += min(net_yi * 4, 20)
        reasons.append(f"净买 {net_yi:.2f} 亿")
    elif net_yi < 0:
        score += max(net_yi * 4, -20)
        reasons.append(f"净卖 {abs(net_yi):.2f} 亿")

    ratio = item["net_ratio"]
    if ratio:
        if ratio > 0:
            score += min(ratio * 0.8, 15)
            reasons.append(f"占成交 {ratio:.1f}%")
        else:
            score += max(ratio * 0.8, -15)
            reasons.append(f"净卖占成交 {abs(ratio):.1f}%")

    turn = item["turnover"]
    if turn:
        if 5 <= turn <= 25:
            score += 8
            reasons.append(f"换手 {turn:.1f}%（活跃但未过度换手）")
        elif turn > 40:
            score -= 5
            reasons.append(f"换手 {turn:.1f}%（过度换手）")

    after = item.get("after5")
    if after:   # ★ 0 = 没有后续数据（★ nan 已归零），★ ★ ★ 不参与打分
        if after > 0:
            score += min(after * 0.6, 12)
            reasons.append(f"上榜后5日 {after:+.1f}%")
        else:
            score += max(after * 0.6, -12)
            reasons.append(f"上榜后5日 {after:+.1f}%")

    return {"score": round(score, 1), "reasons": reasons}


async def get_lhb(start_date: str = "", end_date: str = "",
                  limit: int = 60) -> Dict[str, Any]:
    """★ ★ ★ 近期龙虎榜 + 每条的建议分 ★ ★ ★"""
    today = time.strftime("%Y%m%d")
    if not end_date:
        end_date = today
    # 用户可能传 2026-12-10，★ 统一成 20261210
    end_date = str(end_date).replace("-", "").strip()
    start_date = str(start_date or "").replace("-", "").strip()
    if not start_date:
        # ★ 默认看最近 30 天 ★
        # ★★ BUG 修（2026-12-10）：★ ★ ★ today 的切片下标算错了 ★ ★ ★
        #   strftime("%Y%m%d") 出来的是 **8 位**："2026" + "12" + "10"
        #   正确下标：年 [0:4] / 月 [4:6] / 日 [6:8]
        #   原来写的是 月 [5:7] / 日 [8:10]
        #     → 日 [8:10] 越界 ⇒ 切片出空串 ⇒ int('') ⇒ ValueError
        #     → **不传日期的默认路径 100% 500**（前端「龙虎榜建议」就是这么调的）
        #   月 [5:7] 之所以「看着对」是巧合：月份 "12" 恰好横跨下标 4-5，
        #   切片 [5:7] 拿到 "1"+"2" 正好也是 "12"；月份换成 "03" 就会错。
        y = int(today[0:4])
        m = int(today[4:6])
        d = int(today[6:8]) - 30
        while d <= 0:
            m -= 1
            if m <= 0:
                m = 12
                y -= 1
            d += 30
        start_date = f"{y:04d}{m:02d}{d:02d}"

    key = LHB_KEY.format(start=start_date, end=end_date)
    hit = await cache_get(key)
    if hit:
        items = hit.get("items") or []
    else:
        def _pull():
            import akshare as ak
            # 区间较长时 akshare 会返回 None，
            # 所以按 7 天一段分段拉，再合并。
            import datetime as _dt
            rows = []
            _s = _dt.datetime.strptime(start_date, '%Y%m%d').date()
            _e = _dt.datetime.strptime(end_date, '%Y%m%d').date()
            step = _dt.timedelta(days=7)
            guard = 0
            while _s <= _e and guard < 40:
                guard += 1
                _seg_s = _s.strftime('%Y%m%d')
                _seg_e = min(_s + step - _dt.timedelta(days=1), _e).strftime('%Y%m%d')
                try:
                    df = ak.stock_lhb_detail_em(start_date=_seg_s, end_date=_seg_e)
                    if df is not None and len(df):
                        rows.extend(_lhb_rows(df))
                except Exception:
                    pass
                _s = _s + step
            if not rows:
                df = ak.stock_lhb_detail_em(start_date=start_date, end_date=end_date)
                if df is not None and len(df):
                    rows = _lhb_rows(df)
            return rows

        try:
            items = await asyncio.to_thread(_pull)
            await cache_set(key, {"items": items, "start": start_date, "end": end_date},
                     LHB_TTL_OK)
        except Exception as e:      # noqa: BLE001
            return {"ok": False, "error": "龙虎榜暂时拿不到：" + f"{type(e).__name__}: {str(e)[:140]}",
                    "start": start_date, "end": end_date}

    # ★ ★ ★ 同一只票合并多条（★ ★ ★ 取净买额最大的一次），★ ★ ★ 再打分 ★ ★ ★
    best: Dict[str, Dict[str, Any]] = {}
    for it in items:
        c = it["code"]
        cur = best.get(c)
        if cur is None or it["net_buy"] > cur["net_buy"]:
            best[c] = it

    out = []
    for it in best.values():
        sc = _lhb_score(it)
        out.append({**it, "score": sc["score"], "reasons": sc["reasons"]})
    out.sort(key=lambda x: -x["score"])
    return {"ok": True, "start": start_date, "end": end_date,
            "count": len(out), "items": out[:limit]}


async def get_lhb_suggest(limit: int = 20) -> Dict[str, Any]:
    """★ ★ ★ 自选股录入时的「近期龙虎榜建议」★ ★ ★"""
    r = await get_lhb(limit=limit)
    if not r.get("ok"):
        return r
    items = r.get("items") or []
    # ★ ★ ★ 只推「净买为正」且分数够高的 ★ ★ ★
    good = [i for i in items if i["net_buy"] > 0 and i["score"] >= 10]
    out = []
    for i in good[:limit]:
        out.append({
            "code": i["code"], "name": i["name"], "date": i["date"],
            "reason": i["reason"], "net_buy": i["net_buy"],
            "turnover": i["turnover"], "score": i["score"],
            "reasons": i["reasons"],
        })
    return {"ok": True, "count": len(out), "items": out,
            "total_scanned": len(items),
            "notice": ("这些是近期上榜且资金净买入的票，★ ★ ★ "
                       "★ 只是数据排序，★ ★ ★ 不构成买卖建议")}


async def get_chip_panel(stock_code: str, force: bool = False) -> Dict[str, Any]:
    """★ ★ ★ 深度研判用的「筹码 + 行业」组合面板 ★ ★ ★"""
    chip = await get_chip(stock_code, force=force)
    industry = ""
    try:
        # ★ ★ ★ 2026-12-10 修：★ get_industry 是 **IndustryService 的方法** ★ ★ ★
        #   原来写的是 `IS.get_industry(code)`（模块级调用）⇒ AttributeError
        #   ⇒ 异常被 except 吞掉 ⇒ **行业永远是空字符串** ★ ★ ★
        #   （用户要的「行业判断」就是这么没的 ★）
        from app.services.industry_service import industry_service

        ind = await industry_service.get_industry(stock_code)
        if ind:
            industry = str(ind)
    except Exception:      # noqa: BLE001
        industry = ""
    return {"ok": True, "chip": chip, "industry": industry}
