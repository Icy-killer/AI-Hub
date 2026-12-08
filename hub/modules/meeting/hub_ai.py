"""会议录音模块 · 工作台统一模型层适配。

**模块自己不碰模型、不碰密钥。**

    from hub_ai import hub_chat, hub_models

    text = hub_chat([{"role": "user", "content": "..."}])

设计：
  - 优先走工作台的 ``POST /api/ai/chat``（工作台代发请求、注入密钥）
  - 工作台连不上 → 降级到本机 LM Studio（``http://127.0.0.1:1235/v1``，OpenAI 兼容）
  - 两条路都不通 → 抛异常，由上层决定要不要再退到别处
  - **模块里没有明文密钥**，也不读 ``*_API_KEY``（云端 ASR 走 config.minimax_keys，
    那是另一套 API，与 LLM 无关）

★★ 健康检查绝不能阻塞（2026-11-27 修的启动失败根因）
-------------------------------------------------------
原来 ``hub_health()`` 会在请求线程里同步打回工作台 ``/api/ai/runtime``
（超时 20 秒）。而工作台的 ``POST /api/apps/{id}/start`` 是 async 处理，
里面**同步**做 2 秒健康探测 —— 于是形成死等：

    工作台 start()  ──(同步卡住事件循环)──▶  探测模块 /api/status（2s 超时）
            ▲                                        │
            └────── 模块 /api/status 打回工作台 ◀─────┘

模块的 ``/api/status`` 等不到工作台回话 → 工作台 2 秒超时 →
工作台判定「端口在监听，但 HTTP 无响应」= degraded → 前端显示「启动失败」。
**实测每次从工作台启动都必现**（latency_ms≈2002）。

修法：健康数据由**后台线程**刷新成快照，请求线程只读内存，
一个字节的网络 I/O 都不做 → ``/api/status`` 稳定 1~2ms。
"""
from __future__ import annotations

import json
import threading
import time
import urllib.error
import urllib.request
from typing import Any

import mpaths

HUB_BASE = mpaths.HUB_BASE.rstrip("/")
CHAT_PATH = "/api/ai/chat"
RUNTIME_PATH = "/api/ai/runtime"
MODELS_PATH = "/api/ai/models"

# 工作台默认在 8900，本机 LM Studio 是 1235
LMSTUDIO_BASE = "http://127.0.0.1:1235/v1"

TIMEOUT = 1500            # 真调用（长会议提炼 + 第二遍复核），给足时间
RUNTIME_TIMEOUT = 20.0    # 工作台 /api/ai/runtime 会逐个探活引擎，可能比较慢
HEALTH_TIMEOUT = 1.5      # ★ 后台健康探测专用：短超时，慢就当作「暂不可用」
HEALTH_INTERVAL = 20.0    # 后台刷新间隔（秒）
RUNTIME_FAIL_TTL = 8.0    # 负缓存：探测失败也记一下，别每次请求都去撞墙

_lock = threading.Lock()
_runtime_cache: dict[str, Any] = {"at": 0.0, "data": None}
# 健康快照：{"at": 时间戳, "data": {...}}。data 为 None = 还没探过。
_health_cache: dict[str, Any] = {"at": 0.0, "data": None}
_health_thread: threading.Thread | None = None


class HubAIError(RuntimeError):
    """工作台与本地模型都不通。"""


# ---------------------------------------------------------------- 底层 HTTP

def _post_json(url: str, payload: dict[str, Any], timeout: float) -> tuple[int, str]:
    req = urllib.request.Request(
        url, data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"}, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.status, resp.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as e:
        try:
            body = e.read().decode("utf-8", "replace")
        except Exception:
            body = ""
        return e.code, body or f"HTTP {e.code}"
    except Exception as e:
        return 0, "NETWORK_ERROR: %s" % str(e)[:200]


def _get_json(url: str, timeout: float) -> tuple[int, str]:
    try:
        req = urllib.request.Request(url, method="GET")
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.status, resp.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as e:
        return e.code, ""
    except Exception:
        return 0, ""


# ---------------------------------------------------------------- 运行时配置

def get_runtime(force: bool = False, timeout: float = RUNTIME_TIMEOUT) -> dict[str, Any] | None:
    """取工作台的模型运行时配置。取不到返回 ``None``（调用方降级）。

    带**正负双向缓存**：成功缓存 30 秒，失败缓存 8 秒。
    失败也要缓存，否则工作台一挂，每个调用点都会去等一次超时。
    """
    now = time.time()
    with _lock:
        age = now - _runtime_cache["at"]
        data = _runtime_cache["data"]
        if not force:
            if data is not None and age < 30.0:
                return data
            if data is None and age < RUNTIME_FAIL_TTL:
                return None
    status, body = _get_json(f"{HUB_BASE}{RUNTIME_PATH}", timeout=timeout)
    fresh: dict[str, Any] | None = None
    if status == 200:
        try:
            parsed = json.loads(body)
            if isinstance(parsed, dict):
                fresh = parsed
        except Exception:
            fresh = None
    with _lock:
        _runtime_cache["at"] = time.time()
        _runtime_cache["data"] = fresh
    return fresh


def model_from_runtime(rt: dict[str, Any] | None) -> str:
    """从运行时配置里取「当前会用的模型名」。"""
    if not rt:
        return ""
    for role in ("primary", "cloud", "local"):
        eng = rt.get(role) or {}
        if eng.get("model") and (eng.get("available") or eng.get("configured")):
            return str(eng["model"])
    for eng in rt.get("engines") or []:
        if eng.get("model") and eng.get("available"):
            return str(eng["model"])
    for eng in rt.get("engines") or []:
        if eng.get("model"):
            return str(eng["model"])
    return ""


def models_from_runtime(rt: dict[str, Any] | None) -> list[str]:
    """从运行时配置里取全部模型名（去重保序）。"""
    out: list[str] = []
    if not rt:
        return out
    cur = model_from_runtime(rt)
    if cur:
        out.append(cur)
    for eng in rt.get("engines") or []:
        mid = str(eng.get("model") or "")
        if mid and mid not in out:
            out.append(mid)
    return out


# ---------------------------------------------------------------- 健康快照

def _build_health() -> dict[str, Any]:
    """真去探一次工作台（**只允许后台线程调**）。"""
    rt = get_runtime(force=True, timeout=HEALTH_TIMEOUT)
    if not rt:
        return {"ok": False, "source": "none", "state": "down",
                "message": "工作台未响应（/api/ai/runtime 探测超时）。"
                           "纪要生成会降级到本机 LM Studio。"}
    engines = rt.get("engines") or []
    avail = [e for e in engines if e.get("available")]
    out = {
        "ok": bool(avail),
        "state": "ready" if avail else "no_engine",
        "source": "hub",
        "route": rt.get("route"),
        "model": model_from_runtime(rt),
        "models": models_from_runtime(rt),
        "engines": [
            {"id": e.get("id"), "label": e.get("label"), "model": e.get("model"),
             "available": e.get("available"), "type": e.get("type")}
            for e in engines
        ],
    }
    if not avail:
        out["message"] = "工作台里没有可用的 AI 引擎（去「设置 → AI 引擎」配置或启动一个）"
    return out


def _refresh_health_once() -> dict[str, Any]:
    try:
        snap = _build_health()
    except Exception as e:                      # 后台线程绝不能死
        snap = {"ok": False, "source": "none", "state": "error",
                "message": "探测工作台模型时出错：%s" % str(e)[:160]}
    snap["at"] = time.time()
    with _lock:
        _health_cache["at"] = snap["at"]
        _health_cache["data"] = snap
    return snap


def start_health_refresher(interval: float = HEALTH_INTERVAL) -> None:
    """启动后台健康刷新线程（幂等）。服务一启动就调它。"""
    global _health_thread
    with _lock:
        if _health_thread is not None and _health_thread.is_alive():
            return
        t = threading.Thread(target=_health_loop, args=(interval,),
                             name="hub-ai-health", daemon=True)
        _health_thread = t
    t.start()


def _health_loop(interval: float) -> None:
    while True:
        snap = _refresh_health_once()
        # 正常 20 秒刷一次；探失败（工作台刚好忙/没起）就 5 秒后重试，
        # 免得界面上一个红叉挂很久
        time.sleep(max(3.0, interval if snap.get("ok") else min(interval, 5.0)))


def hub_health() -> dict[str, Any]:
    """给 ``/api/status`` 用的健康快照。

    ★ **只读内存，绝不做网络 I/O** —— 工作台探活只有 2 秒超时，
      这里一旦阻塞就会让工作台误判「启动失败」（见模块 docstring 的时序图）。
      快照还没好就返回「探测中」，那是正常状态，不是故障。
    """
    start_health_refresher()                    # 幂等，保证线程在跑
    with _lock:
        snap = _health_cache["data"]
        at = _health_cache["at"]
    if snap is None:
        return {"ok": True, "source": "hub", "state": "warming", "pending": True,
                "message": "工作台模型探测中…", "models": [], "engines": []}
    out = dict(snap)
    out["age_sec"] = round(max(0.0, time.time() - at), 1)
    if out["age_sec"] > HEALTH_INTERVAL * 3:
        # 线程被卡住很久（极少见）→ 明说数据陈旧，别装作新鲜
        out["stale"] = True
    return out


def current_model_fast() -> str:
    """当前模型名 —— **纯内存读，绝不发网络请求**（启动横幅这类路径用它）。"""
    with _lock:
        snap = _health_cache["data"] or {}
    return str(snap.get("model") or "")


def current_model() -> str:
    """当前会用的模型名。

    先读内存快照（0 耗时）；快照还没探好时退一步读运行时缓存（带负缓存，
    正常也是 0 耗时，最坏 1.5 秒）。**不要在任何「健康检查」路径上调它**，
    也不要在启动横幅这种「宁可不显示也别卡住」的地方用它 —— 那用
    ``current_model_fast()``。
    """
    mid = current_model_fast()
    if mid:
        return mid
    return model_from_runtime(get_runtime(timeout=HEALTH_TIMEOUT))


def current_model_refresh(timeout: float = 4.0) -> str:
    """强制探一次工作台再取模型名（给「自检」这类用户主动点的操作）。"""
    rt = get_runtime(force=True, timeout=timeout)
    mid = model_from_runtime(rt)
    if mid:
        # 顺手把快照刷新，避免别处还显示旧名字
        _refresh_health_once()
    return mid


def hub_model_list() -> list[str]:
    """工作台里现在有哪些模型（纯内存读快照，空表表示还没探到）。"""
    with _lock:
        snap = _health_cache["data"] or {}
    return list(snap.get("models") or [])


def model_known(model: str) -> bool:
    """这个模型名工作台里还有吗？

    快照还没探到 → 返回 True（无从判断就别拦），交给工作台自己路由。
    """
    if not model:
        return True
    known = hub_model_list()
    if not known:
        return True
    return model in known


# ---------------------------------------------------------------- 调用

def hub_models() -> list[str]:
    """列工作台当前可用模型（尽力而为，失败返回空表）。"""
    out = hub_model_list()
    if not out:
        out = models_from_runtime(get_runtime(timeout=HEALTH_TIMEOUT))
    if not out:
        status, body = _get_json(f"{LMSTUDIO_BASE}/models", timeout=5.0)
        if status == 200:
            try:
                for m in (json.loads(body).get("data") or []):
                    mid = str(m.get("id") or "")
                    if mid and mid not in out:
                        out.append(mid)
            except Exception:
                pass
    return sorted(out)


def _call_lmstudio(messages: list[dict[str, str]], model: str,
                   temperature: float, max_tokens: int) -> str:
    payload = {"model": model, "messages": messages,
               "temperature": temperature, "stream": False}
    if max_tokens:
        payload["max_tokens"] = max_tokens
    status, body = _post_json(f"{LMSTUDIO_BASE}/chat/completions", payload, TIMEOUT)
    if status != 200:
        raise HubAIError(f"LM Studio 返回 {status}：{(body or '')[:300]}")
    try:
        data = json.loads(body)
        return (data["choices"][0]["message"]["content"] or "")
    except Exception as e:
        raise HubAIError(f"LM Studio 返回格式异常：{str(body)[:200]}") from e


def hub_chat(messages: list[dict[str, str]], *, temperature: float = 0.35,
             max_tokens: int = 8000, model: str | None = None) -> str:
    """通过工作台调一次大模型，返回文本。

    顺序：工作台 /api/ai/chat → 本机 LM Studio。
    """
    if not messages:
        raise HubAIError("消息列表为空")

    # ① 工作台代发
    payload: dict[str, Any] = {
        "messages": messages,
        "temperature": temperature,
        "max_tokens": max_tokens,
    }
    if model:
        payload["model"] = model
    status, body = _post_json(f"{HUB_BASE}{CHAT_PATH}", payload, TIMEOUT)
    if status == 200:
        try:
            data = json.loads(body)
            text = (data.get("text") or "").strip()
            if text:
                return text
        except Exception:
            pass
    hub_err = body[:300] if status else "工作台连不上"

    # ② 降级：本机 LM Studio
    mid = model or ""
    if not mid:
        rt = get_runtime()          # 用缓存，不强制刷新（避免慢）
        candidates = []
        if rt:
            for role in ("primary", "local", "cloud"):
                eng = (rt.get(role) or {})
                if eng.get("configured") and eng.get("model"):
                    candidates.append(eng["model"])
            for eng in rt.get("engines") or []:
                if eng.get("model"):
                    candidates.append(eng["model"])
        if not candidates:
            candidates = hub_models()
        if candidates:
            mid = candidates[0]
    if mid:
        try:
            return _call_lmstudio(messages, mid, temperature, max_tokens)
        except HubAIError as e:
            raise HubAIError(
                f"工作台不可用（{hub_err}）；本地 LM Studio 也不通：{e}") from e

    raise HubAIError(
        f"工作台不可用（{hub_err}），本机也没找到可用模型。"
        f"请到工作台「设置 → AI 引擎」里配置一个引擎，或启动 LM Studio。")
