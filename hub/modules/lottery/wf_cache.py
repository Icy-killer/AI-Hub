"""★ 回测结果缓存（★ 2026-12-07）。

★★ 为什么必须加（★ 实测）
---------------------------
★ ``run_walkforward('ssq')`` 实测要 **2m50s**（★ 3537 期 × 多个候选 ×
  多个 random seed）★ ⇒ ★ HTTP 端点会 **300 秒超时**★ ★ 前端根本等不到。

★ 缓存策略（★ ★ 要点）：
  1. ★ **按参数组合做 key**（★ game / train_ratio / train_window / method / seed）
  2. ★ **TTL 1 天**（★ 开奖数据每天变，★ 缓存过久会拿到过期结论）
  3. ★ ★ **缓存里要记「数据期数与最后一期」** —— ★ 数据更新了就自动失效
  4. ★ 落盘到 ``data/ebookwall`` 同级的 ``data/lottery/walkforward_cache/``
  5. ★ **命中缓存时返回里标 ``from_cache: True``** ★ ★ 让前端能显示「用了缓存」
"""
from __future__ import annotations

import hashlib
import json
import os
import time
from pathlib import Path
from typing import Any

#: ★ 缓存 TTL（★ 秒）—— ★ 开奖数据每天更新，★ 1 天足够
TTL = 86400

#: ★ 缓存目录
CACHE_DIR = Path(os.environ.get(
    "LOTTERY_CACHE_DIR",
    str(Path(__file__).resolve().parents[3] / "data" / "lottery" / "walkforward_cache")))


def _key(game: str, train_ratio: float, train_window: int,
         method: str, seed: int) -> str:
    raw = f"{game}|{train_ratio}|{train_window}|{method}|{seed}"
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:24]


def _path(key: str) -> Path:
    return CACHE_DIR / f"{key}.json"


def _data_fingerprint(game: str) -> str:
    """★ 当前数据的指纹（★ 期数 + 最后一期号 + 最后日期）。

    ★ ★ 数据一变（★ 新开一期）★ 指纹就变 → ★ 缓存自动失效。
    """
    try:
        from hub.modules.lottery import store
        rows = store.list_draws(game, limit=100000)
        if not rows:
            return "empty"
        last = rows[-1]
        return (f"{len(rows)}|{last.get('issue','')}|{last.get('date','')}")
    except Exception:      # noqa: BLE001
        return "unknown"


def get_cached(game: str, train_ratio: float, train_window: int,
               method: str, seed: int) -> dict[str, Any] | None:
    """★ 读缓存。★ 命中且数据未变才返回。"""
    p = _path(_key(game, train_ratio, train_window, method, seed))
    if not p.is_file():
        return None
    try:
        obj = json.loads(p.read_text(encoding="utf-8"))
    except Exception:      # noqa: BLE001
        return None
    if time.time() - float(obj.get("saved_at", 0)) > TTL:
        return None
    if obj.get("fingerprint") != _data_fingerprint(game):
        return None            # ★ 数据变了 → 缓存失效
    res = obj.get("result")
    if not isinstance(res, dict):
        return None
    res = dict(res)
    res["from_cache"] = True
    res["cached_at"] = obj.get("saved_at")
    return res


def put_cached(game: str, train_ratio: float, train_window: int,
               method: str, seed: int, result: dict[str, Any]) -> None:
    """★ 写缓存（★ 失败不影响主流程）。"""
    try:
        CACHE_DIR.mkdir(parents=True, exist_ok=True)
        obj = {
            "saved_at": time.time(),
            "fingerprint": _data_fingerprint(game),
            "params": {"game": game, "train_ratio": train_ratio,
                       "train_window": train_window, "method": method,
                       "seed": seed},
            "result": result,
        }
        _path(_key(game, train_ratio, train_window, method, seed)).write_text(
            json.dumps(obj, ensure_ascii=False), encoding="utf-8")
    except Exception:      # noqa: BLE001
        pass


def clear_cache() -> int:
    """★ 清空缓存，返回清掉的文件数。"""
    n = 0
    try:
        for f in CACHE_DIR.glob("*.json"):
            f.unlink()
            n += 1
    except Exception:      # noqa: BLE001
        pass
    return n
