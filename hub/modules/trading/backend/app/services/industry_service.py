"""
行业分类服务模块

解决"自选股行业分类是空白的"问题：
    新增自选股时自动识别行业，存量自选股可批量回填。

数据源（东方财富 push2 clist，f100 字段 = 所属行业）：
    A 股：m:0+t:6,m:0+t:80,m:1+t:2,m:1+t:23,m:0+t:81+s:2048 → 5927 只
    港股：m:128+t:3,m:128+t:4,m:128+t:1,m:128+t:2 → 4738 只（27 个行业分类）

特点：
    · 单页 0.11-0.19s，全表并发拉取约 3-5s
    · 结果落盘缓存 7 天（行业分类变动极少）
    · 东财限流时降级到 AKShare 行业成分股接口
"""

import asyncio
import json
import os
import time
from typing import Any, Dict, List, Optional

from app.core.cache import cache_get, cache_set

CACHE_KEY_INDUSTRY = "industry:map:all"
INDUSTRY_TTL = 3600 * 24 * 7   # 7 天

from app.core.paths import data_dir
_SNAPSHOT_DIR = str(data_dir())
_SNAPSHOT_PATH = os.path.join(_SNAPSHOT_DIR, "industry_snapshot.json")
_SNAPSHOT_MAX_AGE_HOURS = 24 * 7


# 东财市场筛选串
_A_SHARE_FS = "m:0+t:6,m:0+t:80,m:1+t:2,m:1+t:23,m:0+t:81+s:2048"
_HK_FS = "m:128+t:3,m:128+t:4,m:128+t:1,m:128+t:2"


async def _fetch_em_industry(fs: str, page_size: int = 100, max_pages: int = 70) -> Dict[str, str]:
    """从东方财富拉取 {代码: 行业} 映射"""
    import httpx

    headers = {"User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
                             "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0 Safari/537.36"}
    base = "https://push2.eastmoney.com/api/qt/clist/get"

    async with httpx.AsyncClient(timeout=15, headers=headers) as client:
        first = await client.get(base, params={
            "pn": 1, "pz": page_size, "po": 1, "np": 1, "fltt": 2, "invt": 2, "fid": "f3",
            "fs": fs, "fields": "f12,f14,f100"})
        total = ((first.json().get("data") or {}).get("total")) or 0
    if not total:
        return {}

    pages = min((total + page_size - 1) // page_size, max_pages)
    sem = asyncio.Semaphore(8)

    async def _page(pn: int) -> List[Dict[str, str]]:
        async with sem:
            try:
                async with httpx.AsyncClient(timeout=15, headers=headers) as client:
                    resp = await client.get(base, params={
                        "pn": pn, "pz": page_size, "po": 1, "np": 1, "fltt": 2, "invt": 2,
                        "fid": "f3", "fs": fs, "fields": "f12,f14,f100"})
                return (resp.json().get("data") or {}).get("diff") or []
            except Exception:
                return []

    chunks = await asyncio.gather(*[_page(p) for p in range(1, pages + 1)])
    out: Dict[str, str] = {}
    for chunk in chunks:
        for row in chunk:
            code = str(row.get("f12") or "").strip()
            ind = str(row.get("f100") or "").strip()
            if code and ind and ind not in ("-", "--"):
                out[code] = ind
    return out


def _fetch_akshare_industry_sync() -> Dict[str, str]:
    """AKShare 行业成分股（东财限流时的降级源，较慢）"""
    try:
        import akshare as ak
        out: Dict[str, str] = {}
        names = ak.stock_board_industry_name_em()
        for _, row in names.iterrows():
            board = str(row.get("板块名称") or "").strip()
            if not board:
                continue
            try:
                cons = ak.stock_board_industry_cons_em(symbol=board)
            except Exception:
                continue
            for _, c in cons.iterrows():
                code = str(c.get("代码") or "").strip()
                if code:
                    out[code] = board
        return out
    except Exception as e:
        print(f"[IndustryService] AKShare 行业映射失败: {e}")
        return {}


class IndustryService:
    """行业分类服务"""

    def __init__(self):
        self._map: Optional[Dict[str, str]] = None
        self._hk_map: Optional[Dict[str, str]] = None
        self._loaded_at: Optional[float] = None

    # ---------- 主入口 ----------
    async def get_map(self, force: bool = False) -> Dict[str, str]:
        """获取 {A股代码: 行业} 映射"""
        if not force and self._map:
            if time.time() - (self._loaded_at or 0) < INDUSTRY_TTL:
                return self._map

        if not force:
            cached = await cache_get(CACHE_KEY_INDUSTRY)
            if cached:
                self._map = cached.get("a", {})
                self._hk_map = cached.get("hk", {})
                self._loaded_at = time.time()
                return self._map

        snap = self._read_snapshot()
        if snap and not force:
            self._map = snap.get("a", {})
            self._hk_map = snap.get("hk", {})
            self._loaded_at = time.time()
            print(f"[IndustryService] 磁盘快照加载：A股 {len(self._map)} · 港股 {len(self._hk_map)}")
            return self._map

        t0 = time.time()
        a_map, hk_map = await asyncio.gather(
            _fetch_em_industry(_A_SHARE_FS),
            _fetch_em_industry(_HK_FS),
            return_exceptions=True,
        )
        if isinstance(a_map, Exception):
            print(f"[IndustryService] A股行业源异常: {a_map}")
            a_map = {}
        if isinstance(hk_map, Exception):
            print(f"[IndustryService] 港股行业源异常: {hk_map}")
            hk_map = {}

        if not a_map:
            print("[IndustryService] 东财行业源不可用，降级 AKShare…")
            a_map = await asyncio.to_thread(_fetch_akshare_industry_sync)

        self._map = a_map
        self._hk_map = hk_map
        self._loaded_at = time.time()
        print(f"[IndustryService] 行业映射构建完成：A股 {len(a_map)} · 港股 {len(hk_map)} "
              f"耗时 {time.time() - t0:.1f}s")

        await cache_set(CACHE_KEY_INDUSTRY, {"a": a_map, "hk": hk_map}, ttl=INDUSTRY_TTL)
        self._write_snapshot(a_map, hk_map)
        return self._map

    async def get_industry(self, stock_code: str) -> Optional[str]:
        """查单只标的的行业分类（自动识别 A 股 / 港股）"""
        raw = (stock_code or "").strip().upper()
        if not raw:
            return None
        pure = raw.split(".")[0]
        if not pure.isdigit():
            return None

        await self.get_map()
        # 港股优先查港股表（港股代码 5 位且与 A 股 6 位不冲突，但要用 .HK 明确）
        is_hk = raw.endswith(".HK") or raw.startswith("HK")
        if is_hk and self._hk_map:
            return self._hk_map.get(pure.zfill(5))
        if self._map and pure in self._map:
            return self._map.get(pure)
        if self._hk_map:
            hk = self._hk_map.get(pure.zfill(5))
            if hk:
                return hk
        return self._map.get(pure) if self._map else None

    async def batch_fill(self, user_id: int, db) -> Dict[str, Any]:
        """为用户存量自选股批量回填行业分类"""
        from sqlalchemy import select
        from app.models.watchlist import Watchlist

        await self.get_map()
        result = await db.execute(
            select(Watchlist).where(
                Watchlist.user_id == user_id,
                (Watchlist.industry.is_(None)) | (Watchlist.industry == ""),
            )
        )
        items = result.scalars().all()
        filled = 0
        for item in items:
            ind = await self.get_industry(item.stock_code)
            if ind:
                item.industry = ind
                filled += 1
        if filled:
            await db.commit()
        return {"total": len(items), "filled": filled}

    # ---------- 快照 ----------
    @staticmethod
    def _read_snapshot() -> Optional[Dict[str, Dict[str, str]]]:
        try:
            if not os.path.exists(_SNAPSHOT_PATH):
                return None
            age_h = (time.time() - os.path.getmtime(_SNAPSHOT_PATH)) / 3600
            if age_h > _SNAPSHOT_MAX_AGE_HOURS:
                return None
            with open(_SNAPSHOT_PATH, "r", encoding="utf-8") as f:
                data = json.load(f)
            if isinstance(data, dict) and data.get("a"):
                return data
        except Exception as e:
            print(f"[IndustryService] 快照读取失败: {e}")
        return None

    @staticmethod
    def _write_snapshot(a_map: Dict[str, str], hk_map: Dict[str, str]):
        try:
            os.makedirs(_SNAPSHOT_DIR, exist_ok=True)
            tmp = _SNAPSHOT_PATH + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump({"a": a_map, "hk": hk_map}, f, ensure_ascii=False, separators=(",", ":"))
            os.replace(tmp, _SNAPSHOT_PATH)
            print(f"[IndustryService] 行业快照已落盘 → {_SNAPSHOT_PATH}")
        except Exception as e:
            print(f"[IndustryService] 快照写入失败: {e}")


industry_service = IndustryService()
