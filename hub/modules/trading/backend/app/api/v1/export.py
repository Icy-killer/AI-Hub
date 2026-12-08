"""
📤 一键导出 API

    GET /api/v1/export/kinds              可导出的类型与格式
    GET /api/v1/export/{kind}?format=xxx  下载文件（csv / xlsx / html / json）
    GET /api/v1/export/report/latest      最近一次深度研判 → HTML 报告
"""

import urllib.parse
from typing import Any, Dict, Optional

from fastapi import APIRouter, Depends, Query
from fastapi.responses import Response
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.security import get_current_user
from app.models.user import User
from app.schemas.base import APIResponse
from app.services.export_service import EXPORT_KINDS, export_data

router = APIRouter(prefix="/export", tags=["一键导出"])


@router.get(
    "/kinds",
    response_model=APIResponse,
    summary="可导出类型清单",
    description="返回导出中心支持的数据类型、格式与当前数据量，前端据此渲染导出面板",
)
async def export_kinds(
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> APIResponse:
    counts = await _count_all(db, current_user.id)
    kinds = {}
    for key, k in EXPORT_KINDS.items():
        item = dict(k)
        item["count"] = counts.get(key, 0)
        item["count_label"] = {
            "watchlist": f"{counts.get('watchlist', 0)} 只自选股",
            "trade": f"{counts.get('positions', 0)} 笔持仓 / {counts.get('orders', 0)} 笔委托",
            "report": f"{counts.get('deductions', 0)} 条研判记录",
            "backup": f"共 {sum(counts.values())} 条记录",
        }.get(key, "")
        kinds[key] = item
    return APIResponse(code=0, message="success", data={"kinds": kinds})


async def _count_all(db: AsyncSession, user_id: int) -> Dict[str, int]:
    """统计各数据集条数（导出面板预览用）"""
    from sqlalchemy import func, select

    from app.models.llm_decision import LLMDecision
    from app.models.trade_order import TradeOrder
    from app.models.trade_position import TradePosition
    from app.models.watchlist import Watchlist

    out = {}
    for key, model in (("watchlist", Watchlist), ("positions", TradePosition),
                       ("orders", TradeOrder), ("deductions", LLMDecision)):
        try:
            n = await db.execute(
                select(func.count()).select_from(model).where(model.user_id == user_id)
            )
            out[key] = int(n.scalar() or 0)
        except Exception:
            out[key] = 0
    return out


@router.get(
    "/report/latest",
    summary="最近一次深度研判报告（HTML）",
    description="读取数据库中最近一条深度研判记录，生成可打印的 HTML 报告",
)
async def export_latest_report(
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> Response:
    from sqlalchemy import select

    from app.models.llm_decision import LLMDecision
    from app.services.export_service import _build_report_html

    rows = await db.execute(
        select(LLMDecision).order_by(LLMDecision.id.desc()).limit(1)
    )
    d = rows.scalars().first()
    if not d:
        return Response(
            content="<!doctype html><meta charset='utf-8'><body style='font-family:-apple-system;padding:40px'>"
                    "<h2>暂无可导出的研判报告</h2><p>请先在「深度研判」页运行一次研判。</p>",
            media_type="text/html; charset=utf-8",
            headers={"Content-Disposition": 'inline; filename="report.html"'},
        )

    payload: Dict[str, Any] = {
        "data": {
            "stock_code": d.stock_code,
            "stock_name": d.stock_code,
            "decision": d.decision,
            "confidence": d.confidence,
            "engine": d.engine,
            "round_number": d.round_number,
            "weighted_score": None,
            "reasoning": _safe_reasoning(d.reasoning),
            "dimension_scores": d.dimension_scores or {},
            "dimension_details": {},
            "dimension_labels": {},
        }
    }
    html = _build_report_html(payload)
    return Response(
        content=html,
        media_type="text/html; charset=utf-8",
        headers={"Content-Disposition": 'inline; filename="tigerquant_report.html"'},
    )


def _safe_reasoning(reasoning: Any) -> Dict[str, Any]:
    import json

    if isinstance(reasoning, dict):
        return reasoning
    try:
        return json.loads(reasoning) if reasoning else {}
    except Exception:
        return {"summary": str(reasoning or "")}


@router.post(
    "/report",
    summary="导出指定的深度研判结果（HTML）",
    description="前端把当前研判结果（含新闻 / 产业链 / 财报）整体提交，生成可打印报告",
)
async def export_report_payload(
    payload: Dict[str, Any],
    current_user: User = Depends(get_current_user),
) -> Response:
    from app.services.export_service import _build_report_html

    data = (payload or {}).get("data")
    if not data:
        return Response(
            content="缺少研判数据",
            status_code=400,
            media_type="text/plain; charset=utf-8",
        )
    try:
        html = _build_report_html(payload)
    except Exception as e:
        return Response(
            content=f"报告生成失败：{e}",
            status_code=500,
            media_type="text/plain; charset=utf-8",
        )
    name = f"老虎炒股_研判报告_{data.get('stock_code') or ''}.html"
    quoted = urllib.parse.quote(name)
    return Response(
        content=html,
        media_type="text/html; charset=utf-8",
        headers={
            "Content-Disposition": f"attachment; filename*=UTF-8''{quoted}",
            "Content-Length": str(len(html)),
        },
    )


@router.get(
    "/{kind}",
    summary="导出数据文件",
    description=(
        "kind: watchlist（自选股）/ trade（持仓+委托）/ report（研判报告）/ backup（全量备份）"
        "<br>format: csv / xlsx / html / json"
    ),
)
async def export_file(
    kind: str,
    format: str = Query("csv", description="导出格式：csv / xlsx / html / json"),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> Response:
    user_id = current_user.id

    report_payload = None
    if kind == "report":
        report_payload = await _latest_report_payload(db)

    try:
        result = await export_data(
            db=db, user_id=user_id, kind=kind, fmt=format, report_payload=report_payload
        )
    except ValueError as e:
        return Response(
            content=str(e),
            status_code=400,
            media_type="text/plain; charset=utf-8",
        )
    except Exception as e:
        return Response(
            content=f"导出失败：{e}",
            status_code=500,
            media_type="text/plain; charset=utf-8",
        )

    filename = result["filename"]
    quoted = urllib.parse.quote(filename)
    return Response(
        content=result["content"],
        media_type=result["content_type"],
        headers={
            "Content-Disposition": f"attachment; filename*=UTF-8''{quoted}",
            "Content-Length": str(len(result["content"])),
        },
    )


async def _latest_report_payload(db) -> Dict[str, Any]:
    from sqlalchemy import select

    from app.models.llm_decision import LLMDecision

    rows = await db.execute(
        select(LLMDecision).order_by(LLMDecision.id.desc()).limit(1)
    )
    d = rows.scalars().first()
    if not d:
        return {}
    return {
        "data": {
            "stock_code": d.stock_code,
            "stock_name": d.stock_code,
            "decision": d.decision,
            "confidence": d.confidence,
            "engine": d.engine,
            "round_number": d.round_number,
            "reasoning": _safe_reasoning(d.reasoning),
            "dimension_scores": d.dimension_scores or {},
            "dimension_details": {},
            "dimension_labels": {},
        }
    }
