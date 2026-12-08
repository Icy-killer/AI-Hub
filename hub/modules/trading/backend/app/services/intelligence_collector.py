"""
📡 情报采集器（v3.4）

★ 为什么有它：
   驾驶舱的「实时事件流」一直是空的 —— 因为**根本没有采集器在跑**。
   intelligence_service 只负责存取事件，没人往里灌数据。
   这里补上真正的采集链路：

       东财 7x24 快讯 → 解析 → 情感/影响打分 → 落库 → 驾驶舱事件流

设计：
    · 后台 asyncio 任务，进程启动即开始，按间隔轮询
    · 去重：按标题哈希，避免重复入库
    · 情感打分：关键词规则（利好/利空词表），够用且零成本
    · 影响打分：按标题里的信号强度词（暴涨/暴跌/重大/停牌…）
    · 优雅停止：进程退出时取消任务
    · 失败不崩：采集异常只记日志，不影响主服务

数据源：
    东财全球财经快讯 https://kuaixun.eastmoney.com/
    （公开接口，无需 key，实测稳定）
"""
import asyncio
import hashlib
import re
import time
from typing import Any, Dict, List, Optional

from app.core.database import async_session_factory
from app.models.intelligence_event import IntelligenceEvent, SourceType

# 东财 7x24 快讯
FAST_NEWS_URL = "https://np-listapi.eastmoney.com/comm/web/getFastNewsList"
HEADERS = {
    "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
                  "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120 Safari/537.36",
    "Referer": "https://kuaixun.eastmoney.com/",
}

# ---------- 情感打分词表 ----------
_BULLISH = {
    "增长": 0.3, "上涨": 0.3, "涨停": 0.5, "大涨": 0.4, "新高": 0.4,
    "盈利": 0.3, "增持": 0.3, "回购": 0.3, "中标": 0.3, "签约": 0.2,
    "超预期": 0.4, "利好": 0.4, "复苏": 0.3, "突破": 0.3, "扩产": 0.2,
    "获批": 0.3, "合作": 0.2, "补贴": 0.2, "减税": 0.2, "降准": 0.4,
    "降息": 0.3, "宽松": 0.3, "提振": 0.3, "净流入": 0.3, "上调": 0.3,
}
_BEARISH = {
    "下跌": -0.3, "跌停": -0.5, "大跌": -0.4, "新低": -0.4, "亏损": -0.35,
    "减持": -0.3, "下滑": -0.3, "低于预期": -0.4, "利空": -0.4, "风险": -0.2,
    "制裁": -0.4, "冲突": -0.3, "危机": -0.4, "停牌": -0.3, "违规": -0.4,
    "调查": -0.3, "处罚": -0.35, "退市": -0.5, "破产": -0.5, "加息": -0.3,
    "收紧": -0.3, "暴跌": -0.5, "计提": -0.3, "商誉减值": -0.35, "召回": -0.25,
}

# 影响强度词（决定 impact_score 0~10）
_IMPACT_HIGH = {
    "重大": 8.5, "暴跌": 8.5, "暴涨": 8.5, "涨停": 8, "跌停": 8,
    "停牌": 8, "退市": 9, "破产": 9, "重组": 8, "收购": 7.5,
    "中标": 6.5, "业绩": 7, "财报": 7, "制裁": 8, "战争": 8.5,
    "地震": 8, "台风": 6, "降准": 8, "降息": 7.5, "加息": 7.5,
    "政策": 6.5, "监管": 6, "央行": 7, "国务院": 7.5, "发改委": 7,
}
_IMPACT_MED = {
    "合作": 5, "签约": 5, "扩产": 4.5, "投资": 5, "获批": 5.5,
    "发布": 4, "新品": 4.5, "订单": 5.5, "增持": 4.5, "回购": 4.5,
    "减持": 4.5, "调查": 6, "处罚": 6.5, "分红": 4, "融资": 4.5,
}


def _score_sentiment(text: str) -> float:
    """情感打分（-1 ~ +1）"""
    score = 0.0
    for kw, w in _BULLISH.items():
        if kw in text:
            score += w
    for kw, w in _BEARISH.items():
        if kw in text:
            score += w
    return round(max(-1.0, min(1.0, score)), 3)


def _score_impact(text: str) -> float:
    """影响打分（0 ~ 10）"""
    best = 0.0
    for kw, w in _IMPACT_HIGH.items():
        if kw in text:
            best = max(best, w)
    if best == 0:
        for kw, w in _IMPACT_MED.items():
            if kw in text:
                best = max(best, w)
    if best == 0:
        # 长度兜底：越长的消息越可能有信息量
        best = min(4.0, 1.5 + len(text) / 80)
    return round(best, 1)


def _title_hash(title: str) -> str:
    return hashlib.md5(title.strip().encode("utf-8")).hexdigest()[:16]


class IntelligenceCollector:
    """情报采集器"""

    def __init__(self):
        self._task: Optional[asyncio.Task] = None
        self._stop = False
        self.last_run_at: Optional[float] = None
        self.last_error: Optional[str] = None
        self.total_collected = 0
        self.running = False

    # ==================== 抓取 ====================
    async def fetch_fast_news(self, limit: int = 30) -> List[Dict[str, Any]]:
        """抓东财 7x24 快讯"""
        import httpx

        params = {
            "client": "web", "biz": "web_724", "fastColumn": "102",
            "sortEnd": "", "pageSize": str(limit), "req_trace": "1",
        }
        async with httpx.AsyncClient(timeout=15) as client:
            r = await client.get(FAST_NEWS_URL, params=params, headers=HEADERS)
            r.raise_for_status()
            data = r.json()
        lst = (data.get("data") or {}).get("fastNewsList") or []
        out = []
        for x in lst:
            title = (x.get("title") or x.get("summary") or "").strip()
            if not title:
                continue
            summary = (x.get("summary") or "").strip()
            out.append({
                "title": title,
                "summary": summary or title,
                "show_time": x.get("showTime") or "",
                "url": x.get("url") or "",
                "source": "东方财富·7x24快讯",
            })
        return out

    # ==================== 落库 ====================
    async def collect_once(self) -> Dict[str, Any]:
        """采集一轮（去重 + 打分 + 落库）"""
        started = time.time()
        try:
            items = await self.fetch_fast_news(30)
        except Exception as e:
            self.last_error = f"抓取失败: {e}"
            return {"ok": False, "message": self.last_error, "added": 0}

        added = 0
        try:
            async with async_session_factory() as session:
                from sqlalchemy import select

                for it in items:
                    h = _title_hash(it["title"])
                    exists = await session.execute(
                        select(IntelligenceEvent).where(
                            IntelligenceEvent.extra_info.op("->>")("hash") == h
                        )
                    )
                    if exists.scalar_one_or_none():
                        continue

                    text = f"{it['title']} {it['summary']}"
                    ev = IntelligenceEvent(
                        source_type=SourceType.NEWS,
                        title=it["title"][:500],
                        content={
                            "summary": it["summary"][:2000],
                            "raw_url": it["url"],
                            "related_stocks": [],
                        },
                        sentiment_score=_score_sentiment(text),
                        impact_score=_score_impact(text),
                        extra_info={
                            "hash": h,
                            "source_url": it["url"],
                            "source_name": it["source"],
                            "show_time": it["show_time"],
                            "tags": ["快讯"],
                        },
                    )
                    session.add(ev)
                    added += 1

                if added:
                    await session.commit()
        except Exception as e:
            self.last_error = f"落库失败: {e}"
            return {"ok": False, "message": self.last_error, "added": 0}

        self.last_error = None
        self.last_run_at = time.time()
        self.total_collected += added
        return {
            "ok": True, "added": added, "fetched": len(items),
            "elapsed": round(time.time() - started, 2),
            "message": f"采集完成：抓取 {len(items)} 条，新增 {added} 条",
        }

    # ==================== 后台调度 ====================
    async def _loop(self, interval: int):
        # ★ v3.4：首次采集延后 15 秒
        #   服务刚启动时前端正在做初始化写入（建用户、加载自选股…），
        #   这时候插进去采集会跟写入请求抢 SQLite 写锁 → 请求超时。
        #   错峰开跑，避开启动高峰。
        await asyncio.sleep(15)
        while not self._stop:
            try:
                r = await self.collect_once()
                if r.get("added"):
                    print(f"[Collector] {r['message']}（{r['elapsed']}s）")
            except Exception as e:
                print(f"[Collector] 采集异常（不影响服务）：{e}")
            await asyncio.sleep(interval)

    def start(self, interval: int = 300):
        """启动后台采集（interval 秒，默认 5 分钟）"""
        if self._task and not self._task.done():
            return False
        self._stop = False
        self.running = True
        self._task = asyncio.create_task(self._loop(interval))
        print(f"[Collector] 情报采集已启动（每 {interval // 60} 分钟一次）")
        return True

    async def stop(self):
        self._stop = True
        self.running = False
        if self._task and not self._task.done():
            self._task.cancel()
            try:
                await self._task
            except (asyncio.CancelledError, Exception):
                pass
        print("[Collector] 情报采集已停止")

    def status(self) -> Dict[str, Any]:
        return {
            "running": self.running,
            "last_run_at": self.last_run_at,
            "last_run_text": (
                time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(self.last_run_at))
                if self.last_run_at else "尚未运行"
            ),
            "total_collected": self.total_collected,
            "last_error": self.last_error,
            "source": "东方财富·7x24快讯",
            "interval_seconds": 300,
        }


intelligence_collector = IntelligenceCollector()
