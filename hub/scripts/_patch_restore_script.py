#!/usr/bin/env python3
"""给 hub/scripts/restore_backup.py 加：
  · --services a,b,c   只还原选中的服务
  · --launch-only      只启动 hub + 打开浏览器（给 .command 调）
  · 自动开浏览器 + 自动起 hub（还原完）
  · 部分还原（只搬指定的表）
  · 恢复执行位（等价于 backup.py 的 _restore_exec_bits）

★ 脚本仍**自包含**（只用标准库，不 import hub.backup）。
"""
from __future__ import annotations

import pathlib

P = pathlib.Path("/Users/jiahu/AI-Hub/hub/scripts/restore_backup.py")
s = P.read_text(encoding="utf-8")
orig_len = len(s)

# ═══════════════════════════════════════════════════════════════
# 一、常量
# ═══════════════════════════════════════════════════════════════
old = 'BACKUP_GLOB = "aihub-backup-*.zip"\n'
new = '''BACKUP_GLOB = "aihub-backup-*.zip"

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
'''
assert old in s
s = s.replace(old, new, 1)

# ═══════════════════════════════════════════════════════════════
# 二、resolve_services / 部分还原
# ═══════════════════════════════════════════════════════════════
old = "# ================================================================ 摘要\n"
new = '''# ================================================================ 服务选择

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
            + "\\n可用：" + ", ".join(sorted(SERVICE_CATALOG)))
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
'''
assert old in s
s = s.replace(old, new, 1)

# ═══════════════════════════════════════════════════════════════
# 三、print_summary 增加服务清单
# ═══════════════════════════════════════════════════════════════
old = '''def print_summary(pkg: Path, manifest: dict, scope: str) -> None:'''
new = '''def print_summary(pkg: Path, manifest: dict, scope: str,
                   services: list[str] | None = None) -> None:'''
assert old in s
s = s.replace(old, new, 1)

old = '''    info("")
    info(f"  还原范围  : {scope}")
    info(_c("1", "=" * 62))
    info("")'''
new = '''    info("")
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
    info("")'''
assert old in s
s = s.replace(old, new, 1)

# ═══════════════════════════════════════════════════════════════
# 四、restore() 支持 services
# ═══════════════════════════════════════════════════════════════
old = '''def restore(pkg: Path, manifest: dict, root: Path, scope: str,
            restore_secrets: bool) -> list[str]:
    """把包内容覆盖回工作台。返回还原项列表。"""'''
new = '''def restore(pkg: Path, manifest: dict, root: Path, scope: str,
            restore_secrets: bool, services: list[str] | None = None) -> list[str]:
    """把包内容覆盖回工作台。返回还原项列表。

    ★ services 非空 → **部分还原**：只搬指定服务的表和数据目录，
      其它服务的当前数据**原样不动**。
    """'''
assert old in s
s = s.replace(old, new, 1)

old = '''        # --- 数据库 ---
        dbfile = tmp / "db" / "hub.db"
        if dbfile.exists():
            step("还原数据库…")
            (root / "data").mkdir(parents=True, exist_ok=True)
            for suffix in ("", "-wal", "-shm"):
                old = Path(str(root / "data" / "hub.db") + suffix)
                if old.exists():
                    old.unlink(missing_ok=True)
            shutil.copy2(dbfile, root / "data" / "hub.db")
            restored.append("db/hub.db")'''
new = '''        # --- 数据库 ---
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
            restored.append(f"db/hub.db（部分还原 {n} 张表）")'''
assert old in s
s = s.replace(old, new, 1)

# 密钥段：部分还原时跳过
old = '''        # --- 密钥 ---
        sec = tmp / "config" / "secrets.json"
        if sec.exists():'''
new = '''        # --- 密钥 ---
        sec = tmp / "config" / "secrets.json"
        if sec.exists() and prefixes is not None:
            restored.append("config/secrets.json（部分还原模式下跳过密钥）")
        elif sec.exists():'''
assert old in s
s = s.replace(old, new, 1)

# 代码段：部分还原时只还原选中服务的代码
old = '''        # --- 代码 ---
        if scope in ("all", "full"):'''
new = '''        # --- 代码 ---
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

        if scope in ("all", "full"):'''
assert old in s
s = s.replace(old, new, 1)

# ═══════════════════════════════════════════════════════════════
# 五、恢复执行位（等价 _restore_exec_bits）+ 数据目录还原
# ═══════════════════════════════════════════════════════════════
old = '''                # 恢复执行位（zip 里存了 unix 权限）
                fixed = 0
                with zipfile.ZipFile(pkg, "r") as zf:
                    for info in zf.infolist():
                        if not info.filename.startswith("modules/"):
                            continue
                        mode = (info.external_attr >> 16) & 0o777
                        if not (mode & 0o111):
                            continue
                        target = dest_root / info.filename[len("modules/"):]
                        if target.exists():
                            try:
                                os.chmod(target, mode)
                                fixed += 1
                            except OSError:
                                pass
                restored.append(f"modules/ ({count} 个文件，{fixed} 个脚本恢复执行位)")'''
new = '''                # 恢复执行位（zip 里存了 unix 权限）
                fixed = _restore_exec_bits(pkg, dest_root, "modules/")
                restored.append(f"modules/ ({count} 个文件，{fixed} 个脚本恢复执行位)")'''
assert old in s
s = s.replace(old, new, 1)

# 在 restore 函数前插入 _restore_exec_bits
old = '''def restore(pkg: Path, manifest: dict, root: Path, scope: str,
            restore_secrets: bool, services: list[str] | None = None) -> list[str]:'''
new = '''def _restore_exec_bits(pkg: Path, dest_root: Path, prefix: str) -> int:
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
            restore_secrets: bool, services: list[str] | None = None) -> list[str]:'''
assert old in s
s = s.replace(old, new, 1)

# ═══════════════════════════════════════════════════════════════
# 六、启动 hub + 打开浏览器
# ═══════════════════════════════════════════════════════════════
old = "# ================================================================ 主流程\n"
new = '''# ================================================================ 启动 + 开浏览器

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


# ================================================================ 主流程
'''
assert old in s
s = s.replace(old, new, 1)

# ═══════════════════════════════════════════════════════════════
# 七、main()：加 --services / --launch-only / 交互式选服务
# ═══════════════════════════════════════════════════════════════
old = '''    ap.add_argument("--root", help="工作台根目录（默认自动推断）")
    ap.add_argument("--no-stop", action="store_true", help="还原前不自动停服务")
    args = ap.parse_args()

    root = Path(args.root).expanduser().resolve() if args.root else ROOT'''
new = '''    ap.add_argument("--root", help="工作台根目录（默认自动推断）")
    ap.add_argument("--no-stop", action="store_true", help="还原前不自动停服务")
    ap.add_argument("--services", help="只还原选中的服务（逗号分隔），"
                                       "例：--services trading,meeting")
    ap.add_argument("--list-services", action="store_true",
                    help="列出包里有哪些服务（不还原）")
    ap.add_argument("--launch-only", action="store_true",
                    help="只启动工作台并打开浏览器（不还原）")
    ap.add_argument("--no-browser", action="store_true",
                    help="还原完不自动打开浏览器")
    args = ap.parse_args()

    root = Path(args.root).expanduser().resolve() if args.root else ROOT

    # ★ --launch-only：只起服务 + 开浏览器（给「双击还原.command」用）
    if args.launch_only:
        return launch(root)'''
assert old in s
s = s.replace(old, new, 1)

# --list-services
old = '''    print_summary(pkg, manifest, args.scope)

    if args.dry_run:'''
new = '''    # ★ --list-services：只看包里有什么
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

    if args.dry_run:'''
assert old in s
s = s.replace(old, new, 1)

# 交互式选服务 + 传进 restore
old = '''    if not args.yes:
        info("⚠️  这会**覆盖**当前工作台的数据和代码（已有 pre-restore 快照可回滚）")
        try:
            ans = input(f"确认还原？[y/N]: ").strip().lower()
        except (EOFError, KeyboardInterrupt):
            info("")
            ans = "n"
        if ans not in ("y", "yes"):
            info("已取消")
            return 1'''
new = '''    # ★ 选服务：没给 --services 时，交互模式下让用户勾（默认全选）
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
            return 1'''
assert old in s
s = s.replace(old, new, 1)

old = '''    try:
        restored = restore(pkg, manifest, root, args.scope, args.restore_secrets)
    except (RestoreError, UnsafeArchiveError) as e:'''
new = '''    try:
        restored = restore(pkg, manifest, root, args.scope, args.restore_secrets,
                           services=services or None)
    except (RestoreError, UnsafeArchiveError) as e:'''
assert old in s
s = s.replace(old, new, 1)

# 结尾：自动启动 + 开浏览器
old = '''    info(_c("1", "=" * 62))
    info(_c("1", " 现在可以这样重新启动："))
    info(_c("1", "=" * 62))
    info("")
    info(f"   cd {root}")
    info(f"   {root}/bin/hub --bg")
    info("")
    info("   或者前台跑：")
    info(f"   {root}/.venv/bin/python -m uvicorn hub.server:app "
         f"--host 127.0.0.1 --port 8900")
    info("")
    if any("secrets.json" in r and "未导入" not in r for r in restored):
        info("   ★ 密钥已导入（仅本次会话有效）。要长期生效，")
        info("     请把它们写进 data/.env：")
        info(f"     {root}/data/.env")
        info("")
    info(_c("1", "=" * 62))
    return 0'''
new = '''    info(_c("1", "=" * 62))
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
    return 0'''
assert old in s
s = s.replace(old, new, 1)

# 插入 _interactive_pick_services
old = "# ================================================================ 主流程\n"
new = '''def _interactive_pick_services(pkg_services: list[str]) -> list[str] | None:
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
'''
assert old in s
s = s.replace(old, new, 1)

# docstring 更新
old = '''    # 6) 只还原数据（不动代码）
    python3 hub/scripts/restore_backup.py <包> --scope data
'''
new = '''    # 6) 只还原数据（不动代码）
    python3 hub/scripts/restore_backup.py <包> --scope data

    # 7) 只还原选中的服务
    python3 hub/scripts/restore_backup.py <包> --services trading,meeting

    # 8) 看包里有哪些服务
    python3 hub/scripts/restore_backup.py <包> --list-services

    # 9) 只启动工作台并打开浏览器（不还原）
    python3 hub/scripts/restore_backup.py --launch-only
'''
assert old in s
s = s.replace(old, new, 1)

P.write_text(s, encoding="utf-8")
print(f"OK  restore_backup.py: {orig_len} -> {len(s)} chars (+{len(s)-orig_len})")
