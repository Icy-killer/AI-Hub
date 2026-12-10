"""
⏱ 分时行情服务（2026-12-10 · 子项 5）

虎哥需求：「交易台最好能看到当天不同时间下的 K 图」
⇒ 要**分钟级**数据，不是日 K。

★ 数据来源与取舍（★ 诚实约束 ★）：
    · A 股：AKShare `stock_zh_a_hist_min_em`（东财）—— 1/5/15/30/60 分钟
      ★ 缺点：东财对单 IP 有限流，失败时降级到腾讯分时接口 ★
    · 港股：AKShare 没有稳定的港股分钟接口
      ★ ⇒ 走腾讯 `web.ifzq.gtimg.cn/appstock/app/minute/query`（港股分时）★
    · 日内均价：★ 用「累计成交额 / 累计成交量」算 —— 这才是真正的均价线 ★
      （不是简单算术平均）

★ 为什么要有服务层（而不是直接在前端调 akshare）：
    ① 分钟数据**很重**（240 根/天）⇒ 必须缓存（60 秒）★
    ② 东财限流 ⇒ 必须有降级路径，不能让前端一直转圈 ★
    ③ 口径统一（时间格式、均价算法）⇒ 前后端不会各算各的 ★
"""
from __future__ import annotations

import asyncio
import time
from typing import Any, Dict, List, Optional

from app.core.cache import cache_get, cache_set

# 缓存 TTL（秒）—— 分时数据 60 秒内不会变多少
INTRADAY_TTL = 60
# 缓存键
INTRADAY_KEY = "intraday:{code}:{period}"


def _num(v: Any) -> Optional[float]:
    """安全转 float（空串 / None / nan 都当没有值）"""
    try:
        f = float(v)
        if f != f or f in (float("inf"), float("-inf")):
            return None
        return f
    except (TypeError, ValueError):
        return None


def _is_hk(code: str) -> bool:
    return ".HK" in code.upper() or code.upper().startswith("HK")


def _ak_symbol(code: str) -> Optional[str]:
    """把 600519.SH / 00700.HK 转成 akshare 要的纯代码"""
    c = code.strip().upper()
    if c.endswith(".HK"):
        return c[:-3]
    if "." in c:
        return c.split(".")[0]
    return c or None


async def _fetch_akshare_min(code: str, period: str) -> List[Dict[str, Any]]:
    """★ A 股分钟线（东财）★★ ★ ★"""

    def _pull() -> List[Dict[str, Any]]:
        import akshare as ak

        sym = _ak_symbol(code)
        if not sym:
            return []
        df = ak.stock_zh_a_hist_min_em(
            symbol=sym,
            period=period,          # "1" / "5" / "15" / "30" / "60"
            adjust="",
            start_date="",
            end_date="",
        )
        if df is None or len(df) == 0:
            return []
        out: List[Dict[str, Any]] = []
        for r in df.to_dict("records"):
            t = str(r.get("时间") or "")
            # 只留今天（★ 用户要的是「当天」分时 ★）
            if not t:
                continue
            close = _num(r.get("收盘"))
            vol = _num(r.get("成交量")) or 0.0
            amt = _num(r.get("成交额")) or 0.0
            out.append({
                "time": t,
                "open": _num(r.get("开盘")),
                "high": _num(r.get("最高")),
                "low": _num(r.get("最低")),
                "close": close,
                "volume": vol,
                "amount": amt,
                "avg": (amt / vol) if (vol and amt) else None,   # ★ 均价线用成交额/成交量 ★
            })
        return out

    return await asyncio.to_thread(_pull)


async def _fetch_tencent_min(code: str) -> List[Dict[str, Any]]:
    """★ 腾讯分时（★ 港股 + A 股都能用，作为东财限流时的降级）★★ ★ ★

    接口：https://web.ifzq.gtimg.cn/appstock/app/minute/query?code=sh600519
    返回 {"data":{"sh600519":{"data":{"data":["0930 10.00 100 1000 ..."]}}}}
    每行格式：时间 价格 成交量(手) 成交额(元)
    ★ 只有价格和量 ⇒ 均价线按「累计额/累计量」现算 ★
    """

    def _pull() -> List[Dict[str, Any]]:
        import httpx

        sym = code.strip().upper()
        if sym.endswith(".HK"):
            sym = "hk" + sym[:-3]
        else:
            # ★ BUG 修（2026-12-10）：★ 原来先 split(".")[0] 把 ".SH" 去掉后，
            #   就再也不会走下面的「加市场前缀」分支 ⇒ 拿到 "600519" 这种
            #   **腾讯不认**的裸代码 ⇒ 空数据。
            #   ⇒ 现在：先剥后缀，**再**按裸代码判断市场补前缀。 ★
            if "." in sym:
                sym = sym.split(".")[0]
            if not sym.startswith(("sh", "sz", "bj", "hk")):
                if sym.startswith(("6", "9", "5")):
                    sym = "sh" + sym
                elif sym.startswith(("4", "8")):
                    sym = "bj" + sym
                else:
                    sym = "sz" + sym

        url = "https://web.ifzq.gtimg.cn/appstock/app/minute/query"
        resp = httpx.get(url, params={"code": sym}, timeout=8.0)
        resp.raise_for_status()
        payload = resp.json()
        node = (payload.get("data") or {}).get(sym) or {}
        rows = ((node.get("data") or {}).get("data")) or []
        date = str((node.get("data") or {}).get("date") or "")
        out: List[Dict[str, Any]] = []
        prev_price = None
        prev_cum_vol = 0.0
        prev_cum_amt = 0.0
        for line in rows:
            parts = str(line).split()
            if len(parts) < 3:
                continue
            hhmm = parts[0]
            price = _num(parts[1])
            if price is None:
                continue
            # ★ ★ ★ 腾讯的成交量/成交额是**累计值**（不是当分钟值）★ ★ ★
            #   实测：'0930 1520.00 437 66424000.00' → '1351 ... 23115 3530453001'
            #   ⇒ 增量 = 本行累计 - 上一行累计
            #   ★ 之前当成「每分钟值」再累加一遍 ⇒ 均价线算出来是 3.46（错）★
            cum_vol_raw = _num(parts[2]) or 0.0
            cum_amt = _num(parts[3]) if len(parts) > 3 else None
            # ★ ★ ★ 单位差异（★ 实测 ★）：
            #   A 股：第 3 列是**手**（×100 = 股）
            #   港股：第 3 列**已经是股**（不再 ×100）
            #   ⇒ 用「累计成交额 / (累计量 × 价格)」反推哪种才对 ★
            #      A 股：66424000 / (437 × 1520)   = 100  ⇒ 是「手」⇒ ×100
            #      港股：250194482 / (722403 × 346) = 1    ⇒ 已是「股」⇒ 不动
            cum_vol = cum_vol_raw
            if cum_amt and price and cum_vol_raw:
                implied = cum_amt / (cum_vol_raw * price)
                if 50 <= implied <= 200:
                    cum_vol = cum_vol_raw * 100      # 手 → 股
            if cum_amt is None:
                cum_amt = prev_cum_amt + (cum_vol - prev_cum_vol) * price
            vol = max(cum_vol - prev_cum_vol, 0.0)
            amt = max(cum_amt - prev_cum_amt, 0.0)
            prev_cum_vol, prev_cum_amt = cum_vol, cum_amt
            out.append({
                "time": f"{date} {hhmm}" if date else hhmm,
                "open": prev_price if prev_price is not None else price,
                "high": price,
                "low": price,
                "close": price,
                "volume": vol,
                "amount": amt,
                # ★ 均价线 = 累计成交额 / 累计成交量（★ 这才是真正的均价）★
                "avg": (cum_amt / cum_vol) if cum_vol else None,
            })
            prev_price = price
        return out

    return await asyncio.to_thread(_pull)


def _today_prefix() -> str:
    return time.strftime("%Y-%m-%d")


def _filter_today(rows: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """★ 只保留今天的数据（★ 用户要「当天」分时）★

    · 有完整日期的（AKShare）→ 按前缀比
    · 只有 HH:MM 的（腾讯）→ 全部保留（本来就是当天）
    """
    if not rows:
        return []
    sample = rows[0].get("time") or ""
    if len(sample) > 8 and "-" in sample:
        prefix = _today_prefix()
        return [r for r in rows if str(r.get("time") or "").startswith(prefix)]
    return rows


async def get_intraday(
    stock_code: str, period: str = "1", limit: int = 500,
) -> Dict[str, Any]:
    """取一只票的**当天分时**数据。

    返回：
        {
            "ok": True,
            "code": "600519.SH",
            "period": "1",
            "source": "eastmoney" | "tencent",
            "points": [{"time","open","high","low","close","volume","amount","avg"}, ...],
            "prev_close": float | None,
            "count": int,
        }
    """
    code = (stock_code or "").strip().upper()
    if not code:
        return {"ok": False, "error": "缺少股票代码"}

    period = period if period in ("1", "5", "15", "30", "60") else "1"
    key = INTRADAY_KEY.format(code=code, period=period)

    hit = await cache_get(key)
    if hit:
        hit["cached"] = True
        return hit

    rows: List[Dict[str, Any]] = []
    source = ""
    err = ""

    # ① A 股优先走东财分钟线
    if not _is_hk(code):
        try:
            rows = await _fetch_akshare_min(code, period)
            source = "eastmoney"
        except Exception as e:      # noqa: BLE001
            err = f"{type(e).__name__}: {str(e)[:120]}"
            rows = []

    # ② 港股直接走腾讯；A 股东财失败也降级腾讯
    if not rows:
        try:
            rows = await _fetch_tencent_min(code)
            source = "tencent"
        except Exception as e:      # noqa: BLE001
            err = (err + " | " if err else "") + f"{type(e).__name__}: {str(e)[:120]}"
            rows = []

    rows = _filter_today(rows)
    if limit and len(rows) > limit:
        rows = rows[-limit:]

    if not rows:
        return {
            "ok": False,
            "code": code,
            "error": ("分时数据暂时拿不到" + (f"（{err}）" if err else "")),
            "points": [],
            "count": 0,
        }

    # 昨收：算当日涨跌幅要用
    prev_close = None
    try:
        from app.services.market_service import MarketService

        quote = await MarketService().get_quote(code)
        if quote:
            prev_close = _num(quote.get("prev_close") or quote.get("pre_close"))
            if prev_close is None:
                pc = _num(quote.get("close"))
                chg = _num(quote.get("change_pct"))
                if pc and chg is not None:
                    prev_close = round(pc / (1 + chg / 100.0), 4)
    except Exception:      # noqa: BLE001
        prev_close = None

    out = {
        "ok": True,
        "code": code,
        "period": period,
        "source": source,
        "prev_close": prev_close,
        "points": rows,
        "count": len(rows),
        "date": _today_prefix(),
    }
    await cache_set(key, out, INTRADAY_TTL)
    return out


class IntradayService:
    """分时行情服务（薄壳，便于将来注入依赖）"""

    async def get_intraday(
        self, stock_code: str, period: str = "1", limit: int = 500,
    ) -> Dict[str, Any]:
        return await get_intraday(stock_code, period=period, limit=limit)


intraday_service = IntradayService()
