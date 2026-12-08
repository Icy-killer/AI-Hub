"""
🤖 LLM 引擎管理 API（v3.4）

    GET    /api/v1/llm-providers            列出自定义引擎
    GET    /api/v1/llm-providers/presets    类型预设（表单提示）
    POST   /api/v1/llm-providers            新增引擎
    PUT    /api/v1/llm-providers/{id}       修改引擎
    DELETE /api/v1/llm-providers/{id}       删除引擎
    POST   /api/v1/llm-providers/{id}/probe 探活
"""

from typing import Any, Dict, Optional

from fastapi import APIRouter, Body, Depends, Path
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.security import get_current_user
from app.models.user import User
from app.schemas.base import APIResponse
from app.services.llm_provider_service import llm_provider_service

router = APIRouter(prefix="/llm-providers", tags=["LLM 引擎管理"])


class ProviderCreate(BaseModel):
    """新增引擎"""

    name: str = Field(..., description="显示名，如 我的DeepSeek")
    provider: str = Field("openai", description="类型：openai / ollama / anthropic")
    base_url: str = Field("", description="接口地址")
    model: str = Field(..., description="模型名")
    api_key: str = Field("", description="API Key")
    enabled: bool = Field(True, description="是否启用")
    priority: int = Field(10, description="优先级，小的优先")


class ProviderUpdate(BaseModel):
    """修改引擎（api_key 留空表示不改）"""

    name: Optional[str] = None
    provider: Optional[str] = None
    base_url: Optional[str] = None
    model: Optional[str] = None
    api_key: Optional[str] = None
    enabled: Optional[bool] = None
    priority: Optional[int] = None


@router.get(
    "",
    response_model=APIResponse,
    summary="列出自定义 LLM 引擎",
    description="返回用户录入的所有自定义引擎（密钥脱敏）",
)
async def list_providers(
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> APIResponse:
    try:
        items = await llm_provider_service.list_providers(db=db)
        return APIResponse(code=0, message="success", data={"items": items, "total": len(items)})
    except Exception as e:
        return APIResponse(code=500, message=f"读取失败: {str(e)}", data=None)


@router.get(
    "/presets",
    response_model=APIResponse,
    summary="引擎类型预设",
    description="返回各类型引擎的填写提示（地址样例、说明）",
)
async def get_presets(
    current_user: User = Depends(get_current_user),
) -> APIResponse:
    return APIResponse(code=0, message="success", data=await llm_provider_service.presets())


@router.post(
    "",
    response_model=APIResponse,
    summary="新增 LLM 引擎",
    description="录入一个新的模型引擎（名称/类型/地址/模型名/Key）",
)
async def create_provider(
    payload: ProviderCreate,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> APIResponse:
    try:
        out = await llm_provider_service.create(payload.model_dump(), db=db)
        return APIResponse(code=0, message=f"已添加引擎「{out['name']}」", data=out)
    except ValueError as e:
        return APIResponse(code=400, message=str(e), data=None)
    except Exception as e:
        return APIResponse(code=500, message=f"添加失败: {str(e)}", data=None)


@router.put(
    "/{pid}",
    response_model=APIResponse,
    summary="修改 LLM 引擎",
)
async def update_provider(
    pid: int = Path(..., ge=1, description="引擎ID"),
    payload: ProviderUpdate = Body(...),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> APIResponse:
    try:
        out = await llm_provider_service.update(pid, payload.model_dump(exclude_unset=True), db=db)
        return APIResponse(code=0, message="已保存", data=out)
    except ValueError as e:
        return APIResponse(code=400, message=str(e), data=None)
    except Exception as e:
        return APIResponse(code=500, message=f"保存失败: {str(e)}", data=None)


@router.delete(
    "/{pid}",
    response_model=APIResponse,
    summary="删除 LLM 引擎",
)
async def delete_provider(
    pid: int = Path(..., ge=1, description="引擎ID"),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> APIResponse:
    try:
        ok = await llm_provider_service.delete(pid, db=db)
        return APIResponse(code=0 if ok else 404,
                          message="已删除" if ok else "引擎不存在",
                          data={"deleted": ok})
    except Exception as e:
        return APIResponse(code=500, message=f"删除失败: {str(e)}", data=None)


@router.post(
    "/{pid}/probe",
    response_model=APIResponse,
    summary="探活 LLM 引擎",
    description="真实调用接口检查连通性，并返回该服务可用的模型列表",
)
async def probe_provider(
    pid: int = Path(..., ge=1, description="引擎ID"),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> APIResponse:
    try:
        out = await llm_provider_service.probe(pid, db=db)
        return APIResponse(code=0 if out.get("ok") else 200, message=out.get("message", ""), data=out)
    except ValueError as e:
        return APIResponse(code=404, message=str(e), data=None)
    except Exception as e:
        return APIResponse(code=500, message=f"探活失败: {str(e)}", data=None)
