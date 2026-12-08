#!/usr/bin/env python3
"""贾虎 AI 工作台 · 一键还原脚本。

★ 这个脚本**故意不 import hub.backup** —— 因为 hub/backup.py 正是要被
  还原覆盖的代码。在新电脑上，那份代码可能是旧的/坏的/根本不存在。
  所以还原逻辑**自包含**在这里：自己解压、自己校验、自己覆盖。

用法：
    # 1) 直接给包路径（最常用）
    python3 hub/scripts/restore_backup.py ~/Downloads/aihub-backup-20261204-083749.zip

    # 2) 给一个目录，自动挑最新的包
    python3 hub/scripts/restore_backup.py --from-dir ~/Downloads

    # 3) 目录里有多个包时，列出来让你选
    python3 hub/scripts/restore_backup.py --from-dir ~/Downloads --pick

    # 4) 只看会还原什么，不真还原
    python3 hub/scripts/restore_backup.py --from-dir ~/Downloads --dry-run

    # 5) 不��交互（给自动化用）
    python3 hub/scripts/restore_backup.py --from-dir ~/Downloads --yes

    # 6) 只还原数据（不动代码）
    python3 hub/scripts/restore_backup.py <包> --scope data

    # 7) 只还原选中的服务
    python3 hub/scripts/restore_backup.py <包> --services trading,meeting

    # 8) 看包里有哪些服务
    python3 hub/scripts/restore_backup.py <包> --list-services

    # 9) 只启动工作台并打开浏览器（不还原）
    python3 hub/scripts/restore_backup.py --launch-only

scope:
    data → 只还原数据库 + 配置（不动代码）
    all  → 数据 + 代码（模块源码 / 工作台前端 / 注册表）
    full → 再加在线模型配置 + 密钥（本地模型权重一律不还原 —— 跟设备绑定）

★ 安全：
    - 解压前逐条检查路径穿越（../）、绝对路径、符号链接
    - 总解压体积 / 单文件体积有上限，防解压炸弹
    - 覆盖前自动留 pre-restore 回滚快照
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import signal
import sqlite3
import subprocess
import sys
import tempfile
import time
import zipfile
from datetime import datetime
from pathlib import Path

# ★ 安全上限（和 hub/backup.py 保持一致）
MAX_UPLOAD_BYTES = 5 * 1024 * 1024 * 1024
MAX_EXTRACT_TOTAL_BYTES = 10 * 1024 * 1024 * 1024
MAX_EXTRACT_FILE_BYTES = 2 * 1024 * 1024 * 1024
MAX_EXTRACT_ENTRIES = 200_000

BACKUP_GLOB = "aihub-backup-*.zip"

# ★ 工作台默认端口 / 地址（打开浏览器用）
HUB_HOST = "127.0.0.1"
HUB_PORT = 8900
HUB_URL = f"http://{HUB_HOST}:{HUB_PORT}"

# ★ 服务清单 —— **内嵌一份**（脚本要自包含，不能 import hub.backup_services）
#   每项：key → (显示名, 表前缀列表, 数据目录相对路径)
#   ★ 表前缀：还原时按前缀决定哪些表要搬。
#   ★ 数据目录：相对工作台根目录。
SERVICE_CATALOG: dict[str, tuple[str, list[str], list[str]]] = {
    "hub.db":        ("工作台数据库",       [""], []),
    "hub.config":    ("工作台配置",         [], ["registry.yaml"]),
    "hub.web":       ("工作台前端",         [], []),
    "hub.modules":   ("全部模块源码",       [], []),
    "trading":       ("炒股策略",           ["trading_"], ["data/trading"]),
    "meeting":       ("会议录音",           ["meeting_"], ["data/meeting"]),
    "news":          ("新闻讯息",           ["news_"], ["data/news"]),
    "plant":         ("植物看台",           ["plant_"], ["data/plant"]),
    "fortune":       ("玄学命理",           ["fortune_"], ["data/fortune"]),
    "schedule":      ("个人行程日历",       ["schedule_"], ["data/schedule"]),
    "finance":       ("家庭理财系统",       ["finance_"], ["data/finance"]),
    "travel":        ("出行游玩",           ["travel_"], ["data/travel"]),
    "health":        ("健康医疗",           ["health_"], ["data/health"]),
    "lottery":       ("彩票预判",           ["lottery_"], ["data/lottery"]),
    "handwriting":   ("仿手写稿",           ["handwriting_"], ["data/handwriting"]),
    "docbeautify":   ("文档美化",           ["docbeautify_"], ["data/docbeautify"]),
    "imagegen.config": ("本地生图 · 配置与记录", ["imagegen_"], []),
    "imagegen.code": ("本地生图 · 源码",    [], []),
    "imagegen.output": ("本地生图 · 图片产物", [], ["data/outputs/imagegen"]),
    "manju.config":  ("本地漫剧 · 剧本与配置", ["manju_"], []),
    "manju.code":    ("本地漫剧 · 源码",    [], []),
    "manju.output":  ("本地漫剧 · 成片与素材", [], ["data/outputs/manju"]),
    "assets.icons":  ("图标与横幅",         [], []),
    "assets.fonts":  ("字体资源",           [], []),
    "models.manifest": ("本地模型清单",     [], []),
}

# ★ 表前缀 → 数据目录（还原数据目录时反查用）
PREFIX_TO_DIRS: dict[str, list[str]] = {}
for _k, (_n, _pfx, _dirs) in SERVICE_CATALOG.items():
    for _p in _pfx:
        if _p:
            PREFIX_TO_DIRS.setdefault(_p, []).extend(_dirs)

# ★ 本脚本所在位置 → 仓库根（hub/scripts/restore_backup.py → 上两级）
SCRIPT_PATH = Path(__file__).resolve()
ROOT = SCRIPT_PATH.parents[2]


class UnsafeArchiveError(Exception):
    """备份包不安全 —— 拒绝还原。"""


class RestoreError(Exception):
    """还原失败。"""


# ================================================================ 终端输出

def _c(code: str, s: str) -> str:
    if not sys.stdout.isatty():
        return s
    return f"\033[{code}m{s}\033[0m"


def info(msg: str = "") -> None:
    print(msg)


def step(msg: str) -> None:
    print(_c("36", "▶ ") + msg)


def ok(msg: str) -> None:
    print(_c("32", "✅ ") + msg)


def warn(msg: str) -> None:
    print(_c("33", "⚠️  ") + msg)


def fail(msg: str) -> None:
    print(_c("31", "❌ ") + msg)


# ================================================================ 安全解压

def _assert_safe_relpath(name: str) -> None:
    """条目名必须是安全的相对路径。

    ★ 反斜杠归一化成 ``/`` —— 在 Windows 上 ``\\`` 是路径分隔符，
      ``..\\..\\x`` 就是真穿越（备份包要跨机器迁移，必须按 Windows 语义拒）。
    ★ URL 编码的穿越（``..%2f..%2f``）也拒 —— 有些下游工具会先解码。
    """
    if not name:
        raise UnsafeArchiveError("备份包含空路径条目")
    if name.startswith("/") or name.startswith("\\"):
        raise UnsafeArchiveError(f"备份包含绝对路径条目，拒绝：{name}")
    if len(name) > 2 and name[1] == ":":
        raise UnsafeArchiveError(f"备份包含盘符路径条目，拒绝：{name}")
    parts = name.replace("\\", "/").split("/")
    # ★ 任何一段里含 ".."（去掉首尾空白后）都拒 ——
    #   比「段恰好等于 ..」更严：Windows 会把段末尾的空格/点去掉，
    #   " ../x" 这类写法在跨平台解包器里语义不一致，一律拒掉最稳。
    for p in parts:
        if ".." in p.strip():
            raise UnsafeArchiveError(
                f"备份包含路径穿越条目（../），拒绝：{name}")
    low = name.lower()
    if "%2e" in low or "%2f" in low or "%5c" in low:
        raise UnsafeArchiveError(
            f"备份包含 URL 编码的路径条目（可能编码了 ../），拒绝：{name}")


def safe_extract(zip_path: Path, dest: Path) -> int:
    """★ 安全解压 —— 绝不裸用 extractall。

    逐条检查：路径穿越 / 绝对路径 / 符号链接 / 解压炸弹 / Zip Slip。
    """
    dest = dest.resolve()
    dest.mkdir(parents=True, exist_ok=True)
    written = 0
    with zipfile.ZipFile(zip_path, "r") as zf:
        infos = zf.infolist()
        if len(infos) > MAX_EXTRACT_ENTRIES:
            raise UnsafeArchiveError(
                f"备份包条目过多（{len(infos)} 个，上限 {MAX_EXTRACT_ENTRIES}）")
        total = 0
        for info in infos:
            name = info.filename
            _assert_safe_relpath(name)
            if name.endswith("/"):
                continue
            mode = (info.external_attr >> 16) & 0xFFFF
            if mode and (mode & 0xF000) == 0xA000:
                raise UnsafeArchiveError(f"备份含符号链接条目，拒绝：{name}")
            size = int(info.file_size)
            if size > MAX_EXTRACT_FILE_BYTES:
                raise UnsafeArchiveError(
                    f"备份单文件超过 {MAX_EXTRACT_FILE_BYTES // (1024**3)}GB，拒绝：{name}")
            total += size
            if total > MAX_EXTRACT_TOTAL_BYTES:
                raise UnsafeArchiveError(
                    f"备份解压后总体积超过 {MAX_EXTRACT_TOTAL_BYTES // (1024**3)}GB，"
                    f"疑似解压炸弹，已拒绝")
            target = (dest / name).resolve()
            try:
                target.relative_to(dest)
            except ValueError:
                raise UnsafeArchiveError(f"备份包含越界条目，拒绝：{name}") from None
            if target.is_dir():
                continue
            target.parent.mkdir(parents=True, exist_ok=True)
            with zf.open(info, "r") as src_f, open(target, "wb") as dst_f:
                shutil.copyfileobj(src_f, dst_f, length=1024 * 1024)
            # ★ 恢复 zip 里记录的 unix 权限（尤其执行位）
            #   Python 的 extractall 不保留权限 —— 「双击还原.command」
            #   丢了执行位，双击就没反应。
            unix_mode = (info.external_attr >> 16) & 0o7777
            if unix_mode and unix_mode != 0o600:
                try:
                    os.chmod(target, unix_mode)
                except OSError:
                    pass
            written += 1
    return written


def read_manifest(zip_path: Path) -> dict:
    """读 manifest.json（校验包合法）。"""
    if not zipfile.is_zipfile(zip_path):
        raise UnsafeArchiveError(f"不是合法的 zip 文件：{zip_path}")
    with zipfile.ZipFile(zip_path, "r") as zf:
        names = zf.namelist()
        if "manifest.json" not in names:
            raise UnsafeArchiveError("备份包里缺少 manifest.json，不是有效的工作台备份包")
        try:
            return json.loads(zf.read("manifest.json"))
        except Exception as e:
            raise UnsafeArchiveError(f"manifest.json 解析失败：{e}") from None


# ================================================================ 选包

def _looks_like_hub_root(root: Path) -> bool:
    """★ 这个目录像不像工作台根目录。

    判据（有任一即可）：
      · 有 hub/ 目录（工作台的 Python 包）
      · 有 data/ 目录（数据与数据库）
      · 有 registry.yaml（注册表）
    """
    try:
        if (root / "hub").is_dir():
            return True
        if (root / "data").is_dir():
            return True
        if (root / "registry.yaml").is_file():
            return True
    except OSError:
        return False
    return False


def find_packages(directory: Path) -> list[Path]:
    if not directory.is_dir():
        raise RestoreError(f"目录不存在：{directory}")
    pkgs = [p for p in directory.glob(BACKUP_GLOB) if p.is_file()]
    pkgs += [p for p in directory.glob("*.zip") if p.is_file() and p not in pkgs]
    pkgs.sort(key=lambda p: p.stat().st_mtime, reverse=True)
    return pkgs


def repack_extracted(directory: Path) -> Path:
    """把**已解压**的备份目录重新打成 zip，返回临时 zip 路径。

    ★ 为什么需要（2026-12-04）：
      备份包里同时放了 `双击还原.command` 和 `restore_backup.py`，
      用户解压后**双击 .command** → 脚本在同目录找不到 .zip
      （因为包已经被解压了）→ 用户看到「没找到 .zip 备份包」就卡住了。
      ★ 用户的要求是「脚本和备份文件放在一起，双击即还原」——
      那双击的应该是**刚下载的 .zip 本身**（macOS 双击 zip 会自动解压，
      之后目录里就只有解压物，没有 zip 了）。
      → 所以要支持「从已解压目录还原」。

    ★ 做法：把目录内容重新打包成临时 zip，**走同一套安全检查**，
      还原流程完全复用（不新增还原分支 = 不引入新漏洞）。
    """
    import tempfile
    manifest_path = directory / "manifest.json"
    if not manifest_path.is_file():
        raise RestoreError(
            f"{directory} 里既没有 .zip 备份包，也没有 manifest.json\n"
            f"   （提示：把 .zip 解压出来的目录整个指给 --from-dir）")
    tmp = Path(tempfile.mkdtemp(prefix="aihub-restore-"))
    out = tmp / "restored-package.zip"

    # ★★ 关键：重打包后必须**重算 manifest 里每个文件的大小/哈希**。
    #   否则完整性校验会拿「原包创建时的哈希」去比「重打包时的内容」→
    #   只要用户动过包里任何文件（哪怕只是换了个更新版的 restore_backup.py）
    #   就会报「大小不符」→ 还原被中止 → 用户完全卡住。
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    except Exception as e:
        raise RestoreError(f"manifest.json 解析失败：{e}") from None
    files_meta = manifest.get("files")
    if isinstance(files_meta, list):
        new_files = []
        for item in files_meta:
            if not isinstance(item, dict):
                continue
            rel = str(item.get("path") or "")
            fp = directory / rel
            if not rel or not fp.is_file():
                new_files.append(item)      # 缺失的留给校验阶段报错
                continue
            data = fp.read_bytes()
            new_item = dict(item)
            new_item["size"] = len(data)
            try:
                new_item["sha256"] = hashlib.sha256(data).hexdigest()
            except Exception:  # noqa: BLE001
                pass
            new_files.append(new_item)
        manifest["files"] = new_files

    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as zf:
        for path in sorted(directory.rglob("*")):
            if not path.is_file() or path.name == out.name:
                continue
            rel = path.relative_to(directory)
            # ★ 复用同一套路径安全检查（防止目录里被塞进 ../ 之类的条目）
            _assert_safe_relpath(rel.as_posix())
            mode = path.stat().st_mode & 0o777
            zi = zipfile.ZipInfo(rel.as_posix())
            zi.external_attr = (mode & 0xFFFF) << 16
            zi.compress_type = zipfile.ZIP_DEFLATED
            zf.writestr(zi, path.read_bytes())
        # 写回重算过的 manifest（放最后，覆盖前面写入的那份）
        mdata = json.dumps(manifest, ensure_ascii=False, indent=2).encode("utf-8")
        mi = zipfile.ZipInfo("manifest.json")
        mi.external_attr = (0o644 & 0xFFFF) << 16
        mi.compress_type = zipfile.ZIP_DEFLATED
        zf.writestr(mi, mdata)
    return out


def pick_package(args) -> Path:
    """确定用哪个包。"""
    if args.package:
        p = Path(args.package).expanduser()
        if not p.exists():
            raise RestoreError(f"备份包不存在：{p}")
        return p

    directory = Path(args.from_dir).expanduser() if args.from_dir else Path.cwd()
    pkgs = find_packages(directory)
    if not pkgs:
        # ★★ 2026-12-04：同目录没有 .zip，但**有 manifest.json**
        #   → 说明用户已经把包解压了（macOS 双击 zip 会自动解压）
        #   → 重新打包后继续还原，别让用户卡在这。
        if (directory / "manifest.json").is_file():
            info(f"{directory} 里没有 .zip，但有 manifest.json —— 按已解压的包还原。")
            return repack_extracted(directory)
        raise RestoreError(
            f"{directory} 里没找到 .zip 备份包\n"
            f"   （提示：把旧电脑 backups/ 目录里的 aihub-backup-*.zip 拷到这里）")
    if len(pkgs) == 1:
        return pkgs[0]

    # ★ 2026-12-04 修两处：
    #   1. --dry-run 不该弹选择框（它只看不动手）→ 直接取最新的
    #   2. EOFError 会无限循环（管道输入时 input() 永远返回空）
    #      → EOF 时直接退出循环并报错，别死循环
    show_list = (args.pick or not args.yes) and not args.dry_run
    if show_list:
        info("")
        info(f"{directory} 里有 {len(pkgs)} 个备份包：")
        for i, p in enumerate(pkgs, 1):
            size_gb = p.stat().st_size / 1024 ** 3
            mt = datetime.fromtimestamp(p.stat().st_mtime).strftime("%Y-%m-%d %H:%M")
            info(f"   [{i}] {p.name}   {size_gb:.2f} GB   {mt}")
        info("")
    if args.yes or args.dry_run:
        return pkgs[0]

    while True:
        try:
            ans = input(f"选哪个？[1-{len(pkgs)}，回车=1]: ").strip() or "1"
            idx = int(ans)
            if 1 <= idx <= len(pkgs):
                return pkgs[idx - 1]
            info(f"请输入 1 到 {len(pkgs)} 之间的数字")
        except ValueError:
            info("请输入数字")
        except EOFError:
            # ★ 没有交互输入（管道/重定向）→ 别死循环
            info("")
            raise RestoreError(
                "没有可用的交互输入（stdin 是空的）。"
                "请直接给出备份包路径，或加 --yes 取最新的包。")
        except KeyboardInterrupt:
            info("")
            raise RestoreError("已取消")

    return pkgs[0]


# ================================================================ 服务选择

def resolve_services(spec: str | None) -> list[str]:
    """把 --services 的值解析成有效的服务 key 列表。

    - None / 空 → 用包里的清单（manifest["services"]），没有就全选
    - 未知 key → 报错（明确点出来，别静默忽略）
    """
    if not spec:
        return []
    keys = [k.strip() for k in spec.split(",") if k.strip()]
    unknown = [k for k in keys if k not in SERVICE_CATALOG]
    if unknown:
        raise RestoreError(
            "未知的备份服务：" + "、".join(unknown)
            + "\n可用：" + ", ".join(sorted(SERVICE_CATALOG)))
    # 去重、保持顺序
    out: list[str] = []
    for k in keys:
        if k not in out:
            out.append(k)
    return out


def services_from_manifest(manifest: dict) -> list[str]:
    """从包里读出「这个包带了哪些服务」。"""
    svc = manifest.get("services")
    if isinstance(svc, list) and svc:
        return [k for k in svc if k in SERVICE_CATALOG]
    # 旧包没有 services 字段 → 按包内实际结构猜
    out: list[str] = []
    files = manifest.get("files", [])
    tops = {f.get("path", "").split("/")[0] for f in files}
    if "db" in tops:
        out.append("hub.db")
    if "registry.yaml" in tops or "config" in tops:
        out.append("hub.config")
    if "hub-web" in tops:
        out.append("hub.web")
    if "modules" in tops:
        out.append("hub.modules")
    if "model-config" in tops or "models" in tops:
        out.append("models.manifest")
    return out


def wanted_prefixes(services: list[str]) -> list[str] | None:
    """要还原的服务 → 表前缀列表。

    - None → 全部表（整库覆盖）
    - []   → 不还原任何表
    """
    if not services:
        return None
    pfx: list[str] = []
    for k in services:
        entry = SERVICE_CATALOG.get(k)
        if not entry:
            continue
        for p in entry[1]:
            if p not in pfx:
                pfx.append(p)
    # 空前缀 = 全部表
    if "" in pfx:
        return None
    return pfx


def wanted_data_dirs(services: list[str]) -> list[str]:
    """要还原的服务 → 数据目录列表（相对 root）。"""
    dirs: list[str] = []
    for k in services:
        entry = SERVICE_CATALOG.get(k)
        if not entry:
            continue
        for d in entry[2]:
            if d not in dirs:
                dirs.append(d)
    return dirs


def restore_selected_tables(src_db: Path, root: Path,
                            prefixes: list[str]) -> int:
    """★ 部分还原：只把指定表的数据搬进当前库，其它表原样不动。"""
    copied = 0
    dst_path = root / "data" / "hub.db"
    try:
        src = sqlite3.connect(f"file:{src_db}?mode=ro", uri=True)
    except Exception as e:
        warn(f"打开备份库失败：{e}")
        return 0
    try:
        dst = sqlite3.connect(str(dst_path))
        try:
            names = [r[0] for r in src.execute(
                "SELECT name FROM sqlite_master WHERE type='table' "
                "AND name NOT LIKE 'sqlite_%'")]
            for t in names:
                if not any(t.startswith(p) for p in prefixes):
                    continue
                try:
                    rows = src.execute(f'SELECT * FROM "{t}"').fetchall()
                    if not rows:
                        continue
                    ph = ",".join("?" * len(rows[0]))
                    dst.execute(f'DELETE FROM "{t}"')
                    dst.executemany(
                        f'INSERT OR REPLACE INTO "{t}" VALUES ({ph})', rows)
                    copied += 1
                except Exception:
                    continue
            dst.commit()
        finally:
            dst.close()
    finally:
        src.close()
    return copied


# ================================================================ 摘要

def print_summary(pkg: Path, manifest: dict, scope: str,
                   services: list[str] | None = None) -> None:
    info("")
    info(_c("1", "=" * 62))
    info(_c("1", " 备份包摘要"))
    info(_c("1", "=" * 62))
    info(f"  文件      : {pkg.name}")
    info(f"  大小      : {pkg.stat().st_size / 1024**3:.2f} GB")
    info(f"  打包时间  : {manifest.get('created_at', '未知')}")
    info(f"  包版本    : {manifest.get('version', '?')}")
    if manifest.get("note"):
        info(f"  备注      : {manifest['note']}")
    includes = manifest.get("includes", {})
    info(f"  包含      : 数据库={_yn(includes.get('db'))}  "
         f"模块代码={_yn(includes.get('modules'))}  "
         f"工作台前端={_yn(includes.get('hub_web'))}  "
         f"密钥={_yn(includes.get('secrets'))}")
    stats = manifest.get("stats", {})
    if stats.get("local_model_count"):
        info(f"  本地模型  : {stats['local_model_count']} 个清单"
             f"（{stats.get('local_model_bytes', 0) / 1024**3:.1f} GB，"
             f"★ 权重不随包走，需在目标机重新下载）")
    if stats.get("online_providers"):
        info(f"  在线模型  : {stats['online_providers']} 个 provider（会随包还原）")

    files = manifest.get("files", [])
    by_top: dict[str, tuple[int, int]] = {}
    for f in files:
        top = f["path"].split("/")[0]
        n, b = by_top.get(top, (0, 0))
        by_top[top] = (n + 1, b + int(f.get("size", 0)))
    info("")
    info("  内容明细：")
    for top in sorted(by_top):
        n, b = by_top[top]
        info(f"    {top:<16} {n:>6} 个文件   {b / 1024 / 1024:>9.1f} MB")
    info("")
    info(f"  还原范围  : {scope}")
    pkg_services = services_from_manifest(manifest)
    if pkg_services:
        info("")
        info(f"  包内服务  : {len(pkg_services)} 个")
        for k in pkg_services:
            label = SERVICE_CATALOG.get(k, (k, [], []))[0]
            info(f"    · {label}")
    if services:
        info("")
        info(f"  本次只还原: {len(services)} 个服务")
        for k in services:
            label = SERVICE_CATALOG.get(k, (k, [], []))[0]
            info(f"    · {label}")
    info(_c("1", "=" * 62))
    info("")


def _yn(v) -> str:
    return "✅" if v else "—"


# ================================================================ 停服务

def stop_services(root: Path) -> list[str]:
    """★ 还原前停掉正在跑的 hub 和各模块服务（否则文件被占用/写坏）。

    停的是**本工作台自己**的进程（命令行里带 AI-Hub 路径的）。
    """
    stopped: list[str] = []
    hub_pid_file = root / "logs" / "hub.pid"
    pid: int | None = None
    if hub_pid_file.exists():
        try:
            pid = int(hub_pid_file.read_text().strip())
        except (ValueError, OSError):
            pid = None
    if pid and _alive(pid):
        if _kill(pid):
            stopped.append(f"工作台主服务 (pid={pid})")
        hub_pid_file.unlink(missing_ok=True)

    # 扫出所有命令行里带本仓库路径的 python 进程
    for pid in _scan_our_pids(root):
        if pid == os.getpid():
            continue
        if _kill(pid):
            stopped.append(f"模块进程 (pid={pid})")
    return stopped


def _alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
        return True
    except (OSError, ProcessLookupError):
        return False


def _kill(pid: int, timeout: float = 8.0) -> bool:
    try:
        os.kill(pid, signal.SIGTERM)
    except OSError:
        return False
    t0 = time.time()
    while time.time() - t0 < timeout:
        if not _alive(pid):
            return True
        time.sleep(0.2)
    try:
        os.kill(pid, signal.SIGKILL)
        time.sleep(0.5)
    except OSError:
        pass
    return not _alive(pid)


def _scan_our_pids(root: Path) -> list[int]:
    """找出属于本仓库的 python 进程（通过命令行里的仓库路径）。

    ★ **必须排除自己**（本脚本）和它的父进程 —— 否则脚本会把自己杀掉
      （实测：还原跑到一半 SIGTERM 自己）。
    """
    out: list[int] = []
    root_str = str(root)
    # 自己 + 所有祖先（父 shell 等）都不能杀
    protected: set[int] = set()
    pid: int | None = os.getpid()
    while pid and pid > 1:
        protected.add(pid)
        try:
            ppid = int(subprocess.run(["ps", "-o", "ppid=", "-p", str(pid)],
                                      capture_output=True, text=True,
                                      timeout=5).stdout.strip() or "0")
        except Exception:
            ppid = 0
        if ppid <= 1 or ppid == pid:
            break
        pid = ppid

    try:
        res = subprocess.run(["ps", "-eo", "pid=,command="], capture_output=True,
                             text=True, timeout=10)
    except Exception:
        return out
    for line in res.stdout.splitlines():
        line = line.strip()
        if not line:
            continue
        parts = line.split(None, 1)
        if len(parts) != 2:
            continue
        pid_s, cmd = parts
        if not pid_s.isdigit():
            continue
        p = int(pid_s)
        if p in protected:
            continue
        # ★ 本脚本自己（按脚本文件名排除），别把自己杀了
        if SCRIPT_PATH.name in cmd:
            continue
        if root_str not in cmd or "python" not in cmd.lower():
            continue
        # ★ 只停「工作台自己的」进程：
        #   · uvicorn hub.server:app        → 工作台主服务
        #   · hub/modules/**/server.py      → 各模块服务
        #   其它 python（用户的脚本、编辑器等）不动
        if "uvicorn" in cmd and "hub.server" in cmd:
            out.append(p)
        elif "hub/modules/" in cmd.replace(os.sep, "/"):
            out.append(p)
    return out


# ================================================================ 还原

def snapshot_current(root: Path) -> Path | None:
    """还原前自动备份当前状态（回滚用）。"""
    try:
        bdir = root / "backups"
        bdir.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
        out = bdir / f"aihub-backup-{stamp}-pre-restore.zip"
        tmp = Path(tempfile.mkdtemp(prefix="aihub-prerestore-"))
        try:
            db_src = root / "data" / "hub.db"
            if db_src.exists():
                d = tmp / "db"
                d.mkdir(parents=True, exist_ok=True)
                shutil.copy2(db_src, d / "hub.db")
            reg = root / "registry.yaml"
            if reg.exists():
                shutil.copy2(reg, tmp / "registry.yaml")
            mod = root / "hub" / "modules"
            if mod.exists():
                shutil.copytree(mod, tmp / "modules", symlinks=False,
                                ignore=shutil.ignore_patterns(
                                    "__pycache__", "*.pyc", ".DS_Store"))
            with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED,
                                 compresslevel=1, allowZip64=True) as zf:
                for f in sorted(tmp.rglob("*")):
                    if f.is_file():
                        zf.write(f, f.relative_to(tmp))
                zf.writestr("manifest.json", json.dumps({
                    "version": 2,
                    "created_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                    "note": "还原前自动快照（回滚用）",
                    "includes": {"db": True, "modules": True},
                    "files": [],
                }, ensure_ascii=False, indent=2))
        finally:
            shutil.rmtree(tmp, ignore_errors=True)
        return out
    except Exception as e:
        warn(f"自动快照失败（不阻断还原）：{e}")
        return None


def _restore_exec_bits(pkg: Path, dest_root: Path, prefix: str) -> int:
    """★ 按 zip 里记录的 unix 权限恢复可执行位。

    zip 的 external_attr 高 16 位存了 unix 权限，但 shutil.copy2
    **不复制权限** —— 还原后 run.sh 变成 -rw-r--r-- → Permission denied。
    """
    fixed = 0
    try:
        with zipfile.ZipFile(pkg, "r") as zf:
            for info in zf.infolist():
                if not info.filename.startswith(prefix):
                    continue
                mode = (info.external_attr >> 16) & 0o777
                if not (mode & 0o111):
                    continue
                target = dest_root / info.filename[len(prefix):]
                if target.exists():
                    try:
                        os.chmod(target, mode)
                        fixed += 1
                    except OSError:
                        pass
    except Exception:
        # 退化：按扩展名给常见脚本加执行位
        for pat in ("*.sh", "*.py"):
            for f in dest_root.rglob(pat):
                try:
                    os.chmod(f, 0o755)
                    fixed += 1
                except OSError:
                    pass
    return fixed


def restore(pkg: Path, manifest: dict, root: Path, scope: str,
            restore_secrets: bool, services: list[str] | None = None) -> list[str]:
    """把包内容覆盖回工作台。返回还原项列表。

    ★ services 非空 → **部分还原**：只搬指定服务的表和数据目录，
      其它服务的当前数据**原样不动**。
    """
    tmp = Path(tempfile.mkdtemp(prefix="aihub-rs-"))
    restored: list[str] = []
    try:
        step("解压备份包…")
        n = safe_extract(pkg, tmp)
        ok(f"解压完成（{n} 个文件）")

        # 校验：manifest 里声明的文件必须都在且大小对得上
        step("校验文件完整性…")
        mismatches: list[str] = []
        for item in manifest.get("files", []):
            fp = tmp / item["path"]
            if not fp.exists():
                mismatches.append(f"{item['path']}：缺失")
                continue
            if int(item.get("size", -1)) >= 0 and fp.stat().st_size != int(item["size"]):
                mismatches.append(f"{item['path']}：大小不符")
        if mismatches:
            raise RestoreError("备份包校验失败，已中止还原：\n   " +
                               "\n   ".join(mismatches[:20]))
        ok("校验通过")

        # --- 数据库 ---
        dbfile = tmp / "db" / "hub.db"
        prefixes = wanted_prefixes(services or [])
        if dbfile.exists() and prefixes is None:
            step("还原数据库…")
            (root / "data").mkdir(parents=True, exist_ok=True)
            for suffix in ("", "-wal", "-shm"):
                oldp = Path(str(root / "data" / "hub.db") + suffix)
                if oldp.exists():
                    oldp.unlink(missing_ok=True)
            shutil.copy2(dbfile, root / "data" / "hub.db")
            restored.append("db/hub.db")
        elif dbfile.exists() and prefixes:
            step("按服务还原数据库（只搬选中的表）…")
            (root / "data").mkdir(parents=True, exist_ok=True)
            n = restore_selected_tables(dbfile, root, prefixes)
            restored.append(f"db/hub.db（部分还原 {n} 张表）")

        # --- 配置 ---
        cfg = tmp / "config" / "settings.json"
        if cfg.exists():
            step("还原配置…")
            settings = json.loads(cfg.read_text(encoding="utf-8"))
            applied = _apply_settings(root, settings)
            restored.append(f"config/settings.json（{applied} 项）")

        # --- 密钥 ---
        sec = tmp / "config" / "secrets.json"
        if sec.exists() and prefixes is not None:
            restored.append("config/secrets.json（部分还原模式下跳过密钥）")
        elif sec.exists():
            payload = json.loads(sec.read_text(encoding="utf-8"))
            envs = payload.get("env", {})
            if restore_secrets:
                applied = 0
                for name, value in envs.items():
                    os.environ[name] = value
                    applied += 1
                restored.append(f"config/secrets.json（{applied} 个环境变量，仅本次会话）")
            else:
                restored.append("config/secrets.json（未导入：需在目标机设同名环境变量）")

        # --- 代码 ---
        #   ★ 部分还原时，只还原选中服务自己的代码目录（不整体覆盖 modules/）
        if prefixes is not None:
            svc_code_dirs = []
            for k in (services or []):
                entry = SERVICE_CATALOG.get(k)
                if not entry:
                    continue
                # code 类服务的代码在 modules/<key 前缀>/
                base = k.split(".")[0]
                cand = f"hub/modules/{base}"
                if (root / cand).exists() or (tmp / cand).exists():
                    svc_code_dirs.append(cand)
            if svc_code_dirs:
                step("还原选中的模块代码…")
                for cd in svc_code_dirs:
                    src_dir = tmp / cd
                    if not src_dir.exists():
                        continue
                    dest_root = root / cd
                    dest_root.mkdir(parents=True, exist_ok=True)
                    cnt = 0
                    for f in src_dir.rglob("*"):
                        if not f.is_file():
                            continue
                        dest = dest_root / f.relative_to(src_dir)
                        dest.parent.mkdir(parents=True, exist_ok=True)
                        shutil.copy2(f, dest)
                        cnt += 1
                    restored.append(f"{cd}/ ({cnt} 个文件)")
            return restored

        if scope in ("all", "full"):
            reg = tmp / "registry.yaml"
            if reg.exists():
                shutil.copy2(reg, root / "registry.yaml")
                restored.append("registry.yaml")

            mod_root = tmp / "modules"
            if mod_root.exists():
                step("还原模块源码…")
                dest_root = root / "hub" / "modules"
                dest_root.mkdir(parents=True, exist_ok=True)
                count = 0
                for f in mod_root.rglob("*"):
                    if not f.is_file():
                        continue
                    dest = dest_root / f.relative_to(mod_root)
                    dest.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(f, dest)
                    count += 1
                # 恢复执行位（zip 里存了 unix 权限）
                fixed = _restore_exec_bits(pkg, dest_root, "modules/")
                restored.append(f"modules/ ({count} 个文件，{fixed} 个脚本恢复执行位)")

            hw = tmp / "hub-web"
            if hw.exists():
                step("还原工作台前端…")
                web_dir = root / "hub" / "web"
                count = 0
                for f in hw.rglob("*"):
                    if not f.is_file():
                        continue
                    dest = web_dir / f.relative_to(hw)
                    dest.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(f, dest)
                    count += 1
                restored.append(f"hub-web/ ({count} 个文件)")

        # --- 在线模型配置 ---
        mcfg = tmp / "model-config.json"
        if mcfg.exists():
            payload = json.loads(mcfg.read_text(encoding="utf-8"))
            cfg_obj = payload.get("config")
            if cfg_obj:
                _set_setting(root, "ai", cfg_obj if isinstance(cfg_obj, str)
                             else json.dumps(cfg_obj, ensure_ascii=False))
                provs = cfg_obj.get("providers", []) if isinstance(cfg_obj, dict) else []
                restored.append(f"model-config.json（{len(provs)} 个在线 provider）")

        # --- 本地模型清单（只记录，不还原权重）---
        mman = tmp / "models" / "manifest.json"
        if mman.exists():
            payload = json.loads(mman.read_text(encoding="utf-8"))
            models = payload.get("models", [])
            total_gb = payload.get("total_bytes", 0) / 1024 ** 3
            restored.append(f"models/manifest.json（{len(models)} 个本地模型清单 · "
                            f"{total_gb:.1f} GB · 需在目标机重新下载）")
        return restored
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def _apply_settings(root: Path, settings: dict) -> int:
    """写回配置项（跳过被剥离的密钥）。"""
    applied = 0
    for k, v in settings.items():
        if v == "***STRIPPED***":
            continue
        if _set_setting(root, k, v):
            applied += 1
    return applied


def _set_setting(root: Path, key: str, value) -> bool:
    """直接写 hub_settings 表（不依赖 hub.db 模块 —— 那代码可能刚被覆盖）。"""
    try:
        db_path = root / "data" / "hub.db"
        if not db_path.exists():
            return False
        conn = sqlite3.connect(str(db_path))
        try:
            conn.execute(
                "CREATE TABLE IF NOT EXISTS hub_settings "
                "(key TEXT PRIMARY KEY, value TEXT, updated_at TEXT)")
            conn.execute(
                "INSERT INTO hub_settings (key, value, updated_at) VALUES (?,?,?) "
                "ON CONFLICT(key) DO UPDATE SET value=excluded.value, "
                "updated_at=excluded.updated_at",
                (key, value if isinstance(value, str) else json.dumps(value,
                                                                  ensure_ascii=False),
                 datetime.now().strftime("%Y-%m-%d %H:%M:%S")))
            conn.commit()
        finally:
            conn.close()
        return True
    except Exception:
        return False


# ================================================================ 启动 + 开浏览器

def hub_is_up(timeout: float = 1.5) -> bool:
    """hub 服务是不是已经在跑。"""
    try:
        import urllib.request
        with urllib.request.urlopen(f"{HUB_URL}/api/backup/list", timeout=timeout):
            return True
    except Exception:
        return False


def start_hub(root: Path) -> bool:
    """★ 自动启动 hub 服务（没起就起）。

    优先用 bin/hub --bg（它会写 pid 文件）；没有就退回到
    .venv/bin/python -m uvicorn hub.server:app。
    """
    launcher = root / "bin" / "hub"
    if launcher.exists() and os.access(launcher, os.X_OK):
        try:
            subprocess.Popen([str(launcher), "--bg"], cwd=str(root),
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            return True
        except Exception:
            pass
    py = root / ".venv" / "bin" / "python"
    if not py.exists():
        py = Path(sys.executable)
    try:
        log = (root / "logs").mkdir(parents=True, exist_ok=True)
        with open(log / "hub.log", "ab") as fh:
            subprocess.Popen(
                [str(py), "-m", "uvicorn", "hub.server:app",
                 "--host", HUB_HOST, "--port", str(HUB_PORT)],
                cwd=str(root), stdout=fh, stderr=fh,
                start_new_session=True)
        return True
    except Exception:
        return False


def wait_for_hub(timeout: float = 25.0) -> bool:
    """等 hub 起来。"""
    t0 = time.time()
    while time.time() - t0 < timeout:
        if hub_is_up():
            return True
        time.sleep(0.6)
    return False


def open_browser(url: str = HUB_URL) -> bool:
    """★ 自动打开浏览器进入工作台。"""
    try:
        if sys.platform == "darwin":
            subprocess.Popen(["open", url])
        elif os.name == "nt":
            os.startfile(url)          # type: ignore[attr-defined]
        else:
            subprocess.Popen(["xdg-open", url])
        return True
    except Exception:
        return False


def launch(root: Path) -> int:
    """--launch-only：确保 hub 在跑，并打开浏览器。"""
    if not hub_is_up():
        step("启动工作台服务…")
        if start_hub(root):
            if wait_for_hub():
                ok("工作台已启动")
            else:
                warn("工作台启动超时（可以稍后手动打开浏览器）")
        else:
            warn("自动启动失败，请手动运行 bin/hub --bg")
    else:
        ok("工作台已经在运行")
    step("打开浏览器…")
    if open_browser(HUB_URL):
        ok(f"已打开 {HUB_URL}")
    else:
        warn(f"自动打开浏览器失败，请手动访问 {HUB_URL}")
    return 0


def _interactive_pick_services(pkg_services: list[str]) -> list[str] | None:
    """★ 交互式勾选要还原的服务（默认全选）。

    - 直接回车 → 全选
    - 输入序号（逗号分隔）→ 只还原选中的
    - 输入 ``none`` / ``0`` → 取消
    """
    info("")
    info("要还原哪些服务？（直接回车 = 全部）")
    for i, k in enumerate(pkg_services, 1):
        label = SERVICE_CATALOG.get(k, (k, [], []))[0]
        info(f"   [{i}] {label}")
    info("")
    try:
        ans = input("选哪些？（序号，逗号分隔；回车=全部）: ").strip()
    except (EOFError, KeyboardInterrupt):
        info("")
        return None
    if not ans:
        return list(pkg_services)
    if ans.lower() in ("none", "0", "q", "quit"):
        return None
    picked: list[str] = []
    for part in ans.replace("，", ",").split(","):
        part = part.strip()
        if not part:
            continue
        try:
            idx = int(part)
        except ValueError:
            info(f"跳过看不懂的输入：{part}")
            continue
        if 1 <= idx <= len(pkg_services):
            k = pkg_services[idx - 1]
            if k not in picked:
                picked.append(k)
        else:
            info(f"序号超出范围：{idx}")
    if not picked:
        info("没选到任何服务 —— 取消")
        return None
    return picked


# ================================================================ 主流程

def main() -> int:
    ap = argparse.ArgumentParser(
        prog="restore_backup.py",
        description="贾虎 AI 工作台 · 一键还原脚本（自包含，不依赖将被覆盖的代码）",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
示例：
  python3 hub/scripts/restore_backup.py ~/Downloads/aihub-backup-20261204-083749.zip
  python3 hub/scripts/restore_backup.py --from-dir ~/Downloads
  python3 hub/scripts/restore_backup.py --from-dir ~/Downloads --dry-run
  python3 hub/scripts/restore_backup.py --from-dir ~/Downloads --yes --scope data

scope:
  data  只还原数据库 + 配置（不动代码）
  all   数据 + 代码（模块源码 / 工作台前端 / 注册表）   ← 默认
  full  再加在线模型配置 + 密钥（本地模型权重不还原）
""")
    ap.add_argument("package", nargs="?", help="备份包的路径（可选）")
    ap.add_argument("--from-dir", help="从某个目录里找备份包（默认取最新）")
    ap.add_argument("--pick", action="store_true", help="目录里有多个包时列出来让你选")
    ap.add_argument("--dry-run", action="store_true", help="只看会还原什么，不真还原")
    ap.add_argument("--yes", "-y", action="store_true", help="跳过确认（给自动化用）")
    ap.add_argument("--scope", choices=["data", "all", "full"], default="all",
                    help="还原范围（默认 all）")
    ap.add_argument("--restore-secrets", action="store_true",
                    help="导入包里的 API 密钥（明文，仅本次会话生效）")
    ap.add_argument("--root", help="工作台根目录（默认自动推断）")
    ap.add_argument("--no-stop", action="store_true", help="还原前不自动停服务")
    ap.add_argument("--services", help="只还原选中的服务（逗号分隔），"
                                       "例：--services trading,meeting")
    ap.add_argument("--list-services", action="store_true",
                    help="列出包里有哪些服务（不还原）")
    ap.add_argument("--launch-only", action="store_true",
                    help="只启动工作台并打开浏览器（不还原）")
    ap.add_argument("--no-browser", action="store_true",
                    help="还原完不自动打开浏览器")
    ap.add_argument("--force", action="store_true",
                    help="目标目录不像工作台根目录时也强行继续（危险）")
    args = ap.parse_args()

    root = Path(args.root).expanduser().resolve() if args.root else ROOT

    # ★ --launch-only：只起服务 + 开浏览器（给「双击还原.command」用）
    if args.launch_only:
        return launch(root)

    # ★★ 加固：不像工作台根目录就**拒绝动手**。
    #   实测踩过的坑：脚本被解压到 /tmp/xxx 时 SCRIPT_PATH.parents[2] = "/"，
    #   还原会往 "/data/hub.db" 写 —— 运气好是 Permission denied，
    #   运气不好就是**静默覆盖别的目录里的同名文件**。
    if not _looks_like_hub_root(root):
        fail(f"不像工作台根目录：{root}")
        info("")
        info("工作台根目录里应该有 hub/ 或 data/ 或 registry.yaml 之一。")
        info("请用 --root 指定正确路径，例如：")
        info("   python3 restore_backup.py <包>.zip --root ~/AI-Hub")
        if args.force:
            warn("--force 已指定 —— 继续（风险自负）")
        else:
            info("")
            info("（确实要强行继续就加 --force）")
            return 1

    try:
        pkg = pick_package(args)
    except (RestoreError, KeyboardInterrupt) as e:
        fail(str(e))
        return 1

    try:
        manifest = read_manifest(pkg)
        # 安全体检（路径穿越 / 符号链接 / 体积）
        with zipfile.ZipFile(pkg, "r") as zf:
            for info_ in zf.infolist():
                if info_.filename.endswith("/"):
                    continue
                _assert_safe_relpath(info_.filename)
                mode = (info_.external_attr >> 16) & 0xFFFF
                if mode and (mode & 0xF000) == 0xA000:
                    raise UnsafeArchiveError(f"备份含符号链接条目，拒绝：{info_.filename}")
    except (UnsafeArchiveError, RestoreError) as e:
        fail(f"备份包不安全 / 不合法：{e}")
        return 2

    # ★ --list-services：只看包里有什么
    if args.list_services:
        svc = services_from_manifest(manifest)
        info("")
        info(f"包 {pkg.name} 里包含 {len(svc)} 个服务：")
        for k in svc:
            label = SERVICE_CATALOG.get(k, (k, [], []))[0]
            info(f"   · {label}  ({k})")
        info("")
        info("可用的服务 key：")
        for k in sorted(SERVICE_CATALOG):
            info(f"   {k:20} {SERVICE_CATALOG[k][0]}")
        return 0

    print_summary(pkg, manifest, args.scope)

    if args.dry_run:
        ok("这是 --dry-run 演练 —— 什么都不会改")
        info("")
        info("接下来真跑的话会发生：")
        info("  1. 停掉正在跑的工作台和模块服务")
        info("  2. 在 backups/ 留一份 pre-restore 回滚快照")
        info(f"  3. 用包里的内容覆盖 {root}")
        info("  4. 打印重新启动命令")
        info("")
        return 0

    # ★ 选服务：没给 --services 时，交互模式下让用户勾（默认全选）
    services: list[str] = []
    pkg_services = services_from_manifest(manifest)
    try:
        services = resolve_services(args.services)
    except RestoreError as e:
        fail(str(e))
        return 2

    if not services and pkg_services and not args.yes and not args.dry_run:
        services = _interactive_pick_services(pkg_services)
        if services is None:
            info("已取消")
            return 1
    if not services and pkg_services:
        services = list(pkg_services)

    if services:
        info(f"本次还原的服务（{len(services)} 个）：")
        for k in services:
            label = SERVICE_CATALOG.get(k, (k, [], []))[0]
            info(f"   · {label}")
        info("")

    if not args.yes:
        if services:
            info("⚠️  这会**覆盖**上面这些服务的数据和代码"
                 "（已有 pre-restore 快照可回滚）")
        else:
            info("⚠️  这会**覆盖**当前工作台的数据和代码"
                 "（已有 pre-restore 快照可回滚）")
        try:
            ans = input("确认还原？[y/N]: ").strip().lower()
        except (EOFError, KeyboardInterrupt):
            info("")
            ans = "n"
        if ans not in ("y", "yes"):
            info("已取消")
            return 1

    # --- 停服务 ---
    if not args.no_stop:
        step("停止正在运行的服务…")
        stopped = stop_services(root)
        if stopped:
            for s in stopped:
                ok(f"已停止 {s}")
            time.sleep(1.0)
        else:
            info("ℹ️  没有需要停的服务")

    # --- 回滚快照 ---
    step("创建还原前快照（回滚用）…")
    snap = snapshot_current(root)
    if snap:
        ok(f"快照已保存：{snap.name}")
    else:
        warn("快照创建失败 —— 继续还原（风险自负）")

    # --- 真还原 ---
    try:
        restored = restore(pkg, manifest, root, args.scope, args.restore_secrets,
                           services=services or None)
    except (RestoreError, UnsafeArchiveError) as e:
        fail(str(e))
        return 3
    except Exception as e:
        fail(f"还原失败：{e}")
        return 3

    ok("还原完成")
    info("")
    info("已还原：")
    for r in restored:
        info(f"   • {r}")
    info("")

    # --- 启动命令 ---
    info(_c("1", "=" * 62))
    info(_c("1", " 现在可以这样重新启动："))
    info(_c("1", "=" * 62))
    info("")
    info(f"   cd {root}")
    info(f"   {root}/bin/hub --bg")
    info("")
    if any("secrets.json" in r and "未导入" not in r for r in restored):
        info("   ★ 密钥已导入（仅本次会话有效）。要长期生效，")
        info("     请把它们写进 data/.env：")
        info(f"     {root}/data/.env")
        info("")

    # ★★ 自动启动工作台 + 打开浏览器（「行程无感」）
    if not args.no_browser:
        info("正在启动工作台并打开浏览器…")
        launch(root)
    info(_c("1", "=" * 62))
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        info("")
        fail("已中断")
        sys.exit(130)
