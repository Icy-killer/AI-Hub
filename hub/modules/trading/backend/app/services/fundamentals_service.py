"""
🐯 基本面服务 · 财报三表驱动

数据源（全部免费、免 token）：
    1. 新浪三表   ak.stock_financial_report_sina  → 利润表 / 资产负债表 / 现金流量表
    2. 同花顺指标 ak.stock_financial_analysis_indicator → 86 项财务指标（含周转率/偿债/成长）

核心能力：
    · TTM 口径换算（季报累计 → 滚动12个月，消除季节性）
    · 估值测算：PE(TTM) / PB / PS / PEG / 股息率 / EV-EBITDA 近似
    · 杜邦 ROE 三因子拆解（净利率 × 总资产周转率 × 权益乘数）
    · 财务健康扫描：《财务诡计》十三项危险信号（可计算部分）
    · 护城河评估：晨星框架（毛利率水平 + 稳定性 + ROE 持续性 + 同业分位）

方法论来源：虎哥 EMBA 课件（欧阳良宜《公司金融》/ 史永翔《公司财务管理》）
              +《财务诡计》+ 晨星《股市真规则》护城河框架
"""

import asyncio
import math
from datetime import datetime, timedelta
from typing import Any, Dict, List, Optional, Tuple

from app.core.cache import cache_get, cache_set
from app.core.config import settings


# ==================== 行业代表股（用于护城河同业对标） ====================
# 覆盖 A 股主流行业，每行业取 3-6 只龙头/代表股
INDUSTRY_PEERS: Dict[str, List[str]] = {
    "白酒": ["600519.SH", "000858.SZ", "000568.SZ", "600809.SH", "000596.SZ"],
    "银行": ["601398.SH", "600036.SH", "601166.SH", "000001.SZ", "601288.SH"],
    "保险": ["601318.SH", "601601.SH", "601336.SH"],
    "券商": ["600030.SH", "000776.SZ", "601688.SH", "300059.SZ"],
    "医药生物": ["600276.SH", "300760.SH", "600196.SH", "000538.SZ", "002422.SZ"],
    "食品饮料": ["600887.SH", "000895.SZ", "600298.SH", "002304.SZ"],
    "家电": ["000333.SZ", "000651.SZ", "600690.SH", "000921.SZ"],
    "汽车": ["600104.SH", "000625.SZ", "601633.SH", "002594.SZ", "600741.SH"],
    "新能源车": ["300750.SZ", "002594.SZ", "601127.SH", "000625.SZ"],
    "半导体": ["688981.SH", "603501.SH", "002371.SZ", "688012.SH"],
    "电子": ["002475.SZ", "000725.SZ", "002241.SZ", "300308.SZ"],
    "计算机": ["002230.SZ", "600588.SH", "300454.SZ", "002415.SZ"],
    "通信": ["600050.SH", "000063.SZ", "600941.SH", "601728.SH"],
    "电力": ["600900.SH", "601985.SH", "003816.SZ", "600011.SH"],
    "石油石化": ["601857.SH", "600028.SH", "600346.SH"],
    "煤炭": ["601088.SH", "601225.SH", "600188.SH"],
    "钢铁": ["600019.SH", "000898.SZ", "600010.SH"],
    "有色金属": ["603799.SH", "601899.SH", "600111.SH", "000630.SZ"],
    "建筑装饰": ["601668.SH", "601390.SH", "601186.SH"],
    "房地产": ["000002.SZ", "600048.SH", "001979.SZ"],
    "交通运输": ["601006.SH", "600009.SH", "002352.SZ"],
    "国防军工": ["600893.SH", "000768.SZ", "600760.SH"],
    "传媒": ["002027.SZ", "300413.SZ", "600637.SH"],
    "机械设备": ["600031.SH", "000157.SZ", "603338.SH"],
    "基础化工": ["600309.SH", "600426.SH", "002648.SZ"],
    "农林牧渔": ["000876.SZ", "002714.SZ", "300498.SZ"],
    "公用事业": ["003816.SZ", "600011.SH", "000027.SZ"],
    "纺织服饰": ["002563.SZ", "600177.SH", "002269.SZ"],
    "商贸零售": ["601888.SH", "600690.SH", "000759.SZ"],
    "社会服务": ["600138.SH", "603288.SH", "600754.SH"],
    "轻工制造": ["002572.SZ", "603833.SH", "600315.SH"],
}

# 股票 → 行业 反查（延迟建立）
_PEER_INDEX: Optional[Dict[str, str]] = None


def _peer_index() -> Dict[str, str]:
    """建立 股票代码 → 行业 的反查表"""
    global _PEER_INDEX
    if _PEER_INDEX is None:
        idx: Dict[str, str] = {}
        for industry, codes in INDUSTRY_PEERS.items():
            for c in codes:
                idx[c] = industry
        _PEER_INDEX = idx
    return _PEER_INDEX


def _industry_of(stock_code: str) -> Optional[str]:
    return _peer_index().get(stock_code.upper())


# ==================== 财务健康信号定义（《财务诡计》可计算项） ====================
FINANCIAL_RISK_RULES = [
    {"key": "ar_growth", "name": "应收账款增速超营收", "cat": "收入质量", "level": "critical",
     "desc": "应收账款增速显著高于营收增速，警惕放宽信用政策虚增收入"},
    {"key": "inventory_growth", "name": "存货增速超营收", "cat": "资产质量", "level": "warning",
     "desc": "存货增速高于营收增速，可能存在滞销或跌价准备不足"},
    {"key": "cash_to_profit", "name": "经营现金流与净利润背离", "cat": "利润含金量", "level": "critical",
     "desc": "净现比过低，利润未转化为现金，存在纸面利润或收入确认激进嫌疑"},
    {"key": "sales_cash_ratio", "name": "销售回款比例偏低", "cat": "收入质量", "level": "warning",
     "desc": "销售商品收到现金/营业收入 偏低，收入确认或回款质量存疑"},
    {"key": "margin_drop", "name": "毛利率显著下滑", "cat": "定价权", "level": "warning",
     "desc": "毛利率同比下滑超 3pct，定价权或成本控制能力减弱"},
    {"key": "goodwill_ratio", "name": "商誉占净资产比重过高", "cat": "减值风险", "level": "warning",
     "desc": "商誉占归母净资产比重偏高，存在未来减值冲击业绩风险"},
    {"key": "debt_ratio", "name": "资产负债率偏高", "cat": "偿债能力", "level": "warning",
     "desc": "资产负债率超过 70%（非金融企业），财务杠杆偏高"},
    {"key": "liquidity", "name": "短期偿债能力不足", "cat": "偿债能力", "level": "critical",
     "desc": "流动比率/速动比率低于安全线，短期流动性承压"},
    {"key": "interest_cover", "name": "利息保障倍数不足", "cat": "偿债能力", "level": "critical",
     "desc": "利息支付倍数低于 3 倍，盈利对利息覆盖不足"},
    {"key": "ocf_negative", "name": "经营现金流为负", "cat": "利润含金量", "level": "critical",
     "desc": "经营活动现金流净额为负，公司靠融资维持运转"},
    {"key": "profit_rev_divergence", "name": "利润增速远超营收增速", "cat": "利润质量", "level": "warning",
     "desc": "净利润增速远高于营收增速，盈利增长可能来自非经常性损益"},
    {"key": "expense_ratio_up", "name": "期间费用率大幅上升", "cat": "经营效率", "level": "info",
     "desc": "期间费用率同比明显上升，经营杠杆反向，费用管控承压"},
    {"key": "roe_decline", "name": "ROE 连续下滑", "cat": "盈利能力", "level": "warning",
     "desc": "净资产收益率连续多个报告期下滑，资本回报能力弱化"},
]


def _safe_div(a: Any, b: Any, default: Optional[float] = None) -> Optional[float]:
    """安全除法：分母为 0/None/NaN 时返回 default"""
    try:
        if a is None or b is None:
            return default
        fa, fb = float(a), float(b)
        if fb == 0 or math.isnan(fb) or math.isnan(fa):
            return default
        return fa / fb
    except (TypeError, ValueError):
        return default


def _num(v: Any) -> Optional[float]:
    """转 float，过滤 NaN/None"""
    try:
        if v is None:
            return None
        f = float(v)
        if math.isnan(f) or math.isinf(f):
            return None
        return f
    except (TypeError, ValueError):
        return None


class FundamentalsService:
    """财报基本面服务"""

    CACHE_TTL = 43200  # 12 小时（财报数据按季度变化）

    def __init__(self):
        self._lock = asyncio.Lock()

    # ==================== 对外主入口 ====================
    async def get_fundamentals(
        self,
        stock_code: str,
        current_price: Optional[float] = None,
        with_peers: bool = True,
    ) -> Optional[Dict[str, Any]]:
        """
        获取完整基本面数据包

        Returns:
            {
              "stock_code", "report_period", "data_status",
              "income", "balance", "cashflow",   # TTM 化核心科目
              "growth", "profitability", "valuation", "dupont",
              "health": {"signals": [...], "score": ..},
              "moat": {"type": ..., "score": .., "evidence": [...]},
              "peers": [...],
              "charts": {...}
            }
        """
        std = self._std_code(stock_code)
        if not std:
            return None

        cache_key = f"fundamentals:{std}"
        cached = await cache_get(cache_key)
        if cached:
            cached["from_cache"] = True
            # 现价变化时重算估值；未传现价则沿用缓存中的价格
            price = current_price or (cached.get("valuation") or {}).get("price")
            if price:
                self._refresh_valuation(cached, price)
            return cached

        async with self._lock:
            cached = await cache_get(cache_key)
            if cached:
                price = current_price or (cached.get("valuation") or {}).get("price")
                if price:
                    self._refresh_valuation(cached, price)
                return cached

            # 未指定现价时自动取实时行情
            if current_price is None:
                current_price = await self._fetch_price(stock_code)

            raw = await self._fetch_statements(std)
            if not raw:
                return None

            data = self._build_fundamentals(std, raw, current_price)

            if with_peers:
                peers = await self._fetch_peers(std)
                if peers:
                    data["peers"] = peers
                    self._apply_peer_benchmark(data, peers)

            await cache_set(cache_key, data, self.CACHE_TTL)
            return data

    async def _fetch_price(self, stock_code: str) -> Optional[float]:
        """自动取实时价（用于估值计算）"""
        try:
            from app.services.market_service import MarketService
            q = await MarketService().get_quote(stock_code)
            return float(q.get("close")) if q and q.get("close") else None
        except Exception:
            return None

    # ==================== 数据抓取 ====================
    @staticmethod
    def _std_code(stock_code: str) -> Optional[str]:
        """600519.SH → sh600519（新浪格式）；港美股返回 None"""
        raw = (stock_code or "").strip().upper()
        if "." in raw:
            pure, suf = raw.rsplit(".", 1)
            if suf in ("SH", "SS"):
                return f"sh{pure}"
            if suf == "SZ":
                return f"sz{pure}"
            if suf == "BJ":
                return f"bj{pure}"
        if raw.isdigit() and len(raw) == 6:
            if raw.startswith(("60", "68", "90", "11", "13")):
                return f"sh{raw}"
            if raw.startswith(("00", "30", "20", "12", "15", "8")):
                return f"sz{raw}"
        return None

    async def _fetch_statements(self, sina_code: str) -> Optional[Dict[str, Any]]:
        """抓取三表 + 同花顺财务指标"""
        def _fetch():
            import akshare as ak

            out: Dict[str, Any] = {}
            try:
                out["income"] = ak.stock_financial_report_sina(
                    stock=sina_code, symbol="利润表")
            except Exception as e:
                print(f"[Fundamentals] 利润表失败: {e}")
            try:
                out["balance"] = ak.stock_financial_report_sina(
                    stock=sina_code, symbol="资产负债表")
            except Exception as e:
                print(f"[Fundamentals] 资产负债表失败: {e}")
            try:
                out["cashflow"] = ak.stock_financial_report_sina(
                    stock=sina_code, symbol="现金流量表")
            except Exception as e:
                print(f"[Fundamentals] 现金流量表失败: {e}")
            try:
                pure = sina_code[2:]
                out["indicators"] = ak.stock_financial_analysis_indicator(
                    symbol=pure, start_year="2023")
            except Exception as e:
                print(f"[Fundamentals] 财务指标失败: {e}")
            return out if out else None

        try:
            return await asyncio.to_thread(_fetch)
        except Exception as e:
            print(f"[Fundamentals] 抓取异常: {e}")
            return None

    # ==================== TTM 换算 ====================
    @staticmethod
    def _period_key(report_date: Any) -> str:
        return str(report_date)[:8]

    @staticmethod
    def _is_annual(period: str) -> bool:
        return period.endswith("1231")

    @staticmethod
    def _prev_year_same(period: str) -> str:
        """20260930 → 20250930"""
        return f"{int(period[:4]) - 1}{period[4:]}"

    @staticmethod
    def _last_year_end(period: str) -> str:
        """20260930 → 20251231"""
        return f"{int(period[:4]) - 1}1231"

    def _ttm_value(
        self,
        df,
        column: str,
        periods: List[str],
    ) -> Optional[float]:
        """
        按累计口径计算 TTM

        年报期：直接取值
        其他期：最新累计 - 上年同期累计 + 上年全年
        """
        if df is None or column not in df.columns or not periods:
            return None

        data = {}
        for _, row in df.iterrows():
            p = self._period_key(row.get("报告日"))
            if p:
                data[p] = _num(row.get(column))

        latest = periods[0]
        if self._is_annual(latest):
            return data.get(latest)

        cur = data.get(latest)
        prev_same = data.get(self._prev_year_same(latest))
        last_annual = data.get(self._last_year_end(latest))

        if cur is None:
            return None
        if prev_same is not None and last_annual is not None:
            return cur - prev_same + last_annual
        if last_annual is not None:
            # 无同期累计（新股或缺数据）→ 用上年全年做近似
            return last_annual
        return cur

    @staticmethod
    def _point_value(df, column: str, periods: List[str]) -> Optional[float]:
        """时点值（资产负债表）：取最新期"""
        if df is None or column not in df.columns or not periods:
            return None
        for _, row in df.iterrows():
            p = FundamentalsService._period_key(row.get("报告日"))
            if p == periods[0]:
                return _num(row.get(column))
        return None

    @staticmethod
    def _prior_point(df, column: str, periods: List[str], back: int = 1) -> Optional[float]:
        """取往前第 back 期的时点值（用于算平均值）"""
        if df is None or column not in df.columns or len(periods) <= back:
            return None
        target = periods[back]
        for _, row in df.iterrows():
            p = FundamentalsService._period_key(row.get("报告日"))
            if p == target:
                return _num(row.get(column))
        return None

    @staticmethod
    def _point_at(df, column: str, period: str) -> Optional[float]:
        """按指定报告期取时点值（用于同比计算）"""
        if df is None or column not in df.columns or not period:
            return None
        for _, row in df.iterrows():
            p = FundamentalsService._period_key(row.get("报告日"))
            if p == period:
                return _num(row.get(column))
        return None

    # ==================== 核心计算 ====================
    def _build_fundamentals(
        self,
        std_code: str,
        raw: Dict[str, Any],
        current_price: Optional[float],
    ) -> Dict[str, Any]:
        income = raw.get("income")
        balance = raw.get("balance")
        cashflow = raw.get("cashflow")
        indicators = raw.get("indicators")

        # 报告期序列（统一按报告期对齐）
        inc_periods = self._periods(income)
        bal_periods = self._periods(balance)
        cf_periods = self._periods(cashflow)
        ind_periods = self._periods(indicators, col="日期")

        all_periods = inc_periods or bal_periods or cf_periods
        report_period = all_periods[0] if all_periods else None

        # ---------- 利润表 TTM ----------
        revenue = self._ttm_multi(income, ["营业收入", "营业总收入"], inc_periods)
        revenue_total = self._ttm_multi(income, ["营业总收入"], inc_periods)
        cost = self._ttm_multi(income, ["营业成本", "营业总成本"], inc_periods)
        net_profit = self._ttm_multi(
            income, ["归属于母公司所有者的净利润", "归属母公司股东的净利润", "净利润"], inc_periods)
        np_total = self._ttm_multi(income, ["净利润"], inc_periods)
        op_profit = self._ttm_multi(income, ["营业利润"], inc_periods)
        sell_exp = self._ttm_multi(income, ["销售费用", "营业费用"], inc_periods)
        admin_exp = self._ttm_multi(income, ["管理费用"], inc_periods)
        rd_exp = self._ttm_multi(income, ["研发费用"], inc_periods)
        fin_exp = self._ttm_multi(income, ["财务费用", "利息费用"], inc_periods)
        tax = self._ttm_multi(income, ["所得税费用"], inc_periods)

        gross_profit = (revenue - cost) if (revenue is not None and cost is not None) else None
        gross_margin = _safe_div(gross_profit, revenue)

        # 同比（去年同期 TTM）
        prev_periods = [self._prev_year_same(p) for p in inc_periods]
        prev_revenue = self._ttm_multi(income, ["营业收入", "营业总收入"], prev_periods)
        prev_cost = self._ttm_multi(income, ["营业成本", "营业总成本"], prev_periods)
        prev_net = self._ttm_multi(
            income, ["归属于母公司所有者的净利润", "归属母公司股东的净利润", "净利润"], prev_periods)
        prev_gross_margin = _safe_div(
            (prev_revenue - prev_cost) if (prev_revenue is not None and prev_cost is not None) else None,
            prev_revenue,
        )

        revenue_yoy = None
        if revenue is not None and prev_revenue not in (None, 0):
            revenue_yoy = round((revenue - prev_revenue) / abs(prev_revenue) * 100, 2)
        profit_yoy = None
        if net_profit is not None and prev_net not in (None, 0):
            profit_yoy = round((net_profit - prev_net) / abs(prev_net) * 100, 2)

        # ---------- 资产负债表（时点） ----------
        total_assets = self._point_multi(balance, ["资产总计", "资产总计(合计)"], bal_periods)
        total_liab = self._point_multi(balance, ["负债合计", "负债总计"], bal_periods)
        equity = self._point_multi(
            balance,
            ["归属于母公司股东权益合计", "归属于母公司所有者权益合计", "归属母公司股东权益合计",
             "股东权益合计", "所有者权益合计"],
            bal_periods,
        )
        share_capital = self._point_multi(
            balance, ["实收资本(或股本)", "股本", "实收资本"], bal_periods)
        cash = self._point_multi(balance, ["货币资金", "现金及存放中央银行款项"], bal_periods)
        receivable = self._point_multi(
            balance, ["应收账款", "应收账款合计", "应收票据及应收账款"], bal_periods)
        inventory = self._point_multi(balance, ["存货", "存货净额"], bal_periods)
        goodwill = self._point_multi(balance, ["商誉"], bal_periods)
        current_assets = self._point_multi(balance, ["流动资产合计", "流动资产"], bal_periods)
        current_liab = self._point_multi(balance, ["流动负债合计", "流动负债"], bal_periods)
        short_debt = self._point_multi(balance, ["短期借款"], bal_periods)
        long_debt = self._point_multi(balance, ["长期借款"], bal_periods)

        equity_col = self._first_col(
            balance,
            ["归属于母公司股东权益合计", "归属于母公司所有者权益合计", "归属母公司股东权益合计",
             "股东权益合计", "所有者权益合计"],
        )
        assets_col = self._first_col(balance, ["资产总计", "资产总计(合计)"])
        receivable_col = self._first_col(balance, ["应收账款", "应收账款合计", "应收票据及应收账款"])
        inventory_col = self._first_col(balance, ["存货", "存货净额"])

        prev_assets = self._prior_point(balance, assets_col, bal_periods, 1) if assets_col else None
        prev_equity = self._prior_point(balance, equity_col, bal_periods, 1) if equity_col else None
        prev_receivable = self._prior_point(balance, receivable_col, bal_periods, 1) if receivable_col else None
        prev_inventory = self._prior_point(balance, inventory_col, bal_periods, 1) if inventory_col else None

        # 去年同期同期的时点值（用于同比口径，避免把季间波动当成增长）
        yoy_period = self._prev_year_same(bal_periods[0]) if bal_periods else None
        yoy_receivable = self._point_at(balance, receivable_col, yoy_period) if receivable_col else None
        yoy_inventory = self._point_at(balance, inventory_col, yoy_period) if inventory_col else None
        yoy_equity = self._point_at(balance, equity_col, yoy_period) if equity_col else None
        yoy_assets = self._point_at(balance, assets_col, yoy_period) if assets_col else None

        # ---------- 现金流量表 TTM ----------
        ocf = self._ttm_multi(cashflow, ["经营活动产生的现金流量净额"], cf_periods)
        sales_cash = self._ttm_multi(cashflow, ["销售商品、提供劳务收到的现金"], cf_periods)
        icf = self._ttm_multi(cashflow, ["投资活动产生的现金流量净额"], cf_periods)

        # ---------- 同花顺指标（补充偿债/周转） ----------
        ths = self._pick_indicators(indicators, ind_periods)

        # ---------- 派生指标 ----------
        net_margin = _safe_div(net_profit, revenue)
        expense_total = None
        for x in (sell_exp, admin_exp, rd_exp, fin_exp):
            if x is not None:
                expense_total = (expense_total or 0) + x
        expense_ratio = _safe_div(expense_total, revenue)

        avg_equity = None
        if equity is not None and prev_equity is not None:
            avg_equity = (equity + prev_equity) / 2
        elif equity is not None:
            avg_equity = equity

        avg_assets = None
        if total_assets is not None and prev_assets is not None:
            avg_assets = (total_assets + prev_assets) / 2
        elif total_assets is not None:
            avg_assets = total_assets

        roe = _safe_div(net_profit, avg_equity)
        roe_pct = round(roe * 100, 2) if roe is not None else ths.get("roe_ths")
        roa = _safe_div(net_profit, avg_assets)
        roa_pct = round(roa * 100, 2) if roa is not None else ths.get("roa")

        asset_turnover = _safe_div(revenue, avg_assets)
        equity_multiplier = _safe_div(avg_assets, avg_equity)
        if equity_multiplier is None and ths.get("equity_ratio"):
            # 兜底：由「股东权益比率(%)」反推权益乘数 = 100 / 权益占比
            ratio = ths.get("equity_ratio")
            if ratio and ratio > 0:
                equity_multiplier = 100.0 / ratio
        debt_ratio = _safe_div(total_liab, total_assets)
        debt_ratio_pct = round(debt_ratio * 100, 2) if debt_ratio is not None else None

        # 杜邦拆解校验
        dupont = {
            "roe": roe_pct,
            "net_margin": round(net_margin * 100, 2) if net_margin is not None else None,
            "asset_turnover": round(asset_turnover, 3) if asset_turnover is not None else None,
            "equity_multiplier": round(equity_multiplier, 3) if equity_multiplier is not None else None,
            "formula": "ROE = 销售净利率 × 总资产周转率 × 权益乘数",
        }
        if all(v is not None for k, v in dupont.items() if k != "formula"):
            dupont["check"] = round(
                dupont["net_margin"] / 100 * dupont["asset_turnover"] * dupont["equity_multiplier"] * 100, 2
            )

        # 周转天数
        ar_days = None
        if revenue and receivable is not None:
            base_ar = receivable
            if prev_receivable is not None:
                base_ar = (receivable + prev_receivable) / 2
            ar_days = round(_safe_div(base_ar, revenue, 0) * 365, 1) if revenue else None

        inv_days = None
        if cost and inventory is not None:
            base_inv = inventory
            if prev_inventory is not None:
                base_inv = (inventory + prev_inventory) / 2
            inv_days = round(_safe_div(base_inv, cost, 0) * 365, 1) if cost else None

        cash_to_profit = _safe_div(ocf, net_profit)
        sales_cash_ratio = _safe_div(sales_cash, revenue)

        # ---------- 估值 ----------
        shares = share_capital  # 实收资本（股本，面值1元 → 金额即股数）
        eps_ttm = _safe_div(net_profit, shares)
        bps = _safe_div(equity, shares)
        # 兜底：银行/保险等权益科目结构特殊时，用同花顺每股净资产
        if bps is None and ths.get("bps_per_share"):
            bps = ths["bps_per_share"]
        if eps_ttm is None and ths.get("eps_diluted"):
            eps_ttm = ths["eps_diluted"]
        valuation = self._compute_valuation(
            price=current_price,
            shares=shares,
            eps=eps_ttm,
            bps=bps,
            revenue=revenue,
            net_profit=net_profit,
            equity=equity,
            total_assets=total_assets,
            cash=cash,
            short_debt=short_debt,
            long_debt=long_debt,
            op_profit=op_profit,
            profit_yoy=profit_yoy,
            dividend_payout=ths.get("dividend_payout"),
        )

        # ---------- 增长/盈利/质量 分组 ----------
        growth = {
            "revenue_yoy": revenue_yoy,
            "profit_yoy": profit_yoy,
            "equity_yoy": ths.get("equity_growth"),
            "asset_yoy": ths.get("asset_growth"),
            "revenue_ttm": revenue,
            "net_profit_ttm": net_profit,
        }

        profitability = {
            "gross_margin": round(gross_margin * 100, 2) if gross_margin is not None else None,
            "gross_margin_prev": round(prev_gross_margin * 100, 2) if prev_gross_margin is not None else None,
            "net_margin": round(net_margin * 100, 2) if net_margin is not None else None,
            "operating_margin": round(_safe_div(op_profit, revenue) * 100, 2)
            if op_profit is not None and revenue else None,
            "roe": roe_pct,
            "roa": roa_pct if roa_pct is not None else ths.get("roa"),
            "expense_ratio": round(expense_ratio * 100, 2) if expense_ratio is not None else None,
            "expense_ratio_prev": ths.get("expense_ratio_prev"),
            "dividend_payout": ths.get("dividend_payout"),
            "interest_cover": ths.get("interest_cover"),
        }

        quality = {
            "debt_ratio": debt_ratio_pct,
            "current_ratio": ths.get("current_ratio"),
            "quick_ratio": ths.get("quick_ratio"),
            "cash_ratio": ths.get("cash_ratio"),
            "ar_days": ar_days,
            "inventory_days": inv_days,
            "ar_to_revenue": round(_safe_div(receivable, revenue) * 100, 3)
            if receivable is not None and revenue else None,
            "inventory_to_revenue": round(_safe_div(inventory, revenue) * 100, 2)
            if inventory is not None and revenue else None,
            "ar_days_ths": ths.get("ar_days"),
            "inventory_days_ths": ths.get("inventory_days"),
            "cash_to_profit": round(cash_to_profit, 2) if cash_to_profit is not None else None,
            "sales_cash_ratio": round(sales_cash_ratio, 2) if sales_cash_ratio is not None else None,
            "ocf_ttm": ocf,
            "icf_ttm": icf,
            "goodwill": goodwill,
            "goodwill_to_equity": round(_safe_div(goodwill, equity) * 100, 2)
            if goodwill is not None and equity else None,
            "cash_to_assets": round(_safe_div(cash, total_assets) * 100, 2)
            if cash is not None and total_assets else None,
            "short_debt": short_debt,
            "long_debt": long_debt,
            "roe_series": ths.get("roe_series"),
            "gross_margin_series": self._gross_margin_series(income, inc_periods),
        }

        # ---------- 行业特性提示（避免误读行业正常特征为风险） ----------
        quality_notes: List[str] = []
        industry = _industry_of(self._display_code(std_code))
        if inv_days and inv_days > 600:
            quality_notes.append(
                f"存货周转天数 {inv_days:.0f} 天属行业特性（{'白酒基酒储存3-5年' if industry == '白酒' else '长周期生产/储备模式'}），非经营异常信号"
            )
        if ar_days is not None and ar_days < 5:
            quality_notes.append(f"应收账款周转仅 {ar_days:.1f} 天，典型的现款现货/预收型商业模式，现金回笼极快")
        if quality_notes:
            quality["notes"] = quality_notes

        # ---------- 财务健康信号扫描 ----------
        health = self._scan_financial_risks(
            growth=growth, profitability=profitability, quality=quality,
            balance_raw={"goodwill": goodwill, "equity": equity, "receivable": receivable,
                         "inventory": inventory, "prev_receivable": yoy_receivable,
                         "prev_inventory": yoy_inventory, "cash": cash,
                         "total_assets": total_assets, "current_assets": current_assets,
                         "current_liab": current_liab, "total_liab": total_liab,
                         "short_debt": short_debt, "long_debt": long_debt,
                         "equity_yoy": yoy_equity, "assets_yoy": yoy_assets},
        )

        # ---------- 护城河 ----------
        moat = self._assess_moat(profitability, quality, valuation, report_period)

        # ---------- 图表数据 ----------
        charts = self._build_fundamental_charts(ths, growth, profitability, quality, valuation)

        return {
            "stock_code": std_code,
            "report_period": report_period,
            "report_period_label": self._period_label(report_period),
            "data_status": "有数据" if revenue else "数据不足",
            "from_cache": False,
            "income": {
                "revenue_ttm": revenue,
                "revenue_total_ttm": revenue_total,
                "cost_ttm": cost,
                "gross_profit_ttm": gross_profit,
                "net_profit_ttm": net_profit,
                "net_profit_total_ttm": np_total,
                "op_profit_ttm": op_profit,
                "sell_expense": sell_exp,
                "admin_expense": admin_exp,
                "rd_expense": rd_exp,
                "fin_expense": fin_exp,
                "tax_ttm": tax,
            },
            "balance": {
                "total_assets": total_assets,
                "total_liab": total_liab,
                "equity": equity,
                "share_capital": share_capital,
                "cash": cash,
                "receivable": receivable,
                "inventory": inventory,
                "goodwill": goodwill,
                "current_assets": current_assets,
                "current_liab": current_liab,
                "short_debt": short_debt,
                "long_debt": long_debt,
            },
            "cashflow": {
                "ocf_ttm": ocf,
                "sales_cash_ttm": sales_cash,
                "icf_ttm": icf,
            },
            "growth": growth,
            "profitability": profitability,
            "quality": quality,
            "valuation": valuation,
            "dupont": dupont,
            "health": health,
            "moat": moat,
            "charts": charts,
        }

    def _gross_margin_series(
        self, income, periods: List[str], limit: int = 12
    ) -> Dict[str, Any]:
        """
        单季毛利率 / 净利率 序列（从利润表自算，周期严格对齐）

        同花顺的「销售毛利率(%)」字段在最新报告期常为 NaN，因此自算更可靠。
        季报为累计口径，单季 = 本期累计 - 上期累计；Q4单季 = 本年累计 - 上年Q3累计。
        返回 {"periods": [...], "gross": [...], "net": [...]}
        """
        empty = {"periods": [], "gross": [], "net": []}
        if income is None or not periods:
            return empty

        out_periods: List[str] = []
        gross_list: List[float] = []
        net_list: List[float] = []

        for p in periods[:10]:
            rev_c = self._point_at(income, "营业收入", p) or self._point_at(income, "营业总收入", p)
            cost_c = self._point_at(income, "营业成本", p)
            np_c = self._point_at(income, "归属于母公司所有者的净利润", p) or \
                self._point_at(income, "净利润", p)
            if rev_c is None or cost_c is None:
                continue

            prev_p = self._prev_quarter(p)
            prev_rev = self._point_at(income, "营业收入", prev_p) if prev_p else None
            prev_cost = self._point_at(income, "营业成本", prev_p) if prev_p else None
            prev_np = self._point_at(income, "归属于母公司所有者的净利润", prev_p) if prev_p else None

            if prev_rev is not None and prev_cost is not None:
                rev_q = rev_c - prev_rev
                cost_q = cost_c - prev_cost
            else:
                rev_q, cost_q = rev_c, cost_c

            if not rev_q or rev_q <= 0:
                continue

            out_periods.append(p[:6])
            gross_list.append(round((rev_q - cost_q) / rev_q * 100, 2))

            if np_c is not None:
                if prev_np is not None and prev_rev is not None:
                    np_q = np_c - prev_np
                    rev_base = rev_q
                else:
                    np_q, rev_base = np_c, rev_q
                net_list.append(round(np_q / rev_base * 100, 2) if rev_base else None)
            else:
                net_list.append(None)

        return {"periods": out_periods[:limit], "gross": gross_list[:limit], "net": net_list[:limit]}

    @staticmethod
    def _prev_quarter(period: str) -> Optional[str]:
        """上一报告期：20260930→20260630→20260331→20251231→20250930"""
        seq = {
            "1231": None,  # 年报的上一期是上年Q3（跨年）
            "0930": f"{period[:4]}0630",
            "0630": f"{period[:4]}0331",
            "0331": f"{int(period[:4]) - 1}1231",
        }
        if period.endswith("1231"):
            return f"{int(period[:4]) - 1}0930"
        return seq.get(period[4:])

    @staticmethod
    def _first_col(df, candidates: List[str]) -> Optional[str]:
        """
        在候选列名中返回第一个存在的列

        不同行业（银行/保险/地产）的三表字段名差异较大，需要多候选容错。
        """
        if df is None:
            return None
        for c in candidates:
            if c in df.columns:
                return c
        return None

    def _point_multi(self, df, candidates: List[str], periods: List[str]) -> Optional[float]:
        """按候选列名取时点值"""
        col = self._first_col(df, candidates)
        if not col:
            return None
        return self._point_value(df, col, periods)

    def _ttm_multi(self, df, candidates: List[str], periods: List[str]) -> Optional[float]:
        """按候选列名取 TTM 值"""
        col = self._first_col(df, candidates)
        if not col:
            return None
        return self._ttm_value(df, col, periods)

    # ==================== 同花顺指标提取 ====================
    @staticmethod
    def _fmt_date(v: Any) -> str:
        """
        统一日期格式化为 YYYYMMDD

        同花顺接口返回的是 datetime.date 对象，新浪返回的是 '20260930' 字符串，
        两种都要支持。
        """
        if v is None:
            return ""
        if hasattr(v, "strftime"):
            return v.strftime("%Y%m%d")
        s = str(v)
        if len(s) >= 10 and s[4] == "-" and s[7] == "-":
            return s[:4] + s[5:7] + s[8:10]
        return s[:8]

    @staticmethod
    def _periods(df, col: str = "报告日") -> List[str]:
        """提取报告期序列（降序）"""
        if df is None or col not in df.columns:
            return []
        out = []
        for _, row in df.iterrows():
            p = FundamentalsService._fmt_date(row.get(col))
            if p and len(p) == 8 and p.isdigit():
                out.append(p)
        # 去重 + 降序
        seen = set()
        uniq = []
        for p in out:
            if p not in seen:
                seen.add(p)
                uniq.append(p)
        return sorted(uniq, reverse=True)

    def _pick_indicators(self, df, periods: List[str]) -> Dict[str, Any]:
        """从同花顺指标表提取关键指标 + 历史序列"""
        res: Dict[str, Any] = {}
        if df is None or not periods:
            return res

        col_map = {
            "current_ratio": "流动比率",
            "quick_ratio": "速动比率",
            "cash_ratio": "现金比率(%)",
            "interest_cover": "利息支付倍数",
            "ar_days": "应收账款周转天数(天)",
            "inventory_days": "存货周转天数(天)",
            "roa": "总资产报酬率(%)",
            "dividend_payout": "股息发放率(%)",
            "equity_growth": "净资产增长率(%)",
            "asset_growth": "总资产增长率(%)",
            # 每股口径（银行/保险等资产负债表结构特殊时的兜底）
            "eps_diluted": "摊薄每股收益(元)",
            "bps_per_share": "每股净资产_调整前(元)",
            "ocf_per_share": "每股经营性现金流(元)",
            "roe_ths": "净资产收益率(%)",
            "operating_margin_ths": "营业利润率(%)",
            "equity_ratio": "股东权益比率(%)",
        }

        # 最新期值
        latest = periods[0]
        latest_row = None
        for _, row in df.iterrows():
            if self._fmt_date(row.get("日期")) != latest:
                continue
            latest_row = row
            for key, col in col_map.items():
                if col in df.columns:
                    res[key] = _num(row.get(col))
            # 期间费用率（三项费用比重 + 研发）
            if "三项费用比重" in df.columns:
                res["expense_ratio_prev"] = _num(row.get("三项费用比重"))
            break

        # 历史序列（ROE / 毛利率）
        roe_col = "净资产收益率(%)"
        gm_col = "销售毛利率(%)"
        roe_series: List[Dict[str, Any]] = []
        gm_series: List[Dict[str, Any]] = []
        for _, row in df.iterrows():
            d = self._fmt_date(row.get("日期"))
            if not d:
                continue
            rv = _num(row.get(roe_col)) if roe_col in df.columns else None
            gv = _num(row.get(gm_col)) if gm_col in df.columns else None
            if rv is not None:
                roe_series.append({"period": d, "value": rv})
            if gv is not None:
                gm_series.append({"period": d, "value": gv})
        roe_series.sort(key=lambda x: x["period"], reverse=True)
        gm_series.sort(key=lambda x: x["period"], reverse=True)
        res["roe_series"] = roe_series[:12]
        # 毛利率序列优先用同花顺，为空则由调用方用三表自算覆盖
        res["gross_margin_series"] = gm_series[:12]
        if latest_row is not None:
            res["operating_margin"] = _num(latest_row.get("营业利润率(%)"))
            res["operating_margin_series"] = [
                {"period": self._fmt_date(r.get("日期")), "value": _num(r.get("营业利润率(%)"))}
                for _, r in df.iterrows()
                if self._fmt_date(r.get("日期")) and _num(r.get("营业利润率(%)")) is not None
            ][:12]
        return res

    # ==================== 估值测算 ====================
    def _compute_valuation(
        self,
        price: Optional[float],
        shares: Optional[float],
        eps: Optional[float],
        bps: Optional[float],
        revenue: Optional[float],
        net_profit: Optional[float],
        equity: Optional[float],
        total_assets: Optional[float],
        cash: Optional[float],
        short_debt: Optional[float],
        long_debt: Optional[float],
        op_profit: Optional[float],
        profit_yoy: Optional[float],
        dividend_payout: Optional[float],
    ) -> Dict[str, Any]:
        """
        估值测算（欧阳良宜《公司金融》适用边界原则）

        PE(TTM)  适用于盈利稳定、无重大周期波动的成熟企业
        PB       适用于重资产、账面价值有意义的行业（银行/地产/钢铁）
        PS       适用于尚未盈利但有收入的高成长企业
        PEG      PE / 净利润增速，衡量成长与估值的匹配度
        EV/EBITDA 剔除资本结构差异，适合跨杠杆比较
        """
        v: Dict[str, Any] = {"price": price}

        market_cap = None
        if price and shares:
            market_cap = price * shares
            v["market_cap"] = round(market_cap, 2)
            v["market_cap_yi"] = round(market_cap / 1e8, 2)

        if price and eps and eps > 0:
            v["pe_ttm"] = round(price / eps, 2)
            v["eps_ttm"] = round(eps, 4)
        if price and bps and bps > 0:
            v["pb"] = round(price / bps, 2)
            v["bps"] = round(bps, 4)
        if price and market_cap and revenue and revenue > 0:
            v["ps"] = round(market_cap / revenue, 2)

        # EV = 市值 + 有息负债 - 现金；EBITDA ≈ 营业利润 + 折旧（此处用营业利润近似）
        if market_cap is not None and op_profit is not None:
            interest_debt = (short_debt or 0) + (long_debt or 0)
            ev = market_cap + interest_debt - (cash or 0)
            v["ev"] = round(ev, 2)
            if op_profit > 0:
                v["ev_ebitda_approx"] = round(ev / op_profit, 2)
                v["ev_ebitda_note"] = "EBITDA 以营业利润近似（未计折旧摊销），跨杠杆对比用"

        # 股息率（用分红率 × EPS）
        if price and eps and dividend_payout:
            dps = eps * dividend_payout / 100
            v["dps"] = round(dps, 4)
            v["dividend_yield"] = round(dps / price * 100, 2)

        v["profit_yoy"] = profit_yoy
        v["dividend_payout"] = dividend_payout
        if profit_yoy and profit_yoy > 0 and v.get("pe_ttm"):
            v["peg"] = round(v["pe_ttm"] / profit_yoy, 3)

        # 估值适用性说明（对应"估值方法适用边界"框架）
        applicable = []
        if v.get("pe_ttm"):
            applicable.append("PE(TTM)")
        if v.get("pb"):
            applicable.append("PB")
        if v.get("ps"):
            applicable.append("PS")
        if v.get("peg"):
            applicable.append("PEG")
        if v.get("ev_ebitda_approx"):
            applicable.append("EV/EBITDA")
        v["applicable_methods"] = applicable

        # 简易估值分位判断（缺历史分位时给绝对水平判断）
        pe = v.get("pe_ttm")
        if pe:
            if pe < 0:
                v["pe_level"] = "亏损，PE 不适用"
            elif pe < 15:
                v["pe_level"] = "低估"
            elif pe < 30:
                v["pe_level"] = "合理偏低"
            elif pe < 50:
                v["pe_level"] = "合理"
            else:
                v["pe_level"] = "偏高"
        return v

    # ==================== 财务健康信号 ====================
    def _scan_financial_risks(
        self,
        growth: Dict[str, Any],
        profitability: Dict[str, Any],
        quality: Dict[str, Any],
        balance_raw: Dict[str, Any],
    ) -> Dict[str, Any]:
        signals: List[Dict[str, Any]] = []

        def add(rule_key: str, basis: str):
            rule = next((r for r in FINANCIAL_RISK_RULES if r["key"] == rule_key), None)
            if not rule:
                return
            signals.append({
                "signal": rule["name"],
                "category": rule["cat"],
                "level": rule["level"],
                "basis": basis,
                "desc": rule["desc"],
                "source": "财报三表",
            })

        rev_yoy = growth.get("revenue_yoy")
        profit_yoy = growth.get("profit_yoy")
        revenue = growth.get("revenue_ttm")

        # 1. 应收账款增速超营收（同比口径：去年同期 vs 最新报告期）
        #    附加门槛：应收账款占营收 < 0.5% 时，即使增速高对整体影响也微乎其微
        receivable = balance_raw.get("receivable")
        prev_receivable = balance_raw.get("prev_receivable")  # 去年同期
        ar_to_revenue = None
        if receivable is not None and revenue:
            ar_to_revenue = round(receivable / revenue * 100, 3)
        if (receivable and prev_receivable and prev_receivable > 0
                and rev_yoy is not None and (ar_to_revenue or 0) >= 0.5):
            ar_growth = (receivable - prev_receivable) / abs(prev_receivable) * 100
            if ar_growth > rev_yoy + 15 and ar_growth > 25:
                add("ar_growth",
                    f"应收账款同比 +{ar_growth:.1f}%（占营收 {ar_to_revenue:.2f}%），营收同比 {rev_yoy:+.1f}%，剪刀差 {ar_growth - rev_yoy:.1f}pct")

        # 2. 存货增速超营收（同比口径，同样加绝对值门槛）
        inventory = balance_raw.get("inventory")
        prev_inventory = balance_raw.get("prev_inventory")  # 去年同期
        inv_to_revenue = None
        if inventory is not None and revenue:
            inv_to_revenue = round(inventory / revenue * 100, 2)
        if (inventory and prev_inventory and prev_inventory > 0
                and rev_yoy is not None and (inv_to_revenue or 0) >= 3):
            inv_growth = (inventory - prev_inventory) / abs(prev_inventory) * 100
            if inv_growth > rev_yoy + 15 and inv_growth > 25:
                add("inventory_growth",
                    f"存货同比 +{inv_growth:.1f}%（占营收 {inv_to_revenue:.1f}%），营收同比 {rev_yoy:+.1f}%")

        # 3. 净现比
        c2p = quality.get("cash_to_profit")
        if c2p is not None and c2p < 0.8:
            add("cash_to_profit", f"净现比 {c2p:.2f}（经营现金流/净利润），低于 0.8 健康线")

        # 4. 收现比
        scr = quality.get("sales_cash_ratio")
        if scr is not None and scr < 0.9:
            add("sales_cash_ratio", f"销售回款比 {scr:.2f}（销售收现/营业收入），低于 0.9")

        # 5. 毛利率下滑
        gm = profitability.get("gross_margin")
        gm_prev = profitability.get("gross_margin_prev")
        if gm is not None and gm_prev is not None and (gm - gm_prev) < -3:
            add("margin_drop", f"毛利率 {gm:.2f}%，同比 {gm - gm_prev:+.2f}pct")

        # 6. 商誉
        gw_ratio = quality.get("goodwill_to_equity")
        if gw_ratio is not None and gw_ratio > 20:
            add("goodwill_ratio", f"商誉占归母净资产 {gw_ratio:.1f}%，超过 20% 警戒线")

        # 7. 资产负债率
        dr = quality.get("debt_ratio")
        if dr is not None and dr > 70:
            add("debt_ratio", f"资产负债率 {dr:.1f}%，超过 70%")

        # 8. 短期偿债
        cr = quality.get("current_ratio")
        qr = quality.get("quick_ratio")
        if cr is not None and qr is not None and (cr < 1 or qr < 0.5):
            add("liquidity", f"流动比率 {cr:.2f}、速动比率 {qr:.2f}")

        # 9. 利息保障倍数（仅当公司有实质有息负债时才判断；负值/异常值视为口径问题）
        ic = profitability.get("interest_cover")
        interest_debt = (balance_raw.get("short_debt") or 0) + (balance_raw.get("long_debt") or 0)
        if ic is not None and interest_debt > 0 and 0 < ic < 3:
            add("interest_cover", f"利息支付倍数 {ic:.2f}，低于 3 倍（有息负债 {interest_debt/1e8:.1f} 亿）")

        # 10. 经营现金流为负
        ocf = quality.get("ocf_ttm")
        if ocf is not None and ocf < 0:
            add("ocf_negative", f"TTM 经营现金流 {ocf/1e8:.2f} 亿元，为负")

        # 11. 利润增速远超营收
        if profit_yoy is not None and rev_yoy is not None:
            if profit_yoy - rev_yoy > 40 and profit_yoy > 50:
                add("profit_rev_divergence", f"净利同比 {profit_yoy:+.1f}% vs 营收 {rev_yoy:+.1f}%，背离 {profit_yoy - rev_yoy:.0f}pct")

        # 12. 期间费用率上升
        er = profitability.get("expense_ratio")
        er_prev = profitability.get("expense_ratio_prev")
        if er is not None and er_prev is not None and (er - er_prev) > 5:
            add("expense_ratio_up", f"期间费用率 {er:.2f}%，同比 {er - er_prev:+.2f}pct")

        # 13. ROE 连续下滑
        series = quality.get("roe_series") or []
        if len(series) >= 3:
            v3 = [s["value"] for s in series[:3]]
            if v3[0] < v3[1] < v3[2]:
                add("roe_decline", f"ROE 连续三期下滑：{v3[0]:.2f}% → {v3[1]:.2f}% → {v3[2]:.2f}%")

        # 评分：100 起点，每条按严重程度扣分
        penalty = {"critical": 18, "warning": 10, "info": 4}
        score = max(0, 100 - sum(penalty.get(s["level"], 5) for s in signals))
        level = "good" if score >= 80 else ("medium" if score >= 60 else "poor")

        return {
            "signals": signals,
            "score": score,
            "level": level,
            "signal_count": len(signals),
            "critical_count": sum(1 for s in signals if s["level"] == "critical"),
        }

    # ==================== 护城河评估 ====================
    def _assess_moat(
        self,
        profitability: Dict[str, Any],
        quality: Dict[str, Any],
        valuation: Dict[str, Any],
        report_period: Optional[str],
    ) -> Dict[str, Any]:
        """
        晨星《股市真规则》护城河框架（可计算维度）：
            1. 毛利率水平（定价权）
            2. 毛利率稳定性（持续性）
            3. ROE 水平与持续性（资本回报）
            4. 净利率稳定性
        """
        evidence: List[str] = []
        score = 40.0  # 基准分（中性）

        gm = profitability.get("gross_margin")
        roe = profitability.get("roe")
        gms = quality.get("gross_margin_series") or {}
        gm_series = gms.get("gross") or []
        roe_series = [s["value"] for s in (quality.get("roe_series") or [])]

        # 数据充分性检查：毛利率与 ROE 都缺 → 无法评估
        if gm is None and roe is None:
            return {
                "score": None, "level": "数据不足", "type": "无法判定",
                "evidence": ["缺少毛利率与 ROE 数据，无法评估护城河"],
                "gross_margin": gm, "roe": roe, "period": report_period,
            }

        # 1) 毛利率水平
        if gm is not None:
            if gm >= 50:
                score += 18
                evidence.append(f"毛利率 {gm:.1f}% 处于高位，具备强定价权（无形资产/品牌型护城河特征）")
            elif gm >= 30:
                score += 10
                evidence.append(f"毛利率 {gm:.1f}% 中等偏上，具备一定定价权")
            elif gm >= 15:
                score += 2
                evidence.append(f"毛利率 {gm:.1f}% 偏低，定价权有限")
            else:
                score -= 12
                evidence.append(f"毛利率 {gm:.1f}% 很低，制造业同质化竞争特征明显")

        # 2) 毛利率稳定性（用标准差，样本≥3）
        if len(gm_series) >= 3:
            mean_gm = sum(gm_series[:8]) / min(len(gm_series), 8)
            var = sum((x - mean_gm) ** 2 for x in gm_series[:8]) / min(len(gm_series), 8)
            std = var ** 0.5
            if std <= 2:
                score += 12
                evidence.append(f"近 {min(len(gm_series), 8)} 期毛利率标准差仅 {std:.2f}pct，定价能力稳定")
            elif std <= 5:
                score += 6
                evidence.append(f"近 {min(len(gm_series), 8)} 期毛利率标准差 {std:.2f}pct，尚算稳定")
            else:
                score -= 8
                evidence.append(f"近 {min(len(gm_series), 8)} 期毛利率标准差 {std:.2f}pct，波动大，护城河存疑")

        # 3) ROE 水平与持续性
        if roe is not None:
            if roe >= 20:
                score += 15
                evidence.append(f"ROE {roe:.1f}%，资本回报优秀")
            elif roe >= 12:
                score += 8
                evidence.append(f"ROE {roe:.1f}%，资本回报良好")
            elif roe >= 6:
                score += 2
                evidence.append(f"ROE {roe:.1f}%，资本回报一般")
            else:
                score -= 10
                evidence.append(f"ROE {roe:.1f}%，资本回报偏弱")
        if len(roe_series) >= 3:
            r3 = roe_series[:3]
            if r3[0] >= r3[1] >= r3[2] and r3[0] > 0:
                score += 5
                evidence.append("ROE 近三期未下滑，盈利质量稳定")
            elif r3[0] < r3[1] < r3[2]:
                score -= 6
                evidence.append("ROE 近三期持续下滑，竞争优势在减弱")

        # 4) 资产负债结构（护城河的"财务厚度"）
        dr = quality.get("debt_ratio")
        if dr is not None:
            if dr < 30:
                score += 5
                evidence.append(f"资产负债率 {dr:.1f}%，财务结构稳健，抗周期能力强")
            elif dr > 65:
                score -= 8
                evidence.append(f"资产负债率 {dr:.1f}%，杠杆偏高，护城河抗风险能力弱")

        # 5) 现金创造能力（护城河的"变现力"）
        c2p = quality.get("cash_to_profit")
        if c2p is not None:
            if c2p >= 1.0:
                score += 8
                evidence.append(f"净现比 {c2p:.2f}，利润全部转化为现金，商业模式真实")
            elif c2p < 0.7:
                score -= 8
                evidence.append(f"净现比 {c2p:.2f}，利润现金转化不足")

        score = max(0, min(100, round(score)))

        # 护城河类型判定
        moat_type = "无明显护城河"
        if gm is not None and gm >= 40 and roe is not None and roe >= 15:
            moat_type = "无形资产型（品牌/专利/牌照）"
        elif gm is not None and gm >= 20 and c2p is not None and c2p >= 1.0:
            moat_type = "成本优势型"
        elif quality.get("ar_days") is not None and quality.get("ar_days", 0) > 120:
            moat_type = "转换成本型（客户黏性强）"
        elif gm is not None and gm >= 30 and score >= 60:
            moat_type = "网络效应/规模型"
        elif roe is not None and roe >= 15:
            moat_type = "规模/效率型"

        if score >= 75:
            level = "宽护城河"
        elif score >= 60:
            level = "窄护城河"
        elif score >= 45:
            level = "无护城河"
        else:
            level = "护城河受损"

        return {
            "score": score,
            "level": level,
            "type": moat_type,
            "evidence": evidence,
            "gross_margin": gm,
            "roe": roe,
            "period": report_period,
        }

    @staticmethod
    def _display_code(sina_code: str) -> str:
        """sh600519 → 600519.SH"""
        if not sina_code or len(sina_code) < 8:
            return sina_code
        prefix, pure = sina_code[:2], sina_code[2:]
        suffix = {"sh": "SH", "sz": "SZ", "bj": "BJ"}.get(prefix, "SH")
        return f"{pure}.{suffix}"

    # ==================== 同业对标 ====================
    async def _fetch_peers(self, std_code: str) -> List[Dict[str, Any]]:
        """拉取同业代表股的毛利率/ROE/估值，做横向对标"""
        # std_code 形如 sh600519，需要转回标准格式 600519.SH 查行业
        display_code = self._display_code(std_code)
        industry = _industry_of(display_code)
        if not industry:
            return []

        peers_raw = [p for p in INDUSTRY_PEERS.get(industry, []) if p != display_code][:4]
        if not peers_raw:
            return []

        def _fetch():
            import akshare as ak
            out = []
            for p in peers_raw:
                pure = p.split(".")[0]
                try:
                    df = ak.stock_financial_analysis_indicator(symbol=pure, start_year="2023")
                    if df is None or df.empty or "日期" not in df.columns:
                        continue
                    # 按报告期降序，逐行取最新一期「有毛利率或ROE」的记录
                    rows = []
                    for _, r in df.iterrows():
                        d = FundamentalsService._fmt_date(r.get("日期"))
                        if d:
                            rows.append((d, r))
                    rows.sort(key=lambda x: x[0], reverse=True)
                    picked = None
                    for d, r in rows:
                        gm_v = _num(r.get("销售毛利率(%)"))
                        roe_v = _num(r.get("净资产收益率(%)"))
                        opm_v = _num(r.get("营业利润率(%)"))
                        nm_v = _num(r.get("销售净利率(%)"))
                        if gm_v is not None or roe_v is not None or opm_v is not None:
                            picked = (d, r, gm_v, roe_v, opm_v, nm_v)
                            break
                    if not picked:
                        continue
                    d, r, gm_v, roe_v, opm_v, nm_v = picked
                    out.append({
                        "code": p,
                        "name": p.split(".")[0],
                        "period": d,
                        "gross_margin": gm_v,
                        "operating_margin": opm_v,
                        "net_margin": nm_v,
                        "roe": roe_v,
                        "debt_ratio": _num(r.get("资产负债率(%)")),
                        "eps": _num(r.get("摊薄每股收益(元)")),
                    })
                except Exception:
                    continue
            return out

        try:
            peers = await asyncio.to_thread(_fetch)
        except Exception as e:
            print(f"[Fundamentals] 同业对标失败: {e}")
            return []

        for p in peers:
            p["industry"] = industry
        return peers

    def _apply_peer_benchmark(self, data: Dict[str, Any], peers: List[Dict[str, Any]]):
        """把同业中位数写进估值面/护城河"""
        if not peers:
            return

        def median(vals):
            v = sorted([x for x in vals if x is not None])
            if not v:
                return None
            mid = len(v) // 2
            return v[mid] if len(v) % 2 else (v[mid - 1] + v[mid]) / 2

        peer_gm = median([p.get("gross_margin") for p in peers])
        peer_opm = median([p.get("operating_margin") for p in peers])
        peer_nm = median([p.get("net_margin") for p in peers])
        peer_roe = median([p.get("roe") for p in peers])
        peer_debt = median([p.get("debt_ratio") for p in peers])

        data["peer_benchmark"] = {
            "industry": peers[0].get("industry"),
            "peer_count": len(peers),
            "gross_margin_median": peer_gm,
            "operating_margin_median": peer_opm,
            "net_margin_median": peer_nm,
            "roe_median": peer_roe,
            "debt_ratio_median": peer_debt,
        }

        gm = data.get("profitability", {}).get("gross_margin")
        nm = data.get("profitability", {}).get("net_margin")
        roe = data.get("profitability", {}).get("roe")
        dr = data.get("quality", {}).get("debt_ratio")

        moat = data.get("moat", {})
        if gm is not None and peer_gm:
            diff = gm - peer_gm
            if diff > 5:
                moat.setdefault("evidence", []).append(
                    f"毛利率 {gm:.1f}% 高于同业中位数 {peer_gm:.1f}%（+{diff:.1f}pct），存在结构性定价权溢价")
                moat["score"] = min(100, (moat.get("score") or 0) + 8)
            elif diff < -5:
                moat.setdefault("evidence", []).append(
                    f"毛利率 {gm:.1f}% 低于同业中位数 {peer_gm:.1f}%（{diff:.1f}pct），相对竞争力偏弱")
                moat["score"] = max(0, (moat.get("score") or 0) - 8)
        if nm is not None and peer_nm:
            diff = nm - peer_nm
            if diff > 3:
                moat.setdefault("evidence", []).append(
                    f"净利率 {nm:.1f}% 高于同业中位数 {peer_nm:.1f}%，盈利效率领先")
            elif diff < -3:
                moat.setdefault("evidence", []).append(
                    f"净利率 {nm:.1f}% 低于同业中位数 {peer_nm:.1f}%，盈利效率落后")
        if roe is not None and peer_roe:
            diff = roe - peer_roe
            if diff > 3:
                moat.setdefault("evidence", []).append(
                    f"ROE {roe:.1f}% 高于同业中位数 {peer_roe:.1f}%，资本回报领先")
            elif diff < -3:
                moat.setdefault("evidence", []).append(
                    f"ROE {roe:.1f}% 低于同业中位数 {peer_roe:.1f}%，资本回报落后")
        if dr is not None and peer_debt:
            diff = dr - peer_debt
            if diff < -8:
                moat.setdefault("evidence", []).append(
                    f"资产负债率 {dr:.1f}% 显著低于同业 {peer_debt:.1f}%，财务更稳健")

        moat["score"] = max(0, min(100, round(moat.get("score") or 0)))
        data["moat"] = moat

    # ==================== 估值刷新（现价变化时） ====================
    def _refresh_valuation(self, data: Dict[str, Any], price: float):
        """缓存命中但现价变了 → 重算 PE/PB/PS/PEG"""
        bal = data.get("balance", {})
        income = data.get("income", {})
        shares = bal.get("share_capital")
        if not shares:
            return
        eps = _safe_div(income.get("net_profit_ttm"), shares)
        bps = _safe_div(bal.get("equity"), shares)
        rev = income.get("revenue_ttm")
        v = data.setdefault("valuation", {})
        v["price"] = price
        if eps and eps > 0:
            v["pe_ttm"] = round(price / eps, 2)
            v["eps_ttm"] = round(eps, 4)
        if bps and bps > 0:
            v["pb"] = round(price / bps, 2)
            v["bps"] = round(bps, 4)
        if rev and rev > 0:
            v["ps"] = round((price * shares) / rev, 2)
            v["market_cap"] = round(price * shares, 2)
        py = data.get("growth", {}).get("profit_yoy")
        if py and py > 0 and v.get("pe_ttm"):
            v["peg"] = round(v["pe_ttm"] / py, 3)

    # ==================== 图表 ====================
    def _build_fundamental_charts(
        self,
        ths: Dict[str, Any],
        growth: Dict[str, Any],
        profitability: Dict[str, Any],
        quality: Dict[str, Any],
        valuation: Dict[str, Any],
    ) -> Dict[str, Any]:
        charts: Dict[str, Any] = {}

        roe_series = ths.get("roe_series") or []
        gms = quality.get("gross_margin_series") or {}
        if roe_series:
            charts["roe_trend"] = {
                "periods": [s["period"][:6] for s in reversed(roe_series[:10])],
                "values": [s["value"] for s in reversed(roe_series[:10])],
                "title": "ROE 走势（近10期）",
            }
        if gms.get("gross"):
            charts["margin_trend"] = {
                "periods": gms.get("periods", []),
                "gross": gms.get("gross", []),
                "net": gms.get("net", []),
                "title": "单季毛利率 vs 净利率趋势",
            }
        return charts

    @staticmethod
    def _period_label(period: Optional[str]) -> str:
        if not period or len(period) != 8:
            return "未知"
        y, m = period[:4], period[4:6]
        q = {"03": "一季报", "06": "中报", "09": "三季报", "12": "年报"}.get(m, "")
        return f"{y}年{q}"


def shares_ok(equity: Any) -> bool:
    """占位：保留接口兼容性"""
    return equity is not None


# ==================== 单例 ====================
fundamentals_service = FundamentalsService()


# ==================== A 股 / 港股 统一入口 ====================
def is_hk_code(stock_code: str) -> bool:
    """判断是否港股代码（00700.HK / 00700 / hk00700 / 700）"""
    raw = (stock_code or "").strip().upper()
    if not raw:
        return False
    if raw.endswith(".HK") or raw.startswith("HK"):
        return True
    if raw.isdigit() and len(raw) <= 5:
        return True
    return False


async def get_fundamentals_any(
    stock_code: str,
    current_price: Optional[float] = None,
    with_peers: bool = True,
) -> Optional[Dict[str, Any]]:
    """按市场自动路由：A 股走新浪三表，港股走东方财富港股 F10"""
    if is_hk_code(stock_code):
        from app.services.hk_fundamentals_service import hk_fundamentals_service
        return await hk_fundamentals_service.get_fundamentals(
            stock_code, current_price=current_price, with_peers=with_peers
        )
    return await fundamentals_service.get_fundamentals(
        stock_code, current_price=current_price, with_peers=with_peers
    )
