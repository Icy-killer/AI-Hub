#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""玄学命理 · 历史数据导入。

把原项目 `~/WorkBuddy/AI综合办公台/projects/玄学推测` 里的数据
并进工作台统一库 `data/hub.db`：

  * proj/_meta/profile.json        → fortune_profiles + fortune_bazi（命主八字）
  * proj/_meta/daily_cast/*.json   → fortune_casts（每日大六壬课缓存）
  * proj/_meta/history_daily.jsonl → fortune_readings（历史日运）
  * proj/output/2026/*.html        → fortune_readings（HTML 归档）

**原项目只读，不删不改。**

用法：
    python3 scripts/import_legacy.py            # 导入全部
    python3 scripts/import_legacy.py --dry-run  # 只看会导入什么
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

# 允许直接跑脚本：scripts/ → fortune/ → modules/ → hub/ → AI-Hub
ROOT = Path(__file__).resolve().parents[4]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from hub import db                                    # noqa: E402
from hub.modules.fortune import engine as E           # noqa: E402
from hub.modules.fortune import paths as fp           # noqa: E402
from hub.modules.fortune import service as svc        # noqa: E402
from hub.modules.fortune import store                 # noqa: E402


def import_profile(dry: bool = False) -> int:
    """导入命主档案（含八字、大运、标定值）。"""
    src = fp.LEGACY_META / "profile.json"
    if not src.exists():
        print(f"⚠️  找不到 {src}，跳过档案导入")
        return 0
    with open(src, encoding="utf-8") as f:
        p = json.load(f)

    ident = p.get("identity", {}) or {}
    bm = p.get("bazi_main", {}) or {}
    dayun = p.get("dayun", {}) or {}
    cal = p.get("calibration", {}) or {}

    # 从大运里取起运信息
    start_year = None
    start_month = None
    lst = dayun.get("list", []) or []
    if lst:
        r0 = str(lst[0].get("range", ""))
        if "-" in r0:
            try:
                start_year = int(r0.split("-")[0])
            except ValueError:
                pass
    sa = str(dayun.get("start_age", ""))
    if "年" in sa:
        try:
            start_month = int(sa.split("年")[0])
        except ValueError:
            pass

    profile_id = _find_profile(ident.get("name") or "命主")
    data = {
        "name": ident.get("name") or "命主",
        "gender": ident.get("gender") or "男",
        "birth_date": p.get("birth_date") or "",
        "birth_time": p.get("birth_time") or "",
        "birth_lunar": p.get("birth_lunar") or "",
        "shichen": (p.get("true_solar_time", {}) or {}).get("shichen", ""),
        "birth_place": p.get("birth_place") or "",
        "longitude": p.get("longitude") or None,
        "timezone": ident.get("timezone") or "Asia/Shanghai",
        "is_default": 1,
        "note": p.get("context", {}).get("occupation", "") or "",
        "bazi_year": bm.get("year", ""),
        "bazi_month": bm.get("month", ""),
        "bazi_day": bm.get("day", ""),
        "bazi_hour": bm.get("hour", ""),
        "day_master": bm.get("day_master", ""),
        "day_element": bm.get("day_master_element", ""),
        "strength": bm.get("strongness", ""),
        "season": bm.get("season", ""),
        "xi": ",".join(bm.get("xi", []) or []),
        "ji": ",".join(bm.get("ji", []) or []),
        "true_solar": (p.get("true_solar_time", {}) or {}).get("result", ""),
        "calibration": json.dumps(cal, ensure_ascii=False),
        "source": "import",
    }
    if dry:
        print(f"[dry] 命主档案 {data['name']}：{data['bazi_year']} "
              f"{data['bazi_month']} {data['bazi_day']} {data['bazi_hour']}")
        return 1

    if profile_id:
        store.update_profile(profile_id, data)
        store.set_default_profile(profile_id)
    else:
        profile_id = store.create_profile(data)
    print(f"✅ 命主档案已入库 id={profile_id}（{data['name']}）")

    # 原档案的大运转成结构化格式（权威值，不重算）
    dayun_override = _dayun_from_legacy(dayun, bm)

    # 八字详情：保留原档案的大运（权威），补算五行旺衰与流年
    # 原 profile.json 刻意剥掉了出生日期（隐私），但大运是当年按真实生日算好的，
    # 所以**以原档案的大运为准**，不重算覆盖。
    prof = store.get_profile(profile_id)
    if prof:
        try:
            svc.sync_bazi(prof, dayun_override=dayun_override)
            bz = store.get_bazi(profile_id)
            dy = (bz or {}).get("dayun", {}) or {}
            print(f"✅ 八字详情已入库：四柱={bz.get('pillars')} "
                  f"强弱={bz.get('strength')} 大运{len(dy.get('list', []))}步 "
                  f"流年{len(bz.get('liunian', []) or [])}条")
        except Exception as e:      # noqa: BLE001
            print(f"⚠️  八字重算失败（档案仍保留原四柱）：{e}")
    return 1


def _find_profile(name: str) -> int | None:
    row = db.query_one(
        "SELECT id FROM fortune_profiles WHERE name=? ORDER BY id LIMIT 1", (name,))
    return row["id"] if row else None


def _dayun_from_legacy(dayun: dict[str, Any], bazi_main: dict[str, Any]) -> dict[str, Any]:
    """原档案的大运（list 格式）→ 工作台的 dayun 结构。

    原档案是 {"range": "2001-2010", "ganzhi": "己亥", "age": "10-19"}，
    工作台统一成 {"ganzhi", "start", "end", "age_start", "age_end", "shishen"}。
    """
    lst = dayun.get("list", []) or []
    out = []
    dm = (bazi_main.get("day") or "")[:1]
    for item in lst:
        rng = str(item.get("range", ""))
        age = str(item.get("age", ""))
        try:
            s, e = [int(x) for x in rng.split("-")]
        except (ValueError, TypeError):
            continue
        try:
            a0, a1 = [int(x) for x in age.split("-")]
        except (ValueError, TypeError):
            a0 = a1 = 0
        gz = item.get("ganzhi", "")
        ss = E.shishen_of(dm, gz[0]) if (dm and gz) else ""
        out.append({"ganzhi": gz, "start": s, "end": e,
                    "age_start": a0, "age_end": a1, "shishen": ss})
    sa = str(dayun.get("start_age", ""))
    start_age = None
    if "年" in sa:
        try:
            start_age = int(sa.split("年")[0])
        except ValueError:
            pass
    return {
        "direction": dayun.get("direction", ""),
        "start_age": start_age,
        "start_year": lst[0].get("range", "").split("-")[0] if lst else None,
        "list": out,
        "approximate": False,
        "source": "legacy",
    }


def import_casts(dry: bool = False) -> int:
    """导入每日大六壬课缓存。"""
    src_dir = fp.LEGACY_META / "daily_cast"
    if not src_dir.exists():
        print(f"⚠️  找不到 {src_dir}，跳过课缓存导入")
        return 0
    n = 0
    for f in sorted(src_dir.glob("*.json")):
        try:
            with open(f, encoding="utf-8") as fh:
                c = json.load(fh)
        except (OSError, json.JSONDecodeError):
            continue
        cast_date = c.get("date") or f.stem
        if dry:
            print(f"[dry] 课缓存 {cast_date}：{c.get('jieqi', '')} "
                  f"{c.get('day_ganzhi', '')}日")
            n += 1
            continue
        store.save_cast({
            "cast_date": cast_date,
            "jieqi": c.get("jieqi", ""),
            "cmonth": c.get("cmonth", ""),
            "day_ganzhi": c.get("day_ganzhi", ""),
            "hour_ganzhi": c.get("hour_ganzhi", ""),
            "hour_used": c.get("hour_used"),
            "geju": c.get("geju", []),
            "ri_ma": c.get("ri_ma", ""),
            "san_chuan": c.get("san_chuan", {}),
            "si_ke": c.get("si_ke", {}),
            "tian_di_pan": c.get("tian_di_pan", {}),
            "di_zhuan": c.get("di_zhuan", {}),
            "xiaoliuren": c.get("xiaoliuren_brief", ""),
        })
        n += 1
    if not dry:
        print(f"✅ 课缓存导入 {n} 条")
    return n


def import_history(dry: bool = False) -> int:
    """导入历史日运（history_daily.jsonl）。"""
    src = fp.LEGACY_META / "history_daily.jsonl"
    if not src.exists():
        print(f"⚠️  找不到 {src}，跳过历史导入")
        return 0
    prof = store.default_profile()
    if not prof:
        print("⚠️  没有默认命主档案，先导入档案")
        return 0
    n = 0
    with open(src, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                h = json.loads(line)
            except json.JSONDecodeError:
                continue
            date_str = h.get("date")
            if not date_str:
                continue
            if dry:
                n += 1
                continue
            store.save_reading({
                "profile_id": prof.get("id"),
                "cycle": h.get("cycle", "day"),
                "anchor_date": date_str,
                "period_start": date_str,
                "period_end": date_str,
                "period_label": date_str,
                "total_score": h.get("total"),
                "strongest": h.get("_strong"),
                "weakest": h.get("_weak"),
                "dimensions": h.get("scores", {}),
                "score_detail": {},
                "calendar": {},
                "bazi_flow": {"本命四柱": (h.get("panel") or "").split(),
                              "流日": h.get("cast_id", "")},
                "cast": {},
                "tarot": [],
                "interpretation": "",
                "html": "",
                "source": "history",
            })
            n += 1
    if not dry:
        print(f"✅ 历史日运导入 {n} 条")
    else:
        print(f"[dry] 历史日运 {n} 条")
    return n


def import_output_html(dry: bool = False) -> int:
    """导入历史日报 HTML（归档到 fortune_readings.html）。"""
    src_dir = fp.LEGACY_OUTPUT
    if not src_dir.exists():
        print(f"⚠️  找不到 {src_dir}，跳过 HTML 导入")
        return 0
    prof = store.default_profile()
    n = 0
    for f in sorted(src_dir.glob("day-*.html")):
        date_str = f.stem.replace("day-", "")
        html = f.read_text(encoding="utf-8")
        if dry:
            print(f"[dry] HTML {date_str}（{len(html)} 字节）")
            n += 1
            continue
        if not prof:
            continue
        row = db.query_one(
            "SELECT id FROM fortune_readings WHERE profile_id=? AND cycle='day' "
            "AND anchor_date=?", (prof.get("id"), date_str))
        if row:
            db.execute("UPDATE fortune_readings SET html=? WHERE id=?",
                       (html, row["id"]))
        else:
            store.save_reading({
                "profile_id": prof.get("id"),
                "cycle": "day",
                "anchor_date": date_str,
                "period_start": date_str,
                "period_end": date_str,
                "period_label": date_str,
                "total_score": None,
                "strongest": "",
                "weakest": "",
                "dimensions": {},
                "score_detail": {},
                "calendar": {},
                "bazi_flow": {},
                "cast": {},
                "tarot": [],
                "interpretation": "",
                "html": html,
                "source": "import",
            })
        n += 1
    if not dry:
        print(f"✅ 历史 HTML 归档 {n} 份")
    else:
        print(f"[dry] 历史 HTML {n} 份")
    return n


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true", help="只看会导入什么，不写库")
    a = ap.parse_args()

    if not a.dry_run:
        print("执行数据库迁移…")
        done = db.migrate()
        if done:
            print("  已应用：" + ", ".join(done))

    print(f"\n原项目：{fp.LEGACY_ROOT}")
    print(f"目标库：{ROOT / 'data' / 'hub.db'}\n")

    import_profile(a.dry_run)
    import_casts(a.dry_run)
    import_history(a.dry_run)
    import_output_html(a.dry_run)

    if not a.dry_run:
        print("\n—— 导入结果 ——")
        for tbl in ("fortune_profiles", "fortune_bazi", "fortune_readings",
                    "fortune_divinations", "fortune_casts"):
            row = db.query_one(f"SELECT COUNT(*) AS n FROM {tbl}")
            print(f"  {tbl}: {row['n'] if row else 0} 行")


if __name__ == "__main__":
    main()
