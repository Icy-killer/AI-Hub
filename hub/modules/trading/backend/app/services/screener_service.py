"""
⭐ 自选股技术评分服务（v3.6.0）

虎哥需求：
  1. 驾驶舱「技术面速览」上方加「自选股评分 TOP5」—— 找潜在优秀股
  2. 驾驶舱「当前持仓」改为「自选股评分排名」

★ 为什么要单独一个服务（而不是前端循环调 chart 接口）：
   · 102 只自选股逐个调接口 = 102 次网络往返，前端要等 30 秒+
   · 东财行情接口有并发限制 —— 打太狠会被限流（AKShare 已有前车之鉴）
   · 需要**缓存**：盘中数据变化慢，算一次存 30 分钟足够

设计：
  · 结果缓存（内存 + 落盘快照），TTL 30 分钟
  · 并发上限 6（不撞限流）
  · 单只失败不影响整体（跳过，继续）
  · 评分维度：技术面 7 维加权总分（复用 chart_analysis_service._tech_verdict）
"""
import asyncio
import json
import time
from pathlib import Path
from typing import Any, Dict, List, Optional

from app.core.database import async_session_factory

# 缓存
_CACHE: Dict[str, Any] = {"data": None, "ts": 0.0, "ttl": 1800}   # 30 分钟
_INFLIGHT: Optional[asyncio.Task] = None
_SNAPSHOT = "screener_snapshot.json"


class ScreenerService:
    """自选股技术评分榜"""

    CONCURRENCY = 6          # 并发上限（别把东财打爆）
    PER_STOCK_TIMEOUT = 12   # 单只超时

    # ---------- 快照落盘 ----------
    def _snapshot_path(self) -> Path:
        try:
            from app.core.paths import data_dir

            return Path(data_dir()) / _SNAPSHOT
        except Exception:
            return Path.home() / ".tigerstock" / _SNAPSHOT

    def _load_snapshot(self) -> Optional[Dict[str, Any]]:
        try:
            p = self._snapshot_path()
            if not p.exists():
                return None
            data = json.loads(p.read_text(encoding="utf-8"))
            if time.time() - float(data.get("ts") or 0) < _CACHE["ttl"]:
                return data
        except Exception:
            pass
        return None

    def _save_snapshot(self, data: Dict[str, Any]) -> None:
        try:
            p = self._snapshot_path()
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
        except Exception:
            pass

    # ---------- 主入口 ----------
    async def rank(
        self, limit: int = 0, force: bool = False,
    ) -> Dict[str, Any]:
        """
        返回自选股技术评分排名

        limit=0 → 全部
        force=True → 忽略缓存重算
        """
        # ① 缓存命中
        if not force:
            if _CACHE["data"] and time.time() - _CACHE["ts"] < _CACHE["ttl"]:
                return self._shape(_CACHE["data"], limit, cached=True)
            snap = self._load_snapshot()
            if snap:
                _CACHE["data"] = snap.get("items")
                _CACHE["ts"] = float(snap.get("ts") or 0)
                return self._shape(_CACHE["data"], limit, cached=True)

        # ② 计算
        items = await self._compute()
        _CACHE["data"] = items
        _CACHE["ts"] = time.time()
        self._save_snapshot({"ts": _CACHE["ts"], "items": items})
        return self._shape(items, limit, cached=False)

    def _shape(self, items: List[Dict[str, Any]], limit: int, cached: bool) -> Dict[str, Any]:
        out = items[:limit] if limit else items
        return {
            "items": out,
            "total": len(items),
            "shown": len(out),
            "cached": cached,
            "updated_at": time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(_CACHE["ts"])),
            "updated_ts": _CACHE["ts"],
        }

    # ---------- 计算 ----------
    async def _compute(self) -> List[Dict[str, Any]]:
        """并发计算所有自选股的技术面评分"""
        from app.models.watchlist import Watchlist
        from sqlalchemy import select

        async with async_session_factory() as session:
            result = await session.execute(select(Watchlist))
            rows = list(result.scalars().all())

        codes = []
        meta = {}
        for w in rows:
            code = w.stock_code
            if not code:
                continue
            codes.append(code)
            meta[code] = {
                "stock_name": getattr(w, "stock_name", "") or "",
                "industry": getattr(w, "industry", "") or "",
            }

        if not codes:
            return []

        from app.services.chart_analysis_service import chart_analysis_service

        sem = asyncio.Semaphore(self.CONCURRENCY)
        results: List[Dict[str, Any]] = []

        async def one(code: str):
            async with sem:
                try:
                    data = await asyncio.wait_for(
                        chart_analysis_service.analyze(code), timeout=self.PER_STOCK_TIMEOUT
                    )
                except Exception:
                    return None
                verdict = (data or {}).get("tech_verdict") or {}
                score = verdict.get("score")
                if score is None:
                    return None
                m = meta.get(code) or {}
                return {
                    "stock_code": code,
                    "stock_name": (data or {}).get("stock_name") or m.get("stock_name") or "",
                    "industry": m.get("industry") or "",
                    "score": score,
                    "grade": verdict.get("grade") or "",
                    "action": verdict.get("action") or "",
                    "position_pct": verdict.get("position_pct") or 0,
                    "stop_loss": verdict.get("stop_loss") or "",
                    "current_price": (data or {}).get("indicators", {}).get("close"),
                    "change_pct": ((data or {}).get("indicators") or {}).get("change_pct"),
                    "best": (verdict.get("best") or {}).get("label") or "",
                    "best_score": (verdict.get("best") or {}).get("score"),
                    "worst": (verdict.get("worst") or {}).get("label") or "",
                    "worst_score": (verdict.get("worst") or {}).get("score"),
                }

        tasks = [one(c) for c in codes]
        done = await asyncio.gather(*tasks, return_exceptions=True)
        for r in done:
            if isinstance(r, dict):
                results.append(r)

        # 按分数降序
        results.sort(key=lambda x: x.get("score") or 0, reverse=True)
        # 加排名
        for i, r in enumerate(results, 1):
            r["rank"] = i
        return results



    # ==================== 持仓建议（v3.6.2）===================
    async def position_advice(self, account_type: str = "real") -> List[Dict[str, Any]]:
        """
        给每只持仓算「技术分 + 目标价区间 + 止损 + 操作建议」

        ★ 虎哥需求：实仓页面不能只有持仓数字，
          要能看到每只股票的建议和目标价位，并且能排序观察。

        目标价怎么来的（不拍脑袋，全是技术位）：
            目标区间 = 支撑位 ~ 压力位（关键_levels，60 日区间识别）
            止损     = 现价 - 2×ATR（跌破就走）
            建议     = 技术面 7 维加权总分 → 等级 → 操作
        """
        from app.models.trade_position import TradePosition
        from sqlalchemy import select

        async with async_session_factory() as session:
            result = await session.execute(
                select(TradePosition).where(
                    TradePosition.quantity > 0,
                    TradePosition.account_type == account_type,
                )
            )
            positions = list(result.scalars().all())

        if not positions:
            return []

        from app.services.chart_analysis_service import chart_analysis_service

        sem = asyncio.Semaphore(self.CONCURRENCY)
        out: List[Dict[str, Any]] = []

        async def one(pos):
            async with sem:
                code = pos.stock_code
                try:
                    data = await asyncio.wait_for(
                        chart_analysis_service.analyze(code), timeout=self.PER_STOCK_TIMEOUT
                    )
                except Exception:
                    data = None
                verdict = (data or {}).get("tech_verdict") or {}
                kl = (data or {}).get("key_levels") or {}
                ind = (data or {}).get("indicators") or {}

                sup = (kl.get("support") or {}).get("price")
                res = (kl.get("resistance") or {}).get("price")
                atr = ind.get("atr")
                cur = pos.current_price or ind.get("close")

                # ★ 目标区间必须与现价同币种（港股折人民币）
                #   key_levels 里的支撑/压力来自行情原始价 → 港股是港币
                is_hk = pos.stock_code.endswith(".HK")
                fx_rate = (pos.extra_info or {}).get("fx_rate_current")
                if is_hk and not fx_rate:
                    try:
                        from app.services.fx_service import get_hkd_cny_rate

                        fx_rate = get_hkd_cny_rate()
                    except Exception:
                        fx_rate = None
                mult = float(fx_rate) if (is_hk and fx_rate) else 1.0

                # 目标区间：支撑 ~ 压力（压力必须 > 支撑，否则互换）
                tgt_lo = tgt_hi = None
                if sup and res:
                    lo, hi = float(sup) * mult, float(res) * mult
                    tgt_lo, tgt_hi = (lo, hi) if hi > lo else (hi, lo)
                elif sup:
                    tgt_lo = float(sup) * mult
                elif res:
                    tgt_hi = float(res) * mult

                # ★ v3.6.2 止损位必须与现价**同币种**
                #   chart 的 stop_loss 来自 chart_analysis_service，
                #   港股那边是**港币**（因为它用行情原始价算 ATR），
                #   而这里的现价是**人民币**（已折算）→ 直接用会出现
                #   「止损 72.91 > 现价 63.97」这种荒谬值。
                #   所以港股统一在这里用人民币现价重算：现价 - 2×ATR(人民币)。
                stop = None
                if cur and atr:
                    atr_cny = float(atr) * mult
                    stop = round(max(0.0, float(cur) - 2 * atr_cny), 2)

                # 到目标位的空间
                upside = None
                if cur and tgt_hi:
                    upside = round((float(tgt_hi) - float(cur)) / float(cur) * 100, 2)

                return {
                    "id": pos.id,
                    "stock_code": code,
                    "stock_name": (pos.extra_info or {}).get("stock_name") or code,
                    "quantity": pos.quantity,
                    "avg_cost": round(pos.avg_cost or 0, 4),
                    "current_price": round(cur, 4) if cur else None,
                    "market_value": round(pos.market_value or 0, 2),
                    "unrealized_pnl": round(pos.unrealized_pnl or 0, 2),
                    "unrealized_pnl_pct": round(pos.unrealized_pnl_pct or 0, 2)
                    if getattr(pos, "unrealized_pnl_pct", None) is not None else None,
                    "score": verdict.get("score"),
                    "grade": verdict.get("grade"),
                    "action": verdict.get("action"),
                    "position_pct": verdict.get("position_pct"),
                    "target_low": round(tgt_lo, 2) if tgt_lo else None,
                    "target_high": round(tgt_hi, 2) if tgt_hi else None,
                    "stop_loss": stop,
                    "upside_pct": upside,
                    "best": (verdict.get("best") or {}).get("label"),
                    "worst": (verdict.get("worst") or {}).get("label"),
                    "resistance": round(float(res) * mult, 2) if res else None,
                    "support": round(float(sup) * mult, 2) if sup else None,
                    "currency": "CNY",
                }

        results = await asyncio.gather(*[one(p) for p in positions], return_exceptions=True)
        for r in results:
            if isinstance(r, dict):
                out.append(r)
        # 默认按市值降序（大的持仓先看）
        out.sort(key=lambda x: (x.get("market_value") or 0), reverse=True)
        return out


screener_service = ScreenerService()
