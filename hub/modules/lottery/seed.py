"""彩票预判 · 种子数据（网络不可用时的兜底）。

**重要**：种子数据**不是编的假数据** —— 它是**真实开奖结果的离线快照**，
由 ``tools/build_lottery_seed.py`` 从官方接口抓取后固化成 JSON。
所以：
  - 断网时，模块仍然能给出「基于真实历史」的统计特征；
  - 响应里的 ``data_source`` 会明确标 ``seed``，告诉用户这是离线快照。

**为什么还需要它**
----------------
官方接口偶尔限流/改版/断网。模块不能因为抓不到数据就起不来 ——
有了这份快照，最坏情况下退化成「离线统计」，而不是「空白页面」。
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from . import knowledge as K
from . import store

SEED_FILE = Path(__file__).resolve().parent / "seed_data.json"


def _load() -> dict[str, Any]:
    if not SEED_FILE.exists():
        return {}
    try:
        return json.loads(SEED_FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def seed_game(game: str) -> int:
    """把一个玩法的种子快照写进库。返回写入期数。"""
    data = _load()
    rows = (data.get("games") or {}).get(game) or []
    n = 0
    for r in rows:
        try:
            store.upsert_draw(
                game, str(r.get("issue") or ""), str(r.get("draw_date") or ""),
                [int(x) for x in (r.get("numbers") or [])],
                {k: [int(x) for x in v]
                 for k, v in (r.get("zones") or {}).items()},
                float(r.get("pool") or 0), float(r.get("sales") or 0),
                "seed", str(r.get("source_url") or ""))
            n += 1
        except Exception:       # noqa: BLE001 —— 单条失败不中断
            continue
    return n


def seed_all() -> int:
    total = 0
    for g in K.GAMES:
        total += seed_game(g)
    return total


def has_seed(game: str = "") -> bool:
    data = _load()
    games = data.get("games") or {}
    if game:
        return bool(games.get(game))
    return bool(games)
