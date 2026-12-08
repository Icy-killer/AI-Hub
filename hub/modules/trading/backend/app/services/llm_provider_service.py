"""
🤖 LLM 引擎管理服务（迁入工作台版）

★★ 迁入工作台后的变化 —— **本模块不再自己管引擎，也不再存密钥**：

   铁律 3：模型配置与密钥**只由工作台维护**。
   本模块原先有一个 ``llm_providers`` 表，用户的 API Key 直接存在里面
   —— 这在迁入工作台后是不允许的（密钥必须只在工作台的 ``data/.env``）。

   现在的做法：
   - **列出 / 新增 / 修改 / 删除 / 探活** 全部转发给工作台：
         GET    /api/ai/config
         POST   /api/ai/providers
         PATCH  /api/ai/providers/{id}
         DELETE /api/ai/providers/{id}
         GET    /api/ai/health
         GET    /api/ai/models/{id}
   - 本模块**不接收也不保存任何明文密钥**：新增/修改时前端传的
     ``api_key`` 会被翻译成工作台的 ``api_key_env``（环境变量名），
     **明文 Key 由用户在���作台的「设置 → AI 引擎」里写进 data/.env**。

   这样：模块里没有密钥，工作台里也只有「变量名」，明文只存在于
   工作台的 ``data/.env``（chmod 600，不进备份）。
"""
from typing import Any, Dict, List, Optional

import httpx

from app.core.config import settings

HUB_BASE = getattr(settings, "AIHUB_BASE_URL", "http://127.0.0.1:8900")

# 类型预设（前端表单提示用）
PROVIDER_PRESETS = {
    "openai": {
        "label": "OpenAI 兼容",
        "hint": "DeepSeek / Kimi / 通义 / 智谱 / OpenAI 等都走这个协议",
        "base_url_placeholder": "https://api.deepseek.com/v1",
    },
    "ollama": {
        "label": "本地 Ollama",
        "hint": "本机模型服务，如 http://127.0.0.1:11434",
        "base_url_placeholder": "http://127.0.0.1:11434",
    },
    "anthropic": {
        "label": "Anthropic Claude",
        "hint": "Claude 原生接口（/v1/messages）",
        "base_url_placeholder": "https://api.anthropic.com",
    },
}

# 工作台 provider type → 本模块对外的 provider 名
_TYPE_ALIAS = {
    "local": "openai",
    "lmstudio": "ollama",
    "openai": "openai",
    "anthropic": "anthropic",
    "custom": "openai",
}


def _mask_key(env_name: str) -> str:
    """只显示环境变量名（绝不含明文密钥）。"""
    return f"{env_name}（工作台托管）" if env_name else "工作台托管"


class LLMProviderService:
    """LLM 引擎管理 —— 转发到工作台统一配置"""

    # ---------------------------------------------------------------- 内部

    async def _hub_request(self, method: str, path: str, **kw) -> Dict[str, Any]:
        url = f"{HUB_BASE}{path}"
        try:
            async with httpx.AsyncClient(timeout=20.0) as client:
                r = await client.request(method, url, **kw)
                if r.status_code >= 400:
                    detail = r.text[:300]
                    raise ValueError(f"工作台返回 HTTP {r.status_code}：{detail}")
                return r.json()
        except httpx.HTTPError as e:
            raise RuntimeError(f"连不上工作台（{HUB_BASE}）：{e}") from e

    def _pack(self, p: Dict[str, Any]) -> Dict[str, Any]:
        """把工作台的 provider 结构翻译成本模块前端的结构。"""
        pid = str(p.get("id") or "")
        return {
            "id": pid,
            "name": p.get("label") or pid,
            "provider": _TYPE_ALIAS.get(str(p.get("type") or "openai"), "openai"),
            "base_url": p.get("base_url") or "",
            "model": p.get("model") or "",
            # ★ 只给环境变量名，不给明文
            "api_key": _mask_key(str(p.get("api_key_env") or "")),
            "api_key_env": p.get("api_key_env") or "",
            "enabled": True,
            "priority": int(p.get("priority") or 10),
            "is_route": p.get("id") == p.get("_route"),
            "extra": "",
            "created_at": None,
            "updated_at": None,
        }

    # ---------------------------------------------------------------- 对外

    async def list_providers(self, db=None) -> List[Dict[str, Any]]:
        """列出全部引擎（来自工作台统一配置）。"""
        data = await self._hub_request("GET", "/api/ai/config")
        route = data.get("route")
        out = []
        for p in data.get("providers") or []:
            item = self._pack(p)
            item["is_route"] = (item["id"] == route)
            out.append(item)
        return out

    async def create(self, data: Dict[str, Any], db=None) -> Dict[str, Any]:
        """新增引擎。

        ★ 不接受明文密钥。前端若传了 api_key，会提示去工作台设置。
        """
        name = (data.get("name") or "").strip()
        model = (data.get("model") or "").strip()
        if not name:
            raise ValueError("请填写引擎名称")
        if not model:
            raise ValueError("请填写模型名")

        provider = (data.get("provider") or "openai").strip().lower()
        if provider not in PROVIDER_PRESETS:
            raise ValueError(f"不支持的引擎类型：{provider}")

        base_url = (data.get("base_url") or "").strip()
        if not base_url:
            raise ValueError("请填写接口地址")

        # ★ 明文密钥不在本模块落库 —— 只登记「环境变量名」。
        #   用户需要在工作台 data/.env 里写上这个变量的值。
        key_env = (data.get("api_key_env") or "").strip()
        if not key_env:
            key_env = f"{provider.upper()}_API_KEY"

        body = {
            "id": name,
            "type": "local" if provider == "ollama" else provider,
            "label": name,
            "base_url": base_url,
            "model": model,
            "api_key_env": key_env,
            "priority": int(data.get("priority") or 10),
        }
        await self._hub_request("POST", "/api/ai/providers", json=body)
        return self._pack(body)

    async def update(self, pid: int, data: Dict[str, Any], db=None) -> Dict[str, Any]:
        """修改引擎（转发工作台）。"""
        providers = await self.list_providers(db=db)
        target = next((p for p in providers if str(p.get("id")) == str(pid)), None)
        if target is None:
            raise ValueError("引擎不存在")

        patch: Dict[str, Any] = {}
        if data.get("name"):
            patch["label"] = str(data["name"]).strip()
        if data.get("model"):
            patch["model"] = str(data["model"]).strip()
        if data.get("base_url") is not None:
            patch["base_url"] = str(data["base_url"]).strip()
        if data.get("priority") is not None:
            patch["priority"] = int(data["priority"])
        if data.get("api_key_env"):
            patch["api_key_env"] = str(data["api_key_env"]).strip()
        # ★ 不接受明文 api_key（要改密钥请在工作台里改环境变量）

        out = await self._hub_request(
            "PATCH", f"/api/ai/providers/{pid}", json=patch)
        return self._pack(out.get("provider") or patch)

    async def delete(self, pid: int, db=None) -> bool:
        """删除引擎（转发工作台）。"""
        await self._hub_request("DELETE", f"/api/ai/providers/{pid}")
        return True

    async def probe(self, pid: int, db=None) -> Dict[str, Any]:
        """探活一个引擎（转发工作台）。"""
        try:
            health = await self._hub_request("GET", "/api/ai/health")
        except Exception as e:
            return {"ok": False, "message": f"探活失败：{e}", "models": []}

        providers = health.get("providers") or []
        row = next((p for p in providers if str(p.get("id")) == str(pid)), None)
        if row is None:
            return {"ok": False, "message": "引擎不存在", "models": []}

        ok = bool(row.get("healthy"))
        models: List[str] = []
        try:
            md = await self._hub_request("GET", f"/api/ai/models/{pid}")
            models = [str(m.get("id") or "") for m in (md.get("models") or [])]
        except Exception:
            pass

        target = str(row.get("model") or "").lower()
        hit = bool(target) and any(target in m.lower() for m in models)
        return {
            "ok": ok,
            "message": (
                (row.get("message") or "连接正常")
                + (f"（{len(models)} 个可用模型）" if models else "")
                + ("，当前模型已在列表中" if hit else
                   (f"，但列表中未找到「{row.get('model')}」" if models else ""))
            ),
            "models": models[:30],
            "model_found": hit,
        }

    async def presets(self) -> Dict[str, Any]:
        """类型预设（前端表单提示用）"""
        return PROVIDER_PRESETS


llm_provider_service = LLMProviderService()
