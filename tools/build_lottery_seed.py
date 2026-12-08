#!/usr/bin/env python3
"""从官方接口抓真实开奖数据，固化成 ``seed_data.json``（离线兜底快照）。

用法：
    cd ~/AI-Hub && .venv/bin/python tools/build_lottery_seed.py

**为什么需要这一步**
------------------
官方接口偶尔限流/断网。模块必须有「离线也能跑」的兜底，
而兜底数据必须是**真实开奖结果**，不能是编的假号码 ——
所以这里把官方数据原样固化成 JSON 快照。
"""
from __future__ import annotations

import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from hub.modules.lottery import fetcher, knowledge as K  # noqa: E402

OUT = ROOT / "hub" / "modules" / "lottery" / "seed_data.json"
COUNT = 210          # 多抓一点（200 期是需求下限，留余量给滚动更新）


def main() -> int:
    out: dict = {"generated_at": time.strftime("%Y-%m-%d %H:%M:%S"),
                 "note": "真实开奖结果离线快照，来源见各行 source_url",
                 "games": {}}
    for game in K.GAMES:
        g = K.GAMES[game]
        try:
            if g["issuer"] == "cwl":
                rows = fetcher.fetch_cwl(game, COUNT)
            else:
                rows = fetcher.fetch_sporttery(game, COUNT)
        except Exception as e:       # noqa: BLE001
            print(f"  ✗ {game}: {e}")
            continue
        if not rows:
            print(f"  ✗ {game}: 空结果")
            continue
        out["games"][game] = [
            {"issue": r["issue"], "draw_date": r["draw_date"],
             "numbers": r["numbers"], "zones": r["zones"],
             "pool": r["pool"], "sales": r["sales"],
             "source": r["source"], "source_url": r["source_url"]}
            for r in rows
        ]
        print(f"  ✓ {game} ({g['name']}): {len(rows)} 期 "
              f"{rows[0]['issue']} → {rows[-1]['issue']}")
    if not out["games"]:
        print("没有抓到任何数据，保留旧快照")
        return 1
    OUT.write_text(json.dumps(out, ensure_ascii=False, indent=1),
                   encoding="utf-8")
    print(f"\n已写入 {OUT}  ({OUT.stat().st_size / 1024:.1f} KB)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
