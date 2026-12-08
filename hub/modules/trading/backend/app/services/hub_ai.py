"""工作台统一模型配置客户端（迁入工作台版）。

**所有模块都用这一个入口拿模型配置**，不再各自在 .env 里写死
base_url / model / key。

    工作台 (8900)                     本模块
    ┌────────────────────┐           ┌────────────────────┐
    │ /api/ai/runtime    │◄──────────│ hub_ai.get_runtime()│
    │  返回 local/cloud   │           │ 缓存 + 自动刷新     │
    │  已配好的引擎        │           └────────────────────┘
    │ /api/ai/chat       │◄──────────│ hub_ai.chat(...)     │
    │  工作台代发请求      │           │ 不自己拿密钥        │
    └────────────────────┘           └────────────────────┘

要点：
  - **密钥永远不经过本模块**。工作台只给「环境变量名」和「是否就绪」，
    真发请求时走工作台的 /api/ai/chat，由它代发。
  - 工作台连不上时**明确报错**，不偷偷用本地写死的配置（铁律 3）。
  - 缓存 30 秒，避免每次调用都打工作台。
"""
from __future__ import annotations

import logging
import os
import time
from typing import Any, Dict, List, Optional, Tuple

import httpx

logger = logging.getLogger(__name__)

# 工作台地址：从环境变量取，默认 127.0.0.1:8900
HUB_BASE = os.environ.get("AIHUB_BASE_URL", "http://127.0.0.1:8900")
RUNTIME_PATH = "/api/ai/runtime"
CHAT_PATH = "/api/ai/chat"

_CACHE_TTL = 30.0
_cache: Dict[str, Any] = {"at": 0.0, "data": None}


async def get_runtime(force: bool = False) -> Optional[Dict[str, Any]]:
    """拿工作台当前的模型配置。

    返回结构（节选）：
        {
          "route": "lmstudio",
          "local":  {"id","base_url","model","available","api_key_env","has_key",...},
          "cloud":  {...},
          "engines": [{"id","label","model","base_url","available","is_route"}, ...]
        }

    工作台不可用时返回 ``None``（调用方应给出明确错误）。

    ★ 超时说明：``/api/ai/runtime`` 会对每个 provider 做一次探活
      （最多 4 个引擎 × 几秒），所以**首次调用可能超过 4 秒**。
      这里给 15 秒，避免刚启动时因为「探活还没跑完」而误判成工作台没开。
    """
    now = time.time()
    if (not force and _cache["data"] is not None
            and now - _cache["at"] < _CACHE_TTL):
        return _cache["data"]

    try:
        async with httpx.AsyncClient(timeout=15.0) as client:
            r = await client.get(f"{HUB_BASE}{RUNTIME_PATH}")
            r.raise_for_status()
            data = r.json()
    except Exception as e:                       # 工作台没开/网络问题
        logger.warning("取工作台模型配置失败：%s（base=%s）", e, HUB_BASE)
        print(f"[AI] 取工作台模型配置失败：{e}（base={HUB_BASE}）")
        _cache["at"] = 0.0
        _cache["data"] = None
        return None

    _cache["at"] = now
    _cache["data"] = data
    return data


def get_runtime_sync(force: bool = False) -> Optional[Dict[str, Any]]:
    """同步版本（给需要同步读配置的场合用，如槽位清单渲染）。

    拿不到就返回 None（**不缓存失败结果**）。
    """
    now = time.time()
    if (not force and _cache["data"] is not None
            and now - _cache["at"] < _CACHE_TTL):
        return _cache["data"]
    try:
        with httpx.Client(timeout=4.0) as client:
            r = client.get(f"{HUB_BASE}{RUNTIME_PATH}")
            r.raise_for_status()
            data = r.json()
    except Exception as e:
        logger.debug("取工作台模型配置失败：%s", e)
        return None
    _cache["at"] = now
    _cache["data"] = data
    return data


async def get_engine(role: str = "local") -> Optional[Dict[str, Any]]:
    """按用途拿引擎配置。

    role: ``local``（快速筛选/盘中推演）或 ``cloud``（深度研报）。
    """
    rt = await get_runtime()
    if not rt:
        return None
    eng = rt.get(role)
    if not eng or not eng.get("configured"):
        return None
    return eng


async def chat(prompt: str, *, system: str = "", role: str = "local",
               temperature: float = 0.3, max_tokens: int = 2048,
               provider_id: str | None = None,
               ) -> Tuple[str, Dict[str, Any]]:
    """通过工作台调用大模型。

    走 ``POST /api/ai/chat``，由工作台路由到合适的引擎并注入密钥。

    Args:
        prompt: 用户提示词
        system: 系统提示词
        role: ``local`` / ``cloud`` —— 按用途选工作台下发的槽位
        provider_id: **指定**某个引擎 id（不指定就按 role 用槽位）

    返回 ``(文本, 元信息)``。工作台不可用时抛 ``RuntimeError``。
    """
    messages: List[Dict[str, str]] = []
    if system:
        messages.append({"role": "system", "content": system})
    messages.append({"role": "user", "content": prompt})

    body: Dict[str, Any] = {
        "messages": messages,
        "temperature": temperature,
        "max_tokens": max_tokens,
    }
    # 指定用途：local / cloud
    if provider_id:
        body["provider_id"] = provider_id
    else:
        rt = await get_runtime()
        if rt:
            eng = rt.get(role) or {}
            if eng.get("id"):
                body["provider_id"] = eng["id"]

    try:
        async with httpx.AsyncClient(timeout=180.0) as client:
            r = await client.post(f"{HUB_BASE}{CHAT_PATH}", json=body)
            r.raise_for_status()
            data = r.json()
    except Exception as e:
        raise RuntimeError(f"工作台对话失败：{e}") from e

    return data.get("text", ""), {
        "provider": data.get("provider"),
        "model": data.get("model"),
        "latency_ms": data.get("latency_ms"),
        "degraded": data.get("degraded"),
        "usage": data.get("usage"),
    }


def invalidate() -> None:
    """清缓存（切换引擎后调用）。"""
    _cache["at"] = 0.0
    _cache["data"] = None
