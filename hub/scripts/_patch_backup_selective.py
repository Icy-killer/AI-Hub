#!/usr/bin/env python3
"""把 hub/backup.py 改成「按服务勾选」的打包（2026-12-04）。

★ 只改 hub/backup.py，不动别的文件。
★ 用精确字符串替换，不整文件重写。
"""
from __future__ import annotations

import pathlib
import re

ROOT = pathlib.Path("/Users/jiahu/AI-Hub")
BK = ROOT / "hub" / "backup.py"

s = BK.read_text(encoding="utf-8")
orig_len = len(s)

# ═══════════════════════════════════════════════════════════════
# 一、导入 backup_services
# ═══════════════════════════════════════════════════════════════
old = "from . import db, paths\n"
new = "from . import backup_services as bsvc\nfrom . import db, paths\n"
assert old in s, "import 行没找到"
s = s.replace(old, new, 1)

# ═══════════════════════════════════════════════════════════════
# 二、BACKUP_VERSION 升到 3（新增 services 字段）
# ═══════════════════════════════════════════════════════════════
old = "BACKUP_VERSION = 2\n"
new = ("BACKUP_VERSION = 3\n"
       "\n"
       "# ★ 2026-12-04：备份包里带**还原脚本**，双击即还原\n"
       "RESTORE_SCRIPT_NAME = \"restore_backup.py\"\n"
       "RESTORE_CMD_NAME = \"双击还原.command\"\n"
       "RESTORE_BAT_NAME = \"还原.bat\"\n"
       "RESTORE_README_NAME = \"怎么还原.txt\"\n")
assert old in s, "BACKUP_VERSION 没找到"
s = s.replace(old, new, 1)

# ═══════════════════════════════════════════════════════════════
# 三、新的 create_backup（按服务勾选）
# ═══════════════════════════════════════════════════════════════
m = re.search(
    r"\ndef create_backup\(\n.*?\n    finally:\n        shutil\.rmtree\(tmp, ignore_errors=True\)\n",
    s, re.S)
assert m, "create_backup 函数体没定位到"
old_fn = m.group(0)

new_fn = '''
# ---------------------------------------------------------------- 服务打包

def _add_manifest_file(manifest: dict[str, Any], rel: str, size: int,
                       digest: str | None = None) -> None:
    manifest["files"].append({
        "path": rel, "size": size, "sha256": digest or "",
    })


def _collect_dir(src: Path, tmp: Path, prefix: str,
                 manifest: dict[str, Any], *, skip_dirs: tuple[str, ...] = (),
                 max_bytes: int = _MAX_FILE_BYTES,
                 progress: Any = None) -> int:
    """把 src 下的文件复制到 tmp/prefix/ 下，登记到 manifest。"""
    count = 0
    if not src.exists():
        return 0
    for f in _iter_files(src, max_bytes=max_bytes):
        if any(part in skip_dirs for part in f.parts):
            continue
        rel = f"{prefix}/{f.relative_to(src)}"
        dest = tmp / rel
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(f, dest)
        _add_manifest_file(manifest, rel, f.stat().st_size, _sha256_file(f))
        count += 1
    return count


def _pack_script_bundle(tmp: Path, manifest: dict[str, Any]) -> None:
    """★ 把还原脚本塞进包里（用户核心诉求：脚本和备份包放一起，双击即还原）。

    放进��：
      restore_backup.py       —— 自包含的还原脚本（只用标准库）
      双击还原.command        —— macOS 双击即还原 + 自动开浏览器
      还原.bat                —— Windows 双击即还原 + 自动开浏览器
      怎么还原.txt            —— 人看的说明
    """
    scripts_dir = paths.HUB_DIR / "scripts"
    src = scripts_dir / RESTORE_SCRIPT_NAME
    if not src.exists():
        return
    raw = src.read_bytes()
    dest = tmp / RESTORE_SCRIPT_NAME
    dest.write_bytes(raw)
    _add_manifest_file(manifest, RESTORE_SCRIPT_NAME, len(raw), _sha256(raw))

    # macOS 的 .command —— 双击就跑
    cmd = tmp / RESTORE_CMD_NAME
    cmd.write_bytes(_restore_command_script().encode("utf-8"))
    os.chmod(cmd, 0o755)          # ★ 双击需要可执行位
    _add_manifest_file(manifest, RESTORE_CMD_NAME,
                       cmd.stat().st_size, _sha256_file(cmd))

    # Windows 的 .bat
    bat = tmp / RESTORE_BAT_NAME
    bat.write_bytes(_restore_bat_script().encode("utf-8"))
    _add_manifest_file(manifest, RESTORE_BAT_NAME,
                       bat.stat().st_size, _sha256_file(bat))

    readme = tmp / RESTORE_README_NAME
    readme.write_bytes(_restore_readme().encode("utf-8"))
    _add_manifest_file(manifest, RESTORE_README_NAME,
                       readme.stat().st_size, _sha256_file(readme))


def _restore_command_script() -> str:
    """macOS 双击即还原的 .command 内容。

    ★ 关键点：
      1. cd 到脚本所在目录（包解压出来的那一层）
      2. 跑 restore_backup.py（自包含），传自己的路径
      3. 还原完**自动启动 hub 服务**（没起就起）
      4. **自动打开浏览器**进工作台
      5. 窗口别立刻关 —— 让用户看见结果
    """
    return """#!/bin/bash
# 贾虎 AI 工作台 · 双击还原（macOS）
#
# 双击本文件即可。还原完会自动打开浏览器进入工作台。
# 想只看不还原：把这个文件拖到终端，或运行：
#   ./"双击还原.command" --dry-run

set -u
cd "$(dirname "$0")" || exit 1

PY=""
for cand in "/Users/jiahu/AI-Hub/.venv/bin/python" \\
             "$HOME/AI-Hub/.venv/bin/python" \\
             "$(command -v python3)"; do
  if [ -x "$cand" ]; then PY="$cand"; break; fi
done
if [ -z "$PY" ]; then
  echo "找不到 python3，请先安装 Python 3。"
  read -r -p "按回车键关闭…" _ || true
  exit 1
fi

echo "=================================================="
echo " 贾虎 AI 工作台 · 一键还原"
echo "=================================================="
echo ""

# 包名 = 本目录下的 .zip（通常是包和脚本解压在一起）
PKG=""
for f in *.zip; do
  [ -e "$f" ] || continue
  PKG="$f"
  break
done
if [ -z "$PKG" ]; then
  echo "没找到 .zip 备份包。"
  echo "请把这个 .command 放到备份包解压出来的目录里（和 .zip 放一起）。"
  read -r -p "按回车键关闭…" _ || true
  exit 1
fi

"$PY" restore_backup.py "$PKG" "$@"
RC=$?

echo ""
if [ "$RC" -eq 0 ]; then
  echo "还原完成 —— 正在打开工作台…"
  # ★ 自动启动 hub（没起就起），再打开浏览器
  "$PY" restore_backup.py --launch-only >/dev/null 2>&1
else
  echo "还原没成功（退出码 $RC）。上面的信息里有原因。"
  read -r -p "按回车键关闭…" _ || true
fi
"""


def _restore_bat_script() -> str:
    """Windows 双击即还原的 .bat 内容。"""
    return """@echo off
rem 贾虎 AI 工作台 · 双击还原（Windows）
rem
rem 双击本文件即可。还原完会自动打开浏览器进入工作台。
cd /d "%~dp0"

set PY=
if exist "%USERPROFILE%\\AI-Hub\\.venv\\Scripts\\python.exe" set PY=%USERPROFILE%\\AI-Hub\\.venv\\Scripts\\python.exe"
if not "%PY%"=="" goto havepy
for %%P in (python) do set PY=%%~$PATH:P
if not "%PY%"=="" goto havepy
echo 找不到 python，请先安装 Python 3 并加入 PATH。
pause
exit /b 1

:havepy
echo ==================================================
echo  贾虎 AI 工作台 - 一键还原
echo ==================================================
echo.

set PKG=
for %%F in (*.zip) do (set PKG=%%F & goto :gotpkg)
:gotpkg
if "%PKG%"=="" (
  echo 没找到 .zip 备份包。
  echo 请把这个 .bat 放到备份包解压出来的目录里（和 .zip 放一起）。
  pause
  exit /b 1
)

"%PY%" restore_backup.py "%PKG%" %*
set RC=%ERRORLEVEL%

echo.
if "%RC%"=="0" (
  echo 还原完成 —— 正在打开工作台...
  "%PY%" restore_backup.py --launch-only >nul 2>&1
) else (
  echo 还原没成功（退出码 %RC%）。上面的信息里有原因。
  pause
)
"""


def _restore_readme() -> str:
    """包里给人看的说明。"""
    return """贾虎 AI 工作台 · 备份包
==================================================

怎么还原（挑一种）：

【最简单】双击
  macOS  : 双击「双击还原.command」
  Windows: 双击「还原.bat」
  还原完成后会自动打开浏览器进入工作台，什么都不用点。

【命令行】
  python3 restore_backup.py <本包名>.zip
  python3 restore_backup.py <本包名>.zip --dry-run      # 只看会还原什么
  python3 restore_backup.py <本包名>.zip --services a,b   # 只还原选中的服务
  python3 restore_backup.py --from-dir ~/Downloads --pick  # 目录里有多个包时选

【目标机要求】
  · Python 3.9+（系统自带就行）
  · 工作台源码在 ~/AI-Hub（或用 --root 指定路径）

【安全】
  · 脚本只用 Python 标准库，不依赖工作台的代码（那正是要被覆盖的东西）
  · 解压前逐条检查路径穿越 / 符号链接 / 解压炸弹
  · 还原前自动在 backups/ 留一份回滚快照
"""


def create_backup(
    note: str = "",
    include_modules: bool = True,
    include_db: bool = True,
    include_model_manifest: bool = True,
    include_secrets: bool = False,
    include_hub_web: bool = True,
    progress: Any = None,
    services: Any = None,
    include_scripts: bool = True,
) -> dict[str, Any]:
    """★ 打一个备份包（按服务勾选）。

    ★ 2026-12-04 重做：
      - ``services``：要打包的服务 key 列表（None = 默认勾选的那批）。
        服务清单在 ``hub/backup_services.py``。
      - 包里**自带还原脚本**（restore_backup.py + 双击还原.command + 还原.bat），
        用户把 zip 拷到别的电脑，解压后双击就能还原 + 自动开浏览器。
      - **临时目录 + 原子替换**：先在 backups/.tmp-xxx 里写好，再 rename 成正式包。
        不留半个包。

    本地模型权重**不打包**（跟设备绑定，搬过去跑不了），
    只生成清单，让目标机按清单自己下载。
    include_secrets=True 时会带上环境里的模型 API 密钥（**明文**，请妥善保管）。
    """
    paths.ensure_dirs()
    ts = _stamp()
    filename = f"aihub-backup-{ts}.zip"
    out_path = paths.BACKUP_DIR / filename

    # ★ 解析服务清单
    try:
        svc_keys = bsvc.resolve_keys(services)
    except ValueError as e:
        raise ValueError(str(e)) from None
    svc_set = set(svc_keys)

    def has(key: str) -> bool:
        return key in svc_set

    # ★ 旧参数仍然生效（向后兼容）：没传 services 时按旧开关推导
    if services is None:
        svc_keys = []
        if include_db:
            svc_keys.append("hub.db")
        if include_modules:
            svc_keys.append("hub.modules")
        if include_hub_web:
            svc_keys.append("hub.web")
        if include_model_manifest:
            svc_keys.append("models.manifest")
        svc_keys.append("hub.config")
        svc_set = set(svc_keys)

    manifest: dict[str, Any] = {
        "version": BACKUP_VERSION,
        "created_at": _now(),
        "created_ts": ts,
        "note": note,
        "includes": {
            "registry": has("hub.config"),
            "db": has("hub.db"),
            "modules": any(k.startswith(("hub.modules", "imagegen.code",
                                          "manju.code")) for k in svc_set),
            "model_manifest": has("models.manifest"),
            "secrets": include_secrets,
            "hub_web": has("hub.web"),
        },
        "services": svc_keys,           # ★ 这个包带了哪些服务
        "service_detail": [
            {"key": k, "name": bsvc.BY_KEY[k]["name"],
             "layer": bsvc.BY_KEY[k]["layer"],
             "migratable": bsvc.BY_KEY[k]["migratable"]}
            for k in svc_keys if k in bsvc.BY_KEY
        ],
        "files": [],          # {path, size, sha256}
        "models": [],         # {path, size, sha256, source}
        "stats": {},
    }

    tmp = Path(tempfile.mkdtemp(prefix="aihub-bk-"))
    # ★ 打包用另一个临时目录 —— 半成品不落在 backups/ 里
    pack_tmp = paths.BACKUP_DIR / f".tmp-pack-{ts}"
    t0 = time.time()
    try:
        pack_tmp.mkdir(parents=True, exist_ok=True)

        # --- 注册表 / 配置 ---
        if has("hub.config") and paths.REGISTRY_FILE.exists():
            raw = paths.REGISTRY_FILE.read_bytes()
            (tmp / "registry.yaml").write_bytes(raw)
            _add_manifest_file(manifest, "registry.yaml", len(raw), _sha256(raw))

        # --- 数据库 ---
        #   ★ 只在勾了 hub.db 时才快照。但即使没勾，
        #     各模块的**表**也在这个库里 → 按服务的表前缀做「部分还原」标记，
        #     还原时据此只还原对应表的行。
        db_tables_for_services = [
            bsvc.BY_KEY[k]["table_prefix"] for k in svc_keys
            if k in bsvc.BY_KEY and bsvc.BY_KEY[k]["restore"] == "db"
            and bsvc.BY_KEY[k]["table_prefix"] is not None
        ]
        if has("hub.db") or db_tables_for_services:
            db_dir = tmp / "db"
            db_dir.mkdir(parents=True, exist_ok=True)
            src = paths.DB_FILE
            if src.exists():
                raw = _sqlite_snapshot(src)
                (db_dir / "hub.db").write_bytes(raw)
                _add_manifest_file(manifest, "db/hub.db", len(raw), _sha256(raw))
                manifest["db_tables"] = db_tables_for_services
        if progress:
            progress("数据库已快照")

        # --- 配置 ---
        cfg_dir = tmp / "config"
        cfg_dir.mkdir(parents=True, exist_ok=True)
        settings = db.all_settings()
        safe = _strip_secrets(settings)
        cfg_raw = json.dumps(safe, ensure_ascii=False, indent=2).encode("utf-8")
        (cfg_dir / "settings.json").write_bytes(cfg_raw)
        _add_manifest_file(manifest, "config/settings.json", len(cfg_raw),
                           _sha256(cfg_raw))

        # --- 密钥（可选）---
        if include_secrets:
            envs = _collect_env_secrets()
            if envs:
                s_raw = json.dumps(
                    {"env": envs,
                     "note": "★ 明文密钥。仅在你自己完全信任的机器间迁移时使用。"},
                    ensure_ascii=False, indent=2).encode("utf-8")
                (cfg_dir / "secrets.json").write_bytes(s_raw)
                _add_manifest_file(manifest, "config/secrets.json", len(s_raw),
                                   _sha256(s_raw))
                manifest["stats"]["secret_count"] = len(envs)
        if progress:
            progress(f"配置已收集（密钥 {'已带' if include_secrets else '已剥离'}）")

        # --- 模块源码（各服务自己的 code_dirs）---
        code_dirs: list[str] = []
        for k in svc_keys:
            s = bsvc.BY_KEY.get(k)
            if not s:
                continue
            for d in s["code_dirs"]:
                if d not in code_dirs:
                    code_dirs.append(d)
        # ★ hub.modules 是「全部源码」的总开关 —— 它包含其它模块的 code_dirs，
        #   避免重复收集（同一个文件进两次 → manifest 里重复登记）
        if "hub.modules" in svc_set:
            code_dirs = ["hub/modules"]
        for d in code_dirs:
            src = paths.ROOT / d
            if not src.exists():
                continue
            prefix = d if d.startswith("hub/") else d
            n = _collect_dir(src, tmp, prefix, manifest,
                             skip_dirs=("__pycache__", ".venv", "node_modules",
                                        ".git", ".DS_Store"))
            manifest["stats"].setdefault("module_files", 0)
            manifest["stats"]["module_files"] += n
        if progress:
            progress(f"模块源码已收集（{manifest['stats'].get('module_files', 0)} 个文件）")

        # --- 各服务的数据目录 ---
        data_dir_count = 0
        seen_data_dirs: set[str] = set()
        for k in svc_keys:
            s = bsvc.BY_KEY.get(k)
            if not s:
                continue
            for d in list(s["data_dirs"]) + list(s["asset_dirs"]):
                if d in seen_data_dirs:
                    continue
                seen_data_dirs.add(d)
                src = paths.ROOT / d
                if not src.exists():
                    continue
                n = _collect_dir(src, tmp, d, manifest,
                                 skip_dirs=("__pycache__", ".venv", "node_modules",
                                            ".git", ".DS_Store"))
                data_dir_count += n
            # 外部目录（~/.manju/projects 等）
            for ad in s["abs_dirs"]:
                src = Path(ad).expanduser()
                if not src.exists():
                    continue
                prefix = "external/" + ad.strip("~/").replace("/", "_").rstrip("_")
                n = _collect_dir(src, tmp, prefix, manifest,
                                 skip_dirs=("__pycache__", ".venv", "node_modules",
                                            ".git", ".DS_Store"))
                data_dir_count += n
        manifest["stats"]["data_files"] = data_dir_count
        if progress:
            progress(f"服务数据已收集（{data_dir_count} 个文件）")

        # --- 工作台自身前端（hub.web 服务已包含，这里不重复）---
        if has("hub.web"):
            web_dir = paths.ROOT / "hub" / "web"
            if web_dir.exists():
                for f in _iter_files(web_dir):
                    rel = f"hub-web/{f.relative_to(web_dir)}"
                    dest = tmp / rel
                    dest.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(f, dest)
                    _add_manifest_file(manifest, rel, f.stat().st_size,
                                       _sha256_file(f))
                manifest["stats"]["hub_web_files"] = len(
                    [x for x in manifest["files"] if x["path"].startswith("hub-web/")])

        # --- 在线模型配置（真正要带走的东西）---
        ai_cfg = db.get_setting("ai")
        if ai_cfg:
            try:
                parsed = json.loads(ai_cfg) if isinstance(ai_cfg, str) else ai_cfg
            except Exception:
                parsed = {"raw": ai_cfg}
            mc = {
                "note": "★ 在线模型配置。还原后只要环境里有对应的 API 密钥即可直接用。",
                "config": parsed,
            }
            mc_raw = json.dumps(mc, ensure_ascii=False, indent=2).encode("utf-8")
            (tmp / "model-config.json").write_bytes(mc_raw)
            _add_manifest_file(manifest, "model-config.json", len(mc_raw),
                               _sha256(mc_raw))
            provs = (parsed or {}).get("providers", []) if isinstance(parsed, dict) else []
            manifest["stats"]["online_providers"] = len(provs)
            manifest["stats"]["online_route"] = (parsed or {}).get("route") if isinstance(parsed, dict) else None

        # --- 本地模型清单（★ 只记清单，不打包权重）---
        if has("models.manifest"):
            m_dir = tmp / "models"
            m_dir.mkdir(parents=True, exist_ok=True)
            entries: list[dict[str, Any]] = []
            for rel_dir in _MODEL_SEARCH_PATHS:
                base = paths.ROOT / rel_dir
                if not base.exists():
                    continue
                for f in _iter_files(base, max_bytes=0):
                    entries.append({
                        "name": f.relative_to(base).as_posix(),
                        "source": rel_dir,
                        "size": f.stat().st_size,
                        "sha256": _sha256_file(f),
                    })
            hf = Path.home() / _HF_CACHE_SUBDIR
            if hf.exists():
                for f in _iter_files(hf, max_bytes=0):
                    entries.append({
                        "name": f.relative_to(hf).as_posix(),
                        "source": "huggingface",
                        "size": f.stat().st_size,
                        "sha256": _sha256_file(f),
                    })
            _META_PREFIX = (".check_for_", ".agent_harnesses", ".locks")
            entries = [e for e in entries
                       if not e["name"].startswith(_META_PREFIX)
                       and "/.locks/" not in e["name"]]
            grouped: dict[str, dict[str, Any]] = {}
            for e in entries:
                key = f"{e['source']}::{e['name'].split('/')[0]}"
                g = grouped.setdefault(key, {
                    "source": e["source"], "name": e["name"].split("/")[0],
                    "files": 0, "bytes": 0, "sample": [],
                })
                g["files"] += 1
                g["bytes"] += e["size"]
                if len(g["sample"]) < 3:
                    g["sample"].append(e["name"].split("/")[-1])
            models_list = sorted(grouped.values(), key=lambda x: -x["bytes"])
            m_raw = json.dumps({
                "note": ("★ 本地模型清单 —— **不含权重**。"
                         "本地模型与设备绑定（MLX 需 Apple Silicon / CUDA 需 N 卡 / "
                         "量化格式各机不同），请在目标机器上按此清单重新下载。"),
                "total_bytes": sum(x["bytes"] for x in models_list),
                "models": models_list,
            }, ensure_ascii=False, indent=2).encode("utf-8")
            (m_dir / "manifest.json").write_bytes(m_raw)
            _add_manifest_file(manifest, "models/manifest.json", len(m_raw),
                               _sha256(m_raw))
            manifest["models"] = models_list
            manifest["stats"]["local_model_count"] = len(models_list)
            manifest["stats"]["local_model_bytes"] = sum(x["bytes"] for x in models_list)
        if progress:
            progress(f"模型信息已收集（在线 {manifest['stats'].get('online_providers', 0)} 个 / "
                     f"本地清单 {manifest['stats'].get('local_model_count', 0)} 条）")

        # --- ★ 还原脚本（放进包里）---
        if include_scripts:
            _pack_script_bundle(tmp, manifest)
            if progress:
                progress("还原脚本已放进包里（双击即还原）")

        # --- 打包（临时目录 → 原子替换）---
        if progress:
            progress("正在压缩…")
        tmp_zip = pack_tmp / filename
        with zipfile.ZipFile(tmp_zip, "w", zipfile.ZIP_DEFLATED,
                             compresslevel=6, allowZip64=True) as zf:
            for f in sorted(tmp.rglob("*")):
                if f.is_file():
                    zf.write(f, f.relative_to(tmp))
                    if progress and f.suffix in (".zip", ".db"):
                        progress(f"压缩中… {f.name}")

        # manifest 要带上最终的 stats → 重写一次（先删旧的再写）
        manifest["stats"]["package_bytes_estimate"] = tmp_zip.stat().st_size
        manifest["stats"]["elapsed_sec"] = round(time.time() - t0, 1)
        manifest["stats"]["services_count"] = len(svc_keys)
        manifest["stats"]["services"] = svc_keys
        with zipfile.ZipFile(tmp_zip, "a", zipfile.ZIP_DEFLATED) as zf:
            zf.writestr("manifest.json",
                        json.dumps(manifest, ensure_ascii=False, indent=2))

        size = tmp_zip.stat().st_size
        manifest["stats"]["package_bytes"] = size

        # ★ 原子替换：写好了才 rename 进 backups/
        out_path.parent.mkdir(parents=True, exist_ok=True)
        os.replace(tmp_zip, out_path)

        db.execute(
            "INSERT INTO hub_backups (ts, filename, size_bytes, files, kind, note) "
            "VALUES (?,?,?,?,?,?)",
            (_now(), filename, size, len(manifest["files"]), "manual", note or "手动备份"),
        )
        db.log_event(f"已创建备份：{filename}（{size} 字节，{len(svc_keys)} 个服务）",
                     category="backup")

        # ★ 自动清理：保留期可配（默认 3 天），且至少留 keep_min 个
        keep_days = int(db.get_setting("backup.keep_days", 3) or 3)
        keep_min = int(db.get_setting("backup.keep_min", 3) or 3)
        pruned = cleanup_backups(keep_days=keep_days, keep_min=keep_min)

        return {
            "ok": True,
            "filename": filename,
            "path": str(out_path),
            "size_bytes": size,
            "files": len(manifest["files"]),
            "stats": manifest["stats"],
            "created_at": manifest["created_at"],
            "services": svc_keys,
            "has_restore_script": include_scripts,
            "pruned": {"removed_count": pruned["removed_count"],
                       "freed_bytes": pruned["freed_bytes"]},
        }
    except Exception as e:
        out_path.unlink(missing_ok=True)
        db.log_event(f"备份失败：{e}", level="error", category="backup")
        raise
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
        shutil.rmtree(pack_tmp, ignore_errors=True)
'''

s = s[:m.start()] + new_fn + s[m.end():]

# ═══════════════════════════════════════════════════════════════
# 四、restore_backup 支持按服务还原
# ═══════════════════════════════════════════════════════════════
old_restore_sig = '''def restore_backup(
    filename: str,
    keep_rollback: bool = True,
    scope: str = "all",
    restore_secrets: bool = False,
    progress: Any = None,
) -> dict[str, Any]:'''
new_restore_sig = '''def restore_backup(
    filename: str,
    keep_rollback: bool = True,
    scope: str = "all",
    restore_secrets: bool = False,
    progress: Any = None,
    services: Any = None,
) -> dict[str, Any]:'''
assert old_restore_sig in s, "restore_backup 签名没找到"
s = s.replace(old_restore_sig, new_restore_sig, 1)

# 在 restore_backup 内部：解析 services + 只还原对应表的行
old_db_restore = '''        restored: list[str] = []

        # --- 数据库 ---
        dbfile = tmp / "db" / "hub.db"
        if dbfile.exists():
            paths.ensure_dirs()
            for suffix in ("", "-wal", "-shm"):
                old = Path(str(paths.DB_FILE) + suffix)
                if old.exists():
                    old.unlink(missing_ok=True)
            shutil.copy2(dbfile, paths.DB_FILE)
            restored.append("db/hub.db")
            if progress:
                progress("数据库已还原")'''
new_db_restore = '''        restored: list[str] = []

        # --- 数据库 ---
        #   ★ 支持**按服务部分还原**：services 指定了要还原哪些表，
        #     就只把那些表的数据搬过去，其它表保留当前的数据。
        dbfile = tmp / "db" / "hub.db"
        want_tables: list[str] | None = None
        if services:
            try:
                svc_keys = bsvc.resolve_keys(services)
            except ValueError as e:
                raise ValueError(str(e)) from None
            prefixes = [
                bsvc.BY_KEY[k]["table_prefix"] for k in svc_keys
                if k in bsvc.BY_KEY and bsvc.BY_KEY[k]["restore"] == "db"
                and bsvc.BY_KEY[k]["table_prefix"] is not None
            ]
            # ★ 空前缀 = 全部表
            if "" in prefixes:
                want_tables = None
            else:
                want_tables = prefixes
            manifest["restored_services"] = svc_keys
        if dbfile.exists():
            paths.ensure_dirs()
            if want_tables is None:
                for suffix in ("", "-wal", "-shm"):
                    old = Path(str(paths.DB_FILE) + suffix)
                    if old.exists():
                        old.unlink(missing_ok=True)
                shutil.copy2(dbfile, paths.DB_FILE)
                restored.append("db/hub.db")
                if progress:
                    progress("数据库已还原")
            else:
                n = _restore_selected_tables(dbfile, want_tables)
                restored.append(f"db/hub.db（部分还原 {n} 张表）")
                if progress:
                    progress(f"数据库已按服务部分还原（{n} 张表）")'''
assert old_db_restore in s, "数据库还原段没找到"
s = s.replace(old_db_restore, new_db_restore, 1)

# 在 restore_backup 之前插入 _restore_selected_tables
anchor = "def restore_backup(\n"
helper = '''def _restore_selected_tables(src_db: Path, prefixes: list[str]) -> int:
    """★ 只把**指定表**的数据从备份库搬进当前库（部分还原）。

    原理：把当前库当目标，把备份库里那些表的数据 INSERT 进去。
    其它表**原样不动** —— 用户没勾的服务，数据不会丢。
    """
    copied = 0
    try:
        src = sqlite3.connect(f"file:{src_db}?mode=ro", uri=True)
    except Exception:
        return 0
    try:
        dst = sqlite3.connect(str(paths.DB_FILE))
        try:
            src_tables = [r[0] for r in src.execute(
                "SELECT name FROM sqlite_master WHERE type='table' "
                "AND name NOT LIKE 'sqlite_%'")]
            for t in src_tables:
                if not any(t.startswith(p) for p in prefixes):
                    continue
                try:
                    rows = src.execute(f'SELECT * FROM "{t}"').fetchall()
                    if not rows:
                        continue
                    cols = len(rows[0])
                    ph = ",".join("?" * cols)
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


'''
idx = s.index(anchor)
s = s[:idx] + helper + s[idx:]

# 还原结果里带上服务信息
old_ret = '''        return {
            "ok": True,
            "scope": scope,
            "restored": restored,
            "rollback": rollback.get("filename"),
            "secrets_imported": bool(scope == "full" and restore_secrets),
        }'''
new_ret = '''        return {
            "ok": True,
            "scope": scope,
            "restored": restored,
            "rollback": rollback.get("filename"),
            "secrets_imported": bool(scope == "full" and restore_secrets),
            "services": manifest.get("restored_services"),
            "partial_db": want_tables is not None,
        }'''
assert old_ret in s, "restore 返回段没找到"
s = s.replace(old_ret, new_ret, 1)

# ═══════════════════════════════════════════════════════════════
# 五、restore_from_path 支持 services
# ═══════════════════════════════════════════════════════════════
old_rfp = '''def restore_from_path(
    zip_path: str,
    scope: str = "all",
    restore_secrets: bool = False,
    keep_rollback: bool = True,
    import_into_backup_dir: bool = True,
    progress: Any = None,
) -> dict[str, Any]:'''
new_rfp = '''def restore_from_path(
    zip_path: str,
    scope: str = "all",
    restore_secrets: bool = False,
    keep_rollback: bool = True,
    import_into_backup_dir: bool = True,
    progress: Any = None,
    services: Any = None,
) -> dict[str, Any]:'''
assert old_rfp in s, "restore_from_path 签名没找到"
s = s.replace(old_rfp, new_rfp, 1)

old_call = '''    result = restore_backup(filename, keep_rollback=keep_rollback, scope=scope,
                            restore_secrets=restore_secrets, progress=progress)
    result["source_path"] = str(p)
    return result'''
new_call = '''    result = restore_backup(filename, keep_rollback=keep_rollback, scope=scope,
                            restore_secrets=restore_secrets, progress=progress,
                            services=services)
    result["source_path"] = str(p)
    return result'''
assert old_call in s, "restore_from_path 调用段没找到"
s = s.replace(old_call, new_call, 1)

# ═══════════════════════════════════════════════════════════════
# 六、list_backups：读包里的 services + 清理 .tmp-pack-*
# ═══════════════════════════════════════════════════════════════
old_list = '''    for b in out:
        try:
            with zipfile.ZipFile(paths.BACKUP_DIR / b["filename"], "r") as zf:
                if "manifest.json" in zf.namelist():
                    m = json.loads(zf.read("manifest.json"))
                    b["includes"] = m.get("includes", {})
                    b["manifest_version"] = m.get("version", 1)
        except Exception:
            b["includes"] = b.get("includes") or {}
    return out'''
new_list = '''    for b in out:
        try:
            with zipfile.ZipFile(paths.BACKUP_DIR / b["filename"], "r") as zf:
                if "manifest.json" in zf.namelist():
                    m = json.loads(zf.read("manifest.json"))
                    b["includes"] = m.get("includes", {})
                    b["manifest_version"] = m.get("version", 1)
                    # ★ 这个包带了哪些服务（勾选式备份的清单）
                    b["services"] = m.get("services", [])
                    b["has_restore_script"] = any(
                        n in zf.namelist() for n in
                        (RESTORE_SCRIPT_NAME, RESTORE_CMD_NAME))
        except Exception:
            b["includes"] = b.get("includes") or {}
            b.setdefault("services", [])
            b.setdefault("has_restore_script", False)
    # ★ 备份目录总体积（用户要知道占多少盘）
    total = 0
    for p in paths.BACKUP_DIR.glob("*.zip"):
        try:
            total += p.stat().st_size
        except OSError:
            pass
    for b in out:
        b["dir_total_bytes"] = total
        b["dir_count"] = len(list(paths.BACKUP_DIR.glob("*.zip")))
    return out'''
assert old_list in s, "list_backups 段没找到"
s = s.replace(old_list, new_list, 1)

# ═══════════════════════════════════════════════════════════════
# 七、inspect_backup：显示服务清单 + 包内结构
# ═══════════════════════════════════════════════════════════════
old_inspect = '''    return {
        "filename": filename,
        "size_bytes": p.stat().st_size,
        "files": files,
        "created_at": manifest.get("created_at"),
        "note": manifest.get("note", ""),
        "includes": manifest.get("includes", {}),
        "version": manifest.get("version"),
        "stats": manifest.get("stats", {}),
        "breakdown": {k: {"files": by_top[k], "bytes": bytes_by_top[k]} for k in by_top},
    }'''
new_inspect = '''    return {
        "filename": filename,
        "size_bytes": p.stat().st_size,
        "files": files,
        "created_at": manifest.get("created_at"),
        "note": manifest.get("note", ""),
        "includes": manifest.get("includes", {}),
        "version": manifest.get("version"),
        "stats": manifest.get("stats", {}),
        "breakdown": {k: {"files": by_top[k], "bytes": bytes_by_top[k]} for k in by_top},
        # ★ 这个包带了哪些服务
        "services": manifest.get("services", []),
        "service_detail": bsvc.describe_manifest_services(manifest),
        # ★ 包内的顶层结构（还原脚本在不在里面）
        "entries": names[:400],
        "entry_count": len(names),
        "has_restore_script": RESTORE_SCRIPT_NAME in names,
        "has_double_click": RESTORE_CMD_NAME in names or RESTORE_BAT_NAME in names,
    }'''
assert old_inspect in s, "inspect_backup 返回段没找到"
s = s.replace(old_inspect, new_inspect, 1)

# ═══════════════════════════════════════════════════════════════
# 八、validate_zip_package：加 services 预览
# ═══════════════════════════════════════════════════════════════
old_val = '''    return {
        "ok": True,
        "filename": path.name,
        "size_bytes": size,
        "entries": len(names),
        "manifest": manifest,
    }'''
new_val = '''    return {
        "ok": True,
        "filename": path.name,
        "size_bytes": size,
        "entries": len(names),
        "manifest": manifest,
        "services": manifest.get("services", []),
        "service_detail": bsvc.describe_manifest_services(manifest),
        "has_restore_script": RESTORE_SCRIPT_NAME in names,
        "has_double_click": RESTORE_CMD_NAME in names or RESTORE_BAT_NAME in names,
        "top_level": sorted({n.split("/")[0] for n in names})[:60],
    }'''
assert old_val in s, "validate_zip_package 返回段没找到"
s = s.replace(old_val, new_val, 1)

BK.write_text(s, encoding="utf-8")
print(f"OK  backup.py: {orig_len} -> {len(s)} chars (+{len(s)-orig_len})")
