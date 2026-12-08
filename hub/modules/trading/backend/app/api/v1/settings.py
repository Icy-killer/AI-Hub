"""
⚙️ 设置管理 API（通用 KV 配置）

    GET    /api/v1/settings            列出全部设置项
    GET    /api/v1/settings/{key}      读取单项
    PUT    /api/v1/settings/{key}      写入单项
    DELETE /api/v1/settings/{key}      删除单项

用途：
    · 情报采集配置（原来改了不保存，现在能存了）
    · 以后任何模块的配置项都能挂上来，配置随数据库迁移
"""

from typing import Any, Dict, Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from app.core.security import get_current_user
from app.models.user import User
from app.schemas.base import APIResponse
from app.services.settings_service import settings_service

router = APIRouter(prefix="/settings", tags=["设置管理"])


class SettingUpdate(BaseModel):
    """设置项写入请求"""

    value: Any = Field(..., description="配置值（任意 JSON 结构）")
    description: Optional[str] = Field(None, description="说明")


@router.get(
    "",
    response_model=APIResponse,
    summary="列出全部设置项",
    description="返回当前用户的设置项 + 全局设置项",
)
async def list_settings(
    current_user: User = Depends(get_current_user),
) -> APIResponse:
    items = await settings_service.list_all(user_id=current_user.id)
    return APIResponse(code=0, message="success", data={"items": items, "count": len(items)})


@router.get(
    "/{key}",
    response_model=APIResponse,
    summary="读取单项设置",
    description="按 key 读取配置；用户级优先于全局级",
)
async def get_setting(
    key: str,
    current_user: User = Depends(get_current_user),
) -> APIResponse:
    value = await settings_service.get(key, default=None, user_id=current_user.id)
    if value is None:
        return APIResponse(code=404, message=f"设置项不存在：{key}", data=None)
    return APIResponse(code=0, message="success", data={"key": key, "value": value})


@router.put(
    "/{key}",
    response_model=APIResponse,
    summary="写入单项设置",
    description="按 key 写入配置（存在则更新，不存在则新建）",
)
async def set_setting(
    key: str,
    payload: SettingUpdate,
    current_user: User = Depends(get_current_user),
) -> APIResponse:
    try:
        out = await settings_service.set(
            key, payload.value,
            user_id=current_user.id,
            description=payload.description,
        )
        return APIResponse(code=0, message="保存成功", data=out)
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"保存失败：{e}")


@router.delete(
    "/{key}",
    response_model=APIResponse,
    summary="删除单项设置",
    description="删除配置项（回退到默认值）",
)
async def delete_setting(
    key: str,
    current_user: User = Depends(get_current_user),
) -> APIResponse:
    ok = await settings_service.delete(key, user_id=current_user.id)
    if not ok:
        # 用户级没有 → 尝试全局级
        ok = await settings_service.delete(key, user_id=None)
    return APIResponse(code=0 if ok else 404,
                      message="已删除" if ok else f"设置项不存在：{key}",
                      data={"deleted": ok})
