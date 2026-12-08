"""
📚 元信息 API（文档中心数据源）

    GET /api/v1/meta/info              运行时信息（版本/端口/数据目录/引擎状态）
    GET /api/v1/meta/requirements      需求项全清单（分组 + 统计）
    GET /api/v1/meta/routes            API 路由全清单（从 OpenAPI 规格提取）
    GET /api/v1/meta/openapi           原始 OpenAPI JSON 规格
    GET /api/v1/meta/overview          文档中心聚合数据（前端一次拉全）
"""

import os
from typing import Any, Dict, List

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse

from app.core.config import settings
from app.schemas.base import APIResponse
from app.services.requirements_service import APP_VERSION, grouped, stats

try:
    from app.services.llm_engine import dispatcher
except Exception:            # 引擎模块加载失败也不该让 meta 接口挂掉
    dispatcher = None        # type: ignore

router = APIRouter(prefix="/meta", tags=["元信息与文档"])


# ==================== 运行时信息 ====================
@router.get(
    "/info",
    response_model=APIResponse,
    summary="运行时信息",
    description="返回 APP 版本、端口、数据目录、LLM 引擎配置状态等运行时信息",
)
async def meta_info(request: Request) -> APIResponse:
    from app.core.paths import data_dir, web_dir

    # ★ 迁入工作台后：引擎配置**全部来自工作台**，本模块不读 .env、不持密钥。
    engines = []
    local_model = ""
    local_base = ""
    cloud_models: List[Dict[str, Any]] = []
    try:
        from app.services import hub_ai

        rt = hub_ai.get_runtime_sync()
        if rt:
            for i, e in enumerate(rt.get("engines") or [], 1):
                url = str(e.get("base_url") or "")
                is_local = ("127.0.0.1" in url or "localhost" in url)
                if is_local:
                    local_model = e.get("model") or ""
                    local_base = url
                else:
                    cloud_models.append({
                        "slot": len(cloud_models) + 1,
                        "name": e.get("label") or f"在线模型 {len(cloud_models) + 1}",
                        "model": e.get("model"),
                        # ★ 只显示「工作台托管」，不显示任何密钥
                        "key": "工作台托管",
                        "available": bool(e.get("available")),
                    })
    except Exception:
        pass

    return APIResponse(
        code=0,
        message="success",
        data={
            "app": "炒股策略",
            "version": APP_VERSION,
            "api_version": settings.APP_NAME,
            "api_prefix": settings.API_PREFIX,
            "data_dir": str(data_dir()),
            "web_dir": str(web_dir()),
            "is_frozen": bool(getattr(__import__("sys"), "frozen", False)),
            "local_single_user": settings.LOCAL_SINGLE_USER_MODE,
            "default_user": settings.LOCAL_DEFAULT_USERNAME,
            "routing_mode": settings.LLM_ROUTING_MODE,
            # ★ 模型清单：本地模型 + 工作台下发的在线模型
            "models": [
                {
                    "key": "local",
                    "name": "本地模型",
                    "role": "local",
                    "model": local_model or "（工作台未下发）",
                    "base_url": local_base or "（工作台未下发）",
                    "provider": "工作台",
                }
            ] + [
                {
                    "key": f"cloud_{c.get('slot')}",
                    "name": c.get("name"),
                    "role": "cloud",
                    "model": c.get("model"),
                    "base_url": "",
                    "provider": "工作台",
                }
                for c in cloud_models
            ],
            "local_llm": {
                "provider": "工作台",
                "base_url": local_base or "（工作台未下发）",
                "model": local_model or "（工作台未下发）",
                "enabled": settings.LOCAL_MODEL_ENABLED,
                "name": "本地模型",
                # ★ 配置来源：工作台统一模型配置
                "source": getattr(
                    getattr(dispatcher, "local_engine", None), "source", "工作台"),
            },
            "cloud_llm": {
                "api_url": "",
                "default_model": "",
                "engines": cloud_models,
                "engine_count": len(cloud_models),
                "source": "工作台统一模型配置",
            },
            "market_source": settings.MARKET_DATA_SOURCE,
            "risk": {
                "max_position_ratio": settings.DEFAULT_MAX_POSITION_RATIO,
                "max_daily_loss_ratio": settings.MAX_DAILY_LOSS_RATIO,
                "max_total_exposure": settings.MAX_TOTAL_EXPOSURE,
                "commission_rate": settings.COMMISSION_RATE,
                "stamp_tax_rate": settings.STAMP_TAX_RATE,
            },
            "port": os.environ.get("TQ_PORT", "8910"),
        },
    )


# ==================== 需求清单 ====================
@router.get(
    "/requirements",
    response_model=APIResponse,
    summary="需求项全清单",
    description="返回老虎炒股全部需求项（按模块分组，含验收口径与引入版本）",
)
async def meta_requirements() -> APIResponse:
    return APIResponse(
        code=0,
        message="success",
        data={"groups": grouped(), "stats": stats()},
    )


# ==================== API 路由清单 ====================
def _extract_routes(spec: Dict[str, Any]) -> List[Dict[str, Any]]:
    """从 OpenAPI 规格提取路由清单（按 tag 分组，保留 summary）"""
    out: List[Dict[str, Any]] = []
    for path, methods in (spec.get("paths") or {}).items():
        for method, op in (methods or {}).items():
            if method.lower() not in ("get", "post", "put", "delete", "patch"):
                continue
            tags = op.get("tags") or ["未分类"]
            out.append({
                "method": method.upper(),
                "path": path,
                "summary": op.get("summary") or "",
                "description": (op.get("description") or "")[:200],
                "tag": tags[0],
                "params": [
                    {
                        "name": p.get("name"),
                        "in": p.get("in"),
                        "required": bool(p.get("required")),
                        "type": (p.get("schema") or {}).get("type"),
                    }
                    for p in (op.get("parameters") or [])
                ],
            })
    out.sort(key=lambda r: (r["tag"], r["path"], r["method"]))
    return out


@router.get(
    "/routes",
    response_model=APIResponse,
    summary="API 路由全清单",
    description="返回当前服务暴露的全部接口路径、方法、摘要与参数",
)
async def meta_routes(request: Request) -> APIResponse:
    spec = request.app.openapi()
    routes = _extract_routes(spec)
    by_tag: Dict[str, int] = {}
    for r in routes:
        by_tag[r["tag"]] = by_tag.get(r["tag"], 0) + 1
    return APIResponse(
        code=0,
        message="success",
        data={
            "total": len(routes),
            "by_tag": by_tag,
            "routes": routes,
        },
    )


@router.get(
    "/openapi",
    summary="原始 OpenAPI 规格",
    description="返回 FastAPI 自动生成的 OpenAPI JSON 规格（可直接给 Swagger/Postman）",
)
async def meta_openapi(request: Request) -> JSONResponse:
    return JSONResponse(request.app.openapi())


# ==================== 聚合 ====================
@router.get(
    "/overview",
    response_model=APIResponse,
    summary="文档中心聚合数据",
    description="一次性返回需求清单 + 路由清单 + 运行时信息，供前端文档中心渲染",
)
async def meta_overview(request: Request) -> APIResponse:
    spec = request.app.openapi()
    routes = _extract_routes(spec)
    by_tag: Dict[str, int] = {}
    for r in routes:
        by_tag[r["tag"]] = by_tag.get(r["tag"], 0) + 1
    return APIResponse(
        code=0,
        message="success",
        data={
            "version": APP_VERSION,
            "requirements": {"groups": grouped(), "stats": stats()},
            "routes": {"total": len(routes), "by_tag": by_tag, "items": routes},
        },
    )
