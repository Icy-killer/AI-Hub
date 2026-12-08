"""
💱 汇率服务（港币 ↔ 人民币）

为什么需要：
    虎哥的港股成本是**人民币**口径（券商 App 显示的换算成本），
    但行情是**港币**。不换算就没法算盈亏。

★ 关键设计：汇率要**锁定**
    录入持仓时把当时的汇率存下来（cost_fx_rate），
    而不是每次展示都用实时汇率 ——
    否则汇率一变，历史持仓的盈亏就跟着变，用户会看到"昨天赚今天亏"的假象。

    例：腾讯 396.2 港币，锁定汇率 0.8458 → 335.0861 人民币
        成本 384.0524 人民币 ÷ 0.8458 = 454.0 港币（原始买入价）

数据源：新浪 fx_shkdcny（港币兑人民币）
"""
import time
from typing import Any, Dict, Optional

# 汇率缓存：避免每次持仓刷新都去请求外部接口
_CACHE: Dict[str, Any] = {"rate": None, "ts": 0.0}
_TTL = 300.0  # 5 分钟

# 兜底汇率（取不到时用）—— 港币兑人民币近年区间约 0.83~0.94
_FALLBACK_RATE = 0.8507


def _fetch_sina_rate() -> Optional[float]:
    """从新浪取港币兑人民币汇率"""
    try:
        import httpx

        r = httpx.get(
            "https://hq.sinajs.cn/list=fx_shkdcny",
            headers={"User-Agent": "Mozilla/5.0", "Referer": "https://finance.sina.com.cn"},
            timeout=8,
        )
        r.encoding = "gbk"
        body = r.text.split('"')[1] if '"' in r.text else ""
        if not body:
            return None
        parts = body.split(",")
        if len(parts) < 2:
            return None
        rate = float(parts[1])
        # 合理性校验：1 港币 = 0.7~1.1 人民币
        return rate if 0.7 < rate < 1.1 else None
    except Exception:
        return None


def get_hkd_cny_rate(force: bool = False) -> float:
    """
    港币兑人民币汇率（1 HKD = ? CNY）

    带 5 分钟缓存；取不到时用兜底值。
    """
    now = time.time()
    if not force and _CACHE["rate"] and (now - _CACHE["ts"]) < _TTL:
        return _CACHE["rate"]

    rate = _fetch_sina_rate()
    if rate is None:
        rate = _CACHE["rate"] or _FALLBACK_RATE
    _CACHE["rate"] = rate
    _CACHE["ts"] = now
    return rate


def hkd_to_cny(price_hkd: float, rate: Optional[float] = None) -> float:
    """港币价 → 人民币价"""
    r = rate if rate else get_hkd_cny_rate()
    return round(price_hkd * r, 6)


def cny_to_hkd(price_cny: float, rate: Optional[float] = None) -> float:
    """人民币价 → 港币价"""
    r = rate if rate else get_hkd_cny_rate()
    return round(price_cny / r, 6) if r else 0.0


def is_hk_code(stock_code: str) -> bool:
    """判断是否港股代码"""
    c = (stock_code or "").upper()
    return c.endswith(".HK") or (c.startswith("HK") and len(c) == 8) or (
        c.isdigit() and len(c) == 5
    )


def normalize_code(stock_code: str) -> str:
    """归一化股票代码（港股补 .HK 后缀）"""
    c = (stock_code or "").strip().upper()
    if not c:
        return c
    if c.startswith("HK") and c[2:].isdigit():
        c = c[2:].zfill(5)
    if c.isdigit() and len(c) == 5:
        c = c + ".HK"
    return c


def fx_info(force: bool = False) -> Dict[str, Any]:
    """汇率详情（供前端展示与换算预览）"""
    rate = get_hkd_cny_rate(force=force)
    return {
        "pair": "HKD/CNY",
        "rate": round(rate, 6),
        "rate_text": f"1 港币 = {rate:.4f} 人民币",
        "inverse": round(1 / rate, 6) if rate else 0,
        "updated_at": time.strftime("%Y-%m-%d %H:%M:%S"),
        "source": "新浪财经 fx_shkdcny",
    }
