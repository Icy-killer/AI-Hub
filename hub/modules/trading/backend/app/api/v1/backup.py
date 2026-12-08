"""
💾 备份管理 API（v3.4.1）

    GET  /api/v1/backup/status          备份状态 + 数据库健康自检
    GET  /api/v1/backup/list            历史备份列表
    POST /api/v1/backup/run             立即备份一次
    POST /api/v1/backup/restore         从某份备份恢复
"""

from typing import Optional

from fastapi import APIRouter, Body, Depends
from pydantic import BaseModel, Field

from app.core.security import get_current_user
from app.models.user import User
from app.schemas.base import APIResponse
from app.services.backup_service import backup_service

router = APIRouter(prefix="/backup", tags=["备份管理"])


class RestoreRequest(BaseModel):
    name: str = Field(..., description="备份文件名（如 ai_trader.db.20261104-120000.auto.bak）")


@router.get(
    "/status",
    response_model=APIResponse,
    summary="备份状态",
    description="返回数据库大小、备份份数与健康自检结果",
)
async def backup_status(
    current_user: User = Depends(get_current_user),
) -> APIResponse:
    try:
        hc = backup_service.health_check()
        return APIResponse(code=0, message="success", data=hc)
    except Exception as e:
        return APIResponse(code=500, message=f"读取失败: {str(e)}", data=None)


@router.get(
    "/list",
    response_model=APIResponse,
    summary="历史备份列表",
)
async def backup_list(
    current_user: User = Depends(get_current_user),
) -> APIResponse:
    try:
        items = backup_service.list_backups()
        return APIResponse(code=0, message="success", data={"items": items, "total": len(items)})
    except Exception as e:
        return APIResponse(code=500, message=f"读取失败: {str(e)}", data=None)


@router.post(
    "/run",
    response_model=APIResponse,
    summary="立即备份",
)
async def backup_run(
    current_user: User = Depends(get_current_user),
) -> APIResponse:
    try:
        r = await backup_service.backup(tag="manual")
        return APIResponse(code=0 if r.get("ok") else 500, message=r.get("message", ""), data=r)
    except Exception as e:
        return APIResponse(code=500, message=f"备份失败: {str(e)}", data=None)


@router.post(
    "/restore",
    response_model=APIResponse,
    summary="从备份恢复",
    description="用指定备份覆盖当前数据库（恢复前会先给当前库做一份 before-restore 备份）",
)
async def backup_restore(
    payload: RestoreRequest = Body(...),
    current_user: User = Depends(get_current_user),
) -> APIResponse:
    try:
        r = backup_service.restore(payload.name)
        return APIResponse(code=0 if r.get("ok") else 400, message=r.get("message", ""), data=r)
    except Exception as e:
        return APIResponse(code=500, message=f"恢复失败: {str(e)}", data=None)
