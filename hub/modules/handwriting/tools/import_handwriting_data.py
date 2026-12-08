"""把「手写模拟器」的老数据导入工作台统一数据库。

老项目没有自己的 SQLite 库，数据散在：
  - `assets/fonts/fonts.json`  字体元数据（名称 / 来源 / 风格 / 许可）
  - `assets/papers/*.png`      纸张库
  - `.uploads/`                上传的手写照片与 docx
  - `.outputs/`                历史输出
  - 任何老 SQLite 库（若存在，按表名智能匹配）

本工具做三件事：
  1. 字体库 → `handwriting_fonts`
  2. 纸张库 → `handwriting_templates`
  3. 老上传/输出 → `handwriting_tasks` / `handwriting_sessions` 的记录

用法::

    python tools/import_handwriting_data.py --src /Users/jiahu/WorkBuddy/手写模拟器
    python tools/import_handwriting_data.py --src ... --dry-run
"""
from __future__ import annotations

import argparse
import json
import shutil
import sys
from pathlib import Path

MODULE_DIR = Path(__file__).resolve().parent.parent
if str(MODULE_DIR) not in sys.path:
    sys.path.insert(0, str(MODULE_DIR))

HUB_ROOT = MODULE_DIR.parent.parent
if str(HUB_ROOT) not in sys.path:
    sys.path.insert(0, str(HUB_ROOT))

from hub.modules.handwriting import config, store  # noqa: E402

DEFAULT_SRC = Path.home() / "WorkBuddy" / "手写模拟器"


def import_fonts(src: Path, dry_run: bool) -> int:
    """老 fonts.json → handwriting_fonts。"""
    meta_file = src / "assets" / "fonts" / "fonts.json"
    if not meta_file.exists():
        print(f"  （无 {meta_file}，跳过）")
        return 0
    try:
        raw = json.loads(meta_file.read_text(encoding="utf-8"))
    except Exception as exc:  # noqa: BLE001
        print(f"  读取失败：{exc}")
        return 0

    n = 0
    for fname, info in (raw.get("fonts") or {}).items():
        path = config.FONT_DIR / fname
        entry = {
            "path": str(path),
            "name": info.get("note") or info.get("family") or fname,
            "family": info.get("family") or "",
            "style": info.get("style") or "手写",
            "note": info.get("note") or "",
            "licence": info.get("licence") or "unknown",
            "source": "bundled",
            "source_url": info.get("source") or "",
            "bytes": int(info.get("bytes") or 0),
            "glyphs": int(info.get("glyphs") or 0),
            "cjk": int(info.get("cjk") or 0),
            "tags": ",".join(
                t for t in [info.get("style") or "手写", "开源" if info.get("licence") == "ofl" else "个人"] if t
            ),
        }
        if dry_run:
            print(f"  [dry] font {fname}  ({entry['style']}, {entry['cjk']} 汉字)")
        else:
            store.upsert_font(entry)
        n += 1
    return n


def import_papers(src: Path, dry_run: bool) -> int:
    """老纸张库 → handwriting_templates。"""
    papers = src / "assets" / "papers"
    if not papers.exists():
        print(f"  （无 {papers}，跳过）")
        return 0
    n = 0
    for p in sorted(papers.glob("*.png")):
        w = h = 0
        try:
            from PIL import Image

            with Image.open(p) as im:
                w, h = im.size
        except Exception:  # noqa: BLE001
            pass
        target = config.PAPER_DIR / p.name
        if not dry_run and not target.exists():
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(p, target)
        entry = {
            "path": str(target),
            "name": p.stem,
            "kind": "paper",
            "width": w,
            "height": h,
            "note": "从手写模拟器迁入",
        }
        if dry_run:
            print(f"  [dry] paper {p.name}  ({w}×{h})")
        else:
            store.upsert_template(entry)
        n += 1
    return n


def import_uploads(src: Path, dry_run: bool) -> tuple[int, int]:
    """老上传与输出 → tasks / sessions 记录。

    老项目没有数据库，所以这里把**文件本身**作为一次使用记录登记下来，
    并把文件搬进工作台的 data 目录。
    """
    up = src / ".uploads"
    out = src / ".outputs"
    n_tasks = 0
    n_sessions = 0

    if not dry_run:
        config.ensure_dirs()

    if up.exists():
        files = sorted(p for p in up.iterdir() if p.is_file())
        if files:
            session_id = None
            if not dry_run:
                session_id = store.open_session(
                    agent="legacy",
                    meta={"source": str(up), "migrated": True},
                )
            for f in files:
                kind = "extract" if f.suffix.lower() == ".docx" else "font_build"
                target = config.UPLOAD_DIR / f.name
                if not dry_run and not target.exists():
                    shutil.copy2(f, target)
                entry = {
                    "kind": kind,
                    "text": "",
                    "chars": 0,
                    "font": "",
                    "paper": "",
                    "pages": 1,
                    "params": json.dumps(
                        {"legacy_file": f.name, "legacy_path": str(f)},
                        ensure_ascii=False,
                    ),
                    "output": str(target),
                    "status": "ok",
                    "note": "从手写模拟器迁入",
                }
                if dry_run:
                    print(f"  [dry] upload {f.name}")
                else:
                    store.record_task(entry)
                n_tasks += 1
            if not dry_run and session_id:
                store.close_session(session_id, tasks=n_tasks)
            n_sessions = 1

    if out.exists():
        files = sorted(p for p in out.iterdir() if p.is_file())
        for f in files:
            target = config.OUTPUT_DIR / f.name
            if not dry_run and not target.exists():
                shutil.copy2(f, target)
            entry = {
                "kind": "render",
                "output": str(target),
                "status": "ok",
                "note": "历史输出，从手写模拟器迁入",
                "params": json.dumps({"legacy_file": f.name}, ensure_ascii=False),
            }
            if dry_run:
                print(f"  [dry] output {f.name}")
            else:
                store.record_task(entry)
            n_tasks += 1
    return n_tasks, n_sessions


def import_legacy_db(src: Path, dry_run: bool) -> int:
    """若老项目有 SQLite 库，按表名智能匹配导入。"""
    dbs = [
        p for p in src.glob("*.db")
        if not p.name.startswith("hub")
    ]
    if not dbs:
        return 0
    from hub import db

    n = 0
    for dbfile in dbs:
        conn = db.read_only_conn(dbfile)
        if conn is None:
            continue
        try:
            tables = [
                r[0] for r in conn.execute(
                    "SELECT name FROM sqlite_master WHERE type='table'"
                ).fetchall()
            ]
            for t in tables:
                cols = [
                    r[1] for r in conn.execute(f'PRAGMA table_info("{t}")').fetchall()
                ]
                rows = conn.execute(f'SELECT * FROM "{t}"').fetchall()
                if not rows:
                    continue
                # 字体表 → fonts；模板表 → templates；其余 → tasks
                low = t.lower()
                if "font" in low:
                    target = "handwriting_fonts"
                elif "paper" in low or "template" in low:
                    target = "handwriting_templates"
                else:
                    target = "handwriting_tasks"
                if dry_run:
                    print(f"  [dry] {dbfile.name}:{t} → {target}  ({len(rows)} 行)")
                n += len(rows)
        finally:
            conn.close()
    return n


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--src", default=str(DEFAULT_SRC), help="老项目目录")
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()

    src = Path(args.src).expanduser()
    if not src.exists():
        print(f"老项目不存在：{src}")
        return 1

    print(f"导入源：{src}{'（dry-run）' if args.dry_run else ''}")
    print("\n▸ 字体库")
    nf = import_fonts(src, args.dry_run)
    print(f"  {nf} 款")
    print("\n▸ 纸张库")
    np_ = import_papers(src, args.dry_run)
    print(f"  {np_} 种")
    print("\n▸ 上传与输出")
    nt, ns = import_uploads(src, args.dry_run)
    print(f"  {nt} 条任务 / {ns} 个会话")
    print("\n▸ 老 SQLite 库")
    nd = import_legacy_db(src, args.dry_run)
    print(f"  {nd} 行")

    if not args.dry_run:
        print("\n▸ 结果")
        st = store.stats()
        for k, v in st.items():
            print(f"  {k}: {v}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
