"""
LLM 推理模块（迁入贾虎 AI 工作台版）

★★ 迁入工作台后的核心变化 —— **模型配置与密钥都不在本模块**：

   铁律 3：模块不许自己读 ``*_API_KEY`` / ``*_MODEL`` / ``*_BASE_URL``。

   现在的链路：

       本模块 (hub/modules/trading)
            │  ① GET  /api/ai/runtime   → 拿引擎配置（只给地址/模型名/变量名）
            │  ② POST /api/ai/chat      → 工作台代发请求（密钥不经过本模块）
            ▼
       工作台 (8900)
            │  hub.ai.AIService.chat()
            ▼
       MiniMax / 百炼 / LM Studio …

   **本模块不持有任何密钥**，也没有 ``.env`` 读取逻辑。
   `OpenAICompatEngine` / `MiniMaxEngine` 这两个类保留了下来
   （外部代码 import 了它们），但内部实现都改成「问工作台要」。

   本地引擎（LM Studio）和云端引擎（MiniMax/百炼）由工作台按
   ``/api/ai/runtime`` 的 ``local`` / ``cloud`` 槽位给出。

保留不变的公共接口（外部 import 点）：
    TaskType、dispatcher、router、parse_json_response、parse_partial
"""

import json
import re
import time
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Dict, List, Optional, Tuple

import httpx

from app.core.config import settings


# ==================== 全局提示词 ====================
SYSTEM_PROMPT = (
    "你是资深A股量化研究员，擅长多维度数据分析与交易决策推演。"
    "输出必须严格遵循用户指定的 JSON 格式，不要添加额外说明文字。"
)


class _QuotaExceeded(RuntimeError):
    """额度类错误（触发后应禁用该引擎并切换下一个）"""

    pass


# ==================== 任务类型定义 ====================
class TaskType:
    """LLM 任务类型常量"""

    FAST_SCREEN = "fast_screen"        # 快速初筛：大量标的打分 → 本地
    DEEP_ANALYSIS = "deep_analysis"    # 深度分析：单标的深度研报 → 在线
    MARKET_PUSH = "market_push"        # 盘中推演：多轮实时推演 → 本地优先
    HISTORY_REPLAY = "history_replay"  # 历史推演：长上下文情景模拟 → 在线
    REPORT_WRITE = "report_write"      # 日报/周报撰写 → 在线
    NEWS_SUMMARY = "news_summary"      # 新闻摘要 → 本地


# 各任务类型默认路由引擎
# 路由依据（实测）：
#   本地 LM Studio —— 长提示词+长输出时推理耗时可达 4 分钟，
#     适合「短提示词 + 短输出」的快筛、盘中推演、新闻摘要场景；
#   云端 MiniMax M3 —— 深度研判 20 秒内出结构化长文，质量稳定，
#     适合九维拆解、历史推演、研报撰写等长输出场景。
# 两条链路互为降级兜底。
TASK_ENGINE_PREFERENCE: Dict[str, List[str]] = {
    TaskType.FAST_SCREEN: ["local", "cloud"],
    TaskType.DEEP_ANALYSIS: ["cloud", "local"],
    TaskType.MARKET_PUSH: ["local", "cloud"],
    TaskType.HISTORY_REPLAY: ["cloud", "local"],
    TaskType.REPORT_WRITE: ["cloud", "local"],
    TaskType.NEWS_SUMMARY: ["local", "cloud"],
}


# ==================== 用量统计 ====================
@dataclass
class EngineStats:
    """单个引擎的调用统计"""

    engine: str
    calls: int = 0
    successes: int = 0
    failures: int = 0
    total_latency_ms: int = 0
    prompt_tokens: int = 0
    completion_tokens: int = 0

    @property
    def avg_latency_ms(self) -> int:
        return self.total_latency_ms // self.calls if self.calls else 0

    @property
    def success_rate(self) -> float:
        return round(self.successes / self.calls * 100, 1) if self.calls else 0.0

    def to_dict(self) -> Dict[str, Any]:
        return {
            "engine": self.engine,
            "calls": self.calls,
            "successes": self.successes,
            "failures": self.failures,
            "success_rate": self.success_rate,
            "avg_latency_ms": self.avg_latency_ms,
            "prompt_tokens": self.prompt_tokens,
            "completion_tokens": self.completion_tokens,
        }


@dataclass
class EngineRouter:
    """双引擎路由器 + 成本管控"""

    local_stats: EngineStats = field(default_factory=lambda: EngineStats("local"))
    cloud_stats: EngineStats = field(default_factory=lambda: EngineStats("cloud"))
    daily_cloud_calls: int = 0
    daily_cloud_cost: float = 0.0
    daily_budget: float = 50.0  # 每日在线 API 预算（元）
    _date: str = field(default_factory=lambda: datetime.now().strftime("%Y-%m-%d"))

    def _rollover(self):
        """跨日重置预算计数"""
        today = datetime.now().strftime("%Y-%m-%d")
        if today != self._date:
            self._date = today
            self.daily_cloud_calls = 0
            self.daily_cloud_cost = 0.0

    def cloud_budget_exceeded(self) -> bool:
        """判断在线引擎预算是否已超"""
        self._rollover()
        return self.daily_cloud_cost >= self.daily_budget

    def record(self, engine: str, latency_ms: int, success: bool,
               prompt_tokens: int = 0, completion_tokens: int = 0):
        """记录一次调用"""
        stats = self.local_stats if engine == "local" else self.cloud_stats
        stats.calls += 1
        stats.total_latency_ms += latency_ms
        stats.prompt_tokens += prompt_tokens
        stats.completion_tokens += completion_tokens
        if success:
            stats.successes += 1
        else:
            stats.failures += 1
        if engine == "cloud":
            self._rollover()
            self.daily_cloud_calls += 1
            # MiniMax M3 参考计价：约 ¥0.01/千 tokens（按实际账单调整）
            self.daily_cloud_cost += (prompt_tokens + completion_tokens) / 1000 * 0.01

    def snapshot(self) -> Dict[str, Any]:
        """获取路由状态快照（用于前端展示）"""
        self._rollover()
        return {
            "local": self.local_stats.to_dict(),
            "cloud": self.cloud_stats.to_dict(),
            "daily_cloud_calls": self.daily_cloud_calls,
            "daily_cloud_cost": round(self.daily_cloud_cost, 4),
            "daily_budget": self.daily_budget,
            "budget_exceeded": self.cloud_budget_exceeded(),
            "routing_mode": settings.LLM_ROUTING_MODE,
        }


# 全局路由单例
router = EngineRouter()


# ==================== LLM 引擎基类 ====================
class LLMEngine:
    """LLM 引擎抽象基类"""

    name = "base"

    async def generate(self, prompt: str, temperature: float = 0.3,
                       max_tokens: int = 2048) -> Tuple[str, Dict[str, Any]]:
        """生成文本，返回 (响应文本, 用量信息)"""
        raise NotImplementedError

    async def health_check(self) -> bool:
        """健康检查"""
        raise NotImplementedError


class _HubEngineBase(LLMEngine):
    """
    走工作台的引擎基类。

    ★ 密钥**永远不经过本模块**：
      - ``/api/ai/runtime`` 只返回「地址 / 模型名 / 密钥变量名 / 是否就绪」，
        **没有明文密钥**；
      - 真正发请求走 ``POST /api/ai/chat``，由工作台注入密钥并代发。

    子类只需要给出一个 **role**（``local`` / ``cloud``）。
    """

    role = "local"

    def __init__(self):
        self.base_url = ""
        self.model = ""
        self.timeout = float(settings.LOCAL_TIMEOUT)
        self.source = "工作台（未同步）"
        self.provider_id = ""

    async def sync_from_hub(self) -> bool:
        """从工作台同步引擎配置（地址 + 模型名）。成功返回 True。"""
        try:
            from app.services import hub_ai

            eng = await hub_ai.get_engine(self.role)
        except Exception:
            return False
        if not eng:
            return False
        url = (eng.get("base_url") or "").rstrip("/")
        if not url:
            return False
        self.base_url = url
        self.provider_id = str(eng.get("id") or "")
        model = eng.get("model")
        if model:
            self.model = model
        self.timeout = float(eng.get("timeout") or self.timeout)
        self.source = f"工作台（{eng.get('label') or eng.get('id')}）"
        return True

    # 思考模型（reasoning）的 token 预算倍数。
    # ★ 实测：本地 Qwen3.6 的 reasoning 会吃掉 2564+ tokens，
    #   预算太小 → content 被截断成空（表现为「返回空内容」）。
    #   旧版直连时是 8192（本地）/ 12288（云端），这里沿用同样的量级。
    TOKEN_BUDGET_FLOOR = 8192

    async def generate(self, prompt: str, temperature: float = 0.3,
                       max_tokens: int = 2048) -> Tuple[str, Dict[str, Any]]:
        """通过工作台调用大模型。

        ★ 走工作台的 ``POST /api/ai/chat``，密钥由工作台注入，
          本模块全程不接触明文密钥。
        """
        from app.services import hub_ai

        # 思考模型需要足够的 token 预算，否则正文会被思考过程吃光
        budget = max(max_tokens * 3, self.TOKEN_BUDGET_FLOOR)

        start = time.monotonic()
        try:
            text, meta = await hub_ai.chat(
                prompt,
                system=SYSTEM_PROMPT,
                role=self.role,
                temperature=temperature,
                max_tokens=budget,
            )
        except Exception as e:
            latency_ms = int((time.monotonic() - start) * 1000)
            router.record(self.name, latency_ms, False)
            raise RuntimeError(f"{self.name} 调用失败：{e}") from e

        latency_ms = int((time.monotonic() - start) * 1000)
        if not text or not text.strip():
            router.record(self.name, latency_ms, False)
            raise RuntimeError(
                f"{self.name} 返回空内容（思考模型可能吃光了 token 预算 {budget}）"
            )

        # ★ reasoning 模型有时把思考过程塞在 content 里（<think>...</think>），
        #   不剥离的话：JSON 解析失败 + 报告里出现思考废话。
        reasoning_text = ""
        if "<think>" in text:
            reasoning_text = _extract_think(text)
            text = _strip_think(text)
            if not text.strip():
                router.record(self.name, latency_ms, False)
                raise RuntimeError(f"{self.name} 仅返回思考内容（正文为空）")

        usage = {
            "prompt_tokens": (meta.get("usage") or {}).get("prompt_tokens", 0),
            "completion_tokens": (meta.get("usage") or {}).get("completion_tokens", 0),
            "latency_ms": latency_ms,
            "model": meta.get("model") or self.model,
            "provider": meta.get("provider"),
            "degraded": bool(meta.get("degraded")),
            "reasoning": reasoning_text[:2000],
        }
        router.record(self.name, latency_ms, True,
                      usage["prompt_tokens"], usage["completion_tokens"])
        return text, usage

    async def health_check(self) -> bool:
        """向工作台问这个槽位的健康状态。"""
        try:
            from app.services import hub_ai

            rt = await hub_ai.get_runtime(force=True)
            if not rt:
                return False
            eng = rt.get(self.role) or {}
            return bool(eng.get("available"))
        except Exception:
            return False


# ==================== 本地引擎 ====================
class OllamaEngine(_HubEngineBase):
    """
    本地引擎（工作台的 ``local`` 槽位）。

    ★ 迁入工作台后**不再直接连 Ollama**：具体连哪个端点、用哪个模型，
    全由工作台的 ``/api/ai/runtime`` 下发（本机目前是 LM Studio）。
    """

    name = "local"
    role = "local"


class OpenAICompatEngine(_HubEngineBase):
    """
    本地引擎（OpenAI 兼容协议）—— 迁入工作台后与 OllamaEngine 同源。

    ★ 配置来源：**工作台的统一模型配置**（``GET 8900/api/ai/runtime``）。
      本模块**不再有任何 .env 兜底**，也不再持有密钥。
      工作台没开时，调用会明确报错（而不是偷偷用本地写死的地址）。
    """

    name = "local"
    role = "local"


# ==================== 在线引擎 ====================
def _diag(msg: str) -> None:
    """
    写诊断日志到模块数据目录的 logs/llm_diag.log

    ★ 为什么要写文件而不是 print：
       打包成 APP 后 stdout 有缓冲且不保证实时落盘，
       排查「为什么在线模型 401」这类问题时看不到输出等于没日志。
    """
    try:
        from app.core.paths import data_dir

        d = data_dir() / "logs"
        d.mkdir(parents=True, exist_ok=True)
        with open(d / "llm_diag.log", "a", encoding="utf-8") as f:
            f.write(f"{time.strftime('%Y-%m-%d %H:%M:%S')} {msg}\n")
    except Exception:
        pass


def _extract_think(text: str) -> str:
    """
    从 content 中抽出 <think>...</think> 思考内容

    M3 系列（reasoning 模型）会把思考过程塞进 content 字段而非 reasoning_content：
        '<think>We need answer...</think>\n\n{"verdict":"hold"}'
    """
    out = []
    rest = text
    while True:
        i = rest.find("<think>")
        if i < 0:
            break
        j = rest.find("</think>", i)
        if j < 0:
            # 没有闭合标签 → 后面全是思考内容
            out.append(rest[i + 7:])
            rest = ""
            break
        out.append(rest[i + 7:j])
        rest = rest[j + 8:]
    return "\n".join(out).strip()


def _strip_think(text: str) -> str:
    """从 content 中移除 <think>...</think> 思考块，只留正文"""
    out = []
    rest = text
    while True:
        i = rest.find("<think>")
        if i < 0:
            out.append(rest)
            break
        j = rest.find("</think>", i)
        if j < 0:
            # 未闭合 → 丢弃其后全部（都是思考）
            break
        out.append(rest[:i])
        rest = rest[j + 8:]
    return "".join(out).strip()


class MiniMaxEngine(_HubEngineBase):
    """
    在线引擎（工作台的 ``cloud`` 槽位）。

    ★ 迁入工作台后**不再持有 MiniMax Key**：
      - 引擎地址 / 模型名：``GET /api/ai/runtime`` 的 ``cloud`` 槽位
      - 发请求：``POST /api/ai/chat``（工作台注入密钥）

    多 Key 池的「用满一个换下一个」由工作台的 provider 优先级链负责，
    本模块只看到「工作台代发成功/失败」。

    ★ 容错：``cloud`` 槽位指向的引擎若挂掉（地址写错 / 额度耗尽），
      本引擎会**按工作台下发的引擎顺序**逐个试 —— 「用满一个换下一个」。
    """

    name = "cloud"
    role = "cloud"

    # 额度类错误码（保留：用于识别工作台回传的额度耗尽）
    QUOTA_ERROR_CODES = {2056, 1002, 1004, 2013}

    def __init__(self):
        super().__init__()
        # 兼容旧字段：外部代码读 cloud_engine.configured / .model / .key_pool
        self.hub_model = ""
        self.hub_base_url = ""
        self._configured = False
        self._model = ""
        # 工作台下发的云端引擎顺序（按优先级）
        self._engine_ids: List[str] = []

    @property
    def configured(self) -> bool:
        """是否已配置（迁入工作台后 = 工作台是否给出了 cloud 槽位）。"""
        return self._configured

    @property
    def key_pool(self) -> List[str]:
        """兼容旧接口：本模块不持有密钥 → 永远返回空列表。"""
        return []

    @property
    def model(self) -> str:
        """当前引擎的模型名"""
        return self._model or self.hub_model or settings.MINIMAX_MODEL

    @model.setter
    def model(self, value: str) -> None:
        self._model = value or ""

    async def sync_from_hub(self) -> bool:
        ok = await super().sync_from_hub()
        if ok:
            self._configured = True
            self.hub_model = self._model or self.hub_model
            self.hub_base_url = self.base_url
        # 记下工作台下发的云端引擎顺序（按优先级）
        try:
            from app.services import hub_ai

            rt = await hub_ai.get_runtime()
            ids: List[str] = []
            for e in (rt or {}).get("engines") or []:
                url = str(e.get("base_url") or "")
                if url and ("127.0.0.1" in url or "localhost" in url):
                    continue                      # 本机端点不算「在线模型」
                if e.get("id"):
                    ids.append(str(e["id"]))
            self._engine_ids = ids
        except Exception:
            self._engine_ids = []
        return ok

    async def generate(self, prompt: str, temperature: float = 0.3,
                       max_tokens: int = 2048) -> Tuple[str, Dict[str, Any]]:
        """通过工作台调用云端模型。

        ★ 「用满一个换下一个」：工作台的 ``cloud`` 槽位引擎若挂掉
          （地址写错 / 额度耗尽 / 502），按工作台下发的引擎顺序逐个试。
          全部失败才报错。
        """
        from app.services import hub_ai

        # 候选顺序：cloud 槽位优先，然后是工作台下发的其它云端引擎
        candidates: List[str] = []
        if self.provider_id:
            candidates.append(self.provider_id)
        for pid in self._engine_ids:
            if pid not in candidates:
                candidates.append(pid)

        if not candidates:
            # 工作台没给引擎 → 直接用 role 走（由工作台自己路由）
            return await super().generate(prompt, temperature, max_tokens)

        budget = max(max_tokens * 3, self.TOKEN_BUDGET_FLOOR)
        last_error: Optional[str] = None
        start = time.monotonic()

        for pid in candidates:
            try:
                text, meta = await hub_ai.chat(
                    prompt,
                    system=SYSTEM_PROMPT,
                    role=self.role,
                    temperature=temperature,
                    max_tokens=budget,
                    provider_id=pid,
                )
            except Exception as e:
                last_error = f"{pid}: {e}"
                _diag(f"云端引擎 {pid} 调用失败：{e}")
                continue

            if not text or not text.strip():
                last_error = f"{pid}: 返回空内容"
                continue

            reasoning_text = ""
            if "<think>" in text:
                reasoning_text = _extract_think(text)
                text = _strip_think(text)
                if not text.strip():
                    last_error = f"{pid}: 仅返回思考内容"
                    continue

            latency_ms = int((time.monotonic() - start) * 1000)
            usage = {
                "prompt_tokens": (meta.get("usage") or {}).get("prompt_tokens", 0),
                "completion_tokens": (meta.get("usage") or {}).get("completion_tokens", 0),
                "latency_ms": latency_ms,
                "model": meta.get("model") or self.model,
                "provider": meta.get("provider") or pid,
                "degraded": bool(meta.get("degraded")),
                "reasoning": reasoning_text[:2000],
            }
            router.record(self.name, latency_ms, True,
                          usage["prompt_tokens"], usage["completion_tokens"])
            return text, usage

        latency_ms = int((time.monotonic() - start) * 1000)
        router.record(self.name, latency_ms, False)
        raise RuntimeError(f"所有云端引擎均失败：{last_error}")

    def slots(self) -> List[Dict[str, Any]]:
        """
        引擎槽位清单（供前端展示「在线模型 1 / 在线模型 2」）

        ★ 迁入工作台后：槽位由工作台的 provider 链决定，
          本模块只展示「工作台配了哪些云端引擎」，**不暴露密钥**。
        """
        out = []
        try:
            from app.services import hub_ai

            rt = hub_ai.get_runtime_sync() if hasattr(hub_ai, "get_runtime_sync") else None
        except Exception:
            rt = None

        engines = (rt or {}).get("engines") or []
        for i, e in enumerate(engines, 1):
            url = str(e.get("base_url") or "")
            if url and not ("127.0.0.1" in url or "localhost" in url):
                out.append({
                    "slot": len(out) + 1,
                    "name": e.get("label") or f"在线模型 {len(out) + 1}",
                    "model": e.get("model"),
                    "key_hint": "工作台托管",     # ★ 不显示密钥
                    "disabled": not e.get("available"),
                    "available": bool(e.get("available")),
                    "status": "可用" if e.get("available") else "不可用",
                })
        if not out and self._configured:
            out.append({
                "slot": 1,
                "name": "在线模型 1",
                "model": self.model,
                "key_hint": "工作台托管",
                "disabled": False,
                "available": True,
                "status": "可用",
            })
        return out

    async def slot_health(self) -> List[Dict[str, Any]]:
        """
        逐槽位健康检查（每个「在线模型 N」独立探测）

        ★ 迁入工作台后：探测由工作台完成（它知道密钥），
          本模块只读工作台返回的健康状态。
        """
        try:
            from app.services import hub_ai

            rt = await hub_ai.get_runtime(force=True)
        except Exception as e:
            _diag(f"取工作台运行时状态失败：{e}")
            return []

        results = []
        for e in (rt.get("engines") or []):
            url = str(e.get("base_url") or "")
            if url and ("127.0.0.1" in url or "localhost" in url):
                continue          # 本机端点不算「在线模型」
            results.append({
                "slot": len(results) + 1,
                "name": e.get("label") or f"在线模型 {len(results) + 1}",
                "model": e.get("model"),
                "key_hint": "工作台托管",
                "available": bool(e.get("available")),
                "status": "可用" if e.get("available") else "不可用",
                "disabled": not e.get("available"),
            })
        return results


# ==================== 智能路由调度器 ====================
class LLMDispatcher:
    """双引擎智能调度器

    职责:
        1. 按任务类型选择引擎优先级
        2. 本地优先 + 在线降级（auto 模式）
        3. 成本预算管控，超预算强制走本地
        4. 统一 JSON 解析与容错
    """

    def __init__(self):
        self.local_engine = OpenAICompatEngine()
        self.cloud_engine = MiniMaxEngine()
        self._hub_synced = False

    async def sync_from_hub(self) -> bool:
        """启动时从工作台拉一次模型配置。

        工作台的配置是**唯一真源**；拉不到就用默认（不中断）。
        """
        if self._hub_synced:
            return True
        try:
            from app.services import hub_ai

            # ★ 先取一次 runtime（探活可能要几秒），再分别同步两个槽位
            rt = await hub_ai.get_runtime(force=True)
            if not rt:
                return False

            local_ok = False
            local_eng = rt.get("local") or {}
            if local_eng.get("base_url"):
                self.local_engine.base_url = str(local_eng["base_url"]).rstrip("/")
                self.local_engine.provider_id = str(local_eng.get("id") or "")
                self.local_engine.model = local_eng.get("model") or ""
                self.local_engine.timeout = float(local_eng.get("timeout") or self.local_engine.timeout)
                self.local_engine.source = f"工作台（{local_eng.get('label') or local_eng.get('id')}）"
                local_ok = True

            cloud_eng = rt.get("cloud") or {}
            if cloud_eng.get("base_url"):
                self.cloud_engine.base_url = str(cloud_eng["base_url"]).rstrip("/")
                self.cloud_engine.provider_id = str(cloud_eng.get("id") or "")
                self.cloud_engine.model = cloud_eng.get("model") or ""
                self.cloud_engine.timeout = float(cloud_eng.get("timeout") or self.cloud_engine.timeout)
                self.cloud_engine.source = f"工作台（{cloud_eng.get('label') or cloud_eng.get('id')}）"
                self.cloud_engine.hub_model = self.cloud_engine.model
                self.cloud_engine.hub_base_url = self.cloud_engine.base_url
                self.cloud_engine._configured = True

            # ★ 记下工作台下发的**云端引擎顺序**（含 cloud 槽位之外的），
            #   这样云端引擎挂掉时可以「用满一个换下一个」。
            ids: List[str] = []
            for e in rt.get("engines") or []:
                url = str(e.get("base_url") or "")
                if url and ("127.0.0.1" in url or "localhost" in url):
                    continue                      # 本机端点不算「在线模型」
                if e.get("id"):
                    ids.append(str(e["id"]))
            self.cloud_engine._engine_ids = ids
        except Exception as e:
            logger_msg = f"[AI] 从工作台同步模型配置失败：{e}"
            print(logger_msg)
            return False
        if not local_ok:
            print(f"[AI] 工作台未下发 local 引擎配置（runtime 里没有 local 槽位）")
            return False
        self._hub_synced = True
        return local_ok

    def _candidate_engines(self, task_type: str) -> List[LLMEngine]:
        """按任务类型和路由模式确定候选引擎顺序"""
        mode = settings.LLM_ROUTING_MODE.lower()

        if mode == "local":
            return [self.local_engine]
        if mode == "cloud":
            return [self.cloud_engine]

        # auto: 按任务偏好排序
        preference = TASK_ENGINE_PREFERENCE.get(task_type, ["local", "cloud"])
        engines = []
        for name in preference:
            engines.append(self.local_engine if name == "local" else self.cloud_engine)
        return engines

    async def generate(
        self,
        prompt: str,
        task_type: str = TaskType.FAST_SCREEN,
        temperature: float = 0.3,
        max_tokens: int = 2048,
        force_engine: Optional[str] = None,
    ) -> Dict[str, Any]:
        """
        统一推理入口（自动路由 + 降级）

        Args:
            prompt: 提示词
            task_type: 任务类型（决定引擎偏好）
            temperature: 采样温度
            max_tokens: 最大生成 token
            force_engine: 强制指定引擎 ('local'/'cloud')，用于调试

        Returns:
            {
                "success": bool,
                "text": str,
                "engine": str,          # 实际使用的引擎
                "fallback": bool,       # 是否发生降级
                "usage": dict,
                "error": Optional[str],
                "attempts": list        # 每次尝试的记录
            }
        """
        candidates = (
            [self.local_engine if force_engine == "local" else self.cloud_engine]
            if force_engine
            else self._candidate_engines(task_type)
        )

        # 成本管控：在线预算超限时，把 cloud 引擎从候选中剔除
        if router.cloud_budget_exceeded():
            candidates = [e for e in candidates if e.name == "local"]
            if not candidates:
                candidates = [self.local_engine]

        attempts: List[Dict[str, Any]] = []
        last_error: Optional[str] = None

        for idx, engine in enumerate(candidates):
            try:
                text, usage = await engine.generate(prompt, temperature, max_tokens)
                attempts.append({
                    "engine": engine.name,
                    "ok": True,
                    "latency_ms": usage.get("latency_ms"),
                    "error": None,
                })
                return {
                    "success": True,
                    "text": text,
                    "engine": engine.name,
                    "fallback": idx > 0,
                    "usage": usage,
                    "error": None,
                    "attempts": attempts,
                }
            except Exception as e:
                last_error = str(e)
                attempts.append({
                    "engine": engine.name,
                    "ok": False,
                    "latency_ms": None,
                    "error": str(e),
                })

        return {
            "success": False,
            "text": "",
            "engine": None,
            "fallback": True,
            "usage": {},
            "error": last_error or "所有 LLM 引擎均不可用",
            "attempts": attempts,
        }

    async def generate_json(
        self,
        prompt: str,
        task_type: str = TaskType.FAST_SCREEN,
        temperature: float = 0.3,
        max_tokens: int = 2048,
        force_engine: Optional[str] = None,
        fallback_value: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        """生成并强制解析为 JSON（完整解析失败时降级为正则部分解析）"""
        result = await self.generate(prompt, task_type, temperature, max_tokens, force_engine)

        if not result["success"]:
            result["json"] = fallback_value
            result["parse_error"] = "LLM 调用失败，返回降级值"
            return result

        parsed = parse_json_response(result["text"])
        if parsed is not None:
            result["json"] = parsed
            result["parse_error"] = None
            result["partial"] = False
            # 完整 JSON 但缺关键字段（如 risks/trading_plan）→ 也补全
            missing = self._missing_fields(parsed)
            if missing:
                merged = await self._complete_missing(
                    prompt, parsed, missing, task_type, temperature, force_engine
                )
                if merged:
                    for k, v in merged.items():
                        if isinstance(v, dict) and isinstance(result["json"].get(k), dict):
                            result["json"][k].update(v)
                        else:
                            result["json"].setdefault(k, v)
                    result["parse_error"] = "关键字段缺失，已自动补全"
            return result

        # 完整解析失败 → 尝试部分解析
        partial = parse_partial(result["text"])
        if partial is not None:
            result["json"] = partial
            result["parse_error"] = "JSON 格式异常，已用正则部分解析（核心结论保留）"
            result["partial"] = True
            # 部分解析后仍缺关键字段 → 补全调用
            missing = self._missing_fields(partial)
            if missing:
                merged = await self._complete_missing(
                    prompt, partial, missing, task_type, temperature, force_engine
                )
                if merged:
                    for k, v in merged.items():
                        if isinstance(v, dict) and isinstance(result["json"].get(k), dict):
                            result["json"][k].update(v)
                        else:
                            result["json"].setdefault(k, v)
            return result

        result["json"] = fallback_value
        result["parse_error"] = "JSON 解析失败，返回降级值"
        result["partial"] = False
        return result

    @staticmethod
    def _missing_fields(data: Dict[str, Any]) -> List[str]:
        """检测缺失的关键字段（这些字段缺失会严重影响研判完整性）"""
        if not isinstance(data, dict):
            return []
        reasoning = data.get("reasoning") or {}
        missing: List[str] = []
        if not (reasoning.get("risks") or []):
            missing.append("risks")
        if not reasoning.get("trading_plan"):
            missing.append("trading_plan")
        if not data.get("opposite_evidence"):
            missing.append("opposite_evidence")
        return missing

    async def _complete_missing(
        self,
        prompt: str,
        current: Dict[str, Any],
        missing: List[str],
        task_type: str,
        temperature: float,
        force_engine: Optional[str],
    ) -> Optional[Dict[str, Any]]:
        """
        补全调用：只让模型补齐缺失的关键字段

        场景：reasoning 模型思维链过长导致输出截断，
        JSON 只解析出前半段（decision/summary 有，risks/trading_plan 丢）。
        此时发起一次短输出的补全请求，把缺的字段拼回去。
        """
        if not missing:
            return None

        templates = {
            "risks": '"risks":[{"risk":"风险描述","trigger":"触发条件","action":"应对动作"}]',
            "trading_plan": '"trading_plan":{"position_pct":0,"entry_low":0,"entry_high":0,'
                           '"stop_loss":0,"target":0,"holding_period":"","exit_condition":""}',
            "opposite_evidence": '"opposite_evidence":"反面证据（50字内）"',
        }
        want = ",".join(templates[m] for m in missing if m in templates)
        if not want:
            return None

        ask = (
            prompt
            + "\n\n【补充要求】上一次输出不完整（可能被截断）。"
            + f"请只输出以下缺失字段，严格用 JSON，不要任何其他文字：\n{{{want}}}"
        )

        try:
            r2 = await self.generate(ask, task_type, temperature, 1500, force_engine)
        except Exception:
            return None

        if not r2.get("success"):
            return None

        text = r2.get("text", "")
        parsed = parse_json_response(text)
        if parsed is None:
            parsed = parse_partial(text)
        if not parsed:
            return None

        # 只取补全的字段
        out: Dict[str, Any] = {}
        reasoning_out: Dict[str, Any] = {}
        # ★ 2026-12-07 修 KeyError: 'reasoning'
        #   补全请求可能只返回 {"trading_plan": ...} 而**没有 reasoning 外壳**
        #   （模型被要求「只输出缺失字段」时就是这个形状）——
        #   原来这里写 parsed["reasoning"].get(...) → 直接 KeyError 崩掉整个深度分析。
        #   上面 risks 那行用的是 parsed.get("reasoning", {})，两行写法不一致，
        #   说明这里是改到一半留下的。→ 统一用 .get 兜底。
        _parsed_reasoning = parsed.get("reasoning") or {}
        if not isinstance(_parsed_reasoning, dict):
            _parsed_reasoning = {}
        if "risks" in missing and _parsed_reasoning.get("risks"):
            reasoning_out["risks"] = _parsed_reasoning["risks"]
        if "trading_plan" in missing and _parsed_reasoning.get("trading_plan"):
            reasoning_out["trading_plan"] = _parsed_reasoning["trading_plan"]
        if reasoning_out:
            out["reasoning"] = reasoning_out
        if "opposite_evidence" in missing and parsed.get("opposite_evidence"):
            out["opposite_evidence"] = parsed["opposite_evidence"]
        return out or None

    async def health_check(self) -> Dict[str, Any]:
        """健康检查：本地引擎 + 工作台下发的云端引擎（逐槽位）"""
        local_ok = False
        try:
            local_ok = await self.local_engine.health_check()
        except Exception:
            pass

        # 逐槽位探活 → 「在线模型 1」「在线模型 2」各自独立状态
        slots: List[Dict[str, Any]] = []
        try:
            slots = await self.cloud_engine.slot_health()
        except Exception as e:
            print(f"[LLM] 在线槽位探活失败: {e}")
        cloud_ok = any(s.get("available") for s in slots)

        local_model = self.local_engine.model or "（工作台未下发）"
        local_base = self.local_engine.base_url or "（工作台未下发）"

        return {
            "local": {
                "available": local_ok,
                "name": "本地模型",
                "model": local_model,
                "provider": "工作台",
                "base_url": local_base,
                "purpose": "快速筛选 / 盘中推演 / 离线可用",
            },
            # 兼容旧字段：cloud 仍代表「在线整体」
            "cloud": {
                "available": cloud_ok,
                "model": self.cloud_engine.model,
                "configured": self.cloud_engine.configured,
                "purpose": "深度研报 / 复杂推演 / 历史情景模拟",
            },
            # ★ 三个模型并列（迁入工作台后由工作台下发）
            "models": [
                {
                    "key": "local",
                    "name": "本地模型",
                    "role": "local",
                    "model": local_model,
                    "base_url": local_base,
                    "available": local_ok,
                    "status": "可用" if local_ok else "不可用",
                    "purpose": "快速筛选 / 盘中推演 / 离线可用",
                },
            ] + [
                {
                    "key": f"cloud_{s.get('slot')}",
                    "name": s.get("name") or f"在线模型 {s.get('slot')}",
                    "role": "cloud",
                    "model": s.get("model"),
                    "key_hint": s.get("key_hint"),
                    "available": bool(s.get("available")),
                    "status": s.get("status") or "",
                    "disabled": bool(s.get("disabled")),
                    "purpose": "深度研报 / 复杂推演 / 历史情景模拟",
                }
                for s in slots
            ],
            "routing_mode": settings.LLM_ROUTING_MODE,
            "stats": router.snapshot(),
            "source": "工作台统一模型配置",
        }


def parse_partial(text: str) -> Optional[Dict[str, Any]]:
    """
    部分解析兜底：完整 JSON 解析失败时，用正则抽取核心字段

    保证即使模型输出格式异常（多余文字、中文引号、截断），
    也能拿到 决策/置信度/核心判断/反面证据，而不是全盘退回规则引擎。
    """
    if not text:
        return None

    out: Dict[str, Any] = {}

    # 决策
    m = re.search(r'"decision"\s*[:：]\s*["\']?(buy|sell|hold)', text, re.I)
    if m:
        out["decision"] = m.group(1).lower()

    # 置信度
    m = re.search(r'"confidence"\s*[:：]\s*([\d.]+)', text)
    if m:
        try:
            v = float(m.group(1))
            out["confidence"] = v / 100 if v > 1 else v
        except ValueError:
            pass

    # 核心判断（summary）
    m = re.search(r'"summary"\s*[:：]\s*["\'](.+?)["\']\s*[,}]', text, re.S)
    if m:
        out.setdefault("reasoning", {})["summary"] = m.group(1).strip()[:500]

    # 反面证据
    m = re.search(r'"opposite_evidence"\s*[:：]\s*["\'](.+?)["\']\s*[,}]', text, re.S)
    if m:
        out["opposite_evidence"] = m.group(1).strip()[:500]

    # 支撑因素
    m = re.search(r'"key_factors"\s*[:：]\s*\[(.*?)\]', text, re.S)
    if m:
        facts = re.findall(r'["\'](.+?)["\']', m.group(1))
        if facts:
            out.setdefault("reasoning", {})["key_factors"] = facts[:5]

    # 九维拆解（逐维度按中文名精确匹配，兼容任意引号）
    dims = {}
    for name in (
        "技术面", "估值面", "基本面", "财务健康", "护城河",
        "资金面", "情绪面", "政策面", "大盘环境",
    ):
        m = re.search(
            rf'"{name}"\s*[:：]\s*["\'](.+?)["\']\s*[,}}]',
            text,
            re.S,
        )
        if m:
            val = m.group(1).strip()
            if val:
                dims[name] = val[:400]
    if dims:
        out.setdefault("reasoning", {})["dimension_analysis"] = dims

    # 风险清单（对象数组或字符串数组都支持）
    m = re.search(r'"risks"\s*[:：]\s*\[', text)
    if m:
        start = m.end()
        depth = 1
        i = start
        while i < len(text) and depth > 0:
            if text[i] == "[":
                depth += 1
            elif text[i] == "]":
                depth -= 1
            i += 1
        block = text[start: i - 1]
        risks = []
        for rm in re.finditer(
            r'\{[^{}]*\}|"([^"]+)"', block, re.S
        ):
            if rm.group(0).startswith("{"):
                rk = re.search(r'"risk"\s*[:：]\s*["\'](.+?)["\']', rm.group(0), re.S)
                rt = re.search(r'"trigger"\s*[:：]\s*["\'](.+?)["\']', rm.group(0), re.S)
                ra = re.search(r'"action"\s*[:：]\s*["\'](.+?)["\']', rm.group(0), re.S)
                if rk:
                    risks.append({
                        "risk": rk.group(1).strip()[:300],
                        "trigger": (rt.group(1).strip()[:200] if rt else ""),
                        "action": (ra.group(1).strip()[:200] if ra else ""),
                    })
            elif rm.group(1):
                risks.append({"risk": rm.group(1).strip()[:300], "trigger": "", "action": ""})
        if risks:
            out.setdefault("reasoning", {})["risks"] = risks[:6]

    # 操作纪律
    tp = {}
    for key in ("position_pct", "entry_low", "entry_high", "stop_loss", "target"):
        m = re.search(rf'"{key}"\s*[:：]\s*([\d.]+)', text)
        if m:
            try:
                tp[key] = float(m.group(1))
            except ValueError:
                pass
    for key in ("holding_period", "exit_condition"):
        m = re.search(rf'"{key}"\s*[:：]\s*["\'](.+?)["\']\s*[,}}]', text, re.S)
        if m:
            tp[key] = m.group(1).strip()[:200]
    if tp:
        out.setdefault("reasoning", {})["trading_plan"] = tp

    return out if out.get("decision") or out.get("reasoning", {}).get("summary") else None


# ==================== JSON 解析工具 ====================
def _repair_truncated_json(text: str) -> Optional[Dict[str, Any]]:
    """
    修复被截断的 JSON（本地模型输出 max_tokens 限制时常见）

    策略：
        1. 逐级截断到最后一个完整闭合的括号
        2. 补齐缺失的右括号
        3. 移除末尾多余的逗号
    """
    if not text:
        return None

    # 找到最后一个完整闭合的括号位置
    depth = 0
    in_string = False
    escape = False
    last_complete = -1

    for i, ch in enumerate(text):
        if escape:
            escape = False
            continue
        if ch == "\\":
            escape = True
            continue
        if ch == '"':
            in_string = not in_string
            continue
        if in_string:
            continue
        if ch in "{[":
            depth += 1
        elif ch in "}]":
            depth -= 1
            if depth == 0:
                last_complete = i

    if last_complete <= 0:
        return None

    candidate = text[: last_complete + 1]

    # 补齐未闭合的括号
    depth = 0
    in_string = False
    escape = False
    stack = []
    for ch in candidate:
        if escape:
            escape = False
            continue
        if ch == "\\":
            escape = True
            continue
        if ch == '"':
            in_string = not in_string
            continue
        if in_string:
            continue
        if ch in "{[":
            stack.append(ch)
        elif ch in "}]":
            if stack:
                stack.pop()

    # 移除尾部不完整的片段（如 "key": "value 截断"）
    candidate = re.sub(r',\s*"[^"]*"\s*:\s*"[^"]*$', "", candidate)
    candidate = re.sub(r',\s*"[^"]*"\s*:\s*\{[^{}]*$', "", candidate)
    candidate = re.sub(r',\s*$', "", candidate)

    # 补齐右括号
    closer = {"{": "}", "[": "]"}
    for ch in reversed(stack):
        candidate += closer[ch]

    try:
        data = json.loads(candidate)
        return data if isinstance(data, dict) else None
    except json.JSONDecodeError:
        return None


def parse_json_response(text: str) -> Optional[Dict[str, Any]]:
    """
    从 LLM 输出中稳健地提取 JSON 对象

    处理场景:
        - 直接返回 JSON
        - 包裹在 ```json ... ``` 代码块中
        - JSON 前后有多余说明文字
        - 尾部有逗号等轻微格式问题
        - 输出被 max_tokens 截断（自动修复括号）
    """
    if not text:
        return None

    candidates: List[str] = [text.strip()]

    # 提取代码块内容
    code_blocks = re.findall(r"```(?:json)?\s*(.+?)```", text, re.DOTALL)
    candidates.extend(block.strip() for block in code_blocks)

    # 提取第一个 {...} 块
    brace_match = re.search(r"\{.*\}", text, re.DOTALL)
    if brace_match:
        candidates.append(brace_match.group(0))

    for candidate in candidates:
        if not candidate:
            continue
        for attempt in (candidate, candidate.replace(",}", "}").replace(",]", "]")):
            try:
                data = json.loads(attempt)
                if isinstance(data, dict):
                    return data
            except json.JSONDecodeError:
                continue

    # 全部失败 → 尝试修复截断
    for candidate in candidates:
        repaired = _repair_truncated_json(candidate)
        if repaired:
            return repaired

    return None


# ==================== 全局调度器单例 ====================
dispatcher = LLMDispatcher()
