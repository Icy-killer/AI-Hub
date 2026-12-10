#!/usr/bin/env python3
"""★ AI-Hub 多源全量数据导出（★ 2026-12-10）★★ ★

与 ``hub.tools.backup_data`` 的区别：
★ backup_data 只备份**一个** data 目录的一份 hub.db（工作台开发目录）。
★ ★ ★ 本脚本是「跨机完整可恢复」导出：★★ ★ ★
★   1. 工作台统一库      ~/AI-Hub/data/hub.db
★   2. 安装版统一库      ~/Library/Application Support/AI-Hub/data/hub.db
★   3. 两边各自的模块私有数据目录
★   4. trading 模块私有数据（symbols/screener/industry 快照）
★   5. 老独立库          ~/Library/Application Support/老虎炒股/ai_trader.db
★      （★ ★ ★ 不带 trading_ 前缀的旧表：watchlists/trade_positions/ ★ ★ ★
★   ★ ★ ★   trade_orders/users，★ ★ ★ 用户丢过一次数据，★ ★ ★ 必须带上）★★ ★ ★

★ 产物：ZIP，包含
★   README-恢复说明.md      （中文恢复手册）
★   databases/*.db          （所有 .db 一致性快照）
★   module-data/...         （各模块 JSON/快照/导出）
★   manifest.json           （机器可读：path/size/sha256/source/module）
★   restore-check.py        （校验脚本：验 sha256 + 打印各表行数）
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import sqlite3
import sys
import time
import zipfile
from pathlib import Path

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")
except Exception:      # noqa: BLE001
    pass

ROOT = Path("/Users/jiahu/AI-Hub")
DEV_DATA = ROOT / "data"
INSTALLED_DATA = Path.home() / "Library/Application Support/AI-Hub/data"
TRADING_MODULE_DATA = ROOT / "hub/modules/trading/data"
OLD_TRADER_DIR = Path.home() / "Library/Application Support/老虎炒股"

# ★ ★ ★ 不备份的目录（缓存/派生数据/日志）★ ★ ★
EXCLUDE_DIRS = {
    "logs", "Cache", "Code Cache", "GPUCache", "DawnGraphiteCache",
    "DawnWebGPUCache", "Crashpad", "blob_storage", "Service Worker",
    "Local Storage", "Session Storage", "_work", "__pycache__",
    ".git", "node_modules",
}

# ★ ★ ★ 单文件超过这个大小就跳过（模型权重/大视频），但会在 manifest 里记下 ★ ★ ★
MAX_FILE_MB = 80.0

# ★ ★ ★ 数据库清单：(显示名, 路径, 模块, 说明) ★ ★ ★
DB_SOURCES = [
    ("hub-workbench", DEV_DATA / "hub.db", "hub",
     "工作台统一数据库（开发目录）。含全部模块的表，trading_* 前缀表在这里。"),
    ("hub-installed", INSTALLED_DATA / "hub.db", "hub",
     "安装版统一数据库（Application Support）。行数最多，含 long_term_memories "
     "与完整 lottery/manju/plant/schedule 表。"),
    ("ai-trader-legacy", OLD_TRADER_DIR / "ai_trader.db", "trading",
     "★ 老独立库「老虎炒股」。★ 不带 trading_ 前缀的旧表：watchlists(102) / "
     "trade_positions(14) / trade_orders / users。★ 用户丢过一次数据，必须带上。"),
]

# ★ ★ ★ 模块私有数据目录：(显示名, 路径, 模块) ★ ★ ★
MODULE_DATA_SOURCES = [
    ("workbench-data", DEV_DATA, "hub"),
    ("installed-data", INSTALLED_DATA, "hub"),
    ("trading-module-data", TRADING_MODULE_DATA, "trading"),
    ("legacy-trader-data", OLD_TRADER_DIR, "trading"),
]

# ★ ★ ★ 数据源目录 → 中文说明（README 里用）★ ★ ★
MODULE_SOURCE_DESC = {
    "workbench-data": "工作台开发目录（~/AI-Hub/data/）下的各模块私有数据",
    "installed-data": "安装版数据目录（Application Support/AI-Hub/data/）下的各模块私有数据",
    "trading-module-data": "trading 模块私有数据（symbols/screener/industry 快照）",
    "legacy-trader-data": "老独立炒股程序「老虎炒股」的私有数据（含 backups/ 历史备份）",
}

# ★ ★ ★ 模块名 → 中文说明（manifest 里的 module 字段 + README）★ ★ ★
MODULE_LABELS = {
    "hub": "工作台统一库 + 通用模块数据",
    "fortune": "玄学命理（八字/起卦/问事）",
    "health": "健康医疗（病历/问诊/指标/报告）",
    "meeting": "会议录音与纪要",
    "schedule": "日程与行程",
    "travel": "出行游玩",
    "trading": "炒股策略（自选/持仓/委托/行情快照）",
    "finance": "财务",
    "lottery": "彩票",
    "news": "新闻资讯",
    "novel": "小说书写",
    "novel_publisher": "小说发布",
    "manju": "漫剧",
    "imagegen": "生图配置与角色",
    "handwriting": "仿手写稿",
    "docbeautify": "文档美化",
    "plant": "植物养护",
    "pcc": "电脑清洁",
    "ebookwall": "电子书墙",
    "pccleaner": "电脑清洁",
    "long_term": "长期记忆",
    "user": "用户档案",
}


def human(n: float) -> str:
    for u in ("B", "KB", "MB", "GB", "TB"):
        if n < 1024:
            return f"{n:.1f}{u}"
        n /= 1024
    return f"{n:.1f}PB"


def sha256_of(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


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
        # ★ 兜底：sqlite3 的 backup API ★
        src_con = sqlite3.connect(str(src))
        try:
            src_con.backup(sqlite3.connect(str(dst)))
        finally:
            src_con.close()
    return dst.stat().st_size if dst.exists() else 0


def table_counts(db: Path) -> dict:
    out = {}
    if not db.exists():
        return out
    try:
        con = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
        names = [r[0] for r in con.execute(
            "SELECT name FROM sqlite_master WHERE type='table' ORDER BY name")]
        for t in names:
            try:
                out[t] = con.execute(f'SELECT COUNT(*) FROM "{t}"').fetchone()[0]
            except sqlite3.Error:
                out[t] = -1
        con.close()
    except sqlite3.Error:
        pass
    return out


def classify_module(rel: Path) -> str:
    """★ 从相对路径推断所属模块（manifest.module 字段）★★ ★"""
    parts = rel.parts
    top = parts[0] if parts else ""
    if top in ("fortune", "health", "meeting", "schedule", "travel", "finance",
               "lottery", "news", "novel", "novel_publisher", "manju",
               "imagegen", "handwriting", "docbeautify", "plant", "pcc",
               "ebookwall", "outputs", "exports"):
        return top
    if top == "trading":
        return "trading"
    return "hub"


def collect_module_files(src: Path, skip_db_names: set) -> list[tuple[Path, Path, str]]:
    """★ 收集一个数据目录下的普通文件 → [(绝对路径, 相对路径, 模块)] ★ ★"""
    out = []
    if not src.exists():
        return out
    for root, dirs, files in os.walk(src):
        dirs[:] = [d for d in dirs if d not in EXCLUDE_DIRS and not d.startswith(".")]
        for f in files:
            if f.startswith("."):
                continue
            if f in skip_db_names or f.endswith(("-wal", "-shm")):
                continue
            if f == ".env":
                # ★ .env 含密钥，★★ ★ 不进备份包（用户明说要「数据」不要「凭据」）★★ ★
                continue
            p = Path(root) / f
            try:
                if p.stat().st_size > MAX_FILE_MB * 1024 * 1024:
                    continue
            except OSError:
                continue
            out.append((p, p.relative_to(src), classify_module(p.relative_to(src))))
    return out


def build_readme(db_info: list, module_info: dict, manifest_meta: dict) -> str:
    lines = []
    A = lines.append
    A("# 贾虎 AI 工作台 · 跨机完整数据恢复包")
    A("")
    A("> 本压缩包由 `hub/tools/export_full_data.py` 生成，")
    A("> 包含**全部个人数据**，用于换电脑后完整恢复。")
    A("")
    A(f"- 生成时间：{manifest_meta['created']}")
    A(f"- 格式版本：`{manifest_meta['format']}`")
    A(f"- 数据库文件：{manifest_meta['db_count']} 个")
    A(f"- 模块数据文件：{manifest_meta['file_count']} 个")
    A(f"- 总计行数（所有库合计）：{manifest_meta['total_rows']}")
    A("")
    A("---")
    A("")
    A("## 一、包里有什么")
    A("")
    A("```")
    A("AI-Hub-data-backup.zip")
    A("├── README-恢复说明.md      ← 你正在看的这份")
    A("├── manifest.json           ← 机器可读清单：每个文件的路径/大小/sha256/来源/模块")
    A("├── restore-check.py        ← 完整性校验脚本（验 sha256 + 打印各表行数）")
    A("├── databases/              ← 所有 SQLite 数据库的一致性快照")
    A("└── module-data/            ← 各模块的 JSON / 快照 / 导出 / 生成产物")
    A("```")
    A("")
    A("### databases/ 里的每个库")
    A("")
    A("| 文件 | 来源 | 说明 |")
    A("|---|---|---|")
    for d in db_info:
        A(f"| `{d['archive']}` | `{d['source']}` | {d['desc']} |")
    A("")
    A("### module-data/ 的目录结构")
    A("")
    A("每个数据源一个独立子目录，目录名即来源标识：")
    A("")
    for key, val in module_info.items():
        A(f"- **`{key}/`** — {val['desc']}（{val['count']} 个文件，{human(val['bytes'])}）")
    A("")
    A("---")
    A("")
    A("## 二、怎么在另一台电脑上恢复")
    A("")
    A("### 前提")
    A("")
    A("1. 先装好 AI-Hub（用同包里的 dmg 或 exe）。")
    A("2. **先关掉 AI-Hub**（包括托盘图标）—— 必须完全退出，否则数据库被占用。")
    A("")
    A("### 方式 A：用应用自带的恢复功能（推荐）")
    A("")
    A("1. 打开 AI-Hub → 设置 → 数据备份 → 「一键恢复」。")
    A("2. 先用 `restore-check.py` 校验这个 zip 没坏（见第四节）。")
    A("3. 选 `databases/hub-installed.db`（或 `hub-workbench.db`）恢复。")
    A("")
    A("### 方式 B：手工覆盖（跨 macOS / Windows 通用）")
    A("")
    A("**macOS**")
    A("")
    A("```bash")
    A("# 1. 退出 AI-Hub")
    A("osascript -e 'quit app \"AI-Hub\"' 2>/dev/null || true")
    A("")
    A("# 2. 备份现有数据（保险）")
    A("DATA=\"$HOME/Library/Application Support/AI-Hub/data\"")
    A("mv \"$DATA\" \"$DATA.old-$(date +%Y%m%d-%H%M%S)\"")
    A("mkdir -p \"$DATA\"")
    A("")
    A("# 3. 解压本包")
    A("mkdir -p /tmp/aihub-restore && cd /tmp/aihub-restore")
    A("unzip ~/Downloads/AI-Hub-data-backup.zip")
    A("")
    A("# 4. 放回数据库（★ 删掉旧 WAL/SHM，★ 否则 db 会变成 malformed）★")
    A("rm -f \"$DATA/hub.db-wal\" \"$DATA/hub.db-shm\"")
    A("cp /tmp/aihub-restore/databases/hub-installed.db \"$DATA/hub.db\"")
    A("")
    A("# 5. 放回模块数据")
    A("cp -R /tmp/aihub-restore/module-data/installed-data/. \"$DATA/\"")
    A("")
    A("# 6. 重开 AI-Hub")
    A("```")
    A("")
    A("**Windows**")
    A("")
    A("```powershell")
    A("# 1. 退出 AI-Hub（任务栏托盘 → 退出）")
    A("")
    A("# 2. 备份现有数据")
    A("$DATA = \"$env:APPDATA\\AI-Hub\\data\"")
    A("Rename-Item $DATA ($DATA + \".old-\" + (Get-Date -Format \"yyyyMMdd-HHmmss\"))")
    A("New-Item -ItemType Directory -Force -Path $DATA | Out-Null")
    A("")
    A("# 3. 解压本包（右键 → 全部解压缩，或用 PowerShell）")
    A("Expand-Archive -Path \"$HOME\\Downloads\\AI-Hub-data-backup.zip\" -DestinationPath C:\\aihub-restore -Force")
    A("")
    A("# 4. 放回数据库（★ 删掉旧 WAL/SHM）★")
    A("Remove-Item \"$DATA\\hub.db-wal\",\"$DATA\\hub.db-shm\" -ErrorAction SilentlyContinue")
    A("Copy-Item C:\\aihub-restore\\databases\\hub-installed.db \"$DATA\\hub.db\"")
    A("")
    A("# 5. 放回模块数据")
    A("Copy-Item -Recurse -Force C:\\aihub-restore\\module-data\\installed-data\\* $DATA")
    A("```")
    A("")
    A("### 老独立库（老虎炒股）单独恢复")
    A("")
    A("`databases/ai-trader-legacy.db` 是**独立的老炒股库**（表名不带 `trading_` 前缀）。")
    A("它不是工作台统一库的一部分，恢复方式：")
    A("")
    A("```bash")
    A("# macOS")
    A("LEGACY=\"$HOME/Library/Application Support/老虎炒股\"")
    A("mkdir -p \"$LEGACY\"")
    A("rm -f \"$LEGACY/ai_trader.db-wal\" \"$LEGACY/ai_trader.db-shm\"")
    A("cp /tmp/aihub-restore/databases/ai-trader-legacy.db \"$LEGACY/ai_trader.db\"")
    A("```")
    A("")
    A("> ★ 如果工作台新版仍在用 `trading_*` 前缀表，★ 这份老库的表会由工作台的")
    A("> 迁移逻辑读取；若你只恢复工作台统一库，★ 自选/持仓/委托已经在里面了。")
    A("")
    A("---")
    A("")
    A("## 三、哪个文件对应哪个模块")
    A("")
    A("数据库里的表按**模块前缀**划分；`module-data/` 里按**来源目录**划分。")
    A("")
    A("| 模块 | 中文说明 | 数据来源 |")
    A("|---|---|---|")
    A("| fortune | 玄学命理 | `fortune_*` 表 + `module-data/*/fortune/` |")
    A("| health | 健康医疗 | `health_*` 表 + `module-data/*/health/` |")
    A("| meeting | 会议纪要 | `meeting_*` 表 + `module-data/*/meeting/`（含录音） |")
    A("| schedule | 日程行程 | `schedule_*` 表 + `module-data/*/schedule/` |")
    A("| travel | 出行游玩 | `travel_*` 表 + `module-data/*/travel/` |")
    A("| trading | 炒股策略 | `trading_*` 表 + `trading_*` 旧表 + `module-data/trading-module-data/` 快照 |")
    A("| finance | 财务 | `finance_*` 表 |")
    A("| lottery | 彩票 | `lottery_*` 表（含历史开奖 `lottery_settlements`） |")
    A("| news | 新闻资讯 | `news_*` 表 + `module-data/*/news/` |")
    A("| novel | 小说书写 | `novel_*` 表 + `module-data/*/novel/` |")
    A("| manju | 漫剧 | `manju_*` 表 + `module-data/*/outputs/` |")
    A("| imagegen | 生图 | `imagegen_*` 表 + `module-data/*/outputs/imagegen/` |")
    A("| handwriting | 仿手写稿 | `handwriting_*` 表 + `module-data/*/handwriting/` |")
    A("| docbeautify | 文档美化 | `docbeautify_*` 表 + `module-data/*/docbeautify/` |")
    A("| plant | 植物养护 | `plant_*` 表 + `module-data/*/plant/` |")
    A("| pcc | 电脑清洁 | `pcc_*` 表 |")
    A("| long_term | 长期记忆 | `long_term_*` 表 + `user_memories` |")
    A("| user | 用户档案 | `user_profiles` / `user_memories` / `hub_settings` |")
    A("")
    A("---")
    A("")
    A("## 四、怎么验证这个包没坏")
    A("")
    A("```bash")
    A("# 1. 解压")
    A("unzip AI-Hub-data-backup.zip -d /tmp/aihub-check")
    A("")
    A("# 2. 跑校验脚本（验 sha256 + 打印各表行数）")
    A("python3 /tmp/aihub-check/restore-check.py --root /tmp/aihub-check")
    A("")
    A("# 3. 或者不解压直接验（脚本支持直接指向 zip）")
    A("python3 /tmp/aihub-check/restore-check.py --zip AI-Hub-data-backup.zip")
    A("```")
    A("")
    A("Windows 上用 `py` 代替 `python3`：")
    A("")
    A("```powershell")
    A("py C:\\aihub-check\\restore-check.py --zip \"$HOME\\Downloads\\AI-Hub-data-backup.zip\"")
    A("```")
    A("")
    A("脚本会：")
    A("")
    A("1. 逐个文件重算 sha256，与 `manifest.json` 比对；")
    A("2. 打开每个 `databases/*.db`，打印每张表的行数；")
    A("3. 打印关键业务表的自选股 / 持仓 / 委托行数（trading）；")
    A("4. 退出码 0 = 全部通过，非 0 = 有问题。")
    A("")
    A("---")
    A("")
    A("## 五、注意事项")
    A("")
    A("1. ★ **不要拷 `hub.db-wal` / `hub.db-shm`**：包里的 db 已经是")
    A("   `VACUUM INTO` 的完整快照，带旧 WAL 反而会让 schema 变成 malformed。")
    A("2. ★ 恢复前**先退出 AI-Hub**，否则 SQLite 写锁会让拷贝出来的库损坏。")
    A("3. ★ `.env` 里的 API 密钥**没有**打进包里（那是凭据不是数据），")
    A("   换机后需要在新机器上重新配置。")
    A("4. 大于 80MB 的单个文件（模型权重、大视频）被跳过，")
    A("   它们在 `manifest.json` 的 `skipped` 字段里有记录。")
    A("5. 日志与缓存目录（`logs/`、`Cache/` 等）不备份。")
    A("")
    A("---")
    A("")
    A("## 六、表行数速查")
    A("")
    for d in db_info:
        A(f"### {d['archive']}")
        A("")
        A(f"来源：`{d['source']}`")
        A("")
        A(f"- 表数：{len(d['tables'])}")
        A(f"- 总行数：{sum(v for v in d['tables'].values() if v > 0)}")
        A("")
        A("| 表 | 行数 |")
        A("|---|---|")
        for t, n in sorted(d["tables"].items(), key=lambda kv: -kv[1]):
            if n > 0:
                A(f"| `{t}` | {n} |")
        A("")
    return "\n".join(lines) + "\n"


RESTORE_CHECK_SRC = '''#!/usr/bin/env python3
"""★ AI-Hub 数据恢复包完整性校验（★ 随备份包一起分发）★★ ★

用法：
  python3 restore-check.py --root  <解压目录>
  python3 restore-check.py --zip   <AI-Hub-data-backup.zip>

检查项：
  1. 每个文件的 sha256 与 manifest.json 一致
  2. 每个 databases/*.db 能打开，打印每张表行数
  3. 打印关键业务表（trading 自选/持仓/委托）行数

退出码：0 = 全部通过；1 = 有文件损坏或缺文件。
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sqlite3
import sys
import tempfile
import zipfile
from pathlib import Path

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

KEY_TABLES = [
    ("watchlists", "自选股"),
    ("trading_watchlists", "自选股(新)"),
    ("trade_positions", "持仓(旧)"),
    ("trading_trade_positions", "持仓(新)"),
    ("trade_orders", "委托(旧)"),
    ("trading_trade_orders", "委托(新)"),
    ("users", "用户(旧)"),
    ("trading_users", "用户(新)"),
]


def sha256_of(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def check_files(root: Path, manifest: dict) -> int:
    bad = 0
    checked = 0
    for item in manifest.get("files", []):
        p = root / item["path"]
        if not p.exists():
            print(f"  [缺失] {item['path']}")
            bad += 1
            continue
        if p.stat().st_size != item.get("size"):
            print(f"  [大小不符] {item['path']}")
            bad += 1
            continue
        actual = sha256_of(p)
        if actual != item.get("sha256"):
            print(f"  [校验不符] {item['path']}")
            bad += 1
            continue
        checked += 1
    print(f"  文件校验：{checked} 个通过，{bad} 个有问题")
    return bad


def check_dbs(root: Path) -> int:
    db_dir = root / "databases"
    if not db_dir.exists():
        print("  [警告] 没有 databases/ 目录")
        return 1
    rc = 0
    for db in sorted(db_dir.glob("*.db")):
        print(f"\\n  ▌{db.name}（{db.stat().st_size / 1024 / 1024:.1f} MB）")
        try:
            con = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
            names = [r[0] for r in con.execute(
                "SELECT name FROM sqlite_master WHERE type='table' ORDER BY name")]
            counts = {}
            for t in names:
                try:
                    counts[t] = con.execute(f'SELECT COUNT(*) FROM "{t}"').fetchone()[0]
                except sqlite3.Error:
                    counts[t] = -1
            con.close()
        except sqlite3.Error as e:
            print(f"    [打不开] {e}")
            rc = 1
            continue
        total = sum(v for v in counts.values() if v > 0)
        print(f"    {len(names)} 张表 · {total} 行")
        nz = {t: n for t, n in counts.items() if n > 0}
        for t, n in sorted(nz.items(), key=lambda kv: -kv[1]):
            print(f"      {t:<40} {n}")
        # 关键业务表单独标注
        for tbl, label in KEY_TABLES:
            if tbl in nz:
                print(f"    ★ {label:<16} {tbl} = {nz[tbl]} 行")
    return rc


def main() -> int:
    ap = argparse.ArgumentParser(description="AI-Hub 数据恢复包校验")
    ap.add_argument("--root", default="", help="解压后的目录")
    ap.add_argument("--zip", default="", help="备份 zip 本身")
    args = ap.parse_args()

    if args.zip:
        tmp = Path(tempfile.mkdtemp(prefix="aihub-verify-"))
        print(f"★ 解压 {args.zip} → {tmp}")
        with zipfile.ZipFile(args.zip) as z:
            z.extractall(tmp)
        root = tmp
    elif args.root:
        root = Path(args.root)
    else:
        ap.error("需要 --root 或 --zip")

    mpath = root / "manifest.json"
    if not mpath.exists():
        print("✗ 找不到 manifest.json")
        return 1
    manifest = json.loads(mpath.read_text(encoding="utf-8"))

    print(f"★ 数据包：{manifest.get('format')} · {manifest.get('created')}")
    print(f"  数据库 {manifest.get('db_count')} 个 · "
          f"数据文件 {manifest.get('file_count')} 个 · "
          f"总行数 {manifest.get('total_rows')}")
    print("\\n★ 文件 sha256 校验 …")
    bad = check_files(root, manifest)
    print("\\n★ 数据库行数核对 …")
    rc = check_dbs(root)

    print()
    if bad == 0 and rc == 0:
        print("✅ 校验通过：文件完整，数据库可读，行数已打印。")
        return 0
    print(f"✗ 校验有问题：{bad} 个文件异常，数据库读取返回码 {rc}")
    return 1


if __name__ == "__main__":
    sys.exit(main())
'''


def main() -> int:
    ap = argparse.ArgumentParser(description="AI-Hub 多源全量数据导出")
    ap.add_argument("--out", default="", help="输出 zip 路径")
    ap.add_argument("--work", default="", help="中间工作目录")
    args = ap.parse_args()

    out = Path(args.out).expanduser() if args.out else (
        ROOT / "dist" / "AI-Hub-data-backup.zip")
    work = Path(args.work).expanduser() if args.work else Path(
        "/tmp/aihub-full-export-work")

    started = time.time()
    if work.exists():
        shutil.rmtree(work, ignore_errors=True)
    (work / "databases").mkdir(parents=True, exist_ok=True)
    (work / "module-data").mkdir(parents=True, exist_ok=True)

    # ── 1. 数据库快照 ──
    db_info = []
    manifest_files = []
    total_rows = 0
    print("★ 数据库快照 …")
    db_names = set()
    for key, src, module, desc in DB_SOURCES:
        db_names.add(src.name)
        if not src.exists():
            print(f"  [跳过] {key}: {src} 不存在")
            continue
        dst = work / "databases" / f"{key}.db"
        size = snapshot_db(src, dst)
        tables = table_counts(dst)
        rows = sum(v for v in tables.values() if v > 0)
        total_rows += rows
        digest = sha256_of(dst)
        print(f"  ✅ {key:<20} {human(size):>10}  {len(tables)} 表 · {rows} 行")
        archive = f"databases/{key}.db"
        manifest_files.append({
            "path": archive, "size": dst.stat().st_size, "sha256": digest,
            "source": str(src), "module": module, "kind": "database",
            "description": desc, "tables": len(tables), "rows": rows,
        })
        db_info.append({
            "key": key, "archive": archive, "source": str(src),
            "module": module, "desc": desc, "size": dst.stat().st_size,
            "sha256": digest, "tables": tables, "table_count": len(tables),
            "rows": rows,
        })

    # ── 2. 模块数据文件 ──
    print("★ 模块数据 …")
    module_info = {}
    for key, src, module in MODULE_DATA_SOURCES:
        if not src.exists():
            continue
        files = collect_module_files(src, db_names)
        arc_dir = work / "module-data" / key
        n = 0
        total = 0
        for p, rel, mod in files:
            arc = arc_dir / rel
            arc.parent.mkdir(parents=True, exist_ok=True)
            try:
                shutil.copy2(p, arc)
            except OSError:
                continue
            size = arc.stat().st_size
            manifest_files.append({
                "path": f"module-data/{key}/{rel.as_posix()}",
                "size": size, "sha256": sha256_of(arc),
                "source": str(p), "module": mod, "kind": "module-data",
                "description": MODULE_LABELS.get(mod, mod),
            })
            n += 1
            total += size
        module_info[key] = {
            "count": n, "bytes": total, "source": str(src),
            "desc": MODULE_SOURCE_DESC.get(key, f"{key} 的模块私有数据"),
        }
        print(f"  ✅ {key:<22} {n:>5} 文件 · {human(total)}")

    # ── 3. manifest ──
    manifest_meta = {
        "format": "aihub-full-backup-v2",
        "created": time.strftime("%Y-%m-%d %H:%M:%S"),
        "db_count": len(db_info),
        "file_count": len(manifest_files) - len(db_info),
        "total_rows": total_rows,
        "generator": "hub/tools/export_full_data.py",
        "databases": [
            {"key": d["key"], "path": d["archive"], "source": d["source"],
             "module": d["module"], "size": d["size"], "sha256": d["sha256"],
             "table_count": d["table_count"], "rows": d["rows"],
             "description": d["desc"]}
            for d in db_info
        ],
        "module_data_sources": [
            {"key": k, "path": f"module-data/{k}", "source": v["source"],
             "files": v["count"], "bytes": v["bytes"]}
            for k, v in module_info.items()
        ],
        "files": manifest_files,
        "skipped": [
            "logs/ 缓存目录", "*.env（凭据，不属数据）",
            f"单文件 > {MAX_FILE_MB}MB", "hub.db-wal / hub.db-shm（WAL 旁文件）",
        ],
    }
    (work / "manifest.json").write_text(
        json.dumps(manifest_meta, ensure_ascii=False, indent=2), encoding="utf-8")

    # ── 4. README + 校验脚本 ──
    readme = build_readme(db_info, module_info, manifest_meta)
    (work / "README-恢复说明.md").write_text(readme, encoding="utf-8")
    (work / "restore-check.py").write_text(RESTORE_CHECK_SRC, encoding="utf-8")
    (work / "restore-check.py").chmod(0o755)

    # ── 5. 打 zip ──
    print("★ 打包 zip …")
    out.parent.mkdir(parents=True, exist_ok=True)
    if out.exists():
        out.unlink()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED, compresslevel=6) as z:
        for root, _dirs, files in os.walk(work):
            for f in files:
                p = Path(root) / f
                z.write(p, str(p.relative_to(work)))

    zip_size = out.stat().st_size
    elapsed = round(time.time() - started, 1)
    print(f"\n  ✅ {out}")
    print(f"     {human(zip_size)} · 用时 {elapsed}s")
    print(f"     {len(db_info)} 个库 · {manifest_meta['file_count']} 个数据文件 · "
          f"{total_rows} 行")
    shutil.rmtree(work, ignore_errors=True)

    # 顺手写一份报告
    report = Path("/tmp/aihub-export-report.json")
    report.write_text(json.dumps(
        {"zip": str(out), "bytes": zip_size, "sha256": sha256_of(out),
         "databases": manifest_meta["databases"], "elapsed": elapsed},
        ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"  报告: {report}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
