"""
港股基本面服务

设计原则：**继承 A 股 FundamentalsService，复用全部评分逻辑**（财务健康 13 项扫描、
护城河五类识别、估值方法匹配、杜邦拆解、图表构造），只替换数据抓取与口径换算层。

数据源（东方财富港股 F10，实测 0.12-0.51s，无需 token）：
    - stock_hk_financial_indicator_em        关键指标快照（PE/PB/股息率/市值/ROE…21 项）
    - stock_financial_hk_analysis_indicator_em  历史财务指标（36 指标 × 9 期）
    - stock_financial_hk_report_em           三大报表（利润表/资产负债表/现金流量表）

口径说明：
    - 港股财报以人民币记账（东财 CURRENCY 字段），股价为港币 → 统一折算为港币
    - 港股仅提供年度报表，父类 TTM 逻辑对年报期天然等价（_is_annual → 直接取值）
"""
import asyncio
import math
from typing import Any, Dict, List, Optional

from app.services.fundamentals_service import (
    FundamentalsService,
    _num,
    _safe_div,
)


# ==================== 港股科目 → A 股科目映射 ====================
_HK_ITEM_MAP: Dict[str, Dict[str, str]] = {
    "利润表": {
        "营业额": "营业收入",
        "营运收入": "营业总收入",
        "营运支出": "营业成本",
        "经营溢利": "营业利润",
        "除税前溢利": "利润总额",
        "销售及分销费用": "销售费用",
        "行政开支": "管理费用",
        "融资成本": "财务费用",
        "税项": "所得税费用",
        "股东应占溢利": "归属于母公司所有者的净利润",
        "除税后溢利": "净利润",
    },
    "资产负债表": {
        "总资产": "资产总计",
        "总负债": "负债合计",
        "股东权益": "归属于母公司股东权益合计",
        "总权益": "股东权益合计",
        "现金及等价物": "货币资金",
        "短期存款": "货币资金",
        "应收帐款": "应收账款",
        "应收关联方款项": "应收账款",
        "存货": "存货",
        "无形资产": "商誉",
        "流动资产合计": "流动资产合计",
        "流动负债合计": "流动负债合计",
        "短期贷款": "短期借款",
        "长期贷款": "长期借款",
        "股本": "实收资本(或股本)",
    },
    "现金流量表": {
        "经营业务现金净额": "经营活动产生的现金流量净额",
        "投资业务现金净额": "投资活动产生的现金流量净额",
        "融资业务现金净额": "筹资活动产生的现金流量净额",
    },
}

# 东财港股财务指标 → 同花顺指标列名（让父类 _pick_indicators 直接可用）
_HK_IND_MAP: Dict[str, str] = {
    "CURRENT_RATIO": "流动比率",
    "ROA": "总资产报酬率(%)",
    "DILUTED_EPS": "摊薄每股收益(元)",
    "BASIC_EPS": "基本每股收益(元)",
    "BPS": "每股净资产_调整前(元)",
    "PER_NETCASH_OPERATE": "每股经营性现金流(元)",
    "ROE_AVG": "净资产收益率(%)",
    "GROSS_PROFIT_RATIO": "销售毛利率(%)",
    "NET_PROFIT_RATIO": "销售净利率(%)",
    "OPERATE_INCOME_YOY": "营业收入同比增长率(%)",
    "HOLDER_PROFIT_YOY": "净利润同比增长率(%)",
    "HOLDER_PROFIT": "净利润(元)",
    "OPERATE_INCOME": "营业收入(元)",
    "DEBT_ASSET_RATIO": "资产负债率(%)",
    "ROIC_YEARLY": "投入资本回报率(%)",
}


def _hk_rate() -> float:
    """港币兑人民币汇率（1 港币 = ? 人民币），取不到时用 0.92 兜底"""
    try:
        import httpx

        r = httpx.get(
            "https://hq.sinajs.cn/list=fx_shkdcny",
            headers={"User-Agent": "Mozilla/5.0", "Referer": "https://finance.sina.com.cn"},
            timeout=8,
        )
        r.encoding = "gbk"
        body = r.text.split('"')[1] if '"' in r.text else ""
        rate = float(body.split(",")[1]) if body else 0.0
        return rate if 0.7 < rate < 1.1 else 0.92
    except Exception:
        return 0.92


class HKFundamentalsService(FundamentalsService):
    """港股基本面（继承 A 股评分体系）"""

    def __init__(self):
        super().__init__()
        self._hk_snapshot: Dict[str, Any] = {}
        self._hk_per_share: Dict[str, Any] = {}
        self._hk_rate: float = 0.92

    # ==================== 代码归一化 ====================
    def _std_code(self, stock_code: str) -> Optional[str]:
        """00700.HK / 00700 / hk00700 → hk00700"""
        raw = (stock_code or "").strip().upper()
        if not raw:
            return None
        if raw.startswith("HK"):
            raw = raw[2:]
        if raw.endswith(".HK"):
            raw = raw.split(".")[0]
        if raw.isdigit() and len(raw) <= 5:
            return "hk" + raw.zfill(5)
        return None

    def _display_code(self, sina_code: str) -> str:
        """hk00700 → 00700.HK"""
        if not sina_code:
            return sina_code
        if sina_code.startswith("hk"):
            return sina_code[2:] + ".HK"
        return sina_code

    # ==================== 数据抓取 ====================
    async def _fetch_statements(self, sina_code: str) -> Optional[Dict[str, Any]]:
        pure = sina_code[2:]

        def _fetch():
            import akshare as ak

            out: Dict[str, Any] = {}
            for sym, key in (("利润表", "income"), ("资产负债表", "balance"), ("现金流量表", "cashflow")):
                try:
                    df = ak.stock_financial_hk_report_em(stock=pure, symbol=sym, indicator="年度")
                    wide = self._hk_to_wide(df, sym)
                    if wide is not None and len(wide) > 0:
                        out[key] = wide
                except Exception as e:
                    print(f"[HKFund] {sym} 抓取失败 {pure}: {e}")
            try:
                ind = ak.stock_financial_hk_analysis_indicator_em(symbol=pure, indicator="年度")
                out["indicators"] = self._hk_indicator_wide(ind)
            except Exception as e:
                print(f"[HKFund] 财务指标失败 {pure}: {e}")
            try:
                snap = ak.stock_hk_financial_indicator_em(symbol=pure)
                if snap is not None and len(snap) > 0:
                    out["snapshot"] = snap
            except Exception as e:
                print(f"[HKFund] 关键指标失败 {pure}: {e}")
            return out if out else None

        try:
            data = await asyncio.to_thread(_fetch)
        except Exception as e:
            print(f"[HKFund] 抓取异常 {pure}: {e}")
            return None
        if not data:
            return None

        # 快照随数据包传递（★ 不能放实例变量：服务是单例，并发请求会互相污染）
        snap = data.get("snapshot")
        if snap is not None and len(snap):
            data["_hk_snapshot"] = {str(k): _num(v) for k, v in snap.iloc[0].items()}
        self._hk_rate = _hk_rate()
        return data

    # ==================== 长表 → 宽表 ====================
    @staticmethod
    def _hk_to_wide(df, statement: str):
        """东财港股东财长表 → 父类可用的宽表（行=报告日，列=A 股科目名）"""
        import pandas as pd

        if df is None or len(df) == 0:
            return None
        d = df.copy()
        d["报告日"] = d["REPORT_DATE"].apply(FundamentalsService._fmt_date)
        # 只保留年度报告（DATE_TYPE_CODE = 001）
        if "DATE_TYPE_CODE" in d.columns:
            d = d[d["DATE_TYPE_CODE"].astype(str).str.zfill(3) == "001"]
        d = d[d["报告日"].astype(str).str.len() == 8]
        if len(d) == 0:
            return None

        rename = _HK_ITEM_MAP.get(statement, {})
        d["_item"] = d["STD_ITEM_NAME"].astype(str).map(lambda x: rename.get(x, x))
        # 同一科目多行（少数股东权益等）取首个
        wide = d.pivot_table(index="报告日", columns="_item", values="AMOUNT", aggfunc="first")
        wide = wide.reset_index()
        wide = wide.sort_values("报告日", ascending=False).reset_index(drop=True)
        return wide

    @staticmethod
    def _hk_indicator_wide(df):
        """东财港股财务指标 → 同花顺同款列名宽表（父类 _pick_indicators 直接可用）"""
        import pandas as pd

        if df is None or len(df) == 0:
            return None
        d = df.copy()
        d["日期"] = d["REPORT_DATE"].apply(FundamentalsService._fmt_date)
        d = d[d["日期"].astype(str).str.len() == 8]
        if len(d) == 0:
            return None

        for src, dst in _HK_IND_MAP.items():
            if src in d.columns:
                d[dst] = d[src]
        # 权益乘数兜底：股东权益比率 = 100 - 资产负债率
        if "股东权益比率(%)" not in d.columns and "资产负债率(%)" in d.columns:
            d["股东权益比率(%)"] = 100 - d["资产负债率(%)"]
        # 营业利润率：除税前溢利 / 营业总收入（港股无现成字段）
        if "营业利润率(%)" not in d.columns:
            d["营业利润率(%)"] = None

        keep = set(_HK_IND_MAP.values()) | {
            "股东权益比率(%)", "营业利润率(%)", "总资产报酬率(%)", "摊薄每股收益(元)",
            "基本每股收益(元)", "每股净资产_调整前(元)", "每股经营性现金流(元)",
            "净资产收益率(%)", "销售毛利率(%)", "销售净利率(%)", "流动比率",
        }
        cols = ["日期"] + [c for c in d.columns if c in keep]
        # 保留原始英文列（OCF_SALES 等）供港股自定义逻辑使用
        for c in ("OCF_SALES", "ROIC_YEARLY", "DEBT_ASSET_RATIO", "CURRENT_RATIO"):
            if c in d.columns and c not in cols:
                cols.append(c)
        out = d[cols].copy()
        out = out.sort_values("日期", ascending=False).reset_index(drop=True)
        return out

    # ==================== 每股口径（港币） ====================
    def _hk_per_share_data(self) -> Dict[str, Any]:
        """从指标宽表取每股数据，并折算为港币"""
        ind = getattr(self, "_hk_indicators_wide", None)
        return self._hk_per_share

    # ==================== 构建基本面（覆盖父类） ====================
    def _build_fundamentals(
        self,
        std_code: str,
        raw: Dict[str, Any],
        current_price: Optional[float],
    ) -> Dict[str, Any]:
        # 保存指标宽表，供后续每股口径使用
        self._hk_indicators_wide = raw.get("indicators")
        data = super()._build_fundamentals(std_code, raw, current_price)
        if not data:
            return data

        rate = self._hk_rate or 0.92
        snap = raw.get("_hk_snapshot") or {}
        val = data.get("valuation") or {}
        prof = data.get("profitability") or {}
        qual = data.get("quality") or {}

        # ---- 0) 币种统一：财报原始值为人民币（东财口径），全站统一折算为港币 ----
        #      避免「市值(港币) ÷ 收入(人民币)」这类跨币种相除
        def _hkd(v):
            if v is None:
                return None
            try:
                return round(float(v) / rate, 2)
            except (TypeError, ValueError):
                return None

        for block in ("income", "balance", "cashflow"):
            blk = data.get(block)
            if isinstance(blk, dict):
                for k, v in list(blk.items()):
                    if isinstance(v, (int, float)) and not isinstance(v, bool):
                        blk[k] = _hkd(v)
        for k in ("revenue_ttm", "net_profit_ttm"):
            g = data.get("growth")
            if isinstance(g, dict) and isinstance(g.get(k), (int, float)):
                g[k] = _hkd(g[k])

        # ---- 1) 修正每股口径与估值（父类用「股本金额」当股数，港股不适用） ----
        ind = self._hk_indicators_wide
        eps_hkd = bps_hkd = None
        if ind is not None and len(ind):
            row = ind.iloc[0]
            eps = _num(row.get("摊薄每股收益(元)")) or _num(row.get("基本每股收益(元)"))
            bps = _num(row.get("每股净资产_调整前(元)"))
            eps_hkd = round(eps / rate, 4) if eps else None
            bps_hkd = round(bps / rate, 4) if bps else None

        if eps_hkd and current_price:
            val["eps_ttm"] = eps_hkd
            val["pe_ttm"] = round(current_price / eps_hkd, 2)
        if bps_hkd and current_price:
            val["bps"] = bps_hkd
            val["pb"] = round(current_price / bps_hkd, 2)

        # 东财快照的 PE/PB 更权威（含汇率处理），优先采用
        if snap.get("市盈率"):
            val["pe_ttm"] = round(snap["市盈率"], 2)
        if snap.get("市净率"):
            val["pb"] = round(snap["市净率"], 2)
        if snap.get("总市值(港元)"):
            val["market_cap"] = snap["总市值(港元)"]
            val["market_cap_yi"] = round(snap["总市值(港元)"] / 1e8, 2)
        if snap.get("股息率TTM(%)") is not None:
            val["dividend_yield"] = round(snap["股息率TTM(%)"], 2)
        if snap.get("每股股息TTM(港元)") is not None:
            val["dps"] = round(snap["每股股息TTM(港元)"], 4)
        if snap.get("派息比率(%)") is not None:
            val["dividend_payout"] = round(snap["派息比率(%)"], 2)

        # PS：市值(港币) / 营业总收入(已折算港币)
        revenue = (data.get("income") or {}).get("revenue_ttm")
        if val.get("market_cap") and revenue:
            val["ps"] = round(val["market_cap"] / revenue, 2)

        # 重新判定适用方法
        applicable = []
        if val.get("pe_ttm"):
            applicable.append("PE(TTM)")
        if val.get("pb"):
            applicable.append("PB")
        if val.get("ps"):
            applicable.append("PS")
        if val.get("peg"):
            applicable.append("PEG")
        if val.get("ev_ebitda_approx"):
            applicable.append("EV/EBITDA")
        val["applicable_methods"] = applicable
        if val.get("pe_ttm"):
            pe = val["pe_ttm"]
            val["pe_level"] = ("亏损，PE 不适用" if pe < 0 else
                               "低估" if pe < 15 else
                               "合理偏低" if pe < 30 else
                               "合理" if pe < 50 else "偏高")
        val["currency"] = "港币"
        val["fx_note"] = f"财报记账币种已按 1 港币 = {rate:.4f} 人民币折算"

        # ---- 2) 修正盈利能力：港股用东财现成指标更准 ----
        if ind is not None and len(ind):
            row = ind.iloc[0]

            # 银行/保险等特殊业态：利润表科目与一般企业不同（无「营业额」），
            # 用东财现成的营业总收入 / 净利润兜底，避免营收缺失导致 PS 等指标算不出
            inc_blk = data.get("income") or {}
            grow_blk = data.get("growth") or {}
            if not inc_blk.get("revenue_ttm"):
                oi = _num(row.get("营业收入(元)"))
                if oi:
                    inc_blk["revenue_ttm"] = _hkd(oi)
                    grow_blk["revenue_ttm"] = _hkd(oi)
            if not inc_blk.get("net_profit_ttm"):
                hp = _num(row.get("净利润(元)"))
                if hp:
                    inc_blk["net_profit_ttm"] = _hkd(hp)
                    grow_blk["net_profit_ttm"] = _hkd(hp)

            for key, col in (("roe", "净资产收益率(%)"), ("roa", "总资产报酬率(%)")):
                v = _num(row.get(col))
                if v is not None:
                    prof[key] = round(v, 2)
            gm = _num(row.get("销售毛利率(%)"))
            if gm is not None:
                prof["gross_margin"] = round(gm, 2)
            nm = _num(row.get("销售净利率(%)"))
            if nm is not None:
                prof["net_margin"] = round(nm, 2)
            debt = _num(row.get("资产负债率(%)"))
            if debt is not None:
                qual["debt_ratio"] = round(debt, 2)
            cr = _num(row.get("流动比率"))
            if cr is not None:
                qual["current_ratio"] = round(cr, 2)
            equity_ratio = _num(row.get("股东权益比率(%)"))
            if equity_ratio is not None:
                qual["equity_ratio"] = round(equity_ratio, 2)

            # 经营现金流占比 → 净现比（OCF_SALES / 净利率）
            ocf_sales = _num(row.get("经营现金流占营收比(%)"))
            if ocf_sales is None:
                ocf_sales = _num(row.get("OCF_SALES"))
            if ocf_sales is not None and nm:
                qual["sales_cash_ratio"] = round(ocf_sales / 100, 2)
                c2p = _safe_div(ocf_sales / 100, nm / 100)
                if c2p is not None:
                    qual["cash_to_profit"] = round(c2p, 2)
            # ROIC（港股护城河关键）
            roic = _num(row.get("ROIC_YEARLY"))
            if roic is not None:
                prof["roic"] = round(roic, 2)
                qual["roic"] = round(roic, 2)

            # ★ 营收兜底可能发生在 PS 计算之后 → 此处重算 PS，保持口径自洽
            rev2 = (data.get("growth") or {}).get("revenue_ttm")
            if val.get("market_cap") and rev2:
                val["ps"] = round(val["market_cap"] / rev2, 2)

        # ---- 3) 港股专属 ROE / 毛利率 历史序列 ----
        if ind is not None and len(ind):
            roe_series = []
            gm_series = []
            net_series = []
            periods = []
            for _, row in ind.iterrows():
                p = FundamentalsService._fmt_date(row.get("日期"))
                if not p:
                    continue
                rv = _num(row.get("净资产收益率(%)"))
                gv = _num(row.get("销售毛利率(%)"))
                nv = _num(row.get("销售净利率(%)"))
                if rv is not None:
                    roe_series.append({"period": p, "value": round(rv, 2)})
                if gv is not None:
                    gm_series.append(round(gv, 2))
                    periods.append(p[:6])
                if nv is not None:
                    net_series.append(round(nv, 2))
            roe_series.sort(key=lambda x: x["period"], reverse=True)
            if roe_series:
                qual["roe_series"] = roe_series[:10]
            if gm_series:
                qual["gross_margin_series"] = {
                    "periods": periods[:10],
                    "gross": gm_series[:10],
                    "net": net_series[:10] if net_series else [None] * len(gm_series),
                }

        # ---- 4) 重新跑健康扫描与护城河（用修正后的数据） ----
        growth = data.get("growth") or {}
        balance = data.get("balance") or {}
        health = self._scan_financial_risks(
            growth=growth, profitability=prof, quality=qual,
            balance_raw={
                "goodwill": balance.get("goodwill"), "equity": balance.get("equity"),
                "receivable": balance.get("receivable"), "inventory": balance.get("inventory"),
                "prev_receivable": None, "prev_inventory": None,
                "cash": balance.get("cash"), "total_assets": balance.get("total_assets"),
                "current_assets": balance.get("current_assets"),
                "current_liab": balance.get("current_liab"),
                "total_liab": balance.get("total_liab"),
                "short_debt": balance.get("short_debt"), "long_debt": balance.get("long_debt"),
                "equity_yoy": None, "assets_yoy": None,
            },
        )
        moat = self._assess_moat(prof, qual, val, data.get("report_period"))
        charts = self._build_fundamental_charts(qual, growth, prof, qual, val)
        if not charts.get("roe_trend") and qual.get("roe_series"):
            rs = qual["roe_series"][:10][::-1]
            charts["roe_trend"] = {
                "periods": [x["period"][:6] for x in rs],
                "values": [x["value"] for x in rs],
                "title": "ROE 走势（近10期）",
            }

        data["valuation"] = val
        data["profitability"] = prof
        data["quality"] = qual
        data["health"] = health
        data["moat"] = moat
        data["charts"] = charts

        # ---- 5) ROE 失真检测（净资产极小或为负 → ROE 被小基数放大） ----
        #      次新股 / 亏损反转 / 资不抵债的公司常见：ROE 108% 但权益乘数是负数
        equity = (data.get("balance") or {}).get("equity")
        em = (data.get("dupont") or {}).get("equity_multiplier")
        roe_v = prof.get("roe")
        roe_bad = (
            roe_v is not None and roe_v > 60
            and (equity is None or equity <= 0
                 or em is None or em < 1 or em > 8)
        )
        if roe_bad:
            prof["roe_unreliable"] = True
            eq_txt = (f"股东权益仅 {equity/1e8:.1f} 亿港币" if equity and equity > 0
                      else f"股东权益为负（{equity/1e8:.1f} 亿港币）" if equity is not None
                      else "股东权益口径缺失")
            health.setdefault("signals", []).append({
                "signal": "ROE 指标失真（净资产极小或为负）",
                "category": "盈利能力",
                "level": "warning",
                "basis": (f"{eq_txt}，权益乘数 {em}，ROE {roe_v}% 系小基数放大，"
                          f"不宜直接采信为高资本回报"),
                "desc": "小基数（或负净资产）放大 ROE，建议改看 ROIC 与经营现金流判断真实盈利能力",
                "source": "财报三表",
            })

        data["market"] = "港股"
        data["currency"] = "港币"
        if snap:
            data["_hk_snapshot"] = snap
        data["report_period_label"] = self._hk_period_label(data.get("report_period"))
        data["data_status"] = "有数据（港股三表）" if (data.get("income") or {}).get("revenue_ttm") else "数据不足"
        return data

    @staticmethod
    def _hk_period_label(period: Optional[str]) -> str:
        if not period or len(period) != 8:
            return "未知"
        return f"{period[:4]}年年报"

    # ==================== 缓存命中时重算估值（港股口径） ====================
    def _refresh_valuation(self, data: Dict[str, Any], price: float):
        """
        现价变化时重算 PE/PB/PS

        ★ 父类用「股本金额当股数」，对港股完全错误（港股股本是港币金额）
          这里改用东财快照的「已发行股本」与每股指标（已折算港币）
        """
        v = data.setdefault("valuation", {})
        v["price"] = price
        snap = data.get("_hk_snapshot") or {}

        eps = v.get("eps_ttm")
        bps = v.get("bps")
        if eps and eps > 0:
            v["pe_ttm"] = round(price / eps, 2)
        elif snap.get("市盈率") is not None:
            # 每股口径缺失 → 用东财快照的 PE/PB 兜底（权威口径）
            v["pe_ttm"] = round(snap["市盈率"], 2)
        if bps and bps > 0:
            v["pb"] = round(price / bps, 2)
        elif snap.get("市净率") is not None:
            v["pb"] = round(snap["市净率"], 2)

        # 市值：优先用东财快照总市值（★ 多地上市/银行的总股本口径只有东财算得对，
        #        用「已发行股本 × 现价」会漏算非香港注册的股份）
        if snap.get("总市值(港元)"):
            v["market_cap"] = snap["总市值(港元)"]
            v["market_cap_yi"] = round(snap["总市值(港元)"] / 1e8, 2)
        else:
            shares = snap.get("已发行股本(股)")
            if shares and shares > 0:
                v["market_cap"] = round(price * shares, 2)
                v["market_cap_yi"] = round(price * shares / 1e8, 2)

        rev = (data.get("growth") or {}).get("revenue_ttm")
        if rev and rev > 0 and v.get("market_cap"):
            v["ps"] = round(v["market_cap"] / rev, 2)

        py = (data.get("growth") or {}).get("profit_yoy")
        if py and py > 0 and v.get("pe_ttm"):
            v["peg"] = round(v["pe_ttm"] / py, 3)

        # PE 水位重判
        pe = v.get("pe_ttm")
        if pe is not None:
            v["pe_level"] = ("亏损，PE 不适用" if pe < 0 else
                             "低估" if pe < 15 else
                             "合理偏低" if pe < 30 else
                             "合理" if pe < 50 else "偏高")

    # ==================== 港股无 A 股同业对标 ====================
    async def _fetch_peers(self, std_code: str) -> List[Dict[str, Any]]:
        return []


hk_fundamentals_service = HKFundamentalsService()
