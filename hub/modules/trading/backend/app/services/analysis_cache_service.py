"""
⚡ 深度研判缓存 + 进度跟踪（v3.2）

解决两个真实痛点：
    1. **同一只票重复研判浪费额度**（每次 35-55 秒 + 一次在线调用）
    2. **等待期间完全黑箱**（用户只看到「分析中…」，不知道在干嘛）

设计：
    · 缓存键 = f"{user_id}:{stock_code}:{engine}:{数据指纹}"
      数据指纹用「最新K线日期 + 收盘价」→ 盘中价格变了会自动失效重算
    · TTL 默认 30 分钟（盘中调价会自动突破，无需手动清缓存）
    · 命中缓存 → 秒回，并标注 `cached: true` 与原研判时间
    · 进度跟踪 = 内存里的任务状态表，前端轮询 /api/v1/analysis/progress/{code}
      → 能看到「拉行情 / 算指标 / 读财报 / 打九维 / LLM 推理 / 出报告」到哪一步了
"""
import asyncio
import time
from typing import Any, Dict, Optional

# ==================== 进度阶段定义 ====================
# 顺序即前端进度条顺序；done 表示全部完成
STAGES = [
    ("market", "拉取行情与K线"),
    ("indicators", "计算技术指标"),
    ("fundamentals", "读取财报三表"),
    ("dimensions", "九维框架评分"),
    ("risks", "扫描风险信号"),
    ("news", "汇集公司新闻与产业链"),
    ("llm", "AI 深度推理"),
    ("report", "生成研判报告"),
]

STAGE_KEYS = [k for k, _ in STAGES]
STAGE_LABELS = dict(STAGES)


class AnalysisCache:
    """研判结果缓存（进程内，带 TTL）"""

    def __init__(self, ttl_seconds: int = 1800, max_items: int = 200):
        self.ttl = ttl_seconds
        self.max_items = max_items
        self._data: Dict[str, Dict[str, Any]] = {}   # key → {payload, ts, meta}
        self._lock = asyncio.Lock()

    @staticmethod
    def make_key(user_id: Any, stock_code: str, engine: str, fingerprint: str) -> str:
        return f"{user_id}|{stock_code}|{engine or 'auto'}|{fingerprint}"

    async def get(self, key: str) -> Optional[Dict[str, Any]]:
        async with self._lock:
            item = self._data.get(key)
            if not item:
                return None
            age = time.time() - item["ts"]
            if age > self.ttl:
                self._data.pop(key, None)
                return None
            return {
                "payload": item["payload"],
                "ts": item["ts"],
                "age_seconds": int(age),
            }

    async def set(self, key: str, payload: Dict[str, Any], meta: Optional[Dict] = None) -> None:
        async with self._lock:
            # 超量时淘汰最旧的
            if len(self._data) >= self.max_items:
                oldest = min(self._data.items(), key=lambda kv: kv[1]["ts"])
                self._data.pop(oldest[0], None)
            self._data[key] = {"payload": payload, "ts": time.time(), "meta": meta or {}}

    async def invalidate(self, key: str) -> None:
        async with self._lock:
            self._data.pop(key, None)

    async def clear(self) -> int:
        async with self._lock:
            n = len(self._data)
            self._data.clear()
            return n

    async def stats(self) -> Dict[str, Any]:
        async with self._lock:
            now = time.time()
            alive = [k for k, v in self._data.items() if now - v["ts"] <= self.ttl]
            return {
                "items": len(alive),
                "ttl_seconds": self.ttl,
                "max_items": self.max_items,
            }


class ProgressTracker:
    """
    研判进度跟踪（进程内）

    ★ 为什么要这个：
       深度研判要 35-55 秒，其中 AI 推理占大半。
       以前只有一个「⏳ 分析中…」的静态提示，用户无法判断是在跑还是卡死了。
       这里把每个阶段显式打点，前端轮询即可看到实时进度与耗时。
    """

    def __init__(self):
        self._tasks: Dict[str, Dict[str, Any]] = {}

    def _key(self, user_id: Any, stock_code: str) -> str:
        return f"{user_id}|{stock_code}"

    def start(self, user_id: Any, stock_code: str, engine: str = "") -> str:
        key = self._key(user_id, stock_code)
        self._tasks[key] = {
            "stock_code": stock_code,
            "engine": engine,
            "stage": "market",
            "stage_label": STAGE_LABELS["market"],
            "done": False,
            "error": None,
            "started_at": time.time(),
            "updated_at": time.time(),
            "timeline": [],
        }
        return key

    def advance(self, user_id: Any, stock_code: str, stage: str,
                detail: str = "") -> None:
        key = self._key(user_id, stock_code)
        t = self._tasks.get(key)
        if not t:
            return
        now = time.time()
        t["stage"] = stage
        t["stage_label"] = STAGE_LABELS.get(stage, stage)
        t["updated_at"] = now
        t["timeline"].append({
            "stage": stage,
            "label": STAGE_LABELS.get(stage, stage),
            "detail": detail,
            "at": now,
        })
        # 只保留最近 20 条
        if len(t["timeline"]) > 20:
            t["timeline"] = t["timeline"][-20:]

    def finish(self, user_id: Any, stock_code: str, ok: bool = True,
               error: Optional[str] = None, cached: bool = False) -> None:
        key = self._key(user_id, stock_code)
        t = self._tasks.get(key)
        if not t:
            return
        now = time.time()
        t["done"] = True
        t["error"] = error
        t["cached"] = cached
        t["updated_at"] = now
        t["elapsed_seconds"] = round(now - t["started_at"], 1)
        t["stage"] = "report" if ok else "error"
        t["stage_label"] = "完成" if ok else "失败"
        if cached:
            # 缓存命中：中间阶段被跳过了 → 时间线补齐全部阶段，
            # 否则前端进度条只有第一个阶段打勾，其余是空心圈，看着像没跑完
            t["timeline"] = [
                {"stage": k, "label": v, "detail": "（缓存命中，跳过）", "at": now}
                for k, v in STAGES
            ]

    def get(self, user_id: Any, stock_code: str) -> Optional[Dict[str, Any]]:
        key = self._key(user_id, stock_code)
        t = self._tasks.get(key)
        if not t:
            return None
        now = time.time()
        out = dict(t)
        out["elapsed_seconds"] = round(now - t["started_at"], 1)
        out["stages_total"] = len(STAGE_KEYS)
        out["stages"] = [{"key": k, "label": v} for k, v in STAGES]
        return out

    def clear(self) -> int:
        n = len(self._tasks)
        self._tasks.clear()
        return n


# ==================== 全局单例 ====================
analysis_cache = AnalysisCache()
progress_tracker = ProgressTracker()


def data_fingerprint(history: Optional[list], quote: Optional[dict]) -> str:
    """
    数据指纹：用于缓存失效判定

    ★ 盘中调价了必须自动失效重算 —— 否则用户看到的还是半小时前的结论。
    组成：最新K线日期 + 收盘价（4位小数）
    """
    parts = []
    if history:
        try:
            last = history[-1]
            parts.append(str(last.get("date") or last.get("day") or ""))
        except Exception:
            pass
    if quote:
        try:
            parts.append(f"{float(quote.get('close') or 0):.4f}")
        except Exception:
            pass
    if not parts:
        return "empty"
    return "|".join(parts)
