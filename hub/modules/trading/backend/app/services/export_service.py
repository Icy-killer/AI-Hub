"""
📤 一键导出服务

支持四类导出：
    1. watchlist  自选股清单        → CSV / Excel
    2. trade      持仓 + 委托记录   → CSV / Excel
    3. report     深度研判结论报告  → HTML（可打印/分享）
    4. backup     全量数据备份      → JSON（可再导入）

设计原则：
    - 零额外依赖（CSV 手工拼接，Excel 用 openpyxl，HTML 手工模板）
    - Excel 带样式（表头配色、数字格式、冻结首行、自动列宽）
    - HTML 报告走统一设计系统配色，可直接打印成 PDF
"""
import csv
import io
import json
from datetime import datetime
from typing import Any, Dict, List, Optional

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.llm_decision import LLMDecision
from app.models.trade_order import TradeOrder
from app.models.trade_position import TradePosition
from app.models.watchlist import Watchlist

# ==================== 配色（与前端设计系统一致） ====================
BRAND = "005BAC"
BRAND_D = "00427F"
INK = "1A1A1A"
INK3 = "6B7280"
LINE = "E5E6EB"
RED = "C8102E"      # 中国惯例：涨 = 红
GREEN = "00A86B"    # 跌 = 绿
BG2 = "FAFBFC"

# 空数据集时的占位列（保证导出的表结构稳定）
_EMPTY_COLS: Dict[str, List[str]] = {
    "自选股": ["代码", "名称", "行业", "现价", "涨跌幅%", "持仓数量", "成本价", "市值", "浮动盈亏", "盈亏比例%", "加入时间"],
    # ★ v3.3：持仓导出加「成本币种 / 原币成本 / 原币现价」——
    #   港股成本是人民币口径，对账时必须知道折算关系，否则跟券商 App 对不上。
    "当前持仓": ["代码", "名称", "数量", "成本价(人民币)", "成本币种", "原币成本",
                "现价(人民币)", "原币现价", "市值(人民币)", "浮动盈亏(人民币)", "盈亏比例%", "更新时间"],
    "委托记录": ["时间", "代码", "方向", "委托价", "成交价", "数量", "金额", "金额币种",
                "金额(人民币)", "成交数量", "手续费", "状态", "类型", "策略"],
}

EXPORT_KINDS = {
    "watchlist": {
        "name": "自选股清单",
        "desc": "代码 / 名称 / 行业 / 现价 / 涨跌幅 / 持仓 / 市值 / 浮动盈亏",
        "formats": ["csv", "xlsx"],
    },
    "trade": {
        "name": "交易记录",
        "desc": "当前持仓 + 全部委托记录 + 账户总览",
        "formats": ["csv", "xlsx"],
    },
    "report": {
        "name": "深度研判报告",
        "desc": "最近一次研判结论（九维评分 / 风险 / 估值 / 产业链），HTML 可打印",
        "formats": ["html"],
    },
    "backup": {
        "name": "全量备份",
        "desc": "自选股 + 持仓 + 委托 + 推演记录（JSON，可用于迁移）",
        "formats": ["json"],
    },
    "bundle": {
        "name": "整机迁移包",
        "desc": "单个 zip：数据库 + 快照 + 董通日报 + 需求清单 + API 规格 + 配置（换机一键带走）",
        "formats": ["zip"],
    },
}


def _now_str() -> str:
    return datetime.now().strftime("%Y%m%d_%H%M%S")


def _fmt_num(v: Any, nd: int = 2) -> str:
    if v is None:
        return ""
    try:
        return f"{float(v):,.{nd}f}"
    except (TypeError, ValueError):
        return str(v)


# ==================== 数据采集 ====================
async def _collect_watchlist(db: AsyncSession, user_id: int) -> List[Dict[str, Any]]:
    """自选股 + 实时行情（现价/涨跌幅/市值/浮动盈亏在 API 层计算，导出时同样补齐）"""
    rows = await db.execute(
        select(Watchlist).where(Watchlist.user_id == user_id).order_by(Watchlist.id)
    )
    watches = list(rows.scalars().all())
    if not watches:
        return []

    quotes: Dict[str, Dict[str, Any]] = {}
    try:
        from app.services.market_service import MarketService
        raw_quotes = await MarketService().get_batch_quotes([w.stock_code for w in watches])
        # get_batch_quotes 返回列表，需按 stock_code 建索引（注意大小写兼容）
        quotes = {
            (q.get("stock_code") or ""): q
            for q in (raw_quotes or [])
            if q.get("stock_code")
        }
    except Exception as e:
        print(f"[Export] 自选股行情补全失败: {e}")

    items = []
    for w in watches:
        q = quotes.get(w.stock_code) or quotes.get(w.stock_code.upper()) or {}
        price = q.get("close")
        qty = w.quantity or 0
        cost = w.cost_basis
        mv = round(price * qty, 2) if price and qty else None
        pnl = round((price - cost) * qty, 2) if price and cost and qty else None
        pnl_pct = (round((price - cost) / cost * 100, 2)
                   if price and cost and qty else None)
        items.append({
            "代码": w.stock_code,
            "名称": w.stock_name or "",
            "行业": w.industry or "",
            "现价": price,
            "涨跌幅%": q.get("change_pct"),
            "持仓数量": qty or None,
            "成本价": cost,
            "市值": mv,
            "浮动盈亏": pnl,
            "盈亏比例%": pnl_pct,
            "加入时间": str(w.created_at)[:19] if w.created_at else "",
        })
    return items


async def _collect_positions(db: AsyncSession, user_id: int) -> List[Dict[str, Any]]:
    rows = await db.execute(
        select(TradePosition).where(TradePosition.user_id == user_id).order_by(TradePosition.id)
    )
    items = []
    for p in rows.scalars().all():
        pct = (round((p.current_price - p.avg_cost) / p.avg_cost * 100, 2)
               if p.current_price and p.avg_cost else None)
        extra = p.extra_info or {}
        items.append({
            "代码": p.stock_code,
            "名称": extra.get("stock_name") or "",
            "数量": p.quantity,
            # ★ v3.3：成本与现价统一人民币口径，港股另给原币值（对账用）
            "成本价(人民币)": round(p.avg_cost, 4),
            "成本币种": p.cost_currency or "CNY",
            "原币成本": round(p.cost_price_native, 4) if p.cost_price_native else "",
            "现价(人民币)": round(p.current_price, 4) if p.current_price else "",
            "原币现价": extra.get("current_price_native", ""),
            "市值(人民币)": p.market_value,
            "浮动盈亏(人民币)": p.unrealized_pnl,
            "盈亏比例%": pct,
            "更新时间": str(p.updated_at)[:19] if p.updated_at else "",
        })
    return items


async def _collect_orders(db: AsyncSession, user_id: int) -> List[Dict[str, Any]]:
    rows = await db.execute(
        select(TradeOrder).where(TradeOrder.user_id == user_id).order_by(TradeOrder.id.desc())
    )
    items = []
    for o in rows.scalars().all():
        # ★ status / direction 是 Enum 对象，必须取 .value 才能被 Excel / JSON 序列化
        #   （空数据时不触发，有数据时才会 500）
        direction = o.direction.value if hasattr(o.direction, "value") else o.direction
        status = o.status.value if hasattr(o.status, "value") else o.status
        order_type = o.order_type if isinstance(o.order_type, str) else (
            o.order_type.value if hasattr(o.order_type, "value") else str(o.order_type))
        # 金额：模型里没有 amount 字段，用成交价×成交数量（无成交则用委托价×数量）
        if o.filled_price and o.filled_quantity:
            amount = round(o.filled_price * o.filled_quantity, 2)
        elif o.price:
            amount = round(o.price * o.quantity, 2)
        else:
            amount = None
        # ★ v3.3：港股金额是港币 → 另给人民币金额（与持仓/资金同口径，便于对账）
        amount_cny = None
        currency = "CNY"
        try:
            from app.services.fx_service import get_hkd_cny_rate, is_hk_code

            if is_hk_code(o.stock_code):
                currency = "HKD"
                rate = get_hkd_cny_rate()
                if amount is not None:
                    amount_cny = round(amount * rate, 2)
        except Exception:
            pass
        items.append({
            "时间": str(o.created_at)[:19] if o.created_at else "",
            "代码": o.stock_code,
            "方向": {"buy": "买入", "sell": "卖出"}.get(direction, direction),
            "委托价": o.price,
            "成交价": o.filled_price,
            "数量": o.quantity,
            "金额": amount,
            "金额币种": currency,
            "金额(人民币)": amount_cny if amount_cny is not None else amount,
            "成交数量": o.filled_quantity or 0,
            "手续费": o.commission,
            "状态": {"pending": "等待成交", "filled": "已成交",
                     "cancelled": "已撤销", "partial_fill": "部分成交",
                     "rejected": "已拒绝"}.get(status, status),
            "类型": {"limit": "限价单", "market": "市价单"}.get(order_type, order_type or ""),
            "策略": o.strategy_name or "",
        })
    return items


async def _collect_deductions(db: AsyncSession, user_id: int, limit: int = 30) -> List[Dict[str, Any]]:
    rows = await db.execute(
        select(LLMDecision)
        .where(LLMDecision.user_id == user_id)
        .order_by(LLMDecision.id.desc())
        .limit(limit)
    )
    items = []
    for d in rows.scalars().all():
        reasoning = d.reasoning or ""
        if not isinstance(reasoning, str):
            reasoning = json.dumps(reasoning, ensure_ascii=False)
        items.append({
            "时间": str(d.created_at)[:19] if d.created_at else "",
            "代码": d.stock_code,
            "轮次": d.round_number,
            "决策": {"buy": "买入", "sell": "卖出"}.get(d.decision, d.decision),
            "置信度": d.confidence,
            "引擎": d.engine,
            "核心判断": reasoning.strip(),
            "反面证据": d.opposite_evidence or "",
        })
    return items


# ==================== CSV ====================
def _to_csv(sheets: Dict[str, List[Dict[str, Any]]]) -> bytes:
    """多 sheet → 单个 CSV（多 sheet 用空行 + 标题分隔）"""
    buf = io.StringIO()
    writer = csv.writer(buf)
    first = True
    for title, rows in sheets.items():
        if not first:
            writer.writerow([])
        first = False
        writer.writerow([f"# {title}"])
        cols = list(rows[0].keys()) if rows else _EMPTY_COLS.get(title, ["（暂无数据）"])
        writer.writerow(cols)
        for r in rows:
            writer.writerow([r.get(c, "") for c in cols])
    # Excel 打开 CSV 需要 BOM 才能正确识别 UTF-8
    return b"\xef\xbb\xbf" + buf.getvalue().encode("utf-8")


# ==================== Excel ====================
def _to_xlsx(sheets: Dict[str, List[Dict[str, Any]]], title: str = "老虎炒股导出") -> bytes:
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
    from openpyxl.utils import get_column_letter

    wb = Workbook()
    wb.remove(wb.active)

    head_fill = PatternFill("solid", fgColor=BRAND)
    head_font = Font(color="FFFFFF", bold=True, size=11)
    thin = Side(style="thin", color=LINE)
    border = Border(left=thin, right=thin, top=thin, bottom=thin)

    for sheet_name, rows in sheets.items():
        ws = wb.create_sheet(sheet_name[:31])
        cols = list(rows[0].keys()) if rows else _EMPTY_COLS.get(sheet_name, ["（暂无数据）"])

        ws.append(cols)
        for c_idx, col in enumerate(cols, 1):
            cell = ws.cell(row=1, column=c_idx)
            cell.fill = head_fill
            cell.font = head_font
            cell.alignment = Alignment(horizontal="center", vertical="center")
            cell.border = border

        for r in rows:
            ws.append([r.get(c) for c in cols])

        # 列宽自适应（中文按 2 倍宽估算）
        for c_idx, col in enumerate(cols, 1):
            max_len = len(str(col))
            for r in rows[:200]:
                v = r.get(col)
                if v is None:
                    continue
                text = str(v)
                # 数字用格式化后的长度
                if isinstance(v, (int, float)):
                    text = f"{v:,.2f}"
                max_len = max(max_len, len(text))
            width = min(max(max_len * 1.9 + 4, 10), 42)
            ws.column_dimensions[get_column_letter(c_idx)].width = width

        # 数字格式 + 涨跌幅着色
        for c_idx, col in enumerate(cols, 1):
            letter = get_column_letter(c_idx)
            if "率" in col or "涨跌" in col or "盈亏比例" in col:
                for row_i in range(2, ws.max_row + 1):
                    cell = ws.cell(row=row_i, column=c_idx)
                    if isinstance(cell.value, (int, float)):
                        cell.number_format = "0.00\"%\""
                        cell.font = Font(
                            color=RED if cell.value > 0 else (GREEN if cell.value < 0 else INK3),
                            size=11,
                        )
            elif any(k in col for k in ("价", "市值", "盈亏", "金额", "成本")):
                for row_i in range(2, ws.max_row + 1):
                    cell = ws.cell(row=row_i, column=c_idx)
                    if isinstance(cell.value, (int, float)):
                        cell.number_format = "#,##0.00"

        for row in ws.iter_rows(min_row=1, max_row=ws.max_row, max_col=len(cols)):
            for cell in row:
                cell.border = border
                if cell.row > 1:
                    cell.alignment = Alignment(horizontal="right" if cell.column > 1 else "left",
                                               vertical="center")

        ws.freeze_panes = "A2"
        ws.auto_filter.ref = f"A1:{get_column_letter(len(cols))}{ws.max_row}"

    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


# ==================== HTML 研判报告 ====================
_REPORT_CSS = """
*{margin:0;padding:0;box-sizing:border-box}
body{font-family:-apple-system,BlinkMacSystemFont,"PingFang SC","Microsoft YaHei",sans-serif;
  background:#F4F5F7;color:#1A1A1A;line-height:1.6;padding:32px 20px}
.wrap{max-width:900px;margin:0 auto}
.card{background:#fff;border:1px solid #E5E6EB;border-radius:12px;padding:22px 24px;margin-bottom:16px;
  box-shadow:0 1px 2px rgba(16,24,40,.05)}
.h1{font-size:22px;font-weight:700;letter-spacing:-.4px;margin-bottom:4px}
.sub{font-size:12px;color:#6B7280}
.badge{display:inline-block;padding:3px 10px;border-radius:6px;font-size:12px;font-weight:600}
.b-buy{background:#FDECEF;color:#C8102E}.b-sell{background:#E6F7F0;color:#00A86B}.b-hold{background:#FEF4E6;color:#E8890C}
.verdict{background:linear-gradient(135deg,#005BAC,#00427F);color:#fff;border-radius:12px;padding:22px 24px;margin-bottom:16px}
.verdict .lab{font-size:12px;opacity:.8}
.verdict .dec{font-size:28px;font-weight:700;margin:4px 0 8px;letter-spacing:-.5px}
.verdict .sum{font-size:13px;opacity:.92;line-height:1.7}
.stats{display:flex;gap:26px;margin-top:16px;flex-wrap:wrap}
.stat .n{font-size:22px;font-weight:700}.stat .l{font-size:11px;opacity:.8}
table{width:100%;border-collapse:collapse;font-size:13px}
th{background:#FAFBFC;font-size:11px;color:#6B7280;font-weight:600;text-align:left;padding:9px 11px;
  border-bottom:1px solid #E5E6EB;white-space:nowrap}
td{padding:10px 11px;border-bottom:1px solid #F0F1F4}
.bar{height:7px;background:#EEF0F3;border-radius:4px;overflow:hidden;min-width:90px}
.bar>i{display:block;height:100%;border-radius:4px}
.dim-row{display:grid;grid-template-columns:96px 1fr 44px;gap:10px;align-items:center;
  padding:7px 0;border-bottom:1px solid #F0F1F4}
.dim-row:last-child{border-bottom:none}
.dim-n{font-size:13px;font-weight:600}
.dim-s{font-size:15px;font-weight:700;text-align:right;font-variant-numeric:tabular-nums}
.dim-b{font-size:11px;color:#6B7280;margin-top:2px}
.sec{font-size:12px;color:#6B7280;font-weight:600;margin:0 0 10px;letter-spacing:.3px}
.risk{border-left:3px solid #C8102E;background:#FDECEF;padding:11px 13px;border-radius:0 8px 8px 0;margin-bottom:9px}
.risk b{color:#8B0C22}
.chain{display:flex;flex-direction:column;gap:8px}
.node{background:#FAFBFC;border:1px solid #E5E6EB;border-radius:9px;padding:11px 13px}
.node-h{font-size:13px;font-weight:650;margin-bottom:4px}
.node-d{font-size:12px;color:#3A424E;line-height:1.65}
.foot{text-align:center;font-size:11px;color:#9AA1AC;margin-top:22px}
@media print{body{background:#fff;padding:0}.card{box-shadow:none;break-inside:avoid}}
"""


def _build_report_html(payload: Dict[str, Any]) -> bytes:
    """深度研判结论 → 可打印 HTML 报告"""
    d = payload.get("data") or {}
    r = d.get("reasoning") or {}
    dims = d.get("dimension_scores") or {}
    details = d.get("dimension_details") or {}
    labels = d.get("dimension_labels") or {}
    quote = d.get("quote") or {}
    val = (d.get("fundamentals") or {}).get("valuation") or {}
    health = (d.get("fundamentals") or {}).get("health") or {}
    moat = (d.get("fundamentals") or {}).get("moat") or {}
    chain = (d.get("news") or {}).get("chain") or {}
    risks = d.get("risk_signals") or []
    methods = d.get("valuation_methods") or []
    news = ((d.get("news") or {}).get("stock_news") or [])[:8]

    def esc(x: Any) -> str:
        return (str(x).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;"))

    dec = (d.get("decision") or "hold").lower()
    dec_txt = {"buy": "买入", "sell": "卖出"}.get(dec, "持有")
    dec_cls = {"buy": "b-buy", "sell": "b-sell"}.get(dec, "b-hold")

    def tone(v: float) -> str:
        return RED if v > 0 else (GREEN if v < 0 else INK3)

    parts: List[str] = []
    parts.append(f"""<!DOCTYPE html><html lang="zh-CN"><head><meta charset="utf-8">
<title>老虎炒股 · {esc(d.get('stock_name') or d.get('stock_code'))} 深度研判报告</title>
<style>{_REPORT_CSS}</style></head><body><div class="wrap">""")

    # 结论横幅
    parts.append(f"""<div class="verdict">
  <div class="lab">深度研判结论 · {esc(d.get('engine') or '')} · 第 {d.get('round_number') or 1} 轮</div>
  <div class="dec"><span class="badge {dec_cls}" style="background:rgba(255,255,255,.22);color:#fff">{esc(dec_txt)}</span>
     {esc(d.get('stock_name') or '')} {esc(d.get('stock_code') or '')}</div>
  <div class="sum">{esc(r.get('summary') or '（无摘要）')}</div>
  <div class="stats">
    <div class="stat"><div class="n">{d.get('confidence') if d.get('confidence') is not None else '—'}</div><div class="l">置信度</div></div>
    <div class="stat"><div class="n">{esc(fmt_num(d.get('weighted_score'), 1))}</div><div class="l">加权综合分</div></div>
    <div class="stat"><div class="n">{esc(fmt_num(quote.get('close'), 2))}</div><div class="l">现价</div></div>
    <div class="stat"><div class="n">{esc(fmt_num(quote.get('change_pct'), 2))}%</div><div class="l">涨跌幅</div></div>
    <div class="stat"><div class="n">{esc(fmt_num(d.get('data_points'), 0))}</div><div class="l">K线样本</div></div>
  </div>
</div>""")

    # 九维评分
    if dims:
        parts.append('<div class="card"><div class="sec">九维框架化评分</div>')
        for k, v in dims.items():
            det = details.get(k) or {}
            basis = (det.get("basis") or [""])[0]
            parts.append(f"""<div class="dim-row">
  <div><div class="dim-n">{esc(labels.get(k) or k)}</div><div class="dim-b">{esc(basis)}</div></div>
  <div class="bar"><i style="width:{max(2, min(100, (v or 0) * 10))}%;background:{BRAND}"></i></div>
  <div class="dim-s" style="color:{BRAND}">{fmt_num(v, 1)}</div>
</div>""")
        parts.append("</div>")

    # 财报
    if val or health or moat:
        parts.append('<div class="card"><div class="sec">财报基本面</div><table>')
        parts.append("<tr><th>指标</th><th>数值</th><th>指标</th><th>数值</th></tr>")
        cells = [
            ("PE(TTM)", val.get("pe_ttm")), ("PB", val.get("pb")),
            ("ROE", (d.get("fundamentals") or {}).get("profitability", {}).get("roe")),
            ("ROIC", (d.get("fundamentals") or {}).get("profitability", {}).get("roic")),
            ("毛利率", (d.get("fundamentals") or {}).get("profitability", {}).get("gross_margin")),
            ("净利率", (d.get("fundamentals") or {}).get("profitability", {}).get("net_margin")),
            ("资产负债率", (d.get("fundamentals") or {}).get("quality", {}).get("debt_ratio")),
            ("财务健康", f"{health.get('score')}/100" if health.get("score") is not None else "—"),
        ]
        for i in range(0, len(cells), 2):
            row = cells[i:i + 2]
            tds = "".join(
                f"<td><b>{esc(k)}</b></td><td>{esc(fmt_num(v, 2))}</td>" for k, v in row
            )
            parts.append(f"<tr>{tds}</tr>")
        parts.append("</table>")
        if moat.get("evidence"):
            parts.append('<div class="sec" style="margin-top:14px">护城河证据链</div>')
            for e in moat["evidence"][:6]:
                parts.append(f'<div class="node-d" style="margin-bottom:5px">· {esc(e)}</div>')
        parts.append("</div>")

    # 风险
    if risks:
        parts.append('<div class="card"><div class="sec">风险信号</div>')
        for s in risks[:8]:
            parts.append(f"""<div class="risk">
  <b>{esc(s.get('signal') or s.get('title') or '风险')}</b>
  <span class="badge b-hold" style="margin-left:6px">{esc(s.get('level') or '')}</span>
  <div class="node-d">{esc(s.get('basis') or s.get('desc') or '')}</div>
</div>""")
        parts.append("</div>")

    # 估值方法
    if methods:
        parts.append('<div class="card"><div class="sec">估值方法匹配</div><table>')
        parts.append("<tr><th>方法</th><th>适用理由</th><th>适用边界</th></tr>")
        for m in methods:
            parts.append(
                f"<tr><td><b>{esc(m.get('method'))}</b></td>"
                f"<td>{esc(m.get('reason'))}</td>"
                f"<td class='sub'>{esc(m.get('not_suitable_for'))}</td></tr>"
            )
        parts.append("</table></div>")

    # 产业链
    nodes = (chain.get("nodes") or []) if chain else []
    if nodes:
        parts.append(f"""<div class="card"><div class="sec">产业链传导
  <span class="sub">{' → '.join(chain.get('themes') or [])} · 方向 {esc(chain.get('direction') or '—')}</span></div>
  <div class="chain">""")
        for n in nodes:
            up = "、".join(n.get("upstream") or [])[:120]
            down = "、".join(n.get("downstream") or [])[:120]
            parts.append(f"""<div class="node">
  <div class="node-h">L{n.get('level')} {esc(n.get('theme'))}
    <span class="badge {'b-buy' if n.get('direction') == '利好' else 'b-sell' if n.get('direction') == '利空' else 'b-hold'}">{esc(n.get('direction') or '')}</span></div>
  <div class="node-d">{esc(n.get('detail') or '')}</div>
  <div class="dim-b" style="margin-top:5px">↑ 受益：{esc(up)}<br>↓ 受影响：{esc(down)}</div>
</div>""")
        parts.append("</div></div>")

    # 新闻
    if news:
        parts.append('<div class="card"><div class="sec">公司新闻</div>')
        for n in news:
            parts.append(f"""<div style="padding:8px 0;border-bottom:1px solid #F0F1F4">
  <div style="font-size:13px">{esc(n.get('title'))}</div>
  <div class="sub" style="margin-top:2px">{esc(str(n.get('date') or '')[:10])} · {esc(n.get('media') or '')}</div>
</div>""")
        parts.append("</div>")

    # 反面证据
    if r.get("opposite_evidence"):
        parts.append(f"""<div class="card"><div class="sec">反面证据</div>
  <div class="node-d">{esc(r.get('opposite_evidence'))}</div></div>""")

    parts.append(f"""<div class="foot">🐯 老虎炒股 · 导出于 {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}
  · 本报告由 AI 辅助生成，仅供研究参考，不构成投资建议</div></div></body></html>""")
    return "".join(parts).encode("utf-8")


# ==================== JSON 全量备份 ====================
async def _build_backup(db: AsyncSession, user_id: int) -> Dict[str, Any]:
    watch = await _collect_watchlist(db, user_id)
    pos = await _collect_positions(db, user_id)
    orders = await _collect_orders(db, user_id)
    ded = await _collect_deductions(db, user_id, limit=200)
    return {
        "meta": {
            "app": "老虎炒股",
            "version": "2.8",
            "exported_at": datetime.now().isoformat(timespec="seconds"),
            "counts": {"watchlist": len(watch), "positions": len(pos),
                       "orders": len(orders), "deductions": len(ded)},
        },
        "watchlist": watch,
        "positions": pos,
        "orders": orders,
        "deductions": ded,
    }


# ==================== 对外接口 ====================
async def export_data(
    db: AsyncSession,
    user_id: int,
    kind: str,
    fmt: str = "csv",
    report_payload: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """
    生成导出文件

    Returns: {"filename": ..., "content_type": ..., "content": bytes}
    """
    kind = (kind or "").lower()
    fmt = (fmt or "csv").lower()
    stamp = _now_str()

    if kind == "watchlist":
        rows = await _collect_watchlist(db, user_id)
        sheets = {"自选股": rows}
        base = f"老虎炒股_自选股_{stamp}"
    elif kind == "trade":
        sheets = {
            "当前持仓": await _collect_positions(db, user_id),
            "委托记录": await _collect_orders(db, user_id),
        }
        base = f"老虎炒股_交易记录_{stamp}"
    elif kind == "backup":
        data = await _build_backup(db, user_id)
        content = json.dumps(data, ensure_ascii=False, indent=2).encode("utf-8")
        return {
            "filename": f"老虎炒股_全量备份_{stamp}.json",
            "content_type": "application/json; charset=utf-8",
            "content": content,
        }
    elif kind == "report":
        payload = report_payload or {}
        if not payload.get("data"):
            raise ValueError("暂无可导出的研判报告，请先运行一次深度研判")
        content = _build_report_html(payload)
        return {
            "filename": f"老虎炒股_研判报告_{stamp}.html",
            "content_type": "text/html; charset=utf-8",
            "content": content,
        }
    elif kind == "bundle":
        from app.services.migration_service import build_migration_bundle

        result = await build_migration_bundle(db, user_id)
        return result
    else:
        raise ValueError(f"不支持的导出类型：{kind}")

    # 空数据也导出（表头齐全的空表 = 可直接当模板用），不报错打断用户
    if fmt == "csv":
        content = _to_csv(sheets)
        return {
            "filename": f"{base}.csv",
            "content_type": "text/csv; charset=utf-8",
            "content": content,
        }
    if fmt == "xlsx":
        content = _to_xlsx(sheets, title=base)
        return {
            "filename": f"{base}.xlsx",
            "content_type": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            "content": content,
        }
    raise ValueError(f"不支持的导出格式：{fmt}")
