"""
股票搜索 API 路由模块

v2.5 关键改动 —— **零等待搜索**：
    旧链路：每次输入 → 后端搜索 → 首次要建 5578 只索引（5-10 秒）→ 用户干等
    新链路：/search/snapshot 一次下发全量符号表 → 前端内存建索引 → 输入即匹配（< 5ms）

    /search/stocks  保留，作为本地未命中时的远程兜底（腾讯 smartbox，0.1s）
    /search/normalize  代码归一化（补全标准格式 + 名称）
"""

from typing import Optional

from fastapi import APIRouter, Query

from app.schemas.base import APIResponse
from app.services.search_service import normalize_code, symbol_service

router = APIRouter(prefix="/search", tags=["股票搜索"])


@router.get(
    "/snapshot",
    summary="全量符号表快照（前端本地建索引，零等待搜索）",
    description=(
        "一次性下发 A 股 + 港股全量符号表（代码/名称/拼音首字母/全拼/市场），"
        "前端在内存中建索引后即可本地即时匹配，无需每次请求后端。"
    ),
)
async def get_snapshot(
    refresh: bool = Query(False, description="强制重建快照（调试用）"),
) -> APIResponse:
    """
    返回符号表快照。

    - `ready=false` 表示后台还在构建，前端可先展示"加载中"并稍后重试
    - `items` 数组元素：{code, symbol, name, pinyin, initials, market}
    """
    try:
        symbols = await symbol_service.get_symbols(force=refresh)
        if not symbols:
            return APIResponse(
                code=202,
                message="股票索引正在构建中（约需 5-10 秒），请稍候重试",
                data={"items": [], "total": 0, "ready": False},
            )

        # 只下发搜索必需字段，压缩体积（pinyin_parts 不下发，前端用 initials/pinyin 匹配）
        items = [
            {
                "c": s["code"],
                "s": s["symbol"],
                "n": s["name"],
                "p": s.get("pinyin", ""),
                "i": s.get("initials", ""),
                "m": s.get("market", ""),
            }
            for s in symbols
        ]
        return APIResponse(
            code=0,
            message="success",
            data={"items": items, "total": len(items), "ready": True},
        )
    except Exception as e:
        return APIResponse(code=500, message=f"快照获取失败: {str(e)}", data=None)


@router.get(
    "/stocks",
    summary="模糊搜索股票（远程兜底）",
    description="本地快照未命中时使用；支持代码前缀、名称子串、拼音首字母、拼音全拼",
)
async def search_stocks(
    q: str = Query(..., min_length=1, description="关键词：代码/名称/拼音首字母"),
    limit: int = Query(15, ge=1, le=50, description="返回条数"),
) -> APIResponse:
    """
    模糊搜索股票

    匹配优先级：
        1. 代码完全匹配   600519
        2. 代码前缀匹配   600 / 6005
        3. 拼音完全匹配   gzmt
        4. 拼音前缀匹配   gz / guizhou
        5. 名称包含       茅台

    返回：[{code, name, pinyin, short_pinyin, market}]
    """
    try:
        symbols = await symbol_service.get_symbols()
        if not symbols:
            return APIResponse(
                code=202,
                message="股票索引正在构建中（约需 5-10 秒），请稍候重试",
                data={"items": [], "total": 0, "query": q, "indexing": True},
            )

        results = await symbol_service.search(q, limit=limit)
        # 本地没匹配到 → 远程兜底（覆盖新上市/冷门标的）
        if not results:
            remote = await symbol_service.search_remote(q, limit=limit)
            results = remote

        return APIResponse(
            code=0,
            message="success",
            data={"items": results, "total": len(results), "query": q, "indexing": False},
        )
    except Exception as e:
        return APIResponse(code=500, message=f"搜索失败: {str(e)}", data=None)


@router.get(
    "/normalize",
    summary="代码归一化",
    description="把任意写法的股票代码转成标准格式，并附带名称",
)
async def normalize(
    code: str = Query(..., description="任意格式的股票代码"),
) -> APIResponse:
    """
    代码归一化

    支持输入：
        600519 / 600519.SH / 600519.sh / sh600519 / SH600519
        00700 / 00700.HK / hk00700 / 700
        AAPL / aapl

    返回：{code: 标准代码, name: 名称, market: 市场, valid: 是否有效}
    """
    std, prefix = normalize_code(code)
    name = None
    exists = False

    if std:
        # 尝试从符号表取名称
        symbols = await symbol_service.get_symbols()
        pure = std.split(".")[0]
        for s in symbols:
            if s["symbol"] == pure:
                name = s["name"]
                exists = True
                break

        if not exists and prefix in ("hk", "us"):
            # 港美股如果没有在快照里，尝试拉一次实时行情验证
            from app.services.market_service import MarketService

            quote = await MarketService().get_quote(std)
            if quote:
                name = quote.get("stock_name")
                exists = True

    return APIResponse(
        code=0,
        message="success",
        data={
            "input": code,
            "code": std,
            "market": prefix,
            "name": name,
            "valid": bool(std and exists),
            "exists": exists,
        },
    )
