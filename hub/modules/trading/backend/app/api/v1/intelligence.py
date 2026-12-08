"""
情报事件 API 路由模块

提供情报事件流查询和采集配置管理接口。
数据来源：五源数据采集中心（宏观、新闻、公告、资金流向、技术信号）
去重机制：Redis 布隆过滤器防止重复采集。
"""

from typing import Optional

from fastapi import APIRouter, Depends, Query, Path

from app.schemas.intelligence import (
    IntelligenceEventResponse,
    IntelligenceEventListResponse,
    IntelligenceConfigUpdate,
    IntelligenceConfigResponse,
)
from app.schemas.base import APIResponse, SourceType
from app.services.intelligence_service import IntelligenceService

router = APIRouter(prefix="/intelligence", tags=["情报事件流"])


@router.get(
    "/events",
    response_model=APIResponse[IntelligenceEventListResponse],
    summary="获取情报事件列表",
    description="查询采集到的所有情报事件，支持按来源类型和严重程度筛选",
)
async def get_events(
    source_type: Optional[SourceType] = Query(None, description="数据来源类型筛选"),
    min_impact: Optional[float] = Query(None, ge=0, le=10, description="最低影响评分（0-10）"),
    page: int = Query(1, ge=1, description="页码"),
    page_size: int = Query(20, ge=1, le=100, description="每页数量"),
    service: IntelligenceService = Depends(lambda: IntelligenceService()),
) -> APIResponse:
    """
    获取情报事件列表

    - **source_type**: 数据来源类型筛选（可选）
    - **min_impact**: 最低影响评分（可选，0-10）
    - **page**: 页码（默认1）
    - **page_size**: 每页数量（默认20，最大100）

    返回所有采集到的情报事件，按时间倒序排列。
    可用于实时监控面板、智能筛选引擎的初筛条件。
    """
    try:
        events, total = await service.list_events(
            source_type=source_type,
            min_impact=min_impact,
            page=page,
            page_size=page_size,
        )
        return APIResponse(
            code=0,
            message="success",
            data=IntelligenceEventListResponse(events=events, total=total),
        )
    except Exception as e:
        return APIResponse(code=500, message=f"获取事件列表失败: {str(e)}", data=None)


@router.get(
    "/collector/status",
    response_model=APIResponse,
    summary="采集器状态",
    description="情报采集器的运行状态（是否在跑、上次采集时间、累计条数、错误信息）",
)
async def get_collector_status() -> APIResponse:
    """采集器状态"""
    from app.services.intelligence_collector import intelligence_collector

    return APIResponse(code=0, message="success", data=intelligence_collector.status())


@router.post(
    "/collector/run",
    response_model=APIResponse,
    summary="立即采集一轮",
    description="手动触发一次情报采集（用于测试或需要立刻刷新时）",
)
async def run_collector_now() -> APIResponse:
    """立即采集"""
    from app.services.intelligence_collector import intelligence_collector

    result = await intelligence_collector.collect_once()
    return APIResponse(
        code=0 if result.get("ok") else 500,
        message=result.get("message", ""),
        data=result,
    )


@router.get(
    "/events/config",
    response_model=APIResponse[IntelligenceConfigResponse],
    summary="获取采集配置",
    description="查询当前情报数据采集的配置参数",
)
async def get_fetch_config(
    service: IntelligenceService = Depends(lambda: IntelligenceService()),
) -> APIResponse:
    """
    获取采集配置

    返回当前的启用的数据源类型和采集间隔设置。
    """
    try:
        config = await service.get_config()
        return APIResponse(code=0, message="success", data=config)
    except Exception as e:
        return APIResponse(code=500, message=f"获取配置失败: {str(e)}", data=None)


@router.put(
    "/events/config",
    response_model=APIResponse[IntelligenceConfigResponse],
    summary="更新采集配置",
    description="修改情报数据采集的启用类型和采集间隔",
)
async def update_fetch_config(
    config_data: IntelligenceConfigUpdate,
    service: IntelligenceService = Depends(lambda: IntelligenceService()),
) -> APIResponse:
    """
    更新采集配置

    - **enabled_sources**: 启用的数据源类型列表（可选）
    - **fetch_interval_minutes**: 采集间隔分钟数（可选，1-60）

    修改后，定时采集器会在下一个周期生效。
    """
    try:
        config = await service.update_config(config_data)
        return APIResponse(code=0, message="配置已更新", data=config)
    except Exception as e:
        return APIResponse(code=500, message=f"更新配置失败: {str(e)}", data=None)


@router.get(
    "/events/{event_id}",
    response_model=APIResponse[IntelligenceEventResponse],
    summary="获取单个情报事件详情",
    description="查询指定情报事件的完整内容",
)
async def get_event_detail(
    event_id: int = Path(..., ge=1, description="事件ID"),
    service: IntelligenceService = Depends(lambda: IntelligenceService()),
) -> APIResponse:
    """
    获取情报事件详情

    - **event_id**: 事件ID

    返回单个情报事件的完整内容，包括 raw_url、related_stocks 等详细信息。
    """
    try:
        event = await service.get_event(event_id)
        if not event:
            return APIResponse(code=404, message="事件不存在", data=None)
        return APIResponse(code=0, message="success", data=event)
    except Exception as e:
        return APIResponse(code=500, message=f"获取事件详情失败: {str(e)}", data=None)
