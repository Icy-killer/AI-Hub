"""LLM 客户端（迁入贾虎 AI 工作台版）。

**铁律 3：模型走工作台。**
首选路径是 `hub.ai.chat()` —— 走工作台统一模型层（引擎路由 / 降级 / 模型维护）。
原来的直连 LM Studio（`LocalLLM`）保留为**兜底**：工作台没配引擎时仍能跑。

对外接口保持原样（`chat()` / `json_call()` / `health()`），
所以 `agents.py` 等调用方一行都不用改。
"""
from __future__ import annotations

import asyncio
import json
import time
import urllib.error
import urllib.request
from typing import Any

from . import config
from .schema import extract_json


class LLMError(RuntimeError):
    pass


def _hub_ai():
    """取工作台的 AI 门面（拿不到就返回 None）。"""
    try:
        import sys
        root = config.MODULE_DIR.parent.parent
        if str(root) not in sys.path:
            sys.path.insert(0, str(root))
        from hub.ai import ai  # noqa: WPS433
        return ai
    except Exception:  # noqa: BLE001
        return None


class LocalLLM:
    """直连 LM Studio / 任意 OpenAI 兼容端点。**工作台没配引擎时的兜底。**"""

    def __init__(self, base: str | None = None, model: str | None = None,
                 timeout: int = 1800, enable_thinking: bool = False) -> None:
        self.base = (base or config.LLM_BASE).rstrip("/")
        self.model = model or config.LLM_MODEL
        self.timeout = timeout
        # Qwen3.6-35B-A3B 等是推理模型，默认会烧满 max_tokens 做 thinking，
        # 导致 content 为空。结构化生成一律关闭 thinking。
        self.enable_thinking = enable_thinking

    # ------------------------------------------------------------ 低层

    def _post(self, path: str, payload: dict[str, Any]) -> dict[str, Any]:
        req = urllib.request.Request(
            self.base + path,
            data=json.dumps(payload).encode("utf-8"),
            headers={"Content-Type": "application/json"},
        )
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as r:
                return json.loads(r.read())
        except urllib.error.HTTPError as e:
            body = e.read().decode(errors="replace")
            raise LLMError(f"LLM HTTP {e.code}: {body[:500]}") from e
        except urllib.error.URLError as e:
            raise LLMError(
                f"无法连接本地 LLM {self.base}：{e.reason}。"
                "请确认 LM Studio 正在运行并已加载模型。"
            ) from e

    def health(self) -> dict[str, Any]:
        try:
            with urllib.request.urlopen(self.base + "/models", timeout=10) as r:
                data = json.loads(r.read())
            return {"ok": True, "models": [m.get("id") for m in data.get("data", [])]}
        except Exception as e:  # noqa: BLE001
            return {"ok": False, "error": str(e)}

    # ------------------------------------------------------------ 对话

    def chat(self, system: str, user: str,
             temperature: float = 0.7,
             max_tokens: int = 4096,
             retries: int = 2) -> str:
        payload = {
            "model": self.model,
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": user},
            ],
            "temperature": temperature,
            "max_tokens": max_tokens,
        }
        if not self.enable_thinking:
            payload["chat_template_kwargs"] = {"enable_thinking": False}
        last: Exception | None = None
        for attempt in range(retries + 1):
            try:
                data = self._post("/chat/completions", payload)
                msg = data["choices"][0]["message"]
                content = (msg.get("content") or "").strip()
                if content:
                    return content
                # 推理模型把 token 全烧在 thinking 上 → 取出 reasoning 里的 JSON
                reasoning = (msg.get("reasoning_content")
                             or msg.get("reasoning") or "").strip()
                if reasoning:
                    try:
                        extract_json(reasoning)
                        return reasoning
                    except ValueError:
                        pass
                last = LLMError(
                    "模型返回空内容"
                    + ("（thinking 耗尽 max_tokens）" if reasoning else ""))
                if attempt < retries:
                    payload["max_tokens"] = min(int(max_tokens * 2), 16384)
                    payload["chat_template_kwargs"] = {"enable_thinking": False}
            except (LLMError, KeyError, IndexError) as e:
                last = e
            if attempt < retries:
                time.sleep(2 * (attempt + 1))
        raise LLMError(f"LLM 调用失败：{last}")

    # ------------------------------------------------------------ 结构化

    def json_call(self, system: str, user: str,
                  schema: dict[str, Any] | None = None,
                  temperature: float = 0.7,
                  max_tokens: int = 4096,
                  retries: int = 2) -> Any:
        """要求模型输出 JSON，并稳健解析。schema 会被写进提示词做约束。"""
        sys_p = system
        if schema:
            sys_p += (
                "\n\n严格输出 JSON，不要任何解释文字、不要 markdown 围栏。"
                "必须符合以下 JSON Schema：\n"
                + json.dumps(schema, ensure_ascii=False, indent=2)
            )
        else:
            sys_p += "\n\n严格输出 JSON，不要任何解释文字、不要 markdown 围栏。"

        last: Exception | None = None
        for attempt in range(retries + 1):
            text = self.chat(sys_p, user, temperature=temperature,
                             max_tokens=max_tokens, retries=1)
            try:
                return extract_json(text)
            except ValueError as e:
                last = e
                if attempt < retries:
                    # 把失败信息回灌，让模型自我纠正
                    user = user + (
                        f"\n\n[上一次输出无法解析为 JSON：{e}。请只输出合法 JSON。]"
                    )
        raise LLMError(f"模型连续输出无法解析的 JSON：{last}")

    def json_call_chunked(self, system: str, user: str,
                          schema: dict[str, Any],
                          chunk_hint: str,
                          temperature: float = 0.7,
                          max_tokens: int = 4096) -> Any:
        """同 json_call，但额外附带分块提示（用于超长剧本分段生成）。"""
        return self.json_call(
            system, user + "\n\n" + chunk_hint, schema,
            temperature=temperature, max_tokens=max_tokens)


class HubLLM(LocalLLM):
    """走工作台统一模型层（`hub.ai.chat()`）。

    与父类同接口：调用方不需要改。区别只是把 HTTP 直连换成了
    工作台的引擎路由（自带降级、模型维护、超时策略）。
    """

    def __init__(self, base: str | None = None, model: str | None = None,
                 timeout: int = 1800, enable_thinking: bool = False) -> None:
        super().__init__(base=base, model=model, timeout=timeout,
                         enable_thinking=enable_thinking)
        self._ai = _hub_ai()

    # -- 探活：问工作台要引擎列表 --

    def health(self) -> dict[str, Any]:
        ai = self._ai
        if ai is None:
            return {"ok": False, "error": "工作台 AI 模块不可用（hub.ai 导入失败）",
                    "source": "hub"}
        try:
            rows = asyncio.run(ai.health())
        except Exception as e:  # noqa: BLE001
            return {"ok": False, "error": str(e), "source": "hub"}
        healthy = [r for r in rows if r.get("healthy")]
        return {
            "ok": bool(healthy),
            "source": "hub",
            "route": ai.config().get("route"),
            "engines": rows,
            "models": [r.get("model") for r in healthy],
            "error": "" if healthy else "工作台没有可用的 AI 引擎",
        }

    # -- 对话：走 hub.ai --

    def chat(self, system: str, user: str,
             temperature: float = 0.7,
             max_tokens: int = 4096,
             retries: int = 2) -> str:
        ai = self._ai
        if ai is None:
            return super().chat(system, user, temperature=temperature,
                                max_tokens=max_tokens, retries=retries)

        last: Exception | None = None
        for attempt in range(retries + 1):
            try:
                res = asyncio.run(ai.chat(
                    [{"role": "system", "content": system},
                     {"role": "user", "content": user}],
                    temperature=temperature,
                    max_tokens=max_tokens,
                ))
                # ★★ 2026-12-04 真 bug 修复：
                #   `hub.ai.ai.chat()` 返回的是 **ChatResult 对象**，字段名是 ``text``，
                #   **没有 ``content`` 属性** → 原来 `getattr(res, "content", "")`
                #   恒为 "" → 每次都判「工作台引擎返回空内容」→ 退回直连 LM Studio。
                #   ★ 等于「漫剧走工作台引擎」这条路**从来没走通过**。
                #   ⚠️ 注意：`hub.ai.ai.chat()` 返回**对象**（用 `.text`），
                #      而 `hub.ai_service.chat()` 返回**dict**（用 `["text"]`）—— 两者不能混用。
                content = ""
                if isinstance(res, dict):
                    content = (res.get("text") or "").strip()
                else:
                    content = (getattr(res, "text", "") or "").strip()
                if content:
                    return content
                last = LLMError("工作台引擎返回空内容")
            except Exception as e:  # noqa: BLE001
                last = e
            if attempt < retries:
                time.sleep(2 * (attempt + 1))
        # 工作台全挂 → 退到直连 LM Studio
        try:
            return super().chat(system, user, temperature=temperature,
                                max_tokens=max_tokens, retries=0)
        except Exception as e:  # noqa: BLE001
            raise LLMError(f"工作台引擎与本地 LLM 均失败：{last} / {e}") from e


def make_llm(**kw: Any) -> LocalLLM:
    """工厂：能用工作台就用工作台，否则退回直连。

    `MANJU_LLM_MODE` 可强制：`hub` / `local`。
    """
    mode = (config.os.environ.get("MANJU_LLM_MODE") or "auto").lower()
    if mode == "local":
        return LocalLLM(**kw)
    if mode == "hub":
        return HubLLM(**kw)
    ai = _hub_ai()
    if ai is None:
        return LocalLLM(**kw)
    try:
        rows = asyncio.run(ai.health())
        if any(r.get("healthy") for r in rows):
            return HubLLM(**kw)
    except Exception:  # noqa: BLE001
        pass
    return LocalLLM(**kw)
