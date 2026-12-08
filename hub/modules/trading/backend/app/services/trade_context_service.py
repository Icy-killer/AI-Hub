"""★ 近期交易关联（★ 解决「AI 建议每次刷新都独立 → 高频次无效买卖」）

用户诉求（2026-12-06）：
> 「虚拟交易台里面 AI 交易建议，★ 每次刷新都是独立的，应该和之前的交易有关联，
>   不然会持续高频次买卖的无效动作」

★★★ 问题根因（实测）
  1. `AITradeAdvisorService._fingerprint()` 只用
     ``action|stock_code|quantity|current_price`` → ★ **不含持仓/交易上下文**
     → ★ 同一只票的「买入」建议，刷新多少次指纹都一样 → ★ 重复建议
  2. `advise()` 每次都**重新生成整批建议** → ★ 不看「刚才是不是已经建议过并执行了」
  3. 前端 `refreshAiAdvisor()` 只是 `loadAiSuggestions(true)` → ★ 无关联

★★★ 本模块提供三样东西
  ① ``recent_actions``  → 近期已成交的动作（按标的）
  ② ``cooldown``       → **冷却窗口**内的同一动作不再重复建议
     （★ 例：15 分钟内已买过 X → 不再建议买 X）
  ③ ``context``        → 给每条建议挂上「与历史的关系」，★ 前端可展示
     （★ 例：「你 12:30 刚买入过，本轮改为持有观察」）
"""
from __future__ import annotations

import time
from typing import Any, Dict, List, Optional, Set, Tuple

from sqlalchemy import select

from app.core.database import async_session_factory
from app.models.trade_order import TradeOrder

#: ★ 冷却窗口（秒）
#:   - 买/加仓：默认 30 分钟内不再建议买同一只
#:   - 卖/减仓：默认 15 分钟内不再建议卖同一只（卖出后想再买是另一回事）
COOLDOWN_BUY = 30 * 60
COOLDOWN_SELL = 15 * 60
#: ★ 冷却窗口内，价格变动小于这个比例 → 视为「同一件事」，不重复建议
PRICE_EPS = 0.03

#: 已成交的订单状态
FILLED_STATUS = ("filled", "FILLED", "filled_all", "partially_filled",
                 "PARTIALLY_FILLED", "completed", "done")


def _dir_value(direction: Any) -> str:
    """把 direction（枚举/字符串）归一为 buy / sell。"""
    v = getattr(direction, "value", direction)
    s = str(v or "").lower()
    if "buy" in s or "买" in s or "b" == s:
        return "buy"
    if "sell" in s or "卖" in s or "s" == s:
        return "sell"
    return s


class TradeContextService:
    """★ 近期交易上下文（★ 供建议引擎做「关联」与「去重」）"""

    def __init__(self, cooldown_buy: int = COOLDOWN_BUY,
                 cooldown_sell: int = COOLDOWN_SELL,
                 price_eps: float = PRICE_EPS) -> None:
        self.cooldown_buy = int(cooldown_buy)
        self.cooldown_sell = int(cooldown_sell)
        self.price_eps = float(price_eps)

    async def recent_actions(
        self,
        user_id: int,
        account_type: str = "virtual",
        within_seconds: int = 24 * 3600,
    ) -> List[Dict[str, Any]]:
        """★ 取近期已成交的动作（★ 按时间倒序）。

        ★ 数据源：``trade_orders`` 表（★ 已成交的才算）
        ★ 取不到就返回空列表（★ **不阻断**主流程）
        """
        try:
            since = time.time() - within_seconds
            async with async_session_factory() as session:
                result = await session.execute(
                    select(TradeOrder).where(
                        TradeOrder.user_id == user_id,
                        TradeOrder.status.in_(FILLED_STATUS),
                    ).order_by(TradeOrder.id.desc()).limit(120)
                )
                orders = list(result.scalars().all())
        except Exception:
            return []

        out: List[Dict[str, Any]] = []
        for o in orders:
            # ★ 时间：优先用 created_at（★ 没有就退回 id 顺序）
            ts = getattr(o, "created_at", None)
            ts_val = None
            if ts is not None:
                try:
                    # ★★★ 2026-12-06 时区坑（★ 实测踩中）
                    #   模型里是 `default=datetime.utcnow` → ★ **数据库存的是 UTC**
                    #   读出来是 **naive datetime**（不带 tzinfo）
                    #   → ★ 直接 `.timestamp()` 会**当成本地时间**解释
                    #   → ★ 本机 UTC+8 → ★ 整整差 8 小时
                    #   → ★ 结果：刚成交的订单「age」= 28800 秒 → ★ 冷却窗口永远失效
                    #   ✓ 修法：naive → ★ **按 UTC 解释**，再转成时间戳
                    #     （aware → 直接用）
                    if getattr(ts, "tzinfo", None) is None:
                        import calendar
                        ts_val = calendar.timegm(ts.timetuple()) + ts.microsecond / 1e6
                    else:
                        ts_val = ts.timestamp()
                except Exception:
                    ts_val = None
            if ts_val is None:
                ts_val = float(o.id or 0)      # ★ 粗略兜底
            if ts_val < since:
                continue
            qty = int(o.filled_quantity or 0) or int(o.quantity or 0)
            if qty <= 0:
                continue
            extra = o.extra_info or {}
            acct = str(extra.get("account_type") or "")
            # ★ 只看本账户类型（★ 账户类型存在 extra_info）
            if acct and acct != account_type:
                continue
            out.append({
                "stock_code": o.stock_code,
                "action": _dir_value(o.direction),
                "quantity": qty,
                "price": float(o.filled_price or o.price or 0) or 0,
                "ts": ts_val,
                "order_id": o.id,
                "strategy": o.strategy_name or "",
                "source": (extra.get("signal_source") or extra.get("source") or ""),
            })
        return out

    def build_cooldown(
        self,
        actions: List[Dict[str, Any]],
        now: Optional[float] = None,
    ) -> Dict[Tuple[str, str], Dict[str, Any]]:
        """★ 由近期动作构造冷却表。

        返回 ``{(action, stock_code): {ts, price, quantity, order_id, ...}}``
        ★ 同一 (action, code) 只保留**最近一次**
        """
        now = now if now is not None else time.time()
        table: Dict[Tuple[str, str], Dict[str, Any]] = {}
        for a in actions:
            key = (str(a.get("action") or ""), str(a.get("stock_code") or ""))
            if not key[0] or not key[1]:
                continue
            old = table.get(key)
            if old is None or a.get("ts", 0) > old.get("ts", 0):
                table[key] = dict(a)
        return table

    def in_cooldown(
        self,
        action: str,
        stock_code: str,
        price: Optional[float],
        cooldown: Dict[Tuple[str, str], Dict[str, Any]],
        now: Optional[float] = None,
    ) -> Optional[Dict[str, Any]]:
        """★ 判断这个动作是否还在冷却窗口内。

        ★ 同动作 + 同标的 + **价格变动 < 3%** → ★ 算「同一件事」→ 冷却中
        """
        now = now if now is not None else time.time()
        hit = cooldown.get((str(action), str(stock_code)))
        if not hit:
            return None
        window = self.cooldown_buy if action in ("buy", "add") else self.cooldown_sell
        age = now - float(hit.get("ts") or 0)
        if age > window or age < -300:
            return None                      # ★ 窗口外 → 放行
        old_price = float(hit.get("price") or 0)
        new_price = float(price or 0)
        if old_price > 0 and new_price > 0:
            drift = abs(new_price - old_price) / old_price
            if drift > self.price_eps:
                return None                  # ★ 价格已明显变化 → 算新的一笔 → 放行
        return {
            **hit,
            "age_seconds": int(age),
            "cooldown_remaining": int(max(0, window - age)),
            "window_seconds": window,
        }

    def annotate(
        self,
        suggestion: Dict[str, Any],
        cooldown: Dict[Tuple[str, str], Dict[str, Any]],
        now: Optional[float] = None,
    ) -> Dict[str, Any]:
        """★ 给一条建议挂上「与历史的关系」。

        ★ 输出字段：
          ``context``         → {'relation': 'just_bought'|'cooldown'|'new'|'held', ...}
          ``context_text``    → 给前端直接显示的一句话
          ``action_adjust``   → 建议降级为 hold 时置 True
        """
        now = now if now is not None else time.time()
        action = str(suggestion.get("action") or "")
        code = str(suggestion.get("stock_code") or "")
        price = suggestion.get("current_price")

        hit = self.in_cooldown(action, code, price, cooldown, now)
        if hit:
            mins = max(1, int(hit["age_seconds"] // 60))
            remain = max(1, int(hit["cooldown_remaining"] // 60))
            suggestion["context"] = {
                "relation": "cooldown",
                "last_action": action,
                "last_minutes_ago": mins,
                "last_quantity": hit.get("quantity"),
                "last_price": hit.get("price"),
                "cooldown_remaining_minutes": remain,
            }
            suggestion["context_text"] = (
                f"{mins} 分钟前刚{'买入' if hit.get('action') in ('buy','add') else '卖出'}"
                f" {hit.get('quantity')} 股（¥{hit.get('price')}）"
                f" → 冷却中，还有 {remain} 分钟"
            )
            suggestion["action_adjust"] = True
            return suggestion

        # ★ 没有同动作记录 → 看反向动作（★ 刚买过 → 本轮不建议再卖）
        other = "sell" if action in ("buy", "add") else "buy"
        rev = cooldown.get((other, code))
        if rev:
            mins = max(1, int((now - float(rev.get("ts") or 0)) // 60))
            suggestion["context"] = {
                "relation": "recent_opposite",
                "last_action": other,
                "last_minutes_ago": mins,
                "last_quantity": rev.get("quantity"),
            }
            suggestion["context_text"] = (
                f"{mins} 分钟前刚{'买入' if other == 'buy' else '卖出'}"
                f" {rev.get('quantity')} 股 → 本轮建议已结合该操作调整"
            )
        else:
            suggestion["context"] = {"relation": "new"}
            suggestion["context_text"] = "无近期同向操作"
        return suggestion

    async def snapshot(
        self,
        user_id: int,
        account_type: str = "virtual",
        now: Optional[float] = None,
    ) -> Dict[str, Any]:
        """★ 一次拿全：近期动作 + 冷却表 + 统计（★ 给接口用）。"""
        actions = await self.recent_actions(user_id, account_type)
        cooldown = self.build_cooldown(actions, now)
        now = now if now is not None else time.time()
        by_action: Dict[str, int] = {}
        for a in actions:
            k = str(a.get("action") or "")
            by_action[k] = by_action.get(k, 0) + 1
        return {
            "actions": actions,
            "cooldown": {f"{k[0]}|{k[1]}": v for k, v in cooldown.items()},
            "counts": by_action,
            "total": len(actions),
            "window_seconds": 24 * 3600,
            "cooldown_buy_seconds": self.cooldown_buy,
            "cooldown_sell_seconds": self.cooldown_sell,
        }
