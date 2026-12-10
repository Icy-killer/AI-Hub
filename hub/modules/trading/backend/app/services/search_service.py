"""
股票搜索与代码归一化服务

解决四个核心体验问题：
1. 代码格式混乱 —— `600519` / `sh600519` / `600519.SH` / `SH600519` 都要能识别
2. 找不到股票 —— 没有搜索接口，用户只能手抄代码
3. 自选股录入繁琐 —— 名称/行业需要手填
4. **搜索等待太久** —— 原来每次输入都要等后端 5-10 秒建索引 → 改为「本地快照 + 内存匹配」

搜索能力：
- 代码前缀匹配：600 / 6005 / 600519
- 名称子串匹配：茅台 / 平安
- 拼音首字母匹配：gzmt（贵州茅台）/ payh（平安银行）
- 拼音全拼前缀：guizhou
- **港股**：00700（腾讯）/ hk00700 / 00700.HK，港股全表 4738 只

数据源（v2.5）：
- A 股全量代码表：AKShare `stock_info_a_code_name`（5578 只，含拼音生成，~1.5s）
- 港股全表：东方财富 push2 clist 接口（4738 只，48 页 × 0.11s ≈ 5s，可并发）
- 快照落盘到 `backend/data/symbols_snapshot.json`，进程启动即读盘 → **前端零等待**

搜索路径（新）：
    1. 内存快照匹配（本地，< 5ms）→ 主路径，前端直接调用
    2. 腾讯 smartbox 远程搜索（0.1s，兜底，覆盖新上市/冷门标的）→ 可选异步补充
"""

import asyncio
import json
import os
import time
from datetime import datetime, timedelta
from typing import Any, Dict, List, Optional, Tuple

from app.core.cache import cache_get, cache_set

# ==================== 缓存键 ====================
CACHE_KEY_SYMBOLS = "market:symbols:all"
SYMBOLS_TTL = 3600 * 24  # 24 小时

# ==================== 快照落盘路径 ====================
from app.core.paths import data_dir
_SNAPSHOT_DIR = str(data_dir())
_SNAPSHOT_PATH = os.path.join(_SNAPSHOT_DIR, "symbols_snapshot.json")
_SNAPSHOT_MAX_AGE_HOURS = 24


# ==================== 代码归一化 ====================
# 市场后缀 → 新浪前缀
_SUFFIX_TO_PREFIX = {
    "SH": "sh", "SS": "sh", "SHG": "sh",
    "SZ": "sz", "SHE": "sz",
    "HK": "hk", "HKG": "hk",
    "US": "us", "O": "us", "N": "us",
}


def _infer_market_from_code(code: str) -> str:
    """按代码段推断沪深市场"""
    if len(code) != 6 or not code.isdigit():
        return ""
    if code.startswith(("60", "68", "90", "11", "13", "5")):
        return "sh"
    if code.startswith(("00", "30", "20", "12", "15", "16")):
        return "sz"
    if code.startswith(("43", "83", "87", "88", "92")):
        return "bj"   # 北交所
    return ""


def normalize_code(raw: str) -> Tuple[str, str]:
    """
    把任意写法的股票代码归一化为 (标准代码, 市场前缀)

    支持：
        600519.SH  600519.sh  sh600519  SH600519  600519   → A 股
        00700.HK   00700.hk   hk00700   HK00700   00700     → 港股
        0700       （港股补零到 5 位）
        AAPL       aapl       us.AAPL                         → 美股

    Returns:
        (标准代码如 '600519.SH' / '00700.HK', 市场前缀如 'sh'/'hk')
    """
    s = (raw or "").strip().upper().replace(" ", "")
    if not s:
        return "", ""

    # 1) 带后缀：600519.SH / 00700.HK / AAPL.US
    if "." in s:
        left, right = s.rsplit(".", 1)
        prefix = _SUFFIX_TO_PREFIX.get(right, "")
        if prefix:
            if prefix == "hk" and left.isdigit():
                left = left.zfill(5)
            return f"{left}.{right}", prefix
        # AAPL.US 形式
        if right in ("US", "O", "N"):
            return f"{left}.{right}", "us"
        return s, ""

    # 2) 前缀型：SH600519 / HK00700 / USAAPL
    for suf_len in (2, 3):
        head = s[:suf_len]
        prefix = _SUFFIX_TO_PREFIX.get(head)
        if prefix and len(s) > suf_len:
            body = s[suf_len:]
            if prefix == "hk" and body.isdigit():
                body = body.zfill(5)
            return f"{body}.{head}", prefix

    # 3) 纯数字
    if s.isdigit():
        if len(s) == 6:
            mkt = _infer_market_from_code(s)
            if mkt == "sh":
                return f"{s}.SH", "sh"
            if mkt == "sz":
                return f"{s}.SZ", "sz"
            if mkt == "bj":
                return f"{s}.BJ", "bj"
            return f"{s}.SH", "sh"   # 默认沪市兜底
        if len(s) == 5:
            # 港股 5 位代码（如 00700 腾讯 / 09988 阿里）
            return f"{s}.HK", "hk"
        if len(s) in (1, 2, 3, 4):
            # 港股常见简写：700 / 0700 / 9988 → 补零到 5 位
            # 注意：4 位纯数字在 A 股不存在（北交所也是 6 位），安全
            return f"{s.zfill(5)}.HK", "hk"

    # 4) 纯字母 → 美股 ticker
    if s.isalpha() and 1 <= len(s) <= 6:
        return s, "us"

    # 5) 无法识别 → 返回空（禁止把原始输入当代码入库）
    #    例如 "ndsd" / "茅台拼音" / "abc123" 等，必须走搜索联想
    return "", ""


# ==================== 远程数据源 ====================
async def _fetch_hk_symbols() -> List[Dict[str, Any]]:
    """
    东方财富港股全表（4738 只）

    push2 clist 接口单页 100 条 / 0.11s，48 页并发拉取约 3-5s。
    比 AKShare stock_hk_spot_em（63s 且易被限流）快 15 倍。
    """
    try:
        import httpx
        from pypinyin import lazy_pinyin

        headers = {"User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
                                 "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0 Safari/537.36"}
        base = "https://push2.eastmoney.com/api/qt/clist/get"

        async def _page(pn: int) -> List[Dict[str, str]]:
            params = {
                "pn": pn, "pz": 100, "po": 1, "np": 1, "fltt": 2, "invt": 2,
                "fid": "f3",
                "fs": "m:128+t:3,m:128+t:4,m:128+t:1,m:128+t:2",
                "fields": "f12,f14",
            }
            async with httpx.AsyncClient(timeout=15, headers=headers) as client:
                resp = await client.get(base, params=params)
                data = resp.json()
            return (data.get("data") or {}).get("diff") or []

        # 先探总数
        async with httpx.AsyncClient(timeout=15, headers=headers) as client:
            resp = await client.get(base, params={
                "pn": 1, "pz": 100, "po": 1, "np": 1, "fltt": 2, "invt": 2, "fid": "f3",
                "fs": "m:128+t:3,m:128+t:4,m:128+t:1,m:128+t:2", "fields": "f12,f14"})
            total = ((resp.json().get("data") or {}).get("total")) or 0
        if not total:
            return []

        pages = (total + 99) // 100
        # 并发拉取（限制 8 并发，避免触发限流）
        sem = asyncio.Semaphore(8)

        async def _guarded(pn: int) -> List[Dict[str, str]]:
            async with sem:
                try:
                    return await _page(pn)
                except Exception:
                    return []

        chunks = await asyncio.gather(*[_guarded(p) for p in range(1, pages + 1)])

        out: List[Dict[str, Any]] = []
        seen = set()
        for chunk in chunks:
            for row in chunk:
                code = str(row.get("f12") or "").strip()
                name = str(row.get("f14") or "").strip().replace(" ", "")
                if not code or not name or code in seen:
                    continue
                # 只保留 5 位数字港股主板/GEM 代码，排除权证、指数等
                if not (code.isdigit() and len(code) == 5):
                    continue
                seen.add(code)
                display = name.replace("－", "-").replace("—", "-")
                try:
                    parts = [p.upper() for p in lazy_pinyin(display)]
                    full = "".join(parts)
                    initials = "".join(p[0] if p else "" for p in parts)
                except Exception:
                    full, initials, parts = "", "", []
                out.append({
                    "code": f"{code}.HK",
                    "symbol": code,
                    "name": display,
                    "pinyin": full,
                    "initials": initials,
                    "pinyin_parts": parts,
                    "market": "港股",
                })
        return out
    except Exception as e:
        print(f"[SymbolService] 港股代码表加载失败: {e}")
        return []


async def _fetch_hk_symbols_akshare() -> List[Dict[str, Any]]:
    """
    AKShare 港股全表（降级源，东财限流时使用）

    慢（~63s）但稳定，能绕过东财 push2 的 IP 限流。
    """
    return await asyncio.to_thread(_fetch_hk_symbols_akshare_sync)


def _fetch_hk_symbols_akshare_sync() -> List[Dict[str, Any]]:
    try:
        import akshare as ak
        from pypinyin import lazy_pinyin

        df = ak.stock_hk_spot_em()
        out: List[Dict[str, Any]] = []
        seen = set()
        for _, row in df.iterrows():
            code = str(row.get("代码") or "").strip()
            name = str(row.get("名称") or "").strip().replace(" ", "")
            if not code or not name or code in seen:
                continue
            if not (code.isdigit() and len(code) == 5):
                continue
            seen.add(code)
            display = name.replace("－", "-").replace("—", "-")
            try:
                parts = [p.upper() for p in lazy_pinyin(display)]
                full = "".join(parts)
                initials = "".join(p[0] if p else "" for p in parts)
            except Exception:
                full, initials, parts = "", "", []
            out.append({
                "code": f"{code}.HK",
                "symbol": code,
                "name": display,
                "pinyin": full,
                "initials": initials,
                "pinyin_parts": parts,
                "market": "港股",
            })
        return out
    except Exception as e:
        print(f"[SymbolService] AKShare 港股代码表加载失败: {e}")
        return []


def _unescape_unicode(s: str) -> str:
    """★ ★ ★ 把 "\\uXXXX" 形式的转义还原成真正的中文 ★ ★ ★

    ★ 背景（2026-12-10）：★ 腾讯 smartbox 对**退市 / ST 股票**返回的名字
      是**已经 JSON 转义过的字面量**，例如：
        "sh~600242~\\u9000\\u5e02\\u4e2d\\u660c~tszc~GP-A"
      ⇒ 直接用会得到 `\\u9000\\u5e02\\u4e2d\\u660c` 这种**代码型错误** ★ ★ ★

    ★ 做法：★ 只在字符串**确实含 \\u 转义**时才解码 ★
      （json.loads 对普通中文会报错，★ 所以先探测 ★）
    ★ 兼容 surrogate pair（\\ud83d\\ude00 这类 emoji）★
    """
    if not s or "\\u" not in s:
        return s
    try:
        # json.loads 能正确处理 surrogate pair（\ud83d\ude00）★★ ★ ★
        return json.loads(f'"{s}"')
    except (ValueError, TypeError):
        # 兜底：逐个转义还原（忽略不合法的）
        out = []
        i = 0
        n = len(s)
        while i < n:
            if s[i] == "\\" and i + 5 < n + 1 and s[i + 1] == "u":
                hexs = s[i + 2:i + 6]
                if len(hexs) == 4:
                    try:
                        out.append(chr(int(hexs, 16)))
                        i += 6
                        continue
                    except ValueError:
                        pass
            out.append(s[i])
            i += 1
        return "".join(out)


async def _fetch_smartbox(keyword: str, limit: int = 12) -> List[Dict[str, Any]]:
    """
    腾讯 smartbox 远程搜索（兜底）

    0.1s 响应，原生支持 A股 / 港股 / 美股 / 名称 / 拼音首字母。
    用途：本地快照尚未就绪、或用户输入的是新上市冷门标的。
    """
    try:
        import httpx

        async with httpx.AsyncClient(timeout=8) as client:
            resp = await client.get(
                "https://smartbox.gtimg.cn/s3/",
                params={"q": keyword, "t": "all"},
                headers={"User-Agent": "Mozilla/5.0"},
            )
            resp.encoding = "gbk"
            text = resp.text.strip().rstrip(";")
        if "=" not in text:
            return []
        inner = text.split("=", 1)[1].strip().strip('"')
        out: List[Dict[str, Any]] = []
        for rec in inner.split("^"):
            parts = rec.split("~")
            if len(parts) < 4 or parts[0] == "N":
                continue
            mkt, code, name, py = parts[0], parts[1], parts[2], parts[3]
            kind = parts[4] if len(parts) > 4 else ""
            # ★ ★ ★ 2026-12-10 修：★ 腾讯 smartbox 的名字**有时是 JSON 转义的** ★ ★ ★
            #   实测：查 "600242" 返回
            #     v_hint="sh~600242~\\u9000\\u5e02\\u4e2d\\u660c~tszc~GP-A"
            #   ⇒ 第 3 段是**字面量** "\u9000\u5e02\u4e2d\u660c"，★ 不是中文 ★
            #   （退市/ST 股票的腾讯侧名字就是转义过的）
            #   ⇒ 以前原样塞进 name ⇒ 用户在自选股里看到
            #     "\u9000\u5e02\u4e2d\u660c" 这种**代码型错误** ★ ★ ★
            #   ⇒ 这里把 \uXXXX 还原成真正的中文 ★ ★ ★
            name = _unescape_unicode(name)
            # 过滤：只要股票（GP/GP-A），排除权证(QZ)/债券(KJ)/指数(ZS)/基金(LOF)
            if kind and not kind.startswith("GP"):
                continue
            if mkt in ("sh", "sz", "bj"):
                std = f"{code}.{'SH' if mkt == 'sh' else ('SZ' if mkt == 'sz' else 'BJ')}"
                market = "A股"
            elif mkt == "hk":
                if not (code.isdigit() and len(code) == 5):
                    continue
                std = f"{code}.HK"
                market = "港股"
            elif mkt == "us":
                std = f"{code.split('.')[0].upper()}.US"
                market = "美股"
            else:
                continue
            out.append({
                "code": std, "symbol": code, "name": name,
                "pinyin": "", "initials": py, "pinyin_parts": [],
                "market": market, "remote": True,
            })
            if len(out) >= limit:
                break
        return out
    except Exception as e:
        print(f"[SymbolService] smartbox 搜索失败: {e}")
        return []


# ==================== 符号表 ====================
class SymbolService:
    """全市场股票符号表（代码 / 名称 / 拼音），A 股 + 港股"""

    def __init__(self):
        self._symbols: Optional[List[Dict[str, Any]]] = None
        self._loaded_at: Optional[datetime] = None
        self._ready = False          # 快照是否已可用（前端据此判断可否本地搜索）
        self._building = False
        self._build_task: Optional[asyncio.Task] = None

    # ---------- 状态 ----------
    @property
    def ready(self) -> bool:
        return self._ready and bool(self._symbols)

    async def get_symbols(self, force: bool = False) -> List[Dict[str, Any]]:
        """获取全市场符号表（内存 → 磁盘快照 → 远程构建）"""
        if not force and self._symbols and self._ready:
            age = datetime.now() - (self._loaded_at or datetime.now())
            if age < timedelta(seconds=SYMBOLS_TTL):
                return self._symbols

        # 1) 内存已有（未过期）
        if not force and self._symbols:
            age = datetime.now() - (self._loaded_at or datetime.now())
            if age < timedelta(seconds=SYMBOLS_TTL):
                return self._symbols

        # 2) Redis 缓存
        if not force:
            cached = await cache_get(CACHE_KEY_SYMBOLS)
            if cached:
                self._symbols = cached
                self._loaded_at = datetime.now()
                self._ready = True
                return self._symbols

        # 3) 磁盘快照（秒开，避免每次重启都重建）
        snap = self._read_snapshot()
        if snap and not force:
            self._symbols = snap
            self._loaded_at = datetime.now()
            self._ready = True
            print(f"[SymbolService] 从磁盘快照加载 {len(snap)} 只标的")
            return self._symbols

        # 4) 远程构建
        symbols = await self._build_remote()
        if symbols:
            self._symbols = symbols
            self._loaded_at = datetime.now()
            self._ready = True
            await cache_set(CACHE_KEY_SYMBOLS, symbols, ttl=SYMBOLS_TTL)
            self._write_snapshot(symbols)
        return self._symbols or []

    async def _build_remote(self) -> List[Dict[str, Any]]:
        """并发构建 A 股 + 港股符号表"""
        if self._building:
            return self._symbols or []
        self._building = True
        t0 = time.time()
        try:
            a_task = asyncio.to_thread(self._sync_fetch_a)
            hk_task = self._fetch_hk_with_fallback()
            a_list, hk_list = await asyncio.gather(a_task, hk_task, return_exceptions=True)
            if isinstance(a_list, Exception):
                print(f"[SymbolService] A股构建异常: {a_list}")
                a_list = []
            if isinstance(hk_list, Exception):
                print(f"[SymbolService] 港股构建异常: {hk_list}")
                hk_list = []
            merged = list(a_list) + list(hk_list)
            print(f"[SymbolService] 构建完成：A股 {len(a_list)} + 港股 {len(hk_list)} "
                  f"= {len(merged)} 只，耗时 {time.time() - t0:.1f}s")
            return merged
        finally:
            self._building = False

    @staticmethod
    async def _fetch_hk_with_fallback() -> List[Dict[str, Any]]:
        """港股代码表：东财主源 → AKShare 降级"""
        hk = await _fetch_hk_symbols()
        if hk:
            return hk
        print("[SymbolService] 东财港股源不可用（可能限流），降级 AKShare…")
        return await asyncio.to_thread(_fetch_hk_symbols_akshare_sync)

    @staticmethod
    def _sync_fetch_a() -> List[Dict[str, Any]]:
        """A股代码表是同步阻塞调用，放线程里跑"""
        try:
            import akshare as ak
            from pypinyin import lazy_pinyin

            df = ak.stock_info_a_code_name()
            out: List[Dict[str, Any]] = []
            for _, row in df.iterrows():
                code = str(row["code"]).strip()
                name = str(row["name"]).strip().replace(" ", "")
                if not code or not name:
                    continue
                display = name.replace("Ａ", "A").replace("Ｂ", "B")
                if len(display) > 1 and display[-1] in ("A", "B"):
                    display = display[:-1]
                try:
                    parts = [p.upper() for p in lazy_pinyin(display)]
                    full = "".join(parts)
                    initials = "".join(p[0] if p else "" for p in parts)
                except Exception:
                    full, initials, parts = "", "", []
                out.append({
                    "code": f"{code}.{'SH' if code.startswith(('60', '68')) else 'SZ'}",
                    "symbol": code, "name": display,
                    "pinyin": full, "initials": initials,
                    "pinyin_parts": parts, "market": "A股",
                })
            return out
        except Exception as e:
            print(f"[SymbolService] AKShare A股加载失败: {e}")
            return []

    # ---------- 磁盘快照 ----------
    @staticmethod
    def _read_snapshot() -> Optional[List[Dict[str, Any]]]:
        try:
            if not os.path.exists(_SNAPSHOT_PATH):
                return None
            age_h = (time.time() - os.path.getmtime(_SNAPSHOT_PATH)) / 3600
            if age_h > _SNAPSHOT_MAX_AGE_HOURS:
                return None
            with open(_SNAPSHOT_PATH, "r", encoding="utf-8") as f:
                data = json.load(f)
            if isinstance(data, list) and data:
                return data
        except Exception as e:
            print(f"[SymbolService] 快照读取失败: {e}")
        return None

    @staticmethod
    def _write_snapshot(symbols: List[Dict[str, Any]]):
        try:
            os.makedirs(_SNAPSHOT_DIR, exist_ok=True)
            # 去掉 pinyin_parts（体积大、匹配时用不上）
            slim = [
                {k: v for k, v in s.items() if k != "pinyin_parts"}
                for s in symbols
            ]
            tmp = _SNAPSHOT_PATH + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(slim, f, ensure_ascii=False, separators=(",", ":"))
            os.replace(tmp, _SNAPSHOT_PATH)
            print(f"[SymbolService] 快照已落盘 {len(slim)} 只 → {_SNAPSHOT_PATH}")
        except Exception as e:
            print(f"[SymbolService] 快照写入失败: {e}")

    # ---------- 后台预热 ----------
    async def warmup(self):
        """启动后台预热符号表（不阻塞服务启动）"""
        if self._ready:
            return
        try:
            await self.get_symbols()
        except Exception as e:
            print(f"[SymbolService] 预热失败: {e}")

    # ---------- 匹配 ----------
    @staticmethod
    def _match_pinyin_parts(symbol: Dict[str, Any], kw: str) -> bool:
        """
        分字全拼匹配：把每字拼音拼接起来与关键词比对

        贵州茅台 → ["GUIZHOU","MAO","TAI"]
        关键词 "maotai" → 命中（Mao+Tai 连续）
        """
        parts = symbol.get("pinyin_parts") or []
        if not parts or not kw:
            return False
        for i in range(len(parts)):
            joined = ""
            for j in range(i, len(parts)):
                joined += parts[j]
                if joined == kw:
                    return True
                if len(joined) > len(kw):
                    break
        return False

    async def search(
        self, keyword: str, limit: int = 20, include_foreign: bool = False
    ) -> List[Dict[str, Any]]:
        """
        模糊搜索股票（内存快照匹配，< 5ms）

        排序规则：
            1. 代码完全匹配
            2. 代码前缀匹配
            3. 拼音完全匹配
            4. 拼音前缀匹配
            5. 名称包含
        """
        kw = (keyword or "").strip()
        if not kw:
            return []

        symbols = await self.get_symbols()
        if not symbols:
            return []
        kw_upper = kw.upper()
        kw_lower = kw.lower()
        exact, prefix, pinyin_hit, name_hit = [], [], [], []

        for s in symbols:
            code = s["symbol"]
            name = s["name"]
            initials = s.get("initials", "")
            full = s.get("pinyin", "")

            if code == kw_upper:
                exact.append(s)
            elif code.startswith(kw_upper):
                prefix.append(s)
            elif initials and (initials == kw_upper or initials.startswith(kw_upper)):
                pinyin_hit.append(s)
            elif full and (full == kw_upper or full.startswith(kw_upper)):
                pinyin_hit.append(s)
            elif self._match_pinyin_parts(s, kw_upper):
                pinyin_hit.append(s)
            elif name and (kw in name or kw_lower in name.lower()):
                # ★ 名称匹配忽略大小写：港股大量英文名（MINIMAX-W / TESLA / APOLLO出行）
                name_hit.append(s)
            elif full and kw_upper in full:
                # 全拼包含（MINIMAX-W 的 pinyin 就是 "MINIMAX-W"）
                pinyin_hit.append(s)

        merged = exact + prefix + pinyin_hit + name_hit

        # 补充：纯数字短码（如 600）时，把所有以该码开头的都带上
        if len(kw_upper) <= 3 and kw_upper.isdigit() and len(merged) < limit:
            extra = [
                s for s in symbols
                if s["symbol"].startswith(kw_upper) and s not in merged
            ]
            merged += extra

        # 港股 R 股（人民币柜台，如 80700/83690）排在主股之后
        merged = sorted(merged, key=lambda s: 1 if s["symbol"].startswith("8") else 0)

        return merged[:limit]

    async def search_remote(self, keyword: str, limit: int = 12) -> List[Dict[str, Any]]:
        """腾讯 smartbox 远程搜索（兜底）"""
        return await _fetch_smartbox(keyword, limit)


# ==================== 全局单例 ====================
symbol_service = SymbolService()
