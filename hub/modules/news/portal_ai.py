"""新闻讯息 · **门户 AI 剖析**（鼠标选中即出大白话解释）。

★ 定位：
  报纸版式里的「观察」是**出报时**批量算好的静态文字；
  门户要的是**鼠标选中一条新闻 ⇒ 右侧立刻出现实时分析**，
  所以这里需要：
    1. **快** —— 短提示词 + 限制输出长度 + 走工作台统一 AI 层
    2. **不阻塞** —— 服务端异步处理，前端不等待列表交互
    3. **不重复算** —— 结果落 `news_analyses` 表，同一条新闻只算一次

★ 复用 `ai_helper.py` 的分层思路（走 `hub.ai_service`，不自己读 .env），
  但**不复用它的提示词** —— 报纸要「克制中性」，门户要「大白话」。

★ 提示词的核心约束（★ 用户明确要求 ★）：
    - 不用术语
    - 像跟朋友聊天
    - 讲清楚「这条新闻意味着什么」
    - 讲清楚「对生活 / 工作有什么影响」

★ 引擎选择（★ 实测结论 ★）：
  本机 LM Studio 的 `qwen4-35b-a3b-uncensored` **会把 token 全烧在
  `reasoning_content` 上**，`content` 返回空串（实测 max_tokens=1200 仍空，
  耗时 18 秒）—— ★ 这就是「只出思考不出答案」。
  ⇒ 剖析任务**默认走工作台默认引擎**（minimax-cn / MiniMax-M3，实测 2.3 秒
    且输出完整大白话）。
  ⇒ 本地引擎**只作兜底**：默认引擎失败时才试；且必须把
    `reasoning_content` 一起取出来（本地模型有时把答案塞在 reasoning 尾巴）。
"""
from __future__ import annotations

import asyncio
import json
import re
import time
from typing import Any

from hub import ai_service

# ★ 本地兜底引擎（LM Studio）。主键要与 `hub.ai` 的 provider id 一致。
LOCAL_PROVIDER = "lmstudio"
LOCAL_MODEL = "qwen4-35b-a3b-uncensored"

# ★ 本地模型 thinking 太长 ⇒ 给足 max_tokens（★ 用户明确提醒过 ★）
LOCAL_MAX_TOKENS = 1600

# ★ 分析结果的段落切分：模型按固定标签输出，前端按段落渲染。
_ANALYSIS_PROMPT = """你是一个新闻解读的人，给普通人讲新闻。

请用**大白话**解读下面这条新闻，就像跟朋友聊天一样：
- 不用任何专业术语、缩写、行业黑话；
- 先说清楚「这条新闻到底意味着什么」；
- 再说「这对我的生活有什么影响」；
- 最后说「这对我的工作有什么影响」；
- 如果某一部分确实没什么影响，就直接写「对生活没什么特别影响」这样的大白话，不要硬编。

严格按下面三段输出，每段一行，一行开头用标签：
意味着：<这段用大白话说这条新闻意味着什么>
生活：<这段用大白话说对生活的影响>
工作：<这段用大白话说对工作的影响>

三段之外不要输出任何东西，不要标题，不要列表符号。

标题：{title}
{body}"""


def _clean(s: Any) -> str:
    """去掉模型爱加的前后废话和 markdown 记号。"""
    t = str(s or "").strip()
    t = re.sub(r"^```[a-zA-Z]*\s*", "", t)
    t = re.sub(r"```\s*$", "", t)
    # 去掉行首的 markdown 记号
    t = re.sub(r"^[-*·•]\s*", "", t, flags=re.M)
    # 去掉可能的引号包裹
    t = t.strip("「」\"'“”")
    return t.strip()


def _parse_sections(text: str) -> dict[str, str]:
    """把模型输出切成 meaning / life / work 三段。

    ★ 模型不守规矩是常态，所以：先按标签切；切不出来就按段落猜；
      再切不出来就整段塞进 meaning（前端仍能显示）。
    """
    out = {"meaning": "", "life": "", "work": ""}
    t = str(text or "").strip()
    if not t:
        return out

    # ① 按「标签：内容」切
    pat = re.compile(
        r"(?:^|\n)\s*(?:【\s*)?(意味着|生活|工作)(?:】)?\s*[:：]\s*",
        re.M)
    parts = list(pat.finditer(t))
    if parts:
        keys = {"意味着": "meaning", "生活": "life", "工作": "work"}
        for i, m in enumerate(parts):
            end = parts[i + 1].start() if i + 1 < len(parts) else len(t)
            key = keys.get(m.group(1))
            if not key:
                continue
            val = _clean(t[m.end():end])
            if val:
                out[key] = val
        if any(out.values()):
            return out

    # ② 按空行切三段
    paras = [_clean(p) for p in re.split(r"\n\s*\n", t) if _clean(p)]
    if len(paras) >= 3:
        out["meaning"], out["life"], out["work"] = paras[0], paras[1], paras[2]
        return out
    if len(paras) == 2:
        out["meaning"], out["life"] = paras
        return out
    if len(paras) == 1:
        out["meaning"] = paras[0]
    return out


def _body_excerpt(item: dict[str, Any], limit: int = 1200) -> str:
    """拼正文摘要喂给模型（太长会拖慢首字返回）。"""
    parts: list[str] = []
    sub = _clean(item.get("subtitle") or "")
    if sub:
        parts.append(sub)
    body = str(item.get("body") or "").strip()
    if body:
        parts.append(body[:limit])
    obs = _clean(item.get("observation") or "")
    if obs:
        parts.append(obs[:300])
    src = _clean(item.get("source_text") or "")
    if src:
        parts.append(f"（来源：{src[:160]}）")
    return "\n".join(parts) or "（正文暂缺，只有标题）"


def _prompt_for(item: dict[str, Any]) -> str:
    title = _clean(item.get("title") or "（无标题）")
    return _ANALYSIS_PROMPT.format(title=title, body=_body_excerpt(item))


async def _call(prompt: str, *, provider_id: str | None,
                model: str | None, max_tokens: int,
                timeout: float) -> dict[str, Any]:
    """一次 AI 调用。★ ``with_longterm=False``：不注入长期记忆，要快。"""
    return await ai_service.chat(
        [{"role": "user", "content": prompt}],
        temperature=0.65,
        max_tokens=max_tokens,
        with_longterm=False,      # ★ 别注入长期记忆：要快
        timeout=timeout,
        retries=1,
        provider_id=provider_id,
        model=model,
    )


def _pick_text(res: dict[str, Any]) -> str:
    """取模型正文。

    ★ 本地模型（qwen thinking 系）有时把正文塞在 ``reasoning_content``，
      ``content`` 反而是空串 —— 两个都取，content 空就用 reasoning 的尾巴。
    """
    text = str(res.get("text") or "").strip()
    if text:
        return text
    # ai_service.chat 返回的是 ChatResult.to_dict()，一般不含 reasoning；
    # 但不同 provider 字段名可能不同，这里兜底扫一遍。
    for key in ("reasoning_content", "reasoning", "thinking"):
        v = res.get(key)
        if isinstance(v, str) and v.strip():
            # 取 reasoning 的后半段（答案通常在最后）
            tail = v.strip().split("\n\n")
            return tail[-1].strip() if tail else v.strip()
    return ""


async def analyze_async(item: dict[str, Any], *,
                        timeout: float = 20.0,
                        prefer_local: bool = False) -> dict[str, Any]:
    """异步分析一条新闻。返回 dict（含 text / meaning / life / work / 耗时）。

    ★ 默认走工作台默认引擎（快、输出完整）；
      `prefer_local=True` 或默认引擎失败时，退到本地 LM Studio。
    """
    t0 = time.time()
    prompt = _prompt_for(item)

    # 引擎尝试顺序
    attempts: list[tuple[str | None, str | None, int]] = []
    if prefer_local:
        attempts.append((LOCAL_PROVIDER, LOCAL_MODEL, LOCAL_MAX_TOKENS))
        attempts.append((None, None, 420))
    else:
        attempts.append((None, None, 420))
        attempts.append((LOCAL_PROVIDER, LOCAL_MODEL, LOCAL_MAX_TOKENS))

    last_err = ""
    for provider_id, model, max_tokens in attempts:
        try:
            res = await _call(prompt, provider_id=provider_id, model=model,
                              max_tokens=max_tokens, timeout=timeout)
        except Exception as e:                       # noqa: BLE001
            last_err = str(e)
            continue
        raw = _pick_text(res)
        if not raw:
            last_err = "模型只返回了思考内容，没有正文"
            continue
        secs = _parse_sections(raw)
        text = _clean(raw)
        # ★ 三段切不出来时，把整段当 meaning（前端显示得出来）
        if not secs["meaning"] and text:
            secs["meaning"] = text
        return {
            "ok": True,
            "text": text,
            "meaning": secs["meaning"],
            "life": secs["life"],
            "work": secs["work"],
            "provider": str(res.get("provider") or provider_id or ""),
            "model": str(res.get("model") or model or ""),
            "elapsed_ms": int((time.time() - t0) * 1000),
        }

    return {
        "ok": False,
        "error": last_err or "AI 调用失败",
        "text": "",
        "meaning": "",
        "life": "",
        "work": "",
        "elapsed_ms": int((time.time() - t0) * 1000),
    }


def analyze_sync(item: dict[str, Any], *, timeout: float = 20.0,
                 prefer_local: bool = False) -> dict[str, Any]:
    """同步包装（给非 async 上下文用）。"""
    try:
        asyncio.get_running_loop()
    except RuntimeError:
        return asyncio.run(analyze_async(item, timeout=timeout,
                                          prefer_local=prefer_local))
    import concurrent.futures
    with concurrent.futures.ThreadPoolExecutor(max_workers=1) as pool:
        return pool.submit(lambda: asyncio.run(
            analyze_async(item, timeout=timeout,
                          prefer_local=prefer_local))).result()
