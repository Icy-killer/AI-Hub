"""贾虎 AI 工作台 · AI 接入中间层。

**所有模块调同一个接口，不直接碰模型。**

    from hub import ai
    r = await ai.chat([{"role": "user", "content": "你好"}])
    print(r.text)

设计：
  - Provider 抽象：LocalLMStudio / OpenAICompat / Anthropic / Custom
  - 路由策略：默认 local（本机 LM Studio）→ 失败按 priority 降级
  - 绝不静默失败：降级写事件流水，UI 可见「这次是云端算的」
  - 密钥只存**环境变量名**，不存明文
  - **可维护**：支持手动增删改 provider、切换默认模型、实测对话
"""
from __future__ import annotations

import json
import os
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, AsyncIterator, Iterable

import httpx

from . import db
from . import image_guard

# ---------------------------------------------------------------- 数据结构


@dataclass
class ChatMessage:
    role: str          # system | user | assistant
    content: str
    # ★ 新增（向后兼容）：本条消息携带的图片。
    #   元素是 {"data": <bytes>, "media_type": "image/png"} 或
    #          {"url": "https://...", "media_type": "image/jpeg"}
    #   不带图片的老调用方完全不受影响 —— to_dict() 行为不变。
    images: list[dict[str, Any]] = field(default_factory=list)

    @classmethod
    def of(cls, role: str, content: str) -> "ChatMessage":
        return cls(role=role, content=content)

    @classmethod
    def with_images(cls, role: str, content: str,
                    images: list[dict[str, Any]] | None = None) -> "ChatMessage":
        """带图片的一条消息（视觉识别用）。"""
        return cls(role=role, content=content, images=list(images or []))

    def to_dict(self) -> dict[str, str]:
        """纯文本形态 —— 保持老行为不变。"""
        return {"role": self.role, "content": self.content}

    # --------------------------------------------------------------
    # 多模态形态
    # --------------------------------------------------------------

    def to_blocks(self) -> list[dict[str, Any]]:
        """Anthropic 风格的 content 块数组（有图片时）。

        Anthropic Messages API：
            {"type": "image", "source": {"type": "base64",
             "media_type": "image/png", "data": "<b64>"}}
        没有图片时返回单个 text 块（等价于 to_dict 的 content）。
        """
        blocks: list[dict[str, Any]] = []
        for img in self.images:
            src = _image_source(img)
            if src is not None:
                blocks.append({"type": "image", "source": src})
        blocks.append({"type": "text", "text": self.content})
        return blocks

    def to_openai_content(self) -> Any:
        """OpenAI 兼容风格的 content（有图片时是数组）。"""
        parts: list[dict[str, Any]] = []
        for img in self.images:
            url = _image_openai_url(img)
            if url is not None:
                parts.append({"type": "image_url",
                              "image_url": {"url": url}})
        parts.append({"type": "text", "text": self.content})
        return parts


def _image_source(img: dict[str, Any]) -> dict[str, Any] | None:
    """把图片描述转成 Anthropic 的 source 结构。"""
    data = img.get("data")
    media = str(img.get("media_type") or "image/png")
    if isinstance(data, (bytes, bytearray)):
        import base64 as _b64
        return {"type": "base64", "media_type": media,
                "data": _b64.b64encode(bytes(data)).decode("ascii")}
    if isinstance(data, str) and data:
        return {"type": "base64", "media_type": media, "data": data}
    url = img.get("url")
    if isinstance(url, str) and url.startswith("http"):
        return {"type": "url", "url": url}
    return None


def _image_openai_url(img: dict[str, Any]) -> str | None:
    """把图片描述转成 OpenAI 兼容的 data: URL。"""
    url = img.get("url")
    if isinstance(url, str) and url.startswith("http"):
        return url
    data = img.get("data")
    media = str(img.get("media_type") or "image/png")
    if isinstance(data, (bytes, bytearray)):
        import base64 as _b64
        return (f"data:{media};base64,"
                f"{_b64.b64encode(bytes(data)).decode('ascii')}")
    if isinstance(data, str) and data:
        return f"data:{media};base64,{data}"
    return None


@dataclass
class ChatResult:
    """一次对话的结果。"""

    text: str
    provider: str
    model: str
    degraded: bool = False          # True = 没走首选 provider，降级来的
    latency_ms: float = 0.0
    usage: dict[str, Any] = field(default_factory=dict)
    error: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "text": self.text,
            "provider": self.provider,
            "model": self.model,
            "degraded": self.degraded,
            "latency_ms": round(self.latency_ms, 1),
            "usage": self.usage,
            "error": self.error,
        }


class AIError(Exception):
    """AI 调用失败。message 要写清是哪个 provider、什么原因。"""


# ---------------------------------------------------------------- Provider


def _ensure_env_loaded() -> None:
    """确保 ``data/.env`` 里的密钥已进环境变量。

    ★ 为什么要在这里做：以前密钥靠「服务器启动时调 paths.load_env()」
      加载。但如果某个模块单独起进程（比如模块自己跑 uvicorn），
      或者测试脚本直接 import hub.ai，密钥就找不到 —— 表现为
      「Anthropic 未配置密钥」，其实密钥就在 data/.env 里躺着。
    load_env() 是幂等的（已存在的环境变量优先），多调无害。
    """
    global _env_loaded
    if _env_loaded:
        return
    _env_loaded = True
    try:
        from . import paths
        paths.load_env()
    except Exception:      # noqa: BLE001 — 没有 .env 就算了
        pass


#: .env 只加载一次
_env_loaded = False


class Provider:
    """Provider 基类。子类实现 `complete`。"""

    id: str = "base"
    name: str = "base"
    type: str = "custom"

    #: 该 provider 是否支持真流式。False 时 `stream()` 走「一次性拿全文再分块」降级。
    supports_stream: bool = True

    def __init__(self, cfg: dict[str, Any]) -> None:
        self.cfg = cfg
        self.base_url = str(cfg.get("base_url") or "").rstrip("/")
        self.model = str(cfg.get("model") or "")
        self.timeout = float(cfg.get("timeout") or 120.0)
        self.extra_headers: dict[str, str] = dict(cfg.get("headers") or {})
        # api_key_env：只存环境变量名
        self.api_key_env = str(cfg.get("api_key_env") or "")
        # ★ ★ ★ 2026-12-08 修：★ ★ ★ priority=0 是**合法值**（★ ★ ★ 首选引擎）★★★ ★ ★
        # ★ ★ ★ 原来写的是 ``int(cfg.get("priority") or 99)``，★ ★ ★
        # ★ ★ ★ ★ ★ ``0 or 99`` → 99 ★ ★ ★ ★ ★ ⇒ ★ **首选引擎被降到最后** ★ ★ ★ ★ ★
        # ★ ★ ★ ⇒ ★ 每次都先试 lmstudio（★ ★ 没在跑），★ ★ ★
        # ★ ★ ★ ⇒ ★ 用户看到的就是「AI 推测一直等待、无反应」★★ ★ ★
        _prio = cfg.get("priority")
        self.priority = 99 if _prio is None else int(_prio)
        self.label = str(cfg.get("label") or cfg.get("name") or self.id)
        # ★ id 必须来自配置，不能用类属性。
        # 否则同类型的多个 provider（比如两个 MiniMax）会共用同一个 id，
        # 路由/删除/健康映射全都会串。
        self.id = str(cfg.get("id") or self.id)

    # ---- 密钥 ----

    def api_key(self) -> str | None:
        """取密钥。先看环境变量，再看同名的密钥文件。"""
        if not self.api_key_env:
            return None
        _ensure_env_loaded()
        val = os.environ.get(self.api_key_env)
        if val:
            return val.strip()
        # 兜底 1：<数据目录>/keys/<ENV_NAME>（★ ★ 桌面版安装后由 _pyi_entry 写入）★★
        try:
            from hub import paths as _paths
            kd = Path(_paths.DATA_DIR).parent / "keys" / self.api_key_env
            if kd.exists():
                t = kd.read_text(encoding="utf-8").strip()
                if t:
                    return t
        except Exception:      # noqa: BLE001
            pass
        # 兜底 2：~/.clawpilot/<name> 这类密钥文件
        # ★ ★ ★ 2026-12-08 修：★ ★ ★ 名字推导要覆盖多种形态 ★ ★ ★
        # ★ ★ ★ 原来只取 ``split("_")[-1]``：★ ★ ★
        # ★ ★ ★   MINIMAX_CN_API_KEY → "cn"  ★ ★ ★ ⇒ 找 ``~/.clawpilot/cn_api_key`` ★ ★ ★
        # ★ ★ ★   MINIMAX_API_KEY    → "key" ★ ★ ★ ⇒ 找 ``~/.clawpilot/key_api_key`` ★ ★ ★
        # ★ ★ ★ ⇒ ★ ★ **一个都找不到** ★ ★ ★（★ ★ ★ 本机实际是 ``minimax_api_key``）★★ ★ ★
        # ★ ★ ★ ⇒ ★ ★ **MiniMax 永远「未配置密钥」** ★ ★ ★
        # ★ ★ ★ ⇒ ★ ★ 用户看到的：★ ★ 「AI 推测一直等待、无反应」★★ ★ ★
        env = self.api_key_env
        names: list[str] = []
        # 去掉 _API_KEY / _KEY / _TOKEN 后缀
        stem = env
        for suf in ("_API_KEY", "_APIKEY", "_KEY", "_TOKEN", "_SECRET"):
            if stem.endswith(suf):
                stem = stem[: -len(suf)]
                break
        # 依次尝试：完整名、去前缀名、末段名
        for cand in (stem.lower(), stem.lower().replace("_", ""),
                     env.lower(), env.lower().replace("_", ""),
                     stem.split("_")[0].lower() if "_" in stem else stem.lower()):
            if cand and cand not in names:
                names.append(cand)
        # ★ ★ 还要尝试带 provider 名的（★ ★ 如 minimax-cn → minimax）★★ ★
        pid = (self.id or "").lower()
        for base in list(names):
            for sep in ("-", "_"):
                if sep in pid:
                    head = pid.split(sep)[0]
                    if head and head not in names:
                        names.append(head)
                    break
        for nm in names:
            for p in (Path.home() / ".clawpilot" / nm,
                      Path.home() / ".clawpilot" / f"{nm}_api_key"):
                try:
                    if p.exists():
                        t = p.read_text(encoding="utf-8").strip()
                        if t:
                            return t
                except OSError:
                    continue
        return None

    def headers(self) -> dict[str, str]:
        h = {"Content-Type": "application/json"}
        h.update(self.extra_headers)
        return h

    async def complete(
        self,
        messages: list[ChatMessage],
        *,
        temperature: float = 0.7,
        max_tokens: int | None = None,
        stream: bool = False,
        **kwargs: Any,
    ) -> ChatResult:
        raise NotImplementedError

    # --------------------------------------------------------------
    # 流式
    # --------------------------------------------------------------

    async def stream(
        self,
        messages: list[ChatMessage],
        *,
        temperature: float = 0.7,
        max_tokens: int | None = None,
        **kwargs: Any,
    ) -> AsyncIterator[str]:
        """产出逐段文本（真正的流式）。

        ★ 子类覆写 ``_stream_raw`` 来实现真流式；不覆写的 provider
          走**优雅降级**：先一次性拿全文，再按字符切成小段 yield 出来，
          前端体验和真流式几乎一样（只是延迟在开头）。
        """
        if not self.supports_stream:
            async for piece in self._stream_fallback(messages,
                                                    temperature=temperature,
                                                    max_tokens=max_tokens,
                                                    **kwargs):
                yield piece
            return
        try:
            async for piece in self._stream_raw(messages,
                                               temperature=temperature,
                                               max_tokens=max_tokens,
                                               **kwargs):
                yield piece
        except AIError:
            raise
        except httpx.HTTPError as e:
            raise AIError(f"{self.label} 流式连接中断：{e}") from e
        except Exception as e:      # noqa: BLE001
            raise AIError(f"{self.label} 流式出错：{e}") from e

    async def _stream_raw(
        self,
        messages: list[ChatMessage],
        *,
        temperature: float = 0.7,
        max_tokens: int | None = None,
        **kwargs: Any,
    ) -> AsyncIterator[str]:
        """子类实现：真流式读取。默认走降级实现。"""
        async for piece in self._stream_fallback(messages,
                                                temperature=temperature,
                                                max_tokens=max_tokens,
                                                **kwargs):
            yield piece

    async def _stream_fallback(
        self,
        messages: list[ChatMessage],
        *,
        temperature: float = 0.7,
        max_tokens: int | None = None,
        **kwargs: Any,
    ) -> AsyncIterator[str]:
        """降级：一次性拿全文，再按字符分块 yield。

        ★ 为什么要有这个：不是所有 provider / 所有端点都支持 SSE
          （自建端点、老模型、本地引擎某些版本）。但前端「逐字渲染」
          的体验不能因此断掉 —— 一次性拿到全文后切片 yield，
          用户看到的效果和真流式几乎一样。
        """
        res = await self.complete(messages,
                                  temperature=temperature,
                                  max_tokens=max_tokens,
                                  **kwargs)
        text = res.text or ""
        for piece in _chunk_text(text):
            yield piece

    async def health(self) -> tuple[bool, str]:
        """健康检查。返回 (通不通, 说明)。"""
        raise NotImplementedError

    async def list_models(self) -> list[dict[str, Any]]:
        """列出可用模型。返回 [{id, size, ...}]"""
        return []


# ---------------------------------------------------------------- SSE 工具

#: 降级分块大小（字符）。太小会抖，太大就不像流式了。
_FALLBACK_CHUNK = 12


def _chunk_text(text: str, size: int = _FALLBACK_CHUNK) -> list[str]:
    """把全文切成小段（降级流式用）。"""
    t = text or ""
    if not t:
        return []
    return [t[i:i + size] for i in range(0, len(t), size)]


def _err_text(response: httpx.Response, limit: int = 200) -> str:
    """安全地读错误响应的正文。

    ★ 流式响应的 body 是「流」不是「已读内容」，直接取 ``.text`` 会抛
      "Attempted to access streaming response content, without having called read()"。
      这里先尝试 ``aread()``，失败就退回状态码，绝不让错误处理本身把
      真正的错误信息吃掉。
    """
    try:
        body = response.text
    except Exception:      # noqa: BLE001 — 流式响应未 read()
        try:
            body = response.read()[:limit].decode("utf-8", "replace")
        except Exception:      # noqa: BLE001
            body = ""
    return (body or "")[:limit]


async def _aiter_sse_lines(response: httpx.Response) -> AsyncIterator[str]:
    """逐行读 SSE 响应体（不解析，只切行）。

    SSE 的行尾可能是 ``\\n`` 也可能是 ``\\r\\n``，这里统一去掉 ``\\r``。
    """
    async for raw in response.aiter_lines():
        line = raw.rstrip("\r")
        if line:
            yield line


def _sse_payload(line: str) -> str | None:
    """从一行 SSE 里取出 data 部分。

    - ``data: {...}``  → 返回 ``{...}``
    - ``data: [DONE]`` → 返回 ``[DONE]``
    - 其它（``event:`` / ``id:`` / 空行 / 注释）→ 返回 None
    """
    if not line.startswith("data:"):
        return None
    return line[5:].lstrip()


async def _sse_stream_openai(
    response: httpx.Response,
) -> AsyncIterator[str]:
    """解析 OpenAI 兼容的 SSE。

    格式：``data: {"choices":[{"delta":{"content":"..."}}]}``，
    以 ``data: [DONE]`` 结束。
    """
    async for line in _aiter_sse_lines(response):
        payload = _sse_payload(line)
        if payload is None:
            continue
        if payload.strip() == "[DONE]":
            break
        try:
            obj = json.loads(payload)
        except json.JSONDecodeError:
            continue
        for ch in (obj.get("choices") or []):
            delta = ch.get("delta") or {}
            piece = delta.get("content")
            if isinstance(piece, str) and piece:
                yield piece
            # 兼容 reasoning 模型把内容放在 reasoning_content
            if not piece:
                rc = delta.get("reasoning_content")
                if isinstance(rc, str) and rc:
                    yield rc


async def _sse_stream_anthropic(
    response: httpx.Response,
) -> AsyncIterator[str]:
    """解析 Anthropic 自己的 SSE 格式。

    ★ 和 OpenAI 的格式**不一样**，必须单独处理：
      - ``event: content_block_delta`` 标记这是个增量文本块
      - ``data: {"type":"content_block_delta","delta":{"type":"text_delta","text":"..."}}``
      - ``event: message_stop`` 表示结束
    Anthropic 还会发 ``message_start`` / ``content_block_start`` /
    ``ping`` 等事件，这些都要跳过。
    """
    async for line in _aiter_sse_lines(response):
        if line.startswith("event:"):
            evt = line[6:].strip()
            if evt == "message_stop":
                break
            continue
        payload = _sse_payload(line)
        if payload is None:
            continue
        if payload.strip() == "[DONE]":
            break
        try:
            obj = json.loads(payload)
        except json.JSONDecodeError:
            continue
        if obj.get("type") != "content_block_delta":
            continue
        delta = obj.get("delta") or {}
        if delta.get("type") not in (None, "text_delta"):
            continue
        piece = delta.get("text")
        if isinstance(piece, str) and piece:
            yield piece


class LocalLMStudio(Provider):
    """本机 LM Studio（OpenAI 兼容）。默认离线、免费、不上传数据。"""

    id = "lmstudio"
    name = "LM Studio（本机）"
    type = "local"

    async def complete(
        self,
        messages: list[ChatMessage],
        *,
        temperature: float = 0.7,
        max_tokens: int | None = None,
        stream: bool = False,
        **kwargs: Any,
    ) -> ChatResult:
        if not self.base_url:
            self.base_url = "http://127.0.0.1:1235/v1"
        payload: dict[str, Any] = {
            "model": self.model or "local-model",
            "messages": [m.to_dict() for m in messages],
            "temperature": temperature,
            "stream": False,
        }
        if max_tokens:
            payload["max_tokens"] = max_tokens

        t0 = time.perf_counter()
        try:
            async with httpx.AsyncClient(timeout=self.timeout) as c:
                r = await c.post(f"{self.base_url}/chat/completions",
                                 json=payload, headers=self.headers())
                r.raise_for_status()
                data = r.json()
        except httpx.HTTPStatusError as e:
            raise AIError(f"LM Studio 返回 {e.response.status_code}: "
                          f"{_err_text(e.response)}") from e
        except httpx.HTTPError as e:
            raise AIError(f"连不上 LM Studio（{self.base_url}）：{e}") from e

        latency = (time.perf_counter() - t0) * 1000
        try:
            text = data["choices"][0]["message"]["content"]
        except (KeyError, IndexError, TypeError) as e:
            raise AIError(f"LM Studio 返回格式异常：{str(data)[:200]}") from e

        return ChatResult(
            text=text,
            provider=self.id,
            model=data.get("model") or self.model,
            latency_ms=latency,
            usage=data.get("usage") or {},
        )

    async def health(self) -> tuple[bool, str]:
        if not self.base_url:
            self.base_url = "http://127.0.0.1:1235/v1"
        try:
            models = await self.list_models()
            if not models:
                return False, "在线但没有加载任何模型"
            return True, f"{len(models)} 个模型可用"
        except AIError as e:
            return False, str(e)

    async def _stream_raw(
        self,
        messages: list[ChatMessage],
        *,
        temperature: float = 0.7,
        max_tokens: int | None = None,
        **kwargs: Any,
    ) -> AsyncIterator[str]:
        """LM Studio 走 OpenAI 兼容 SSE。"""
        if not self.base_url:
            self.base_url = "http://127.0.0.1:1235/v1"
        payload: dict[str, Any] = {
            "model": self.model or "local-model",
            "messages": [m.to_dict() for m in messages],
            "temperature": temperature,
            "stream": True,
        }
        if max_tokens:
            payload["max_tokens"] = max_tokens

        try:
            async with httpx.AsyncClient(timeout=self.timeout) as c:
                async with c.stream("POST", f"{self.base_url}/chat/completions",
                                    json=payload, headers=self.headers()) as r:
                    r.raise_for_status()
                    async for piece in _sse_stream_openai(r):
                        yield piece
        except httpx.HTTPStatusError as e:
            raise AIError(f"LM Studio 返回 {e.response.status_code}: "
                          f"{_err_text(e.response)}") from e
        except httpx.HTTPError as e:
            raise AIError(f"连不上 LM Studio（{self.base_url}）：{e}") from e

    async def list_models(self) -> list[dict[str, Any]]:
        if not self.base_url:
            self.base_url = "http://127.0.0.1:1235/v1"
        try:
            async with httpx.AsyncClient(timeout=5.0) as c:
                r = await c.get(f"{self.base_url}/models")
                r.raise_for_status()
                data = r.json()
        except httpx.HTTPError as e:
            raise AIError(f"列模型失败：{e}") from e
        out = []
        for m in (data.get("data") or []):
            out.append({
                "id": str(m.get("id", "")),
                "owned_by": str(m.get("owned_by", "")),
                "size": m.get("size"),
            })
        return out


class OpenAICompat(Provider):
    """任意 OpenAI 兼容端点（云端 / vLLM / Ollama / 各家兼容层）。"""

    id = "openai"
    name = "OpenAI 兼容"
    type = "openai"

    async def complete(
        self,
        messages: list[ChatMessage],
        *,
        temperature: float = 0.7,
        max_tokens: int | None = None,
        stream: bool = False,
        **kwargs: Any,
    ) -> ChatResult:
        if not self.base_url:
            raise AIError("OpenAI 兼容 provider 缺少 base_url")
        key = self.api_key()
        headers = self.headers()
        if key:
            headers["Authorization"] = f"Bearer {key}"

        payload: dict[str, Any] = {
            "model": self.model,
            "messages": [
                ({"role": m.role, "content": m.to_openai_content()}
                 if m.images else m.to_dict())
                for m in messages
            ],
            "temperature": temperature,
            "stream": False,
        }
        if max_tokens:
            payload["max_tokens"] = max_tokens
        payload.update(kwargs)

        t0 = time.perf_counter()
        try:
            async with httpx.AsyncClient(timeout=self.timeout) as c:
                r = await c.post(f"{self.base_url}/chat/completions",
                                 json=payload, headers=headers)
                r.raise_for_status()
                data = r.json()
        except httpx.HTTPStatusError as e:
            raise AIError(f"{self.id} 返回 {e.response.status_code}: "
                          f"{_err_text(e.response)}") from e
        except httpx.HTTPError as e:
            raise AIError(f"连不上 {self.id}（{self.base_url}）：{e}") from e

        latency = (time.perf_counter() - t0) * 1000
        try:
            text = data["choices"][0]["message"]["content"]
        except (KeyError, IndexError, TypeError) as e:
            raise AIError(f"{self.id} 返回格式异常：{str(data)[:200]}") from e

        return ChatResult(
            text=text,
            provider=self.id,
            model=data.get("model") or self.model,
            latency_ms=latency,
            usage=data.get("usage") or {},
        )

    async def health(self) -> tuple[bool, str]:
        key = self.api_key()
        headers = self.headers()
        if key:
            headers["Authorization"] = f"Bearer {key}"
        try:
            async with httpx.AsyncClient(timeout=5.0) as c:
                r = await c.get(f"{self.base_url}/models", headers=headers)
                if r.status_code >= 400:
                    return False, f"HTTP {r.status_code}"
                return True, "在线"
        except httpx.HTTPError as e:
            return False, str(e)

    async def _stream_raw(
        self,
        messages: list[ChatMessage],
        *,
        temperature: float = 0.7,
        max_tokens: int | None = None,
        **kwargs: Any,
    ) -> AsyncIterator[str]:
        """OpenAI 兼容端点走标准 SSE。"""
        if not self.base_url:
            raise AIError("OpenAI 兼容 provider 缺少 base_url")
        key = self.api_key()
        headers = self.headers()
        if key:
            headers["Authorization"] = f"Bearer {key}"

        payload: dict[str, Any] = {
            "model": self.model,
            "messages": [
                ({"role": m.role, "content": m.to_openai_content()}
                 if m.images else m.to_dict())
                for m in messages
            ],
            "temperature": temperature,
            "stream": True,
        }
        if max_tokens:
            payload["max_tokens"] = max_tokens
        payload.update(kwargs)

        try:
            async with httpx.AsyncClient(timeout=self.timeout) as c:
                async with c.stream("POST", f"{self.base_url}/chat/completions",
                                    json=payload, headers=headers) as r:
                    r.raise_for_status()
                    async for piece in _sse_stream_openai(r):
                        yield piece
        except httpx.HTTPStatusError as e:
            raise AIError(f"{self.id} 返回 {e.response.status_code}: "
                          f"{_err_text(e.response)}") from e
        except httpx.HTTPError as e:
            raise AIError(f"连不上 {self.id}（{self.base_url}）：{e}") from e

    async def list_models(self) -> list[dict[str, Any]]:
        if not self.base_url:
            raise AIError("缺少 base_url")
        key = self.api_key()
        headers = self.headers()
        if key:
            headers["Authorization"] = f"Bearer {key}"
        try:
            async with httpx.AsyncClient(timeout=8.0) as c:
                r = await c.get(f"{self.base_url}/models", headers=headers)
                r.raise_for_status()
                data = r.json()
        except httpx.HTTPError as e:
            raise AIError(f"列模型失败：{e}") from e
        return [{"id": str(m.get("id", "")), "owned_by": str(m.get("owned_by", ""))}
                for m in (data.get("data") or [])]


class Anthropic(Provider):
    """Claude。原生 Messages API。

    ★ 不同厂商的 Anthropic 兼容层路径不一样：
      - Anthropic 官方：`https://api.anthropic.com/v1` → `/v1/messages`
      - MiniMax：      `https://api.minimaxi.com/anthropic` → **`/anthropic/v1/messages`**
        （少了 `/v1` 就是 404 page not found）
    所以不能简单拼 `base_url + "/messages"`，要在 base_url 不含版本号时补 `/v1`。
    """

    id = "anthropic"
    name = "Anthropic Claude"
    type = "anthropic"

    def _messages_url(self) -> str:
        """算出 Messages 接口的完整 URL。"""
        base = self.base_url.rstrip("/")
        if base.endswith("/v1") or base.endswith("/v2"):
            return f"{base}/messages"
        # 没带版本号的（MiniMax 的 anthropic 兼容层就是这种）→ 补 /v1
        return f"{base}/v1/messages"

    async def complete(
        self,
        messages: list[ChatMessage],
        *,
        temperature: float = 0.7,
        max_tokens: int | None = None,
        stream: bool = False,
        **kwargs: Any,
    ) -> ChatResult:
        if not self.base_url:
            self.base_url = "https://api.anthropic.com/v1"
        key = self.api_key()
        if not key:
            raise AIError("Anthropic 未配置密钥（环境变量未设置）")

        _, payload = self._build_payload(messages,
                                        temperature=temperature,
                                        max_tokens=max_tokens,
                                        stream=False)

        t0 = time.perf_counter()
        try:
            async with httpx.AsyncClient(timeout=self.timeout) as c:
                r = await c.post(self._messages_url(),
                                 json=payload, headers=self._headers())
                r.raise_for_status()
                data = r.json()
        except httpx.HTTPStatusError as e:
            raise AIError(f"Anthropic 返回 {e.response.status_code}: "
                          f"{_err_text(e.response)}") from e
        except httpx.HTTPError as e:
            raise AIError(f"连不上 Anthropic：{e}") from e

        latency = (time.perf_counter() - t0) * 1000
        parts = [b.get("text", "") for b in (data.get("content") or [])
                 if b.get("type") == "text"]
        text = "".join(parts)
        if not text:
            raise AIError("Anthropic 返回空内容")

        return ChatResult(
            text=text,
            provider=self.id,
            model=data.get("model") or self.model,
            latency_ms=latency,
            usage=data.get("usage") or {},
        )

    async def health(self) -> tuple[bool, str]:
        if not self.api_key():
            return False, "未配置密钥"
        return True, "已配置"

    # ---- Anthropic 的请求体（complete 和 stream 共用）----

    def _build_payload(
        self,
        messages: list[ChatMessage],
        *,
        temperature: float,
        max_tokens: int | None,
        stream: bool,
    ) -> tuple[str, dict[str, Any]]:
        """构造 Anthropic 请求体。返回 (system, payload)。"""
        system = "\n\n".join(m.content for m in messages if m.role == "system")
        # ★ 有图片的消息用 content 块数组（Anthropic 多模态格式），
        #   纯文本消息仍走老路径，避免影响现有 9 个模块。
        conv: list[dict[str, Any]] = []
        for m in messages:
            if m.role == "system":
                continue
            if m.images:
                conv.append({"role": m.role, "content": m.to_blocks()})
            else:
                conv.append({"role": m.role, "content": m.content})

        payload: dict[str, Any] = {
            "model": self.model,
            "messages": conv,
            "max_tokens": max_tokens or 4096,
            "temperature": temperature,
        }
        if system:
            payload["system"] = system
        if stream:
            # Anthropic 靠这个开关才吐 SSE
            payload["stream"] = True
        return system, payload

    def _headers(self) -> dict[str, str]:
        headers = {
            "Content-Type": "application/json",
            "x-api-key": self.api_key() or "",
            "anthropic-version": "2023-06-01",
        }
        headers.update(self.extra_headers)
        return headers

    async def _stream_raw(
        self,
        messages: list[ChatMessage],
        *,
        temperature: float = 0.7,
        max_tokens: int | None = None,
        **kwargs: Any,
    ) -> AsyncIterator[str]:
        """Anthropic 用自己的 SSE 格式（``content_block_delta`` + ``delta.text``）。"""
        if not self.base_url:
            self.base_url = "https://api.anthropic.com/v1"
        key = self.api_key()
        if not key:
            raise AIError("Anthropic 未配置密钥（环境变量未设置）")

        _, payload = self._build_payload(messages,
                                        temperature=temperature,
                                        max_tokens=max_tokens,
                                        stream=True)

        try:
            async with httpx.AsyncClient(timeout=self.timeout) as c:
                async with c.stream("POST", self._messages_url(),
                                    json=payload, headers=self._headers()) as r:
                    r.raise_for_status()
                    async for piece in _sse_stream_anthropic(r):
                        yield piece
        except httpx.HTTPStatusError as e:
            raise AIError(f"Anthropic 返回 {e.response.status_code}: "
                          f"{_err_text(e.response)}") from e
        except httpx.HTTPError as e:
            raise AIError(f"连不上 Anthropic：{e}") from e


class Custom(Provider):
    """自定义 HTTP 端点。body 里带 {messages} 占位。"""

    id = "custom"
    name = "自定义端点"
    type = "custom"

    #: 自定义端点的返回格式五花八门（可能不是 SSE、也可能不是 OpenAI 格式），
    #: 所以**默认不支持真流式**，走「拿全文 → 分块 yield」的降级。
    #: 如果用户配的端点确实是 OpenAI 兼容 SSE，可以在 body 里加
    #: ``"stream": true``，我们会自动识别并启用真流式。
    supports_stream = False

    def _body(self, messages: list[ChatMessage],
              *, stream: bool) -> dict[str, Any]:
        body = dict(self.cfg.get("body") or {})
        body.setdefault("messages", [
            ({"role": m.role, "content": m.to_openai_content()}
             if m.images else m.to_dict())
            for m in messages
        ])
        if self.model:
            body.setdefault("model", self.model)
        if stream:
            body.setdefault("stream", True)
        return body

    async def complete(
        self,
        messages: list[ChatMessage],
        *,
        temperature: float = 0.7,
        max_tokens: int | None = None,
        stream: bool = False,
        **kwargs: Any,
    ) -> ChatResult:
        if not self.base_url:
            raise AIError("自定义 provider 缺少 base_url")
        key = self.api_key()
        headers = self.headers()
        if key:
            headers.setdefault("Authorization", f"Bearer {key}")

        body = self._body(messages, stream=False)
        if temperature is not None:
            body.setdefault("temperature", temperature)
        if max_tokens:
            body.setdefault("max_tokens", max_tokens)

        t0 = time.perf_counter()
        try:
            async with httpx.AsyncClient(timeout=self.timeout) as c:
                r = await c.post(self.base_url, json=body, headers=headers)
                r.raise_for_status()
                data = r.json()
        except httpx.HTTPStatusError as e:
            raise AIError(f"自定义端点返回 {e.response.status_code}: "
                          f"{_err_text(e.response)}") from e
        except httpx.HTTPError as e:
            raise AIError(f"连不上自定义端点：{e}") from e

        latency = (time.perf_counter() - t0) * 1000
        text = ""
        for key_path in ("text", "output", "content", "reply", "message"):
            v = data.get(key_path)
            if isinstance(v, str) and v:
                text = v
                break
        if not text:
            raise AIError(f"自定义端点返回里找不到文本字段：{str(data)[:200]}")

        return ChatResult(
            text=text,
            provider=self.id,
            model=self.model,
            latency_ms=latency,
        )

    async def _stream_raw(
        self,
        messages: list[ChatMessage],
        *,
        temperature: float = 0.7,
        max_tokens: int | None = None,
        **kwargs: Any,
    ) -> AsyncIterator[str]:
        """如果用户明确配了 ``stream: true``，就按 OpenAI 兼容 SSE 读。

        否则父类会走降级（一次性拿全文再分块）。
        """
        body_cfg = self.cfg.get("body") or {}
        if not body_cfg.get("stream"):
            # 没声明 stream → 走降级
            async for piece in self._stream_fallback(
                    messages, temperature=temperature,
                    max_tokens=max_tokens, **kwargs):
                yield piece
            return

        if not self.base_url:
            raise AIError("自定义 provider 缺少 base_url")
        key = self.api_key()
        headers = self.headers()
        if key:
            headers.setdefault("Authorization", f"Bearer {key}")

        body = self._body(messages, stream=True)
        if temperature is not None:
            body.setdefault("temperature", temperature)
        if max_tokens:
            body.setdefault("max_tokens", max_tokens)

        try:
            async with httpx.AsyncClient(timeout=self.timeout) as c:
                async with c.stream("POST", self.base_url,
                                    json=body, headers=headers) as r:
                    r.raise_for_status()
                    async for piece in _sse_stream_openai(r):
                        yield piece
        except httpx.HTTPStatusError as e:
            raise AIError(f"自定义端点返回 {e.response.status_code}: "
                          f"{_err_text(e.response)}") from e
        except httpx.HTTPError as e:
            raise AIError(f"连不上自定义端点：{e}") from e

    async def health(self) -> tuple[bool, str]:
        return True, "已配置"


PROVIDER_TYPES: dict[str, type[Provider]] = {
    "local": LocalLMStudio,
    "lmstudio": LocalLMStudio,
    "openai": OpenAICompat,
    "anthropic": Anthropic,
    "custom": Custom,
}

# provider 类型的中文名（前端用）
PROVIDER_TYPE_TEXT = {
    "local": "本机 LM Studio",
    "lmstudio": "本机 LM Studio",
    "openai": "OpenAI 兼容",
    "anthropic": "Claude",
    "custom": "自定义端点",
}


# ---------------------------------------------------------------- 配置

DEFAULT_CONFIG: dict[str, Any] = {
    "route": "local",
    "providers": [
        {
            "id": "lmstudio",
            "type": "local",
            "label": "LM Studio（本机）",
            "base_url": "http://127.0.0.1:1235/v1",
            "model": "",
            "priority": 0,
            "timeout": 120,
        },
    ],
}

# 配置校验规则
PROVIDER_FIELDS = {
    "id": ("文本", True),
    "type": ("类型", True),
    "label": ("显示名", False),
    "base_url": ("接口地址", False),
    "model": ("默认模型", False),
    "api_key_env": ("密钥环境变量名", False),
    "priority": ("优先级", False),
    "timeout": ("超时秒数", False),
}


def get_config() -> dict[str, Any]:
    """取 AI 配置。

    ★ 2026-12-03 修「AI 模型无法接入」：
      DB 里存的 `ai` 值曾经是**双重编码**的（'"{\"route\": ...'）——
      `db.get_setting` 只 json.loads 一次 → 得到 str → 这里判 not dict
      → **静默回退到 DEFAULT_CONFIG（route=local）** →
      用户看到的只有「LM Studio 没有加载模型」，MiniMax/百炼根本没被试过。

      → 这里做**逐层解包**，任何一层是 dict 就用它。
    """
    cfg = db.get_setting("ai", None)
    # 逐层解包（最多 3 层，防御性）
    for _ in range(3):
        if isinstance(cfg, dict):
            break
        if isinstance(cfg, str):
            try:
                cfg = json.loads(cfg)
                continue
            except Exception:
                break
        break
    if not isinstance(cfg, dict) or not cfg.get("providers"):
        return json.loads(json.dumps(DEFAULT_CONFIG))
    return cfg


def set_config(cfg: dict[str, Any]) -> None:
    # ★ 2026-12-03：确保存的是 **dict** 而不是「dict 的字符串」
    #   （之前某处把 json.dumps 的结果又当字符串存了一次 → 双重编码）
    if isinstance(cfg, str):
        try:
            cfg = json.loads(cfg)
        except Exception:
            pass
    db.set_setting("ai", cfg)
    db.log_event("AI 配置已更新", category="ai")


def validate_config(cfg: dict[str, Any]) -> tuple[bool, str]:
    """校验整份配置。"""
    if not isinstance(cfg, dict):
        return False, "配置必须是对象"
    providers = cfg.get("providers")
    if not isinstance(providers, list):
        return False, "providers 必须是列表"
    if not providers:
        return False, "至少要有一个 AI 引擎"

    seen: set[str] = set()
    for i, p in enumerate(providers):
        if not isinstance(p, dict):
            return False, f"第 {i + 1} 个引擎必须是对象"
        pid = str(p.get("id") or "").strip()
        if not pid:
            return False, f"第 {i + 1} 个引擎缺少 id"
        if pid in seen:
            return False, f"引擎 id 重复：{pid}"
        seen.add(pid)
        ptype = str(p.get("type") or "openai").lower()
        if ptype not in PROVIDER_TYPES:
            return False, f"引擎 {pid} 的类型非法：{ptype}"
        if ptype in ("openai", "custom", "anthropic") and not p.get("base_url"):
            return False, f"引擎 {pid} 缺少接口地址"

    route = str(cfg.get("route") or "local")
    if route not in ("local", "auto") and route not in seen:
        return False, f"默认引擎 {route} 不在列表里"
    return True, ""


def _build_providers(cfg: dict[str, Any]) -> list[Provider]:
    out: list[Provider] = []
    for p in cfg.get("providers", []):
        ptype = str(p.get("type") or "openai").lower()
        cls = PROVIDER_TYPES.get(ptype)
        if cls is None:
            continue
        out.append(cls(p))
    out.sort(key=lambda p: p.priority)
    return out


# ---------------------------------------------------------------- 对外接口


class AIService:
    """AI 服务门面。模块只跟它打交道。"""

    def __init__(self) -> None:
        self._cfg: dict[str, Any] | None = None
        self._providers: list[Provider] | None = None

    def config(self) -> dict[str, Any]:
        if self._cfg is None:
            self._cfg = get_config()
        return self._cfg

    def providers(self) -> list[Provider]:
        if self._providers is None:
            self._providers = _build_providers(self.config())
        return self._providers

    def refresh(self) -> None:
        self._cfg = None
        self._providers = None

    def set_config(self, cfg: dict[str, Any]) -> None:
        ok, err = validate_config(cfg)
        if not ok:
            raise AIError(err)
        set_config(cfg)
        self.refresh()

    # ---- 维护操作 ----

    def add_provider(self, cfg: dict[str, Any]) -> dict[str, Any]:
        """新增一个引擎。"""
        conf = json.loads(json.dumps(self.config()))
        pid = str(cfg.get("id") or "").strip()
        if not pid:
            raise AIError("引擎 id 不能为空")
        if any(p.get("id") == pid for p in conf["providers"]):
            raise AIError(f"已经有 id 为 {pid} 的引擎了")
        item = {
            "id": pid,
            "type": str(cfg.get("type") or "openai"),
            "label": str(cfg.get("label") or pid),
            "base_url": str(cfg.get("base_url") or ""),
            "model": str(cfg.get("model") or ""),
            "api_key_env": str(cfg.get("api_key_env") or ""),
            "priority": int(cfg.get("priority") or len(conf["providers"])),
            "timeout": float(cfg.get("timeout") or 120),
        }
        if cfg.get("headers"):
            item["headers"] = cfg["headers"]
        conf["providers"].append(item)
        self.set_config(conf)
        db.log_event(f"新增 AI 引擎：{item['label']}（{item['id']}）", category="ai")
        return item

    def update_provider(self, pid: str, patch: dict[str, Any]) -> dict[str, Any]:
        """修改一个引擎。"""
        conf = json.loads(json.dumps(self.config()))
        target = None
        for p in conf["providers"]:
            if p.get("id") == pid:
                target = p
                break
        if target is None:
            raise AIError(f"找不到引擎 {pid}")

        for k, v in patch.items():
            if k in ("id",):
                continue          # id 不允许改
            if k == "priority":
                target[k] = int(v)
            elif k == "timeout":
                target[k] = float(v)
            else:
                target[k] = v
        self.set_config(conf)
        db.log_event(f"修改 AI 引擎：{target.get('label', pid)}", category="ai")
        return target

    def remove_provider(self, pid: str) -> None:
        """删除一个引擎。"""
        conf = json.loads(json.dumps(self.config()))
        before = len(conf["providers"])
        conf["providers"] = [p for p in conf["providers"] if p.get("id") != pid]
        if len(conf["providers"]) == before:
            raise AIError(f"找不到引擎 {pid}")
        if not conf["providers"]:
            raise AIError("至少要保留一个 AI 引擎")
        if conf.get("route") == pid:
            conf["route"] = conf["providers"][0]["id"]
        self.set_config(conf)
        db.log_event(f"删除 AI 引擎：{pid}", category="ai")

    def set_default_model(self, provider_id: str, model: str) -> None:
        """选默认大模型。"""
        conf = json.loads(json.dumps(self.config()))
        for p in conf["providers"]:
            if p.get("id") == provider_id:
                p["model"] = model
                break
        else:
            raise AIError(f"找不到引擎 {provider_id}")
        self.set_config(conf)
        db.log_event(f"{provider_id} 的默认模型改为 {model}", category="ai")

    def set_route(self, provider_id: str) -> None:
        """设默认走哪个引擎。"""
        conf = json.loads(json.dumps(self.config()))
        if provider_id not in {p.get("id") for p in conf["providers"]}:
            raise AIError(f"找不到引擎 {provider_id}")
        conf["route"] = provider_id
        self.set_config(conf)
        db.log_event(f"默认 AI 引擎改为 {provider_id}", category="ai")

    # ---- 调用 ----

    async def chat(
        self,
        messages: Iterable[ChatMessage | dict[str, Any]],
        *,
        temperature: float = 0.7,
        max_tokens: int | None = None,
        provider_id: str | None = None,
        model: str | None = None,
        allow_fallback: bool = True,
        **kwargs: Any,
    ) -> ChatResult:
        """发一次对话。

        provider_id 指定了就只用它（失败直接抛，不降级）。
        否则按 priority 顺序试，allow_fallback=False 时只试首选。

        ★ 图片安全闸门（2026-11-30）：超长整页截图会被模型判为敏感图，
          一次 500 就能把熔断链全拖死（表现为「所有模型都坏了」）。
          这里在出网前统一过闸 —— 超限自动降采样，救不回来就拦掉那张图。
        """
        msgs = [_norm(m) for m in messages]
        if not msgs:
            raise AIError("消息列表为空")

        # ---- 图片安全闸门（纯文本消息零影响）----
        msgs = image_guard.guard_messages(msgs)

        providers = self.providers()
        if not providers:
            raise AIError("没有配置任何 AI 引擎")

        if provider_id:
            providers = [p for p in providers if p.id == provider_id]
            if not providers:
                raise AIError(f"找不到引擎 `{provider_id}`")
            allow_fallback = False

        route = str(self.config().get("route") or "local")
        if route != "local" and route != "auto" and not provider_id:
            # 指定了默认引擎：把它排到最前
            ordered = sorted(providers, key=lambda p: (p.id != route, p.priority))
            providers = ordered

        errors: list[str] = []
        for idx, prov in enumerate(providers):
            try:
                # 临时切到指定模型
                orig_model = prov.model
                if model:
                    prov.model = model
                try:
                    res = await prov.complete(
                        msgs,
                        temperature=temperature,
                        max_tokens=max_tokens,
                        **kwargs,
                    )
                finally:
                    prov.model = orig_model

                res.degraded = idx > 0
                if res.degraded:
                    db.log_event(
                        f"AI 降级：首选不可用，改用 {prov.label}",
                        level="warn", category="ai",
                        detail="; ".join(errors),
                    )
                return res
            except AIError as e:
                errors.append(f"{prov.label}：{e}")
                if not allow_fallback:
                    raise
                continue

        raise AIError("所有引擎都失败了：\n" + "\n".join(errors))

    async def complete(self, prompt: str, **kwargs: Any) -> ChatResult:
        """便捷方法：单条 user 消息。"""
        return await self.chat([ChatMessage("user", prompt)], **kwargs)

    # --------------------------------------------------------------
    # 流式
    # --------------------------------------------------------------

    def _ordered_providers(
        self,
        provider_id: str | None,
    ) -> list[Provider]:
        """按路由规则排出 provider 顺序。"""
        providers = self.providers()
        if not providers:
            raise AIError("没有配置任何 AI 引擎")
        if provider_id:
            providers = [p for p in providers if p.id == provider_id]
            if not providers:
                raise AIError(f"找不到引擎 `{provider_id}`")
            return providers
        route = str(self.config().get("route") or "local")
        if route != "local" and route != "auto":
            # 指定了默认引擎：把它排到最前
            providers = sorted(providers, key=lambda p: (p.id != route, p.priority))
        return providers

    async def stream(
        self,
        messages: Iterable[ChatMessage | dict[str, Any]],
        *,
        temperature: float = 0.7,
        max_tokens: int | None = None,
        provider_id: str | None = None,
        model: str | None = None,
        allow_fallback: bool = True,
        **kwargs: Any,
    ) -> AsyncIterator[str]:
        """流式对话，产出逐段文本。

        ★ 降级链和 ``chat()`` 一样：首选引擎失败会换下一个引擎。
          但注意 —— **流式一旦吐出内容就不能换引擎**（前端已经显示了一部分），
          所以只有「一个字都还没吐」时才允许降级。
        """
        msgs = [_norm(m) for m in messages]
        if not msgs:
            raise AIError("消息列表为空")
        msgs = image_guard.guard_messages(msgs)

        providers = self._ordered_providers(provider_id)
        errors: list[str] = []
        for idx, prov in enumerate(providers):
            orig_model = prov.model
            if model:
                prov.model = model
            got_any = False
            try:
                async for piece in prov.stream(
                    msgs,
                    temperature=temperature,
                    max_tokens=max_tokens,
                    **kwargs,
                ):
                    got_any = True
                    yield piece
                return
            except AIError as e:
                errors.append(f"{prov.label}：{e}")
                # 已经吐过内容 → 不能静默换引擎（前端会看到两段拼接的怪东西）
                if got_any or not allow_fallback:
                    raise
                continue
            finally:
                prov.model = orig_model

        raise AIError("所有引擎都失败了：\n" + "\n".join(errors))

    async def vision(
        self,
        prompt: str,
        images: list[dict[str, Any]],
        *,
        system: str = "",
        **kwargs: Any,
    ) -> ChatResult:
        """便捷方法：带图片的一次对话（视觉识别）。

        ``images`` 元素形如：
            {"data": b"\\x89PNG...", "media_type": "image/png"}
            {"url": "https://example.com/a.jpg", "media_type": "image/jpeg"}
        """
        msgs: list[ChatMessage] = []
        if system:
            msgs.append(ChatMessage("system", system))
        msgs.append(ChatMessage.with_images("user", prompt, images))
        return await self.chat(msgs, **kwargs)

    async def health(self) -> list[dict[str, Any]]:
        """逐个引擎探活。"""
        out: list[dict[str, Any]] = []
        for p in self.providers():
            try:
                ok, msg = await p.health()
            except Exception as e:      # noqa: BLE001
                ok, msg = False, str(e)
            out.append({
                "id": p.id,
                "label": p.label,
                "type": p.type,
                "type_text": PROVIDER_TYPE_TEXT.get(p.type, p.type),
                "model": p.model,
                "base_url": p.base_url,
                "priority": p.priority,
                "healthy": ok,
                "message": msg,
                "has_key": bool(p.api_key()),
                "key_env": p.api_key_env,
            })
        return out

    async def list_models(self, provider_id: str) -> list[dict[str, Any]]:
        """列某引擎可用的模型。"""
        for p in self.providers():
            if p.id == provider_id:
                return await p.list_models()
        raise AIError(f"找不到引擎 `{provider_id}`")


def _norm(m: ChatMessage | dict[str, Any]) -> ChatMessage:
    """把 dict 形态的消息规范成 ChatMessage。

    老调用方传 ``{"role": ..., "content": ...}`` 的行为完全不变；
    新增可选的 ``images`` 键（列表，元素形如
    ``{"data": b"...", "media_type": "image/png"}``）。
    """
    if isinstance(m, ChatMessage):
        return m
    raw_images = m.get("images") or []
    images: list[dict[str, Any]] = []
    for img in raw_images:
        if isinstance(img, dict):
            images.append(img)
    return ChatMessage(role=str(m.get("role", "user")),
                       content=str(m.get("content", "")),
                       images=images)


# 全局单例
ai = AIService()
