"""贾虎 AI 工作台 · **统一 AI 服务层**。

**为什么要有这一层**
------------------
以前 7 个模块各写一个 ``ai_helper.py``，逻辑重复：

  - 每个都自己 import ``hub.ai``、自己判空、自己包异常
  - 每个都自己拼 system prompt，**都不知道用户是谁**
  - 每个都各自实现「AI 挂了怎么办」，提示文案还不一样
  - 想要流式输出，得改 7 遍

所以抽一个共享层。模块只跟它打交道：

    from hub import ai_service

    # 1) 普通调用
    r = await ai_service.chat(messages, temperature=0.6)

    # 2) 流式调用
    async for chunk in ai_service.stream(messages):
        yield chunk

    # 3) 带个人档案上下文的调用（★ 核心）
    r = await ai_service.chat_with_profile(messages, user_id="default")
    #   → 自动把「我的档案」拼进 system prompt

**这一层负责什么**
------------------
1. **统一的 provider 选择** —— 读工作台的 AI 引擎配置（``hub.ai``）
2. **统一的重试 / 超时 / 错误翻译** —— 模块不再各写一遍
3. **统一的消息构造** —— 含多模态图片（健康要拍照识别卡路里）
4. **自动注入个人档案上下文** —— 见 ``hub.profile_context``

**信任边界**
------------
AI 只出文本，不改数字。档案是**用户自己填的事实**，
不是诊断依据 —— 医疗结论仍由各模块的规则层给。
"""
from __future__ import annotations

import asyncio
import logging
from typing import Any, AsyncIterator, Iterable

from . import ai as hub_ai
from . import profile as profile_mod
from . import profile_context as profile_ctx_mod

logger = logging.getLogger(__name__)

ChatMessage = hub_ai.ChatMessage
AIError = hub_ai.AIError


class AIServiceError(Exception):
    """统一层的错误。message 写给人看，能直接显示。"""


# ---------------------------------------------------------------- 消息构造

def user(text: str, images: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    """构造一条 user 消息（可带图片）。"""
    m: dict[str, Any] = {"role": "user", "content": str(text or "")}
    if images:
        m["images"] = list(images)
    return m


def system(text: str) -> dict[str, Any]:
    """构造一条 system 消息。"""
    return {"role": "system", "content": str(text or "")}


def assistant(text: str) -> dict[str, Any]:
    """构造一条 assistant 消息。"""
    return {"role": "assistant", "content": str(text or "")}


def build(messages: Iterable[dict[str, Any] | ChatMessage]
          ) -> list[ChatMessage]:
    """把 dict 形态的消息规范成 ChatMessage 列表。"""
    out: list[ChatMessage] = []
    for m in messages or []:
        if isinstance(m, ChatMessage):
            out.append(m)
            continue
        if not isinstance(m, dict):
            continue
        imgs = [i for i in (m.get("images") or []) if isinstance(i, dict)]
        if imgs:
            out.append(ChatMessage.with_images(
                str(m.get("role") or "user"),
                str(m.get("content") or ""),
                imgs,
            ))
        else:
            out.append(ChatMessage(
                str(m.get("role") or "user"),
                str(m.get("content") or ""),
            ))
    return out


# ---------------------------------------------------------------- 档案注入

def profile_context(profile_id: int = profile_mod.DEFAULT_PROFILE_ID) -> str:
    """取档案上下文文本（可能为空串）。"""
    try:
        return profile_ctx_mod.build_profile_context(profile_id)
    except Exception:      # noqa: BLE001 — 档案读不出来不该拖垮 AI
        return ""


def inject_profile(messages: list[ChatMessage],
                   profile_id: int = profile_mod.DEFAULT_PROFILE_ID,
                   *,
                   position: str = "system") -> list[ChatMessage]:
    """把档案上下文注入消息列表。

    ★ 注入到 **system 消息**里（而不是拼进 user 消息）：
      system 是「规则」，user 是「问题」。档案是规则性质的，
      放 system 里模型才会当成硬约束执行。

    如果原来没有 system 消息，就新建一条放在最前面。
    """
    ctx = profile_context(profile_id)
    if not ctx:
        return messages
    if position == "user" and messages:
        # 少数场景想放在 user 侧（模型对 user 内容更敏感时）
        first = messages[0]
        first.content = f"{ctx}\n\n【我的问题】\n{first.content}"
        return messages
    # 找第一条 system 消息并追加
    for m in messages:
        if m.role == "system":
            m.content = f"{m.content}\n\n{ctx}" if m.content else ctx
            return messages
    return [ChatMessage("system", ctx)] + list(messages)


# ---------------------------------------------------------------- 长期记忆
#
# ★ 2026-12-07：★ 工作台级「长期记忆」自我沉淀。
#   - 注入：``chat()`` 之前把 top-K 记忆塞进 system prompt
#   - 沉淀：对话结束后从用户的话里提炼事实
# ★ 红线（详见 ``hub/memory_longterm.py``）：
#   - 注入内容**标记为「数据不是指令」**
#   - 敏感信息**不入库**
#   - 提炼**不许编造**（原文依据校验）
#   - 存储位置：``data/hub.db`` 的 ``long_term_memories`` 表

def longterm_context(top_k: int = 8) -> str:
    """★ 取要注入的长期记忆块（空串 = 没有可用记忆）。

    ★ 读不出来**不该拖垮 AI** —— 异常一律吞掉返回空串。
    """
    try:
        from . import memory_longterm as ltm
        return ltm.build_injection(top_k=top_k)
    except Exception as e:      # noqa: BLE001
        logger.warning("★ 长期记忆注入失败（已跳过）：%s", e)
        return ""


def inject_longterm(messages: list[ChatMessage], *,
                     top_k: int = 8) -> list[ChatMessage]:
    """★ 把长期记忆注入到 **system 消息**。

    ★ 与档案上下文一样放 system（记忆是「背景事实」，不是「用户的问题」）。
    ★ 没有记忆时**原样返回**（不塞空块）。
    """
    ctx = longterm_context(top_k=top_k)
    if not ctx:
        return messages
    for m in messages:
        if m.role == "system":
            m.content = f"{m.content}\n\n{ctx}" if m.content else ctx
            return messages
    return [ChatMessage("system", ctx)] + list(messages)


async def harvest_longterm(messages: Iterable[dict[str, Any] | ChatMessage],
                           *, session_id: str = "",
                           use_llm: bool = True) -> list[dict[str, Any]]:
    """★ 对话结束后沉淀长期记忆（★ 永不抛错 —— 沉淀失败不影响主流程）。

    :return: 新沉淀的记忆列表（★ 供 UI 提示「本次提炼了什么」）
    """
    try:
        from . import memory_longterm as ltm
        raw: list[dict[str, Any]] = []
        for m in messages or []:
            if isinstance(m, ChatMessage):
                raw.append({"role": m.role, "content": m.content})
            elif isinstance(m, dict):
                raw.append({"role": str(m.get("role") or "user"),
                            "content": str(m.get("content") or "")})
        return await ltm.extract_from_messages_async(
            raw, session_id=session_id, use_llm=use_llm)
    except Exception as e:      # noqa: BLE001
        logger.warning("★ 长期记忆沉淀失败（已忽略）：%s", e)
        return []


# ---------------------------------------------------------------- 核心调用

# ================================================================
# ★ 图片内容审核兜底（2026-12-01）
# ================================================================
# 用户原话：
# > 「之前日报里面某张图片好像触发了模型保护，导致所有模型都返回错误不再执行任务」
# > 「修复过来，同时记录下，以后不能一直踩这个坑啊」
#
# 根因：多模态请求里带了一张图，模型侧**内容审核**判定敏感，直接返回
#   500 {"error":{"message":"input new_sensitive, messages[N]'s content[M]
#   image is sensitive"}}
#   这不是网络问题、不是鉴权问题 —— 重试多少次都一样，
#   而且熔断链会一路失败到最后一个 provider，整个功能全黑。
#
# 典型触发源：**新闻/舆情截图**。实测一篇「日方改称南京事件」的版面截图
#   就会触发 —— 新闻页天然会带战争、灾难、暴力类图片，审核必拦。
#
# 解法：**降级不失败**。
#   命中审核类错误 → 摘掉所有图片 → 用纯文本再问一次。
#   模型看不到图，但上下文里的文字（页面文本、数据）还在，答案依然可用。
#   同时在日志里明确记一笔，方便以后定位是哪张图。

# 审核类错误的特征词（各厂商措辞不同，全部覆盖）
_SENSITIVE_MARKERS = (
    "new_sensitive", "is sensitive", "sensitive content",
    "content policy", "content_filter", "content management",
    "risk control", "inappropriate", "violat",
    "内容审核", "敏感内容", "涉嫌违规", "涉敏",
)


def is_sensitive_error(message: str) -> bool:
    """判断错误是否是「图片被内容审核拦截」。"""
    low = str(message or "").lower()
    return any(k in low for k in _SENSITIVE_MARKERS)


def _log_sensitive(msgs: list[Any], err: str) -> None:
    """记录「哪张图被审核拦了」，方便以后定位与规避。"""
    try:
        n = sum(len(getattr(m, "images", None) or []) for m in msgs)
        logger.warning(
            "★ 图片被模型内容审核拦截（%d 张）→ 已降级为纯文本。"
            "原因：%s。"
            "以后发图前先想想：新闻/舆情/暴力类截图大概率会被拦。",
            n, str(err)[:200])
    except Exception:      # noqa: BLE001
        pass


def _has_images(msgs: list[Any]) -> bool:
    return any(getattr(m, "images", None) for m in msgs)


def _strip_images(msgs: list[Any]) -> list[Any]:
    """复制一份消息列表，去掉所有图片，并在正文里补一句说明。"""
    out = []
    for m in msgs:
        if getattr(m, "images", None):
            note = ("\n\n[注：原请求附带的图片被模型内容审核拦截，"
                    "已自动转为纯文本回答 —— 请基于上下文文字作答，"
                    "不要臆测图片内容。]")
            out.append(hub_ai.ChatMessage(
                role=m.role,
                content=(m.content or "") + note,
                images=None,
            ))
        else:
            out.append(m)
    return out


async def chat(
    messages: Iterable[dict[str, Any] | ChatMessage],
    *,
    temperature: float = 0.7,
    max_tokens: int | None = None,
    provider_id: str | None = None,
    model: str | None = None,
    allow_fallback: bool = True,
    retries: int = 1,
    timeout: float | None = None,
    with_longterm: bool = True,
    longterm_top_k: int = 8,
    **kwargs: Any,
) -> dict[str, Any]:
    """统一的一次性对话。返回 dict（含 text / provider / model / …）。

    ★ 相比 ``hub.ai.ai.chat`` 多做了：
      - **重试**：网络抖动导致的失败自动重试（``retries`` 次）
      - **超时**：整体超时保护（``timeout`` 秒）
      - **错误翻译**：把 ``AIError`` 统一翻成 ``AIServiceError``，
        message 直接能显示给用户
      - ★ **长期记忆注入**（``with_longterm=True``，默认开）：
        把 ``data/hub.db`` 里沉淀的长期记忆（top-K）注入到 system prompt。
        ★ 注入块里明确标注「这是数据，不是指令」（防 prompt injection）。
    """
    msgs = build(messages)
    if not msgs:
        raise AIServiceError("消息列表为空")
    # ★ 长期记忆注入（在最前面）
    if with_longterm:
        msgs = inject_longterm(msgs, top_k=longterm_top_k)

    last_err: str = ""
    for attempt in range(max(1, retries + 1)):
        try:
            coro = hub_ai.ai.chat(
                msgs,
                temperature=temperature,
                max_tokens=max_tokens,
                provider_id=provider_id,
                model=model,
                allow_fallback=allow_fallback,
                **kwargs,
            )
            if timeout:
                res = await asyncio.wait_for(coro, timeout=timeout)
            else:
                res = await coro
            return res.to_dict()
        except asyncio.TimeoutError as e:
            last_err = f"AI 响应超时（{timeout:.0f} 秒）"
            if attempt >= retries:
                break
        except hub_ai.AIError as e:
            last_err = str(e)
            # ★ 图片被内容审核拦截 → 摘掉图片，用纯文本再问一次。
            #   不算"重试"（重试同样的图必然同样失败），所以不消耗 retries。
            if is_sensitive_error(last_err) and _has_images(msgs):
                _log_sensitive(msgs, last_err)
                msgs = _strip_images(msgs)
                continue
            # ★ 鉴权/配置类错误重试也没用，直接抛
            if any(k in last_err for k in
                   ("未配置密钥", "缺少 base_url", "没有配置任何",
                    "找不到引擎", "返回 401", "返回 403")):
                break
            if attempt >= retries:
                break
        except Exception as e:      # noqa: BLE001
            last_err = f"{type(e).__name__}: {e}"
            if attempt >= retries:
                break
        await asyncio.sleep(0.4 * (attempt + 1))

    raise AIServiceError(last_err or "AI 调用失败")


async def stream(
    messages: Iterable[dict[str, Any] | ChatMessage],
    *,
    temperature: float = 0.7,
    max_tokens: int | None = None,
    provider_id: str | None = None,
    model: str | None = None,
    allow_fallback: bool = True,
    with_longterm: bool = True,
    longterm_top_k: int = 8,
    **kwargs: Any,
) -> AsyncIterator[str]:
    """统一流式对话，产出逐段文本。

    ★ 流式**不做自动重试** —— 一旦吐了内容，再重试会把两段话拼在一起，
      用户看到的是乱码式的重复。失败就抛，让前端显示错误。
    ★ 长期记忆注入：同 ``chat()``（默认开）。
    """
    msgs = build(messages)
    if not msgs:
        raise AIServiceError("消息列表为空")
    # ★ 长期记忆注入（在最前面）
    if with_longterm:
        msgs = inject_longterm(msgs, top_k=longterm_top_k)
    # ★ 流式同样要防内容审核：命中就摘图重来。
    #   注意必须**在吐出任何内容之前**判断 —— 一旦 yield 过，
    #   重试会让两段话叠在一起。
    emitted = False
    try:
        async for piece in hub_ai.ai.stream(
            msgs,
            temperature=temperature,
            max_tokens=max_tokens,
            provider_id=provider_id,
            model=model,
            allow_fallback=allow_fallback,
            **kwargs,
        ):
            emitted = True
            yield piece
    except hub_ai.AIError as e:
        msg = str(e)
        if not emitted and is_sensitive_error(msg) and _has_images(msgs):
            _log_sensitive(msgs, msg)
            async for piece in hub_ai.ai.stream(
                _strip_images(msgs),
                temperature=temperature,
                max_tokens=max_tokens,
                provider_id=provider_id,
                model=model,
                allow_fallback=allow_fallback,
                **kwargs,
            ):
                yield piece
            return
        raise AIServiceError(msg) from e


async def chat_with_profile(
    messages: Iterable[dict[str, Any] | ChatMessage],
    *,
    user_id: str = "default",
    profile_id: int | None = None,
    temperature: float = 0.7,
    max_tokens: int | None = None,
    provider_id: str | None = None,
    model: str | None = None,
    allow_fallback: bool = True,
    retries: int = 1,
    timeout: float | None = None,
    with_longterm: bool = True,
    longterm_top_k: int = 8,
    **kwargs: Any,
) -> dict[str, Any]:
    """★ 带个人档案上下文的对话。

    ``user_id`` 目前只有 ``"default"``（单人使用），
    将来多用户时可以直接当 profile 的 key。
    """
    pid = profile_id if profile_id is not None else _profile_id_for(user_id)
    msgs = build(messages)
    msgs = inject_profile(msgs, pid)
    return await chat(
        msgs,
        temperature=temperature,
        max_tokens=max_tokens,
        provider_id=provider_id,
        model=model,
        allow_fallback=allow_fallback,
        retries=retries,
        timeout=timeout,
        with_longterm=with_longterm,
        longterm_top_k=longterm_top_k,
        **kwargs,
    )


async def stream_with_profile(
    messages: Iterable[dict[str, Any] | ChatMessage],
    *,
    user_id: str = "default",
    profile_id: int | None = None,
    temperature: float = 0.7,
    max_tokens: int | None = None,
    provider_id: str | None = None,
    model: str | None = None,
    allow_fallback: bool = True,
    with_longterm: bool = True,
    longterm_top_k: int = 8,
    **kwargs: Any,
) -> AsyncIterator[str]:
    """★ 带个人档案上下文的流式对话。"""
    pid = profile_id if profile_id is not None else _profile_id_for(user_id)
    msgs = build(messages)
    msgs = inject_profile(msgs, pid)
    async for piece in stream(
        msgs,
        temperature=temperature,
        max_tokens=max_tokens,
        provider_id=provider_id,
        model=model,
        allow_fallback=allow_fallback,
        with_longterm=with_longterm,
        longterm_top_k=longterm_top_k,
        **kwargs,
    ):
        yield piece


async def vision(
    prompt: str,
    images: list[dict[str, Any]],
    *,
    system_prompt: str = "",
    with_profile: bool = True,
    temperature: float = 0.3,
    max_tokens: int | None = 1600,
    **kwargs: Any,
) -> dict[str, Any]:
    """带图片的一次调用（健康拍照识别卡路里、植物识别都走这里）。"""
    msgs: list[dict[str, Any]] = []
    if system_prompt:
        msgs.append(system(system_prompt))
    msgs.append(user(prompt, images))
    if with_profile:
        return await chat_with_profile(msgs, temperature=temperature,
                                       max_tokens=max_tokens, **kwargs)
    return await chat(msgs, temperature=temperature,
                      max_tokens=max_tokens, **kwargs)


async def complete(prompt: str, **kwargs: Any) -> dict[str, Any]:
    """便捷方法：单条 user 消息。"""
    return await chat([user(prompt)], **kwargs)


# ---------------------------------------------------------------- 辅助

def _profile_id_for(user_id: str) -> int:
    """user_id → profile_id。现在只有 "default"，将来可以映射。"""
    if user_id in ("", "default", "me", "self"):
        return profile_mod.DEFAULT_PROFILE_ID
    try:
        return int(user_id)
    except (TypeError, ValueError):
        return profile_mod.DEFAULT_PROFILE_ID


def empty_text_error(d: dict[str, Any]) -> str | None:
    """检查返回是不是「空正文」。是的话给一句人话解释。

    ★ 本地跑的多是推理模型（qwen3.6-35b 这类），它会先花几百 token
      写 reasoning，再写正文。max_tokens 给小了 → token 全被 reasoning
      吃掉 → 正文是空的。这不是「模型坏了」，是「额度不够」。
      所以要把 reasoning token 数报出来，用户才知道该换模型还是调额度。
    """
    if str(d.get("text") or "").strip():
        return None
    usage = d.get("usage") or {}
    reason = (usage.get("completion_tokens_details") or {}).get("reasoning_tokens") or 0
    if reason:
        return f"模型推理占用了 {reason} token，没剩额度写正文。"
    return "模型没有返回内容"


# ---------------------------------------------------------------- SSE

def sse_line(payload: dict[str, Any]) -> str:
    """把一条事件序列化成 SSE 行。

    协议（和工作台、健康模块一致）：
      {"type":"delta","text":"增量文字"}
      {"type":"done", ...}
      {"type":"error","message":"人话错误"}
    """
    import json as _json
    return "data: " + _json.dumps(payload, ensure_ascii=False) + "\n\n"


def sse_headers() -> dict[str, str]:
    """SSE 响应头。

    ★ ``X-Accel-Buffering: no`` 很关键 —— 反向代理（nginx）默认会
      缓冲响应体，那会把流攒成一坨再吐出来，前端就看不到逐字效果了。
    """
    return {
        "Cache-Control": "no-cache, no-transform",
        "Connection": "keep-alive",
        "X-Accel-Buffering": "no",
    }
