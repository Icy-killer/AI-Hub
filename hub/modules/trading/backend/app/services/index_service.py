"""
大盘指数服务模块

提供 A股/港股主要指数的实时行情，供驾驶舱「大盘监控」面板使用。
数据源：新浪财经指数接口。
"""

from datetime import datetime
from typing import Optional, Dict, Any, List

import httpx

from app.core.cache import cache_get, cache_set

# 指数代码映射（新浪格式）
INDEX_MAP: Dict[str, Dict[str, str]] = {
    "sh000001": {"name": "上证指数", "code": "000001.SH"},
    "sz399001": {"name": "深证成指", "code": "399001.SZ"},
    "sz399006": {"name": "创业板指", "code": "399006.SZ"},
    "sh000688": {"name": "科创50", "code": "000688.SH"},
    "sh000300": {"name": "沪深300", "code": "000300.SH"},
    "sh000016": {"name": "上证50", "code": "000016.SH"},
    "sz399905": {"name": "中证500", "code": "399905.SZ"},
    "hkHSI": {"name": "恒生指数", "code": "HSI.HK"},
}

DEFAULT_INDICES = ["sh000001", "sz399001", "sz399006", "sh000688", "hkHSI"]

CACHE_KEY = "market:indices"
CACHE_TTL = 5


class IndexService:
    """大盘指数行情服务"""

    async def get_indices(
        self, index_codes: Optional[List[str]] = None
    ) -> List[Dict[str, Any]]:
        """
        获取指数实时行情

        Args:
            index_codes: 指数代码列表（新浪格式），留空取默认集合
        """
        codes = index_codes or DEFAULT_INDICES

        cached = await cache_get(CACHE_KEY)
        if cached and set(codes).issubset(set(cached.keys())):
            return [cached[c] for c in codes if c in cached]

        try:
            data = await self._fetch_from_sina(codes)
            await cache_set(CACHE_KEY, data, ttl=CACHE_TTL)
            return [data[c] for c in codes if c in data]
        except Exception as e:
            print(f"[IndexService] fetch failed: {e}")
            if cached:
                return [cached[c] for c in codes if c in cached]
            return []

    async def _fetch_from_sina(self, codes: List[str]) -> Dict[str, Dict[str, Any]]:
        """从新浪财经拉取指数行情"""
        url = f"https://hq.sinajs.cn/list={','.join(codes)}"
        headers = {
            "Referer": "https://finance.sina.com.cn",
            "User-Agent": (
                "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
                "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0 Safari/537.36"
            ),
        }

        result: Dict[str, Dict[str, Any]] = {}
        async with httpx.AsyncClient(timeout=10, headers=headers) as client:
            resp = await client.get(url)
            resp.encoding = "gbk"
            text = resp.text.strip()

        for line in text.split("\n"):
            if "=" not in line or '"' not in line:
                continue
            key = line.split("=", 1)[0].replace("var hq_str_", "").strip()
            payload = line.split('="', 1)[1].rstrip('";')
            parts = payload.split(",")
            if len(parts) < 5:
                continue

            meta = INDEX_MAP.get(key, {"name": key, "code": key})
            try:
                current = float(parts[1] or 0)
                prev_close = float(parts[2] or 0)
                open_p = float(parts[3] or 0)
                high = float(parts[4] or 0)
                low = float(parts[5] or 0) if len(parts) > 5 else 0
            except (ValueError, IndexError):
                continue

            if current <= 0:
                continue

            change = round(current - prev_close, 2) if prev_close else 0
            change_pct = round(change / prev_close * 100, 2) if prev_close else 0

            ts = datetime.now()
            if len(parts) > 31 and parts[30] and parts[31]:
                try:
                    ts = datetime.strptime(f"{parts[30]} {parts[31]}", "%Y-%m-%d %H:%M:%S")
                except ValueError:
                    pass

            result[key] = {
                "index_code": meta["code"],
                "index_name": meta["name"],
                "sina_code": key,
                "current": current,
                "open": open_p,
                "high": high,
                "low": low,
                "prev_close": prev_close,
                "change": change,
                "change_pct": change_pct,
                "timestamp": ts,
            }

        return result
