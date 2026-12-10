#!/usr/bin/env python3
"""★ AI-Hub 全量数据备份 / 一键恢复（★ 2026-12-09）★★ ★

备份内容：全量个人数据（八字、体检报告、会议纪要、彩票记录、出行、健康、
账本、玄学档案、小说……），不含出图/做视频的模型权重与大批量产物。

一致性保证：SQLite 用 VACUUM INTO 生成快照（不用 cp，避免 WAL 不一致）。
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import sqlite3
import sys
import tempfile
import time
import zipfile
from pathlib import Path

ROOT = Path("/Users/jiahu/AI-Hub")
DEV_DATA = ROOT / "data"

EXCLUDE_DIRS = {
    "logs", "Cache", "Code Cache", "GPUCache", "DawnGraphiteCache",
    "DawnWebGPUCache", "Crashpad", "blob_storage", "Service Worker",
    "Local Storage", "Session Storage",
}

MAX_FILE_MB = 60.0

GROUPS = [
    ("fortune", "玄学命理（八字/起卦/问事）"),
    ("health", "健康医疗（病历/问诊/报告）"),
    ("meeting", "会议录音与纪要"),
    ("schedule", "日程与个人行程"),
    ("travel", "出行游玩"),
    ("trading", "炒股策略"),
    ("finance", "财务"),
    ("lottery", "彩票"),
    ("news", "新闻资讯"),
    ("novel", "小说书写"),
    ("manju", "漫剧"),
    ("imagegen", "生图配置与角色（不含权重）"),
    ("handwriting", "仿手写稿"),
    ("docbeautify", "文档美化"),
    ("plant", "植物养护"),
    ("pcc", "电脑清洁"),
    ("long_term", "长期记忆"),
    ("user", "用户档案"),
    ("hub_settings", "全局设置"),
]


def human(n: float) -> str:
    for u in ("B", "KB", "MB", "GB"):
        if n < 1024:
            return f"{n:.1f}{u}"
        n /= 1024
    return f"{n:.1f}TB"


def snapshot_db(src: Path, dst: Path) -> int:
    """★ 用 VACUUM INTO 做一致性快照（不用 cp，WAL 状态下 cp 会坏）★★ ★"""
    if not src.exists():
        return 0
    dst.parent.mkdir(parents=True, exist_ok=True)
    if dst.exists():
        dst.unlink()
    con = sqlite3.connect(str(src))
    try:
        try:
            con.execute("PRAGMA wal_checkpoint(FULL)")
        except sqlite3.Error:
            pass
        try:
            con.execute("VACUUM INTO ?", (str(dst),))
        except sqlite3.Error:
            pass
    finally:
        con.close()
    if not dst.exists():
        # ★ 兜底：★ 用 sqlite3 的 backup API ★
        src_con = sqlite3.connect(str(src))
        try:
            src_con.backup(sqlite3.connect(str(dst)))
        finally:
            src_con.close()
    return dst.stat().st_size if dst.exists() else 0


def scan_data(data_dir: Path) -> dict:
    """★ 备份预检：★ 统计表数/行数/体积（★ 不生成文件）★★ ★"""
    db = data_dir / "hub.db"
    tables = {}
    total_rows = 0
    if db.exists():
        try:
            con = sqlite3.connect(str(db))
            names = [r[0] for r in con.execute(
                "SELECT name FROM sqlite_master WHERE type='table' ORDER BY name")]
            for t in names:
                try:
                    n = con.execute(f'SELECT COUNT(*) FROM "{t}"').fetchone()[0]
                except sqlite3.Error:
                    n = 0
                tables[t] = n
                total_rows += n
            con.close()
        except sqlite3.Error:
            pass
    groups = []
    for prefix, label in GROUPS:
        sel = {t: c for t, c in tables.items()
               if t.startswith(prefix) or prefix in t}
        if sel:
            groups.append({"label": label, "tables": len(sel),
                           "rows": sum(sel.values())})
    n_files = 0
    files_bytes = 0
    for root, dirs, files in os.walk(data_dir):
        dirs[:] = [d for d in dirs if d not in EXCLUDE_DIRS and not d.startswith(".")]
        for f in files:
            if f in ("hub.db", "hub.db-wal", "hub.db-shm"):
                continue
            fp = Path(root) / f
            try:
                sz = fp.stat().st_size
            except OSError:
                continue
            if sz > MAX_FILE_MB * 1024 * 1024:
                continue
            n_files += 1
            files_bytes += sz
    return {
        "db_bytes": db.stat().st_size if db.exists() else 0,
        "table_count": len(tables), "total_rows": total_rows,
        "file_count": n_files, "file_bytes": files_bytes,
        "groups": groups,
        "data_dir": str(data_dir),
    }


def do_backup(out_zip: Path, data_dir: Path) -> dict:
    started = time.time()
    manifest = []
    # ★ ★ ★ 2026-12-10 修：★ ★ ★ 固定目录 ``/tmp/aihub-backup-work`` ★ ★ ★
    # ★ ★ ★ ⇒ ★ ★ ★ 两个备份并发会互相踩（★ ★ ★ 后一个 rmtree 掉前一个的工作区）★★ ★ ★
    # ★ ★ ★ ⇒ ★ ★ ★ 改成**每次一个独立临时目录**。★★ ★ ★
    tmpdir = Path(tempfile.mkdtemp(prefix="aihub-backup-"))

    db_src = data_dir / "hub.db"
    db_dst = tmpdir / "db" / "hub.db"
    db_size = snapshot_db(db_src, db_dst)
    print(f"  ★ 数据库快照: {human(db_size)}")

    table_counts = {}
    try:
        con = sqlite3.connect(str(db_dst))
        tables = [r[0] for r in con.execute(
            "SELECT name FROM sqlite_master WHERE type='table' ORDER BY name")]
        for t in tables:
            try:
                n = con.execute(f'SELECT COUNT(*) FROM "{t}"').fetchone()[0]
            except sqlite3.Error:
                n = 0
            table_counts[t] = n
        con.close()
    except sqlite3.Error as e:
        print(f"  ★ 表统计失败: {e}")

    cfg_src = data_dir / "config"
    if cfg_src.exists():
        for p in cfg_src.rglob("*"):
            if p.is_file():
                rel = p.relative_to(cfg_src)
                dst = tmpdir / "config" / rel
                dst.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(p, dst)

    files_to_add = []
    n_files = 0
    files_total = 0
    for root, dirs, files in os.walk(data_dir):
        dirs[:] = [d for d in dirs if d not in EXCLUDE_DIRS and not d.startswith(".")]
        rel_root = Path(root).relative_to(data_dir)
        for f in files:
            p = Path(root) / f
            try:
                size = p.stat().st_size
            except OSError:
                continue
            # ★ ★ ★ 2026-12-09 修：★ ★ ★ 排除数据库本体与它的 WAL/SHM ★ ★ ★
            # ★ ★ ★ 打包的 db 是「VACUUM INTO 的完整快照」，
            # ★ ★ ★ ★ ★ 旧 WAL 跟着进去会让恢复后出现 malformed schema ★ ★ ★ ★ ★
            if f in ("hub.db", "hub.db-wal", "hub.db-shm"):
                continue
            if size > MAX_FILE_MB * 1024 * 1024:
                manifest.append({"path": str(rel_root / f),
                                 "skipped": "too_large", "size": size})
                continue
            arc = (f"data/{rel_root}/{f}" if str(rel_root) != "." else f"data/{f}")
            files_to_add.append((p, arc))
            n_files += 1
            files_total += size
    print(f"  ★ 普通文件: {n_files} 个 · {human(files_total)}")

    out_zip.parent.mkdir(parents=True, exist_ok=True)
    if out_zip.exists():
        out_zip.unlink()
    with zipfile.ZipFile(out_zip, "w", zipfile.ZIP_DEFLATED, compresslevel=6) as z:
        z.write(db_dst, "db/hub.db")
        for p, arc in files_to_add:
            try:
                z.write(p, arc)
            except OSError:
                continue
        cfg_dir = tmpdir / "config"
        if cfg_dir.exists():
            for root, _d, files in os.walk(cfg_dir):
                for f in files:
                    p = Path(root) / f
                    z.write(p, str(p.relative_to(tmpdir)))

    groups_summary = []
    for prefix, label in GROUPS:
        tables = {t: c for t, c in table_counts.items()
                  if t.startswith(prefix) or prefix in t}
        if tables:
            groups_summary.append({
                "label": label, "tables": len(tables),
                "rows": sum(tables.values()), "names": sorted(tables.keys()),
            })
    info = {
        "format": "aihub-backup-v1",
        "created": time.strftime("%Y-%m-%d %H:%M:%S"),
        "db_bytes": db_size, "file_count": n_files,
        "file_bytes": files_total, "table_count": len(table_counts),
        "total_rows": sum(table_counts.values()),
        "groups": groups_summary, "skipped": manifest[:200],
        "excluded_dirs": sorted(EXCLUDE_DIRS),
    }
    (tmpdir / "manifest.json").write_text(
        json.dumps(info, ensure_ascii=False, indent=2), encoding="utf-8")
    readme = (
        "贾虎 AI 工作台 · 全量数据备份\n"
        "========================\n"
        "用工作台「设置 → 数据备份 → 一键恢复」导入。\n"
        "手动方式：把 db/hub.db 覆盖到\n"
        "  macOS:   ~/Library/Application Support/AI-Hub/data/hub.db\n"
        "  Windows: %APPDATA%/AI-Hub/data/hub.db\n"
        "并把 data/ 下的目录一并覆盖过去。\n\n"
        f"创建时间: {info['created']}\n"
        f"数据库: {human(db_size)} · {len(table_counts)} 张表 · {info['total_rows']} 行\n"
        f"附件: {n_files} 个文件 · {human(files_total)}\n"
    )
    with zipfile.ZipFile(out_zip, "a", zipfile.ZIP_DEFLATED) as z:
        z.write(tmpdir / "manifest.json", "manifest.json")
        z.writestr("README.txt", readme)

    shutil.rmtree(tmpdir, ignore_errors=True)
    info["zip_bytes"] = out_zip.stat().st_size
    info["elapsed"] = round(time.time() - started, 1)
    return info


def do_restore(zip_path: Path, data_dir: Path, keep_config: bool = True) -> dict:
    started = time.time()
    # ★ ★ ★ 2026-12-10 修：★ ★ ★
    # ★ ★ ★ 原来用固定目录 ``/tmp/aihub-restore-work``，★ ★ ★
    # ★ ★ ★ ★ ★ 两个恢复并发会互相踩（★ ★ ★ 一个 extract 另一个 shutil.rmtree）★★ ★ ★
    # ★ ★ ★ ⇒ ★ ★ ★ 改成**每次一个独立临时目录**，★ ★ ★ ★ ★ 完事清掉。★★ ★ ★
    tmpdir = Path(tempfile.mkdtemp(prefix="aihub-restore-"))
    with zipfile.ZipFile(zip_path) as z:
        z.extractall(tmpdir)

    db = tmpdir / "db" / "hub.db"
    if not db.exists():
        shutil.rmtree(tmpdir, ignore_errors=True)
        raise RuntimeError("备份包里没有 db/hub.db")
    data_dir.mkdir(parents=True, exist_ok=True)
    live_db = data_dir / "hub.db"

    # ★ ★ ★ ★ 旧库先留一份（★ ★ ★ 恢复错了还能退回去）★★ ★ ★
    backup_db = ""
    if live_db.exists():
        backup_db = str(live_db) + ".before-restore"
        try:
            shutil.copy2(live_db, backup_db)
        except OSError:
            backup_db = ""

    for suffix in ("-wal", "-shm"):
        p = Path(str(live_db) + suffix)
        if p.exists():
            try:
                p.unlink()
            except OSError:
                pass
    # ★ ★ ★ 原子替换（★ ★ ★ 先写临时名再 rename，★ ★ ★ 避免半截文件）★★ ★ ★
    staged = Path(str(live_db) + ".restoring")
    try:
        shutil.copy2(db, staged)
        staged.replace(live_db)
    except OSError:
        shutil.copy2(db, live_db)
        try:
            staged.unlink()
        except OSError:
            pass

    restored_cfg = 0
    if not keep_config and (tmpdir / "config").exists():
        for p in (tmpdir / "config").rglob("*"):
            if p.is_file():
                rel = p.relative_to(tmpdir / "config")
                dst = data_dir / "config" / rel
                dst.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(p, dst)
                restored_cfg += 1

    restored_files = 0
    if (tmpdir / "data").exists():
        for p in (tmpdir / "data").rglob("*"):
            if not p.is_file():
                continue
            # ★ ★ ★ 旧备份里可能有 WAL/SHM（★ ★ ★ 恢复前已删，★ ★ ★ 别再拷回来）★★ ★ ★
            if p.name in ("hub.db-wal", "hub.db-shm"):
                continue
            rel = p.relative_to(tmpdir / "data")
            dst = data_dir / rel
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(p, dst)
            restored_files += 1

    # ★ ★ ★ 兜底：★ ★ ★ 最后再清一次 WAL/SHM（★ ★ ★ 旧 WAL 会让 db 变成 malformed）★★★ ★ ★
    for suffix in ("-wal", "-shm"):
        p = data_dir / ("hub.db" + suffix)
        if p.exists():
            try:
                p.unlink()
            except OSError:
                pass

    manifest = {}
    mpath = tmpdir / "manifest.json"
    if mpath.exists():
        manifest = json.loads(mpath.read_text(encoding="utf-8"))
    shutil.rmtree(tmpdir, ignore_errors=True)
    return {
        "db": str(live_db),
        "db_bytes": live_db.stat().st_size if live_db.exists() else 0,
        "restored_files": restored_files, "restored_config": restored_cfg,
        # ★ ★ ★ 旧库副本（★ ★ ★ 恢复错了可以退回去）★★ ★ ★
        "previous_db": backup_db,
        # ★ ★ ★ ★ 恢复会换掉数据库文件，★ ★ ★ ★
        # ★ ★ ★ ★ ★ **已经打开着这个库的进程（★ ★ ★ 各个模块的 server）会拿着旧句柄**，★★★ ★ ★
        # ★ ★ ★ ★ ★ ⇒ ★ ★ ★ ★ ★ 必须重启工作台才完全生效。★★★ ★ ★
        "restart_required": True,
        "manifest": {k: manifest.get(k) for k in
                     ("created", "table_count", "total_rows", "file_count")},
        "elapsed": round(time.time() - started, 1),
    }


def main() -> int:
    ap = argparse.ArgumentParser(description="AI-Hub 全量数据备份/恢复")
    ap.add_argument("action", choices=["backup", "restore", "inspect"])
    ap.add_argument("--zip", default="")
    ap.add_argument("--data-dir", default=str(DEV_DATA))
    ap.add_argument("--out", default="")
    args = ap.parse_args()
    data_dir = Path(args.data_dir).expanduser()

    if args.action == "inspect":
        zpath = Path(args.zip)
        with zipfile.ZipFile(zpath) as z:
            names = z.namelist()
            print(f"  ★ {zpath} · {len(names)} 项")
            if "manifest.json" in names:
                m = json.loads(z.read("manifest.json").decode("utf-8"))
                print(f"  ★ 创建: {m.get('created')}")
                print(f"  ★ {m.get('table_count')} 张表 · {m.get('total_rows')} 行")
                for g in m.get("groups", []):
                    print(f"      {g['label']:<28} {g['tables']:>3} 表 · {g['rows']:>6} 行")
        return 0

    if args.action == "backup":
        out = Path(args.out) if args.out else (ROOT / "dist" / "AI-Hub-data-backup.zip")
        print(f"★ 备份 → {out}")
        info = do_backup(out, data_dir)
        print(f"\n  ✅ {out} · {human(info['zip_bytes'])} · 用时 {info['elapsed']}s")
        print(f"     {info['table_count']} 张表 · {info['total_rows']} 行 · {info['file_count']} 个附件")
        for g in info["groups"]:
            print(f"     {g['label']:<28} {g['tables']:>3} 表 · {g['rows']:>6} 行")
        return 0

    if args.action == "restore":
        if not args.zip:
            print("★ 需要 --zip")
            return 1
        r = do_restore(Path(args.zip), data_dir)
        print(f"  ✅ 恢复完成：{r['db']} · {human(r['db_bytes'])}")
        print(f"     附件 {r['restored_files']} 个 · 用时 {r['elapsed']}s")
        return 0
    return 1


if __name__ == "__main__":
    sys.exit(main())
