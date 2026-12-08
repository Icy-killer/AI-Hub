"""
行情数据服务模块

负责从外部数据源获取实时和历史行情数据，并提供 Redis 缓存。
支持多种数据源（Tushare Pro、AKShare、Wind），通过统一接口抽象。

核心功能：
1. get_quote: 获取单只股票最新行情（带缓存）
2. get_batch_quotes: 批量获取行情
3. get_history_quotes: 获取历史 K 线数据
4. _fetch_from_tushare: Tushare Pro API 调用
5. _fetch_from_akshare: AKShare 本地爬虫

设计思路：
- 优先从 Redis 缓存读取，未命中时调用外部 API
-  fetched 数据同时写入数据库和缓存
- 异常容错：API 调用失败返回 None，由 API 层处理错误响应
"""

from datetime import datetime, timedelta
from typing import Optional, List, Dict, Any, Tuple

import asyncio

from app.core.cache import MarketCache
from app.models.stock_quote import StockQuote


class MarketService:
    """行情数据服务 - 负责获取和管理股票行情数据"""

    # ==================== 缓存过期时间（秒）====================
    CACHE_TTL_SINGLE = 5       # 单只股票缓存 5 秒
    CACHE_TTL_BATCH = 10       # 批量缓存 10 秒

    def __init__(self):
        self._cache = MarketCache()

    async def get_quote(self, stock_code: str) -> Optional[Dict[str, Any]]:
        """
        获取单只股票最新行情（带 Redis 缓存）

        Args:
            stock_code: 股票代码，如 '600519.SH'

        Returns:
            行情数据字典或 None（未找到/异常时）
        """
        # 1. 尝试从缓存读取
        cached = await self._cache.get_quote(stock_code)
        if cached:
            return cached

        # 2. 缓存未命中，调用外部 API
        try:
            quote_data = await self._fetch_realtime(stock_code)
            if quote_data:
                # 3. 写入缓存
                await self._cache.set_quote(stock_code, quote_data, ttl=self.CACHE_TTL_SINGLE)
                # 4. 持久化到数据库（异步）
                asyncio.create_task(self._save_quote_to_db(quote_data))
                return quote_data
            return None
        except Exception as e:
            print(f"[MarketService] Failed to fetch quote for {stock_code}: {e}")
            return None

    async def get_batch_quotes(self, stock_codes: List[str]) -> List[Dict[str, Any]]:
        """
        批量获取股票行情（优化：新浪单次多标的请求）

        Args:
            stock_codes: 股票代码列表

        Returns:
            行情数据列表
        """
        if not stock_codes:
            return []

        # 1) 逐个查缓存
        results: Dict[str, Dict[str, Any]] = {}
        need_fetch: List[Tuple[str, str]] = []
        for code in stock_codes:
            cached = await self._cache.get_quote(code)
            if cached:
                results[code] = cached
                continue
            pure, market = self._normalize_code(code)
            if not pure or not market:
                continue
            need_fetch.append((pure, market))

        # 2) 未命中的合并成一次网络请求
        if need_fetch:
            batch = await self._fetch_batch_from_sina(need_fetch)
            for std, quote in batch.items():
                results[std] = quote
                await self._cache.set_quote(std, quote, ttl=self.CACHE_TTL_SINGLE)
                # 同时用用户传入的原始代码做一份缓存键
                for raw in stock_codes:
                    if self._normalize_code(raw)[0] == std.split(".")[0]:
                        await self._cache.set_quote(raw, quote, ttl=self.CACHE_TTL_SINGLE)
                        break

        # 3) 按输入顺序返回
        out = []
        for code in stock_codes:
            pure, market = self._normalize_code(code)
            std = self._std_code(pure, market) if pure else code
            q = results.get(std) or results.get(code)
            if q:
                out.append(q)
        return out

    async def get_history_quotes(
        self,
        stock_code: str,
        start_date: Optional[str] = None,
        end_date: Optional[str] = None,
        limit: int = 100,
    ) -> List[Dict[str, Any]]:
        """
        获取历史行情 K 线数据

        Args:
            stock_code: 股票代码
            start_date: 开始日期 YYYY-MM-DD（可选）
            end_date: 结束日期 YYYY-MM-DD（可选）
            limit: 返回条数限制

        Returns:
            历史行情列表
        """
        try:
            return await self._fetch_history(stock_code, start_date, end_date, limit)
        except Exception as e:
            print(f"[MarketService] Failed to fetch history for {stock_code}: {e}")
            return []

    # ==================== 数据源抽象方法 ====================

    async def _fetch_realtime(self, stock_code: str) -> Optional[Dict[str, Any]]:
        """
        获取实时行情（主方法）

        优先级：Tushare Pro → AKShare
        """
        # 尝试 Tushare
        if getattr(self, "_tushare_token", None):
            result = await self._fetch_from_tushare(stock_code)
            if result:
                return result

        # 降级到 AKShare（免费，无需 token）
        return await self._fetch_from_akshare(stock_code)

    async def _fetch_from_tushare(self, stock_code: str) -> Optional[Dict[str, Any]]:
        """
        Tushare Pro API 调用

        Args:
            stock_code: 股票代码

        Returns:
            行情数据或 None
        """
        import httpx

        url = "https://api.tushare.pro"
        payload = {
            "token": getattr(self, "_tushare_token", ""),
            "api_name": "daily_basic",
            "params": {"ts_code": stock_code, "trade_date": ""},
        }

        async with httpx.AsyncClient(timeout=10) as client:
            try:
                resp = await client.post(url, json=payload)
                data = resp.json()

                if data.get("code") != 0:
                    return None

                items = data.get("data", {}).get("items", [])
                if not items:
                    return None

                # 取最新一条记录
                latest = items[0]
                return {
                    "stock_code": stock_code,
                    "open": float(latest.get("open", 0)),
                    "high": float(latest.get("high", 0)),
                    "low": float(latest.get("low", 0)),
                    "close": float(latest.get("close", 0)),
                    "volume": int(latest.get("vol", 0)),
                    "amount": float(latest.get("amount", 0)),
                    "timestamp": datetime.strptime(latest.get("trade_date", ""), "%Y%m%d"),
                }
            except Exception as e:
                print(f"[Tushare] Request failed: {e}")
                return None

    async def _fetch_from_akshare(self, stock_code: str) -> Optional[Dict[str, Any]]:
        """
        实时行情获取（优先新浪财经直连，AKShare 作为备选）

        新浪接口：https://hq.sinajs.cn/list=sh600519
        返回格式：var hq_str_sh600519="贵州茅台,开盘,昨收,现价,最高,最低,...,日期,时间";
        """
        try:
            import httpx

            pure_code, market = self._normalize_code(stock_code)
            if not pure_code:
                return None

            # 1) 优先新浪财经直连（快、稳、无依赖）
            quote = await self._fetch_from_sina(pure_code, market)
            if quote:
                return quote

            # 2) 降级 AKShare
            return await self._fetch_from_akshare_history(pure_code)

        except Exception as e:
            print(f"[Market] Fetch failed for {stock_code}: {e}")
            return None

    def _normalize_code(self, stock_code: str):
        """
        把任意写法的股票代码转换为 (纯代码, 市场前缀)

        委托给 search_service.normalize_code，统一支持：
            600519.SH / 600519.sh / sh600519 / SH600519 / 600519
            00700.HK / hk00700 / AAPL
        """
        from app.services.search_service import normalize_code

        std, prefix = normalize_code(stock_code)
        if not std:
            return (stock_code or "").strip().upper(), ""
        pure = std.split(".")[0]
        return pure, prefix

    async def _fetch_from_sina(self, pure_code: str, market: str) -> Optional[Dict[str, Any]]:
        """新浪财经实时行情接口（A 股 / 港股 / 美股）"""
        import httpx

        if market not in ("sh", "sz", "hk", "us"):
            return None

        # 新浪代码格式：A股 sh600519 / 港股 hk00700 / 美股 gb_aapl
        if market == "us":
            sina_symbol = f"gb_{pure_code.lower()}"
        else:
            sina_symbol = f"{market}{pure_code}"

        url = f"https://hq.sinajs.cn/list={sina_symbol}"
        headers = {
            "Referer": "https://finance.sina.com.cn",
            "User-Agent": (
                "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
                "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0 Safari/537.36"
            ),
        }

        async with httpx.AsyncClient(timeout=10, headers=headers) as client:
            resp = await client.get(url)
            resp.encoding = "gbk"
            text = resp.text.strip()

        if "=" not in text or '"' not in text:
            return None

        payload = text.split('="', 1)[1].rstrip('";')
        parts = payload.split(",")

        # 不同市场字段结构不同，分别解析
        if market == "hk":
            # 港股: 0英文名 1中文名 2今开 3昨收 4最高 5最低 6当前价 7涨跌额 8涨跌幅
            #       9买一价 10卖一价 11成交额 12成交量 ... 17日期 18时间
            if len(parts) < 19:
                return None
            try:
                name = parts[1]
                open_p = float(parts[2] or 0)
                prev_close = float(parts[3] or 0)
                high = float(parts[4] or 0)
                low = float(parts[5] or 0)
                current = float(parts[6] or 0)
                change = float(parts[7] or 0)
                change_pct = float(parts[8] or 0)
                amount = float(parts[11] or 0)
                volume = int(float(parts[12] or 0))
                ts = datetime.strptime(f"{parts[17]} {parts[18]}", "%Y/%m/%d %H:%M")
            except (ValueError, IndexError):
                return None
        elif market == "us":
            # 美股: 0中文名 1现价 2涨跌幅% 3时间 4涨跌额 5开盘 6最高 7最低 8昨收 ... 13成交量 14成交额 ... 25时间戳
            if len(parts) < 15:
                return None
            try:
                name = parts[0]
                current = float(parts[1] or 0)
                change_pct = float(parts[2] or 0)
                ts = datetime.strptime(parts[3], "%Y-%m-%d %H:%M:%S")
                change = float(parts[4] or 0)
                open_p = float(parts[5] or 0)
                high = float(parts[6] or 0)
                low = float(parts[7] or 0)
                prev_close = float(parts[8] or 0)
                volume = int(float(parts[13] or 0))
                amount = float(parts[14] or 0)
            except (ValueError, IndexError):
                return None
        else:
            # A股: 0名称 1开盘 2昨收 3现价 4最高 5最低 ... 8成交量 9成交额 ... 30日期 31时间
            if len(parts) < 10:
                return None
            try:
                name = parts[0]
                open_p = float(parts[1] or 0)
                prev_close = float(parts[2] or 0)
                current = float(parts[3] or 0)
                high = float(parts[4] or 0)
                low = float(parts[5] or 0)
                volume = int(float(parts[8] or 0))
                amount = float(parts[9] or 0)
                # A股接口不直接给涨跌额/涨跌幅，这里自行计算
                change = round(current - prev_close, 4) if prev_close else 0
                change_pct = round(change / prev_close * 100, 2) if prev_close else 0
            except (ValueError, IndexError):
                return None

            date_part = parts[30] if len(parts) > 30 else ""
            time_part = parts[31] if len(parts) > 31 else ""
            ts = datetime.now()
            if date_part and time_part:
                try:
                    ts = datetime.strptime(f"{date_part} {time_part}", "%Y-%m-%d %H:%M:%S")
                except ValueError:
                    pass

        if current <= 0:  # 停牌或无效数据
            return None

        return {
            "stock_code": self._std_code(pure_code, market),
            "stock_name": name,
            "open": open_p,
            "high": high,
            "low": low,
            "close": current,
            "prev_close": prev_close,
            "change": round(change, 4) if change else (round(current - prev_close, 4) if prev_close else 0),
            "change_pct": round(change_pct, 2) if change_pct else (
                round((current - prev_close) / prev_close * 100, 2) if prev_close else 0
            ),
            "volume": volume,
            "amount": amount,
            "timestamp": ts,
            "source": "sina",
        }

    @staticmethod
    def _std_code(pure_code: str, market: str) -> str:
        """生成标准代码（带市场后缀）"""
        suffix = {"sh": "SH", "sz": "SZ", "hk": "HK", "us": "US", "bj": "BJ"}.get(market, market.upper())
        return f"{pure_code}.{suffix}"

    async def _fetch_batch_from_sina(
        self, symbols: List[Tuple[str, str]]
    ) -> Dict[str, Dict[str, Any]]:
        """
        批量获取行情（新浪支持一次请求多标的）

        Args:
            symbols: [(纯代码, 市场前缀), ...]

        Returns:
            {标准代码: 行情dict}
        """
        import httpx

        if not symbols:
            return {}

        sina_list = []
        key_map = {}
        for pure, market in symbols:
            if market == "us":
                s = f"gb_{pure.lower()}"
            elif market in ("sh", "sz", "hk"):
                s = f"{market}{pure}"
            else:
                continue
            sina_list.append(s)
            key_map[s] = self._std_code(pure, market)

        if not sina_list:
            return {}

        url = f"https://hq.sinajs.cn/list={','.join(sina_list)}"
        headers = {
            "Referer": "https://finance.sina.com.cn",
            "User-Agent": (
                "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
                "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0 Safari/537.36"
            ),
        }

        try:
            async with httpx.AsyncClient(timeout=12, headers=headers) as client:
                resp = await client.get(url)
                resp.encoding = "gbk"
                text = resp.text.strip()
        except Exception as e:
            print(f"[Market] Batch fetch failed: {e}")
            return {}

        out: Dict[str, Dict[str, Any]] = {}
        for line in text.split("\n"):
            if "=" not in line or '"' not in line:
                continue
            var_part = line.split("=", 1)[0].replace("var hq_str_", "").strip()
            std = key_map.get(var_part)
            if not std:
                continue
            payload = line.split('="', 1)[1].rstrip('";')
            parts = payload.split(",")
            if len(parts) < 10:
                continue
            try:
                # ★ 港股字段结构与 A 股不同，必须按市场分别解析
                #   hk: 0英文名 1中文名 2今开 3昨收 4最高 5最低 6现价 7涨跌额 8涨跌幅
                #       9买一价 10卖一价 11成交额 12成交量 ... 17日期 18时间
                if std.rsplit(".", 1)[1].lower() == "hk":
                    current = float(parts[6] or 0)
                    prev_close = float(parts[3] or 0)
                    if current <= 0:
                        continue
                    ts = datetime.now()
                    if len(parts) > 18 and parts[17] and parts[18]:
                        try:
                            ts = datetime.strptime(f"{parts[17]} {parts[18]}", "%Y/%m/%d %H:%M")
                        except ValueError:
                            pass
                    out[std] = {
                        "stock_code": std,
                        "stock_name": parts[1],
                        "open": float(parts[2] or 0),
                        "high": float(parts[4] or 0),
                        "low": float(parts[5] or 0),
                        "close": current,
                        "prev_close": prev_close,
                        "change": round(float(parts[7] or 0), 4),
                        "change_pct": round(float(parts[8] or 0), 2),
                        "volume": int(float(parts[12] or 0)),
                        "amount": float(parts[11] or 0),
                        "timestamp": ts,
                        "source": "sina",
                    }
                    continue

                current = float(parts[3] or 0)
                prev_close = float(parts[2] or 0)
                if current <= 0:
                    continue
                ts = datetime.now()
                if len(parts) > 31 and parts[30] and parts[31]:
                    try:
                        ts = datetime.strptime(f"{parts[30]} {parts[31]}", "%Y-%m-%d %H:%M:%S")
                    except ValueError:
                        pass
                out[std] = {
                    "stock_code": std,
                    "stock_name": parts[0],
                    "open": float(parts[1] or 0),
                    "high": float(parts[4] or 0),
                    "low": float(parts[5] or 0),
                    "close": current,
                    "prev_close": prev_close,
                    "change": round(current - prev_close, 4) if prev_close else 0,
                    "change_pct": round((current - prev_close) / prev_close * 100, 2) if prev_close else 0,
                    "volume": int(float(parts[8] or 0)),
                    "amount": float(parts[9] or 0),
                    "timestamp": ts,
                    "source": "sina",
                }
            except (ValueError, IndexError):
                continue
        return out

    async def _fetch_from_akshare_history(self, pure_code: str) -> Optional[Dict[str, Any]]:
        """
        AKShare 历史日线（新浪不可用时的备选，取最近一个交易日）
        """
        try:
            import akshare as ak

            end = datetime.now()
            start = end - timedelta(days=10)

            df = ak.stock_zh_a_hist(
                symbol=pure_code,
                period="daily",
                start_date=start.strftime("%Y%m%d"),
                end_date=end.strftime("%Y%m%d"),
                adjust="qfq",
            )

            if df is None or df.empty:
                return None

            latest = df.iloc[-1]
            close = float(latest.get("收盘", 0))
            open_p = float(latest.get("开盘", 0))
            prev_close = float(df.iloc[-2].get("收盘", open_p)) if len(df) > 1 else open_p

            return {
                "stock_code": pure_code,
                "stock_name": str(latest.get("股票代码", "")),
                "open": open_p,
                "high": float(latest.get("最高", 0)),
                "low": float(latest.get("最低", 0)),
                "close": close,
                "prev_close": prev_close,
                "change": round(close - prev_close, 4),
                "change_pct": round((close - prev_close) / prev_close * 100, 2) if prev_close else 0,
                "volume": int(latest.get("成交量", 0)),
                "amount": float(latest.get("成交额", 0)),
                "timestamp": latest.get("日期", datetime.now()),
                "source": "akshare",
            }
        except ImportError:
            print("[AKShare] akshare not installed")
            return None
        except Exception as e:
            print(f"[AKShare] Fetch failed: {e}")
            return None

    async def _fetch_history(
        self,
        stock_code: str,
        start_date: Optional[str],
        end_date: Optional[str],
        limit: int,
    ) -> List[Dict[str, Any]]:
        """
        获取历史 K 线数据（**前复权**）

        复权是硬需求：茅台每年 6 月除权除息，不复权 K 线会凭空跳空 100+ 元，
        导致 MA/MACD/RSI/ATR 全部算出假信号，AI 结论直接错。

        数据源优先级：
            1. AKShare qfq（前复权，正确）—— 主源
            2. 新浪日K（不复权）—— 备源，会做除权缺口检测并在结果里打标
        """
        pure_code, market = self._normalize_code(stock_code)

        # ★ 港股：腾讯前复权日线（AKShare 港股接口慢且易限流，新浪港股日K已下线）
        if market == "hk":
            hk = await self._fetch_history_hk_tencent(pure_code, limit)
            if hk:
                return hk
            return []

        # 1) 首选 AKShare 前复权
        qfq = await self._fetch_history_akshare_qfq(
            pure_code, market, start_date, end_date, limit
        )
        if qfq:
            return qfq

        # 1.5) 腾讯前复权（东财限流时使用，保持复权精度）
        if market in ("sh", "sz"):
            tx = await self._fetch_history_tencent_qfq(pure_code, market, limit)
            if tx:
                return tx

        # 2) 降级新浪（不复权，做缺口检测）
        try:
            sina_data = await self._fetch_history_from_sina(pure_code, market, limit)
            if sina_data:
                # ★ 明确标记：新浪是不复权数据，必须让下游知道
                for row in sina_data:
                    row["adjust"] = "none"
                    row["source"] = "sina"
                gap = self._detect_adjust_gap(sina_data)
                if gap:
                    print(f"[Market] ⚠ {stock_code} 新浪降级数据存在除权缺口，指标可能失真")
                return sina_data
        except Exception as e:
            print(f"[Sina] History fetch failed: {e}")

        return []

    def _detect_adjust_gap(self, history: List[Dict[str, Any]]) -> bool:
        """
        检测不复权数据里的除权缺口

        判据：单日跌幅 > 18% 但不是涨跌停（主板跌停 10%）→ 极可能是除权日。
        检测到就在数据里打 adjust_warning 标记，供深度研判提示。
        """
        for i in range(1, len(history)):
            pct = history[i].get("change_pct")
            if pct is not None and pct < -18:
                history[i]["adjust_warning"] = (
                    f"检测到 {pct:.1f}% 异常跌幅，疑似除权日（数据未复权，指标可能失真）"
                )
                # 标记整段
                for j in range(max(0, i - 3), len(history)):
                    history[j]["adjust_warning"] = "含疑似除权缺口，指标可能失真"
                return True
        return False

    async def _fetch_history_tencent_qfq(
        self, pure_code: str, market: str, limit: int = 250
    ) -> List[Dict[str, Any]]:
        """
        腾讯前复权日线（A 股备选源，港股由 _fetch_history_hk_tencent 处理）

        接口：https://web.ifzq.gtimg.cn/appstock/app/fqkline/get
              ?_var=kline_dayqfq&param=sh600519,day,,,{limit},qfq
        返回：data.sh600519.qfqday = [[日期,开,收,高,低,成交量(手)], ...]
        耗时 ~0.11s。用于东财（AKShare 上游）限流时的降级。
        """
        try:
            import httpx
            import json as _json

            sym = f"{market}{pure_code}"
            count = max(60, min(limit + 30, 800))
            url = "https://web.ifzq.gtimg.cn/appstock/app/fqkline/get"
            params = {"_var": "kline_dayqfq", "param": f"{sym},day,,,{count},qfq"}
            headers = {"User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
                                     "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0 Safari/537.36"}

            async with httpx.AsyncClient(timeout=15, headers=headers) as client:
                resp = await client.get(url, params=params)
                text = resp.text.strip()

            if "=" not in text:
                return []
            data = _json.loads(text.split("=", 1)[1].strip().rstrip(";"))
            node = (data.get("data") or {}).get(sym) or {}
            rows = node.get("qfqday") or node.get("day") or []
            if not rows:
                return []

            results: List[Dict[str, Any]] = []
            prev_close = 0.0
            for r in rows:
                try:
                    day = str(r[0])
                    open_p = float(r[1])
                    close = float(r[2])
                    high = float(r[3])
                    low = float(r[4])
                    volume = float(r[5] or 0)
                except (ValueError, IndexError, TypeError):
                    continue
                if close <= 0:
                    continue
                try:
                    ts = datetime.strptime(day, "%Y-%m-%d")
                except ValueError:
                    ts = datetime.now()
                change = round(close - prev_close, 4) if prev_close else 0
                change_pct = round(change / prev_close * 100, 2) if prev_close else 0
                results.append({
                    "stock_code": self._std_code(pure_code, market),
                    "open": open_p,
                    "high": high,
                    "low": low,
                    "close": close,
                    "prev_close": prev_close,
                    "change": change,
                    "change_pct": change_pct,
                    "volume": int(volume),
                    "amount": 0,
                    "timestamp": ts,
                    "adjust": "qfq",
                    "source": "tencent",
                })
                prev_close = close

            return results[-limit:] if limit else results
        except Exception as e:
            print(f"[Market] 腾讯前复权K线失败 {pure_code}: {e}")
            return []

    async def _fetch_history_hk_tencent(
        self, pure_code: str, limit: int = 250
    ) -> List[Dict[str, Any]]:
        """
        腾讯港股前复权日线（港股 K 线主源）

        接口：https://web.ifzq.gtimg.cn/appstock/app/hkfqkline/get
              ?_var=kline_dayqfq&param=hk00700,day,,,{limit},qfq
        返回：data.hk00700.qfqday = [[日期,开,收,高,低,成交量,,,成交额], ...]
        耗时 ~0.16s，比 AKShare stock_hk_hist（>3s 且易限流）快 20 倍。
        """
        try:
            import httpx

            count = max(60, min(limit + 30, 800))
            url = "https://web.ifzq.gtimg.cn/appstock/app/hkfqkline/get"
            params = {"_var": "kline_dayqfq", "param": f"hk{pure_code},day,,,{count},qfq"}
            headers = {"User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
                                     "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0 Safari/537.36"}

            async with httpx.AsyncClient(timeout=15, headers=headers) as client:
                resp = await client.get(url, params=params)
                text = resp.text.strip()

            if "=" not in text:
                return []
            payload = text.split("=", 1)[1].strip().rstrip(";")
            import json as _json
            data = _json.loads(payload)
            node = (data.get("data") or {}).get(f"hk{pure_code}") or {}
            rows = node.get("qfqday") or node.get("day") or []
            if not rows:
                return []

            results: List[Dict[str, Any]] = []
            prev_close = 0.0
            for r in rows:
                try:
                    day = str(r[0])
                    open_p = float(r[1])
                    close = float(r[2])
                    high = float(r[3])
                    low = float(r[4])
                    volume = float(r[5] or 0)
                    amount = float(r[8] or 0) if len(r) > 8 else 0
                except (ValueError, IndexError, TypeError):
                    continue
                if close <= 0:
                    continue
                try:
                    ts = datetime.strptime(day, "%Y-%m-%d")
                except ValueError:
                    ts = datetime.now()
                change = round(close - prev_close, 4) if prev_close else 0
                change_pct = round(change / prev_close * 100, 2) if prev_close else 0
                results.append({
                    "stock_code": f"{pure_code}.HK",
                    "open": open_p,
                    "high": high,
                    "low": low,
                    "close": close,
                    "prev_close": prev_close,
                    "change": change,
                    "change_pct": change_pct,
                    "volume": int(volume),
                    "amount": amount,
                    "timestamp": ts,
                    "adjust": "qfq",
                    "source": "tencent",
                })
                prev_close = close

            return results[-limit:] if limit else results
        except Exception as e:
            print(f"[Market] 腾讯港股K线失败 {pure_code}: {e}")
            return []

    async def _fetch_history_akshare_qfq(
        self,
        pure_code: str,
        market: str,
        start_date: Optional[str],
        end_date: Optional[str],
        limit: int,
    ) -> List[Dict[str, Any]]:
        """AKShare 前复权历史日线（主源）"""
        try:
            import akshare as ak
        except ImportError:
            return []

        # 只有 A 股支持
        if not pure_code or not pure_code.isdigit() or market not in ("sh", "sz"):
            return []

        try:
            # 默认拉足够长的区间，保证 limit 足够且能算 MA60/年化波动率
            span_days = max(60, int(limit * 1.6))
            start = (
                datetime.strptime(start_date, "%Y-%m-%d")
                if start_date
                else datetime.now() - timedelta(days=span_days)
            )
            end = datetime.strptime(end_date, "%Y-%m-%d") if end_date else datetime.now()

            df = ak.stock_zh_a_hist(
                symbol=pure_code,
                period="daily",
                start_date=start.strftime("%Y%m%d"),
                end_date=end.strftime("%Y%m%d"),
                adjust="qfq",  # ★ 前复权
            )

            if df is None or df.empty:
                return []

            df = df.tail(limit)
            results = []
            prev_close = float(df.iloc[0].get("收盘", 0)) if len(df) else 0
            for _, row in df.iterrows():
                close = float(row.get("收盘", 0))
                results.append({
                    "stock_code": self._std_code(pure_code, market),
                    "open": float(row.get("开盘", 0)),
                    "high": float(row.get("最高", 0)),
                    "low": float(row.get("最低", 0)),
                    "close": close,
                    "prev_close": prev_close,
                    "change": round(close - prev_close, 4),
                    "change_pct": round((close - prev_close) / prev_close * 100, 2) if prev_close else 0,
                    "volume": int(row.get("成交量", 0)),
                    "amount": float(row.get("成交额", 0)),
                    "timestamp": row.get("日期", datetime.now()),
                    "adjust": "qfq",
                    "source": "akshare",
                })
                prev_close = close

            return results
        except Exception as e:
            print(f"[AKShare-qfq] History fetch failed: {e}")
            return []

    async def _fetch_history_from_sina(
        self, pure_code: str, market: str, limit: int
    ) -> List[Dict[str, Any]]:
        """
        新浪财经历史日K接口

        https://money.finance.sina.com.cn/quotes_service/api/json_v2.php/
            CN_MarketData.getKLineData?symbol=sh600519&scale=240&datalen=100
        """
        import httpx

        if market not in ("sh", "sz"):
            return []

        url = (
            "https://money.finance.sina.com.cn/quotes_service/api/json_v2.php/"
            "CN_MarketData.getKLineData"
        )
        params = {
            "symbol": f"{market}{pure_code}",
            "scale": 240,  # 240分钟 = 日线
            "ma": "no",
            "datalen": str(min(limit, 1023)),
        }
        headers = {
            "Referer": "https://finance.sina.com.cn",
            "User-Agent": (
                "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
                "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0 Safari/537.36"
            ),
        }

        async with httpx.AsyncClient(timeout=15, headers=headers) as client:
            resp = await client.get(url, params=params)
            resp.raise_for_status()
            raw = resp.text.strip()

        # 新浪返回的是非标准 JSON（键无引号），先尝试标准解析
        import json
        import re

        try:
            data = json.loads(raw)
        except json.JSONDecodeError:
            # 修补无引号的键
            fixed = re.sub(r"\{([^{}]*)\}", lambda m: "{" + re.sub(r"([{,])\s*(\w+):", r'\1"\2":', m.group(1)) + "}", raw)
            try:
                data = json.loads(fixed)
            except json.JSONDecodeError:
                return []

        if not isinstance(data, list) or not data:
            return []

        results = []
        prev_close = 0.0
        for row in data:
            try:
                close = float(row.get("close", 0))
                if close <= 0:
                    continue
                open_p = float(row.get("open", 0))
                high = float(row.get("high", 0))
                low = float(row.get("low", 0))
                volume = int(float(row.get("volume", 0) or 0))
            except (TypeError, ValueError):
                continue

            ts = row.get("day", "")
            try:
                ts = datetime.strptime(str(ts), "%Y-%m-%d")
            except ValueError:
                ts = datetime.now()

            results.append({
                "stock_code": f"{pure_code}.{market.upper()}",
                "open": open_p,
                "high": high,
                "low": low,
                "close": close,
                "prev_close": prev_close,
                "change": round(close - prev_close, 4),
                "change_pct": round((close - prev_close) / prev_close * 100, 2) if prev_close else 0,
                "volume": volume,
                "timestamp": ts,
                "source": "sina",
            })
            prev_close = close

        return results[-limit:] if limit else results

    async def _save_quote_to_db(self, quote_data: Dict[str, Any]):
        """将行情数据持久化到数据库（异步后台任务）"""
        try:
            from app.core.database import async_session_factory
            from app.models.stock_quote import StockQuote

            quote = StockQuote(
                stock_code=quote_data["stock_code"],
                open=quote_data["open"],
                high=quote_data["high"],
                low=quote_data["low"],
                close=quote_data["close"],
                volume=quote_data["volume"],
                timestamp=quote_data.get("timestamp", datetime.now()),
            )

            async with async_session_factory() as session:
                session.add(quote)
                await session.commit()
        except Exception as e:
            print(f"[MarketService] DB save failed: {e}")
