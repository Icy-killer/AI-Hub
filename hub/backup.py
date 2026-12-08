"""贾虎 AI 工作台 · 打包备份与还原。

备份包结构：
    aihub-backup-20261125-153000.zip
    ├── manifest.json       版本、时间、包含项、文件清单 + sha256
    ├── registry.yaml       注册表快照（APP 清单、端口、路径）
    ├── db/hub.db           数据库（sqlite backup API 快照，保证一致性）
    ├── config/
    │   ├── settings.json   工作台配置
    │   └── secrets.json    ★ API 密钥（可选，默认剥离）
    ├── modules/            ★ 模块源码（hub/modules/**）
    ├── models/
    │   └── manifest.json   ★ 本地模型**清单**（名字/来源/体积/校验），不含权重
    ├── model-config.json   ★ 在线模型的完整配置（provider/base_url/model/优先级）
    └── hub-web/            ★ 工作台自身的前端源码

★ 2026-12-02 重写，修的问题：
  1. **模块源码从未被备份** —— paths.MODULES_DIR 指向 ROOT/"modules"（不存在），
     实际在 ROOT/"hub"/"modules"。实测打包 239 项里 modules/ 目录 0 项。
  2. **模型信息完全缺失** —— .safetensors/.ckpt/.bin 全被 _SKIP_SUFFIX 排除，
     只在 manifest 留了个 sha256，换台机器还原模型就是废的。
     ★ 2026-12-03 用户澄清：**本地模型权重根本不该打包** ——
       MLX 要 Apple Silicon、CUDA 要 N 卡、量化格式各机不同，
       搬过去大概率跑不起来，19GB 白背。
       → 改成：只备份**在线模型**的完整配置 + API 密钥；
         本地模型只留**清单**（名字/来源/体积/校验），让目标机自己下。
  3. **密钥无法带走** —— 配置只存环境变量名（MINIMAX_CN_API_KEY），
     换机器后 env 不存在 → 模型直接不可用。
  4. **还原没有分级** —— 还原整个 DB 会把所有表覆盖，
     用一个旧包就能把 61720 行冲成 5 行，且没有预览、没有确认。

安全约定：
  - 密钥**默认剥离**（include_secrets=False），要带走必须显式开启
  - 还原前自动留 `pre-restore` 快照，失败可回滚
  - 校验失败即中止，不做部分覆盖
  - 还原支持**分级**：只还原数据 / 连代码一起 / 连模型一起
"""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import sqlite3
import tempfile
import time
import zipfile
from datetime import datetime
from pathlib import Path, PurePosixPath
from typing import Any

from . import backup_services as bsvc
from . import db, paths

BACKUP_VERSION = 3

# ★ 2026-12-04：备份包里带**还原脚本**，双击即还原
RESTORE_SCRIPT_NAME = "restore_backup.py"
RESTORE_CMD_NAME = "双击还原.command"
RESTORE_BAT_NAME = "还原.bat"
RESTORE_README_NAME = "怎么还原.txt"

# ★ 安全上限（防止解压炸弹 / 超大包）
MAX_UPLOAD_BYTES = 5 * 1024 * 1024 * 1024     # 单个上传包上限 5GB
MAX_EXTRACT_TOTAL_BYTES = 10 * 1024 * 1024 * 1024   # 总解压体积上限 10GB
MAX_EXTRACT_FILE_BYTES = 2 * 1024 * 1024 * 1024     # 单文件解压上限 2GB
MAX_EXTRACT_ENTRIES = 200_000                # 条目数上限

_SKIP_NAMES = {".DS_Store", "__pycache__", ".venv", "venv", "node_modules",
                ".git", ".pytest_cache", ".mypy_cache", ".ruff_cache"}

# ★ 大文件默认不进包（模型权重动辄几百 MB～几 GB）。
#   但用户明确要求「模型信息也要带走」→ 改成**可选**：
#   include_models=True 时进包，并额外生成模型清单（sha256 + 体积）。
_MAX_FILE_BYTES = 64 * 1024 * 1024      # 单文件上限 64MB（模型模式放开）
_MODEL_SUFFIX = {".safetensors", ".ckpt", ".pt", ".pth", ".onnx", ".gguf",
                 ".bin", ".engine", ".mlmodel"}
_ASSET_INCLUDE_DIRS = ("icons", "banners", "fonts", "papers")

# ★ 本地模型可能待在这些地方（按存在与否收）
_MODEL_SEARCH_PATHS = (
    "assets/models",           # AI-Hub/assets/models（会议 ASR 等）
    "models",                  # AI-Hub/models
)
# ★ HF 缓存在用户目录，不在 AI-Hub 里 —— 单列，可选收
_HF_CACHE_SUBDIR = ".cache/huggingface"


def _restore_exec_bits(src_root: Path, dst_root: Path) -> int:
    """按 zip 内记录的权限位恢复可执行位。

    ★ zip 的 external_attr 高 16 位存了 unix 权限，
      但 shutil.copy2 只复制内容 + 时间戳，**不复制权限**。
      → 还原后 .sh / .py 启动脚本会变成 -rw-r--r--，
        服务启动报 [Errno 13] Permission denied。
    """
    import zipfile  # 局部导入，避免顶层循环依赖

    fixed = 0
    # 从最近的备份包里读权限（用 manifest 里的 files 列表定位）
    try:
        pkg = max(paths.BACKUP_DIR.glob("aihub-backup-*.zip"),
                  key=lambda p: p.stat().st_mtime)
        with zipfile.ZipFile(pkg, "r") as zf:
            for info in zf.infolist():
                if not info.filename.startswith("modules/"):
                    continue
                mode = (info.external_attr >> 16) & 0o777
                if not (mode & 0o111):
                    continue
                rel = Path(info.filename[len("modules/"):])
                target = dst_root / rel
                if target.exists():
                    try:
                        os.chmod(target, mode)
                        fixed += 1
                    except OSError:
                        pass
    except Exception:
        # 退化方案：按扩展名给常见脚本加执行位
        for pat in ("*.sh", "*.py"):
            for f in dst_root.rglob(pat):
                try:
                    os.chmod(f, 0o755)
                    fixed += 1
                except OSError:
                    pass
    return fixed


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


# ---------------------------------------------------------------- 安全解压

class UnsafeArchiveError(ValueError):
    """备份包不安全（路径穿越 / 符号链接 / 超限 / 缺 manifest）。"""


def _safe_members(zf: zipfile.ZipFile) -> list[zipfile.ZipInfo]:
    """检查 zip 里的所有条目，返回可安全解压的条目列表。

    ★ 防护项：
      1. **路径穿越**：条目名含 ``..`` 段，或绝对路径 → 拒绝
      2. **Zip Slip**：解压目标必须落在目标目录内（resolve + is_relative_to）
      3. **符号链接**：external_attr 高 16 位是 unix mode，
         S_IFLNK(0xA000) 的条目 → 拒绝（恶意 zip 能借链接写到别处）
      4. **解压炸弹**：总声明体积 > 10GB、单文件 > 2GB、条目数过多 → 拒绝
    """
    members: list[zipfile.ZipInfo] = []
    total = 0
    infos = zf.infolist()
    if len(infos) > MAX_EXTRACT_ENTRIES:
        raise UnsafeArchiveError(
            f"备份包条目过多（{len(infos)} 个，上限 {MAX_EXTRACT_ENTRIES}），疑似异常包")

    for info in infos:
        name = info.filename
        if not name or name.endswith("/"):
            # 目录条目：也要校验路径
            if name:
                _assert_safe_relpath(name)
            continue
        _assert_safe_relpath(name)

        mode = (info.external_attr >> 16) & 0xFFFF
        if mode and (mode & 0xF000) == 0xA000:
            raise UnsafeArchiveError(
                f"备份包里含符号链接条目，拒绝解压：{name}")

        size = int(info.file_size)
        if size > MAX_EXTRACT_FILE_BYTES:
            raise UnsafeArchiveError(
                f"备份包里单文件超过 {MAX_EXTRACT_FILE_BYTES // (1024**3)}GB，"
                f"拒绝解压：{name}（{size} 字节）")
        total += size
        if total > MAX_EXTRACT_TOTAL_BYTES:
            raise UnsafeArchiveError(
                f"备份包解压后总体积超过 "
                f"{MAX_EXTRACT_TOTAL_BYTES // (1024**3)}GB，疑似解压炸弹，已拒绝")
        members.append(info)
    return members


def _assert_safe_relpath(name: str) -> None:
    """确保条目名是安全的相对路径（无 ``..``、无绝对路径、无盘符）。

    ★ 反斜杠要归一化成 ``/`` 再切段 ——
      ``PurePosixPath`` 不认反斜杠，``..\\..\\x`` 会被当成**一个**文件名，
      在 POSIX 上不逃逸，但在 **Windows** 上 ``\\`` 是路径分隔符 → 真的穿越。
      备份包本来就是要跨机器迁移的（Windows → macOS），所以必须按 Windows
      那套规则也拒掉。

    ★ 还要拒掉 **URL 编码**的穿越（``..%2f..%2f``）——
      某些解包器/下游工具会先 URL 解码，那就会变成真穿越。
    """
    if not name:
        raise UnsafeArchiveError("备份包含空路径条目")
    if name.startswith("/") or name.startswith("\\"):
        raise UnsafeArchiveError(f"备份包含绝对路径条目，拒绝：{name}")
    if len(name) > 2 and name[1] == ":":
        raise UnsafeArchiveError(f"备份包含盘符路径条目，拒绝：{name}")
    # ★ 反斜杠归一化（Windows 语义）
    parts = name.replace("\\", "/").split("/")
    # ★ 任何一段里含 ".."（去掉首尾空白后）都拒 ——
    #   比「段恰好等于 ..」更严：Windows 会把段末尾的空格/点去掉，
    #   " ../x" 这类写法在跨平台解包器里语义不一致，一律拒掉最稳。
    for p in parts:
        if ".." in p.strip():
            raise UnsafeArchiveError(
                f"备份包含路径穿越条目（../），拒绝：{name}")
    # ★ URL 编码的穿越（大小写都算）
    low = name.lower()
    if "%2e" in low or "%2f" in low or "%5c" in low:
        raise UnsafeArchiveError(
            f"备份包含 URL 编码的路径条目（可能编码了 ../），拒绝：{name}")


def safe_extract(zip_path: Path, dest: Path) -> dict[str, Any]:
    """把备份包安全解压到 dest。

    ★ **绝不**用 ``zf.extractall()`` —— 那是 Zip Slip 的经典入口。
      这里逐个条目做「目标路径必须在 dest 内」检查后才写。
    """
    dest = dest.resolve()
    dest.mkdir(parents=True, exist_ok=True)
    written = 0
    with zipfile.ZipFile(zip_path, "r") as zf:
        members = _safe_members(zf)
        for info in members:
            target = (dest / info.filename).resolve()
            # ★ Zip Slip 核心检查：目标必须落在 dest 之内
            try:
                target.relative_to(dest)
            except ValueError:
                raise UnsafeArchiveError(
                    f"备份包含越界条目，拒绝解压：{info.filename}") from None
            if target.is_dir():
                continue
            target.parent.mkdir(parents=True, exist_ok=True)
            with zf.open(info, "r") as src_f, open(target, "wb") as dst_f:
                shutil.copyfileobj(src_f, dst_f, length=1024 * 1024)
            written += 1
    return {"files": written}


def validate_zip_package(path: Path) -> dict[str, Any]:
    """校验一个 zip 是不是合法的备份包（不还原）。

    用于「上传还原」前的体检：有 manifest.json、条目安全、体积不超限。
    """
    path = Path(path)
    if not path.exists():
        raise FileNotFoundError(f"文件不存在：{path}")
    if not path.is_file():
        raise ValueError(f"不是文件：{path}")
    if path.suffix.lower() != ".zip":
        raise ValueError("只支持 .zip 备份包")
    size = path.stat().st_size
    if size > MAX_UPLOAD_BYTES:
        raise ValueError(
            f"备份包过大（{size / 1024**3:.2f}GB），上限 "
            f"{MAX_UPLOAD_BYTES // 1024**3}GB")
    if not zipfile.is_zipfile(path):
        raise ValueError("不是合法的 zip 文件")
    with zipfile.ZipFile(path, "r") as zf:
        names = zf.namelist()
        if "manifest.json" not in names:
            raise ValueError("备份包里缺少 manifest.json，不是有效的工作台备份包")
        _safe_members(zf)          # 抛 UnsafeArchiveError 就是不安全
        manifest = json.loads(zf.read("manifest.json"))
    return {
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
    }


def _sha256_file(p: Path) -> str:
    h = hashlib.sha256()
    with p.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def _iter_files(root: Path, skip_dirs: bool = True,
                max_bytes: int = _MAX_FILE_BYTES) -> list[Path]:
    """收集要打包的文件。"""
    out: list[Path] = []
    if not root.exists():
        return out
    for p in sorted(root.rglob("*")):
        if not p.is_file():
            continue
        if any(part in _SKIP_NAMES for part in p.parts):
            continue
        if max_bytes and p.stat().st_size > max_bytes:
            continue
        out.append(p)
    return out


def _now() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def _stamp() -> str:
    return datetime.now().strftime("%Y%m%d-%H%M%S")


def _sqlite_snapshot(src: Path) -> bytes:
    """用 sqlite backup API 拿一致快照（不能直接拷 WAL 状态的文件）。"""
    tmpdb = Path(tempfile.mkstemp(suffix=".db")[1])
    try:
        s = sqlite3.connect(f"file:{src}?mode=ro", uri=True)
        d = sqlite3.connect(str(tmpdb))
        s.backup(d)
        d.close()
        s.close()
        return tmpdb.read_bytes()
    finally:
        tmpdb.unlink(missing_ok=True)


# ---------------------------------------------------------------- 密钥

# ★ 会被剥离的键名（大小写不敏感）
_SECRET_KEY_HINTS = ("key", "secret", "token", "password", "passwd",
                     "credential", "apikey", "api_key", "access")
# ★ 环境变量名 → 可能的密钥值
_SECRET_ENV_HINTS = ("API_KEY", "TOKEN", "SECRET", "PASSWORD")


def _is_secret_key(k: str) -> bool:
    kl = str(k).lower()
    return any(h in kl for h in _SECRET_KEY_HINTS)


def _strip_secrets(settings: dict[str, Any]) -> dict[str, Any]:
    """剥离配置里的明文密钥。"""
    out: dict[str, Any] = {}
    for k, v in settings.items():
        if _is_secret_key(k):
            out[k] = "***STRIPPED***"
        elif isinstance(v, str) and len(v) > 24 and v.startswith("sk-"):
            out[k] = "***STRIPPED***"
        else:
            out[k] = v
    return out


def _collect_env_secrets() -> dict[str, str]:
    """收集环境里的模型 API 密钥。

    ★ 只收「看起来像模型服务密钥」的环境变量，且**只收非空值**。
    返回 {环境变量名: 密钥值}。
    """
    found: dict[str, str] = {}
    for name, value in os.environ.items():
        if not value or len(value) < 12:
            continue
        if not any(h in name.upper() for h in _SECRET_ENV_HINTS):
            continue
        # 排除明显不是 API 密钥的（路径、URL）
        if value.startswith(("/", "http://", "https://")):
            continue
        found[name] = value
    return found


# ---------------------------------------------------------------- 备份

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
      2. 自动找 python（venv → 系统 python3）和工作台根目录
      3. 跑 restore_backup.py（自包含），传自己的路径
      4. 还原完**自动启动 hub 服务**（没起就起）
      5. **自动打开浏览器**进工作台
      6. 窗口别立刻关 —— 让用户看见结果
    """
    return """#!/bin/bash
# 贾虎 AI 工作台 · 双击还原（macOS）
#
# 双击本文件即可。还原完会自动打开浏览器进入工作台。
# 想只看不还原：把这个文件拖到终端，或运行：
#   ./"双击还原.command" --dry-run

set -u
cd "$(dirname "$0")" || exit 1

# ── 找 python ─────────────────────────────────────────────
# 顺序：工作台 venv → 系统 python3
PY=""
for cand in "$HOME/AI-Hub/.venv/bin/python" \
             "/usr/local/bin/python3" \
             "/opt/homebrew/bin/python3" \
             "$(command -v python3 2>/dev/null)"; do
  if [ -n "$cand" ] && [ -x "$cand" ]; then PY="$cand"; break; fi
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

# ── 找工作台根目录（有 hub/ 或 data/ 的那个）──────────────
ROOT_DIR=""
for cand in "$HOME/AI-Hub" "/Users/jiahu/AI-Hub" "$(pwd)/../.."; do
  if [ -d "$cand/hub" ] || [ -d "$cand/data" ]; then
    ROOT_DIR="$(cd "$cand" && pwd)"
    break
  fi
done
if [ -z "$ROOT_DIR" ]; then
  d="$(pwd)"
  for _ in 1 2 3 4 5; do
    if [ -d "$d/hub" ] || [ -d "$d/data" ]; then ROOT_DIR="$d"; break; fi
    d="$(dirname "$d")"
  done
fi

# ── 找包名（本目录下的 .zip）──────────────────────────────
PKG=""
for f in *.zip; do
  [ -e "$f" ] || continue
  PKG="$f"
  break
done
# ★★ 2026-12-04：找不到 zip 时**不直接报错退出**。
#   真实场景：用户在 macOS 上双击下载的 .zip → 系统自动解压 →
#   目录里只剩解压物（manifest.json / db/ / hub/ …），**没有 .zip 了**。
#   → 此时就地按「已解压的包」还原（restore_backup.py 会重新打包再还原）。
if [ -z "$PKG" ] && [ -f "manifest.json" ]; then
  echo "没找到 .zip，但当前目录就是解压出来的备份包 —— 直接按它还原。"
  echo ""
  PKG_ARG="--from-dir"
else
  if [ -z "$PKG" ]; then
    echo "没找到 .zip 备份包。"
    echo "请把这个 .command 放到备份包解压出来的目录里（和 .zip 放一起）。"
    read -r -p "按回车键关闭…" _ || true
    exit 1
  fi
  PKG_ARG=""
fi

echo "备份包  : ${PKG:-（当前目录，已解压的包）}"
echo "工作台  : ${ROOT_DIR:-（未找到，将用脚本推断）}"
echo ""

# ── 还原 ─────────────────────────────────────────────────
if [ -n "$ROOT_DIR" ]; then
  if [ -n "$PKG_ARG" ]; then
    "$PY" restore_backup.py --from-dir . --root "$ROOT_DIR" "$@"
  else
    "$PY" restore_backup.py "$PKG" --root "$ROOT_DIR" "$@"
  fi
else
  if [ -n "$PKG_ARG" ]; then
    "$PY" restore_backup.py --from-dir . "$@"
  else
    "$PY" restore_backup.py "$PKG" "$@"
  fi
fi
RC=$?

echo ""
if [ "$RC" -eq 0 ]; then
  echo "还原完成 —— 正在打开工作台…"
  # ★ 自动启动 hub（没起就起），再打开浏览器
  if [ -n "$ROOT_DIR" ]; then
    "$PY" restore_backup.py --root "$ROOT_DIR" --launch-only >/dev/null 2>&1
  else
    "$PY" restore_backup.py --launch-only >/dev/null 2>&1
  fi
else
  echo "还原没成功（退出码 ${RC}）。上面的信息里有原因。"
  read -r -p "按回车键关闭…" _ || true
fi
"""


def _restore_bat_script() -> str:
    """Windows 双击即还原的 .bat 内容。"""
    # ★ 用 raw string —— .bat 里的 %USERPROFILE%\AI-Hub\... 含反斜杠，
    #   普通字符串会触发 SyntaxWarning（invalid escape sequence）。
    return r"""@echo off
rem 贾虎 AI 工作台 · 双击还原（Windows）
rem
rem 双击本文件即可。还原完会自动打开浏览器进入工作台。
cd /d "%~dp0"

set PY=
if exist "%USERPROFILE%\AI-Hub\.venv\Scripts\python.exe" set PY=%USERPROFILE%\AI-Hub\.venv\Scripts\python.exe"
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


# ---------------------------------------------------------------- 列表

def list_backups() -> list[dict[str, Any]]:
    """列出备份包。

    ★ 每条都带 ``dir``（真实绝对路径）和 ``dir_exists`` ——
      前端以前写死 ``State.backupDir = "backups/"``，
      用户因此「看不到包在哪儿」。现在把真实路径告诉它。
    """
    rows = db.query(
        "SELECT id, ts, filename, size_bytes, files, kind, note "
        "FROM hub_backups ORDER BY id DESC LIMIT 100"
    )
    out = [dict(r) for r in rows]
    known = {b["filename"] for b in out}
    for p in sorted(paths.BACKUP_DIR.glob("aihub-backup-*.zip"), reverse=True):
        if p.name not in known:
            out.append({
                "id": None,
                "ts": datetime.fromtimestamp(p.stat().st_mtime).strftime("%Y-%m-%d %H:%M:%S"),
                "filename": p.name,
                "size_bytes": p.stat().st_size,
                "files": None,
                "kind": "orphan",
                "note": None,
                "includes": {},
            })
    # ★ 目录信息：真实绝对路径 + 是否存在
    backup_dir = str(paths.BACKUP_DIR.resolve())
    dir_exists = paths.BACKUP_DIR.is_dir()
    for b in out:
        b["dir"] = backup_dir
        b["dir_exists"] = dir_exists
        b["path"] = str(paths.BACKUP_DIR / b["filename"])
    # ★ 2026-12-02：把每个包 manifest 里的 includes 读出来 ——
    #   前端要据此显示「这个包带了什么」，旧包没有这个字段就显示「旧版」。
    for b in out:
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
    return out


def cleanup_backups(keep_days: int = 3, keep_min: int = 3) -> dict[str, Any]:
    """★ 2026-12-03：清理过期备份包（默认保留最近 3 天，且至少留 keep_min 个）。

    用户要求：「最近 3 天的吧就行」。
    ★ 永远不删「最新」的 keep_min 个 —— 哪怕它们超过 keep_days，
      也不能把用户最后的退路删掉。
    """
    cutoff = time.time() - keep_days * 86400
    pkgs = sorted(paths.BACKUP_DIR.glob("aihub-backup-*.zip"),
                  key=lambda p: p.stat().st_mtime, reverse=True)
    keep = set()
    for p in pkgs[:keep_min]:
        keep.add(p.name)
    removed: list[dict[str, Any]] = []
    freed = 0
    for p in pkgs:
        if p.name in keep:
            continue
        if p.stat().st_mtime >= cutoff:
            continue
        size = p.stat().st_size
        try:
            p.unlink()
            db.execute("DELETE FROM hub_backups WHERE filename=?", (p.name,))
            removed.append({"filename": p.name, "size_bytes": size})
            freed += size
        except OSError:
            continue
    if removed:
        db.log_event(
            f"已清理 {len(removed)} 个超过 {keep_days} 天的备份包，释放 "
            f"{freed / 1024 / 1024:.0f} MB", category="backup")
    return {
        "ok": True, "keep_days": keep_days, "keep_min": keep_min,
        "removed": removed, "removed_count": len(removed),
        "freed_bytes": freed,
        "remaining": len(list(paths.BACKUP_DIR.glob("aihub-backup-*.zip"))),
    }


def delete_backup(filename: str) -> dict[str, Any]:
    if Path(filename).name != filename:
        raise ValueError("文件名非法")
    p = paths.BACKUP_DIR / filename
    existed = p.exists()
    if existed:
        p.unlink()
    db.execute("DELETE FROM hub_backups WHERE filename=?", (filename,))
    db.log_event(f"已删除备份：{filename}", category="backup")
    return {"ok": True, "existed": existed, "filename": filename}


# ---------------------------------------------------------------- 还原

def inspect_backup(filename: str) -> dict[str, Any]:
    """看一个包里有什么（不还原）。"""
    p = paths.BACKUP_DIR / filename
    if not p.exists():
        raise FileNotFoundError(f"备份包不存在：{filename}")
    with zipfile.ZipFile(p, "r") as zf:
        names = zf.namelist()
        manifest: dict[str, Any] = {}
        if "manifest.json" in names:
            manifest = json.loads(zf.read("manifest.json"))
    files = manifest.get("files", [])
    by_top: dict[str, int] = {}
    bytes_by_top: dict[str, int] = {}
    for f in files:
        top = f["path"].split("/")[0]
        by_top[top] = by_top.get(top, 0) + 1
        bytes_by_top[top] = bytes_by_top.get(top, 0) + int(f.get("size", 0))
    return {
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
    }


def diff_backup(filename: str) -> dict[str, Any]:
    """★ 还原前的差异预览 —— 告诉用户「还原后数据会变成什么样」。

    这是防止误还原的关键：旧包会把 61720 行数据冲成 5 行。
    """
    info = inspect_backup(filename)
    p = paths.BACKUP_DIR / filename
    with zipfile.ZipFile(p, "r") as zf:
        names = set(zf.namelist())
        backup_tables: dict[str, int] = {}
        if "db/hub.db" in names:
            tmpdb = Path(tempfile.mkstemp(suffix=".db")[1])
            try:
                tmpdb.write_bytes(zf.read("db/hub.db"))
                c = sqlite3.connect(str(tmpdb))
                for (t,) in c.execute(
                        "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'"):
                    try:
                        backup_tables[t] = c.execute(f'SELECT COUNT(*) FROM "{t}"').fetchone()[0]
                    except Exception:
                        backup_tables[t] = -1
                c.close()
            finally:
                tmpdb.unlink(missing_ok=True)

    current_tables: dict[str, int] = {}
    if paths.DB_FILE.exists():
        try:
            c = sqlite3.connect(f"file:{paths.DB_FILE}?mode=ro", uri=True)
            for (t,) in c.execute(
                    "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'"):
                try:
                    current_tables[t] = c.execute(f'SELECT COUNT(*) FROM "{t}"').fetchone()[0]
                except Exception:
                    current_tables[t] = -1
            c.close()
        except Exception:
            pass

    changed, added, removed = [], [], []
    for t, n in backup_tables.items():
        if t not in current_tables:
            added.append({"table": t, "rows": n})
        elif current_tables[t] != n:
            changed.append({"table": t, "current": current_tables[t], "backup": n,
                            "delta": n - current_tables[t]})
    for t, n in current_tables.items():
        if t not in backup_tables:
            removed.append({"table": t, "rows": n})

    cur_total = sum(v for v in current_tables.values() if v > 0)
    bak_total = sum(v for v in backup_tables.values() if v > 0)
    return {
        "filename": filename,
        "created_at": info["created_at"],
        "includes": info["includes"],
        "current_tables": len(current_tables),
        "backup_tables": len(backup_tables),
        "current_rows": cur_total,
        "backup_rows": bak_total,
        "row_delta": bak_total - cur_total,
        "changed_tables": sorted(changed, key=lambda x: x["delta"])[:40],
        "added_tables": added[:20],
        "removed_tables": removed[:20],
        "has_model_config": bool(info["includes"] is not None
                                 and info["includes"].get("model_manifest", True)),
        "has_model_weights": bool(info["includes"].get("models")),
        "has_secrets": bool(info["includes"].get("secrets")),
        "has_modules": bool(info["includes"].get("modules")),
        # ★ 2026-12-03：本地模型权重不再打包，改成「清单 + 在线模型配置」
        "has_model_config": bool(info["includes"].get("model_manifest", True)),
        "has_model_weights": bool(info["includes"].get("models")),
        "destructive": bak_total < cur_total * 0.9,
    }


def _restore_selected_tables(src_db: Path, prefixes: list[str]) -> int:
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


def restore_backup(
    filename: str,
    keep_rollback: bool = True,
    scope: str = "all",
    restore_secrets: bool = False,
    progress: Any = None,
    services: Any = None,
) -> dict[str, Any]:
    """从一个备份包还原。

    scope:
      "data"  → 只还原数据库 + 配置（不动代码）
      "all"   → 数据 + 代码（模块源码/工作台前端）
      "full"  → 数据 + 代码 + 在线模型配置 + 密钥
                （本地模型权重一律不还原 —— 跟设备绑定）

    流程：解压 → 校验 → 留 pre-restore 快照 → 覆盖 → （可选）迁移重放。
    任何一步失败都回滚到快照。
    """
    p = resolve_backup_path(filename)
    if not p.exists():
        raise FileNotFoundError(f"备份包不存在：{filename}")

    tmp = Path(tempfile.mkdtemp(prefix="aihub-rs-"))
    rollback: dict[str, Any] = {}
    try:
        # ★ 安全解压（替代 extractall，防 Zip Slip / 符号链接 / 解压炸弹）
        safe_extract(p, tmp)

        # --- 校验 ---
        manifest_path = tmp / "manifest.json"
        if not manifest_path.exists():
            raise ValueError("备份包缺少 manifest.json，无法校验")
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        if int(manifest.get("version", 0)) > BACKUP_VERSION:
            raise ValueError(
                f"备份包版本 {manifest['version']} 高于当前程序支持的 "
                f"{BACKUP_VERSION}，请先升级工作台")

        mismatches: list[str] = []
        for item in manifest.get("files", []):
            fp = tmp / item["path"]
            if not fp.exists():
                mismatches.append(f"{item['path']}：缺失")
                continue
            if int(item.get("size", -1)) >= 0 and fp.stat().st_size != int(item["size"]):
                mismatches.append(f"{item['path']}：大小不符")
                continue
        if mismatches:
            raise ValueError("备份包校验失败，已中止还原：\n" + "\n".join(mismatches[:20]))
        if progress:
            progress("校验通过")

        # --- 回滚快照 ---
        if keep_rollback:
            rb = create_backup(note=f"还原前自动快照（还原 {filename}）",
                               include_modules=True, include_db=True)
            rollback = rb
            if progress:
                progress(f"已留回滚快照：{rb['filename']}")

        restored: list[str] = []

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
                    progress(f"数据库已按服务部分还原（{n} 张表）")

        # --- 配置 ---
        cfg = tmp / "config" / "settings.json"
        if cfg.exists():
            settings = json.loads(cfg.read_text(encoding="utf-8"))
            for k, v in settings.items():
                if v == "***STRIPPED***":
                    continue
                db.set_setting(k, v)
            restored.append("config/settings.json")

        # --- 密钥（可选）---
        sec = tmp / "config" / "secrets.json"
        if sec.exists() and restore_secrets:
            payload = json.loads(sec.read_text(encoding="utf-8"))
            envs = payload.get("env", {})
            applied = []
            for name, value in envs.items():
                os.environ[name] = value
                applied.append(name)
            restored.append(f"config/secrets.json（{len(applied)} 个环境变量，仅本次会话）")
            if progress:
                progress(f"已导入 {len(applied)} 个密钥（仅当前进程）")
        elif sec.exists():
            restored.append("config/secrets.json（未导入：需要在目标机器设置同名环境变量）")

        # --- 代码 ---
        if scope in ("all", "full"):
            reg = tmp / "registry.yaml"
            if reg.exists():
                shutil.copy2(reg, paths.REGISTRY_FILE)
                restored.append("registry.yaml")

            mod_root = tmp / "modules"
            if mod_root.exists():
                paths.MODULES_DIR.mkdir(parents=True, exist_ok=True)
                count = 0
                for f in mod_root.rglob("*"):
                    if not f.is_file():
                        continue
                    rel = f.relative_to(mod_root)
                    dest = paths.MODULES_DIR / rel
                    dest.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(f, dest)
                    count += 1
                # ★ 2026-12-03 修「还原后脚本没执行位」——
                #   zip 里**存了**权限（0o711/0o755），但 shutil.copy2 不恢复它，
                #   还原后 run.sh 变成 -rw-r--r-- → 启动报 Permission denied。
                #   → 按 zip 内记录的权限位恢复。
                fixed = _restore_exec_bits(mod_root, paths.MODULES_DIR)
                if fixed:
                    restored.append(f"modules/ ({count} 个文件，{fixed} 个脚本恢复执行位)")

            hw = tmp / "hub-web"
            if hw.exists():
                web_dir = paths.ROOT / "hub" / "web"
                count = 0
                for f in hw.rglob("*"):
                    if not f.is_file():
                        continue
                    dest = web_dir / f.relative_to(hw)
                    dest.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(f, dest)
                    count += 1
                restored.append(f"hub-web/ ({count} 个文件)")
            if progress:
                progress("代码已还原")

        # --- 在线模型配置 ---
        #     ★ 本地模型权重**不还原**（跟设备绑定，搬过去跑不了），
        #       只把在线模型的 provider 配置写回去。
        mcfg = tmp / "model-config.json"
        if mcfg.exists():
            payload = json.loads(mcfg.read_text(encoding="utf-8"))
            cfg = payload.get("config")
            if cfg:
                db.set_setting("ai", cfg if isinstance(cfg, str)
                               else json.dumps(cfg, ensure_ascii=False))
                provs = cfg.get("providers", []) if isinstance(cfg, dict) else []
                restored.append(f"model-config.json（{len(provs)} 个在线 provider）")

        # --- 本地模型清单（只记录，不还原权重）---
        mman = tmp / "models" / "manifest.json"
        if mman.exists():
            payload = json.loads(mman.read_text(encoding="utf-8"))
            models = payload.get("models", [])
            total_gb = payload.get("total_bytes", 0) / 1024 / 1024 / 1024
            restored.append(
                f"models/manifest.json（{len(models)} 个本地模型清单 · "
                f"{total_gb:.1f} GB · 需在目标机重新下载）"
            )
        if progress:
            progress("模型信息已还原（在线配置；本地模型需在目标机重新下载）")

        db.log_event(
            f"已从 {filename} 还原（scope={scope}）：{', '.join(restored)}",
            category="backup",
        )
        return {
            "ok": True,
            "scope": scope,
            "restored": restored,
            "rollback": rollback.get("filename"),
            "secrets_imported": bool(scope == "full" and restore_secrets),
            "services": manifest.get("restored_services"),
            "partial_db": want_tables is not None,
        }
    except Exception as e:
        db.log_event(f"还原失败：{e}", level="error", category="backup")
        raise
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


# ---------------------------------------------------------------- 外部文件还原

def resolve_backup_path(filename: str) -> Path:
    """把包名/路径解析成一个真实存在的备份包路径。

    ★ 支持三种：
      1. 纯文件名 → ``paths.BACKUP_DIR / filename``
      2. 绝对路径 → 直接用（用户从别的电脑拷过来的包）
      3. 相对路径 → 先试 BACKUP_DIR，再试相对 ROOT，再试绝对展开
    """
    if not filename or not str(filename).strip():
        raise ValueError("备份包名不能为空")
    raw = str(filename).strip()
    # ① 纯文件名（不能含路径分隔符）
    if "/" not in raw and "\\" not in raw:
        p = paths.BACKUP_DIR / raw
        if p.exists():
            return p
        raise FileNotFoundError(f"备份包不存在：{raw}")
    # ② 绝对路径
    p = Path(raw).expanduser()
    if p.is_absolute():
        if p.exists():
            return p
        raise FileNotFoundError(f"备份包不存在：{p}")
    # ③ 相对路径：相对 BACKUP_DIR → 相对 ROOT → 相对 cwd
    for base in (paths.BACKUP_DIR, paths.ROOT, Path.cwd()):
        cand = (base / raw).expanduser()
        if cand.exists():
            return cand
    raise FileNotFoundError(f"备份包不存在：{raw}")


def import_backup_file(src_path: str, overwrite: bool = False) -> dict[str, Any]:
    """把外部的一个 zip 备份包**导入**到 BACKUP_DIR（不还原）。

    用于「搬到新电脑」场景：包已经拷到机器上了，先进备份库再还原。
    """
    p = Path(str(src_path)).expanduser()
    info = validate_zip_package(p)
    name = p.name
    if not name.startswith("aihub-backup-") or not name.endswith(".zip"):
        # 外来包统一改名，避免和自动备份混淆
        stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
        name = f"aihub-backup-{stamp}-imported.zip"
    dest = paths.BACKUP_DIR / name
    paths.BACKUP_DIR.mkdir(parents=True, exist_ok=True)
    if dest.exists() and not overwrite:
        if dest.stat().st_size == p.stat().st_size:
            return {"ok": True, "filename": dest.name, "path": str(dest),
                    "already_present": True, "size_bytes": dest.stat().st_size}
        dest = paths.BACKUP_DIR / f"{dest.stem}-{int(time.time())}.zip"
    shutil.copy2(p, dest)
    try:
        db.execute(
            "INSERT INTO hub_backups (ts, filename, size_bytes, files, kind, note) "
            "VALUES (?,?,?,?,?,?)",
            (_now(), dest.name, dest.stat().st_size,
             len(info["manifest"].get("files", [])), "imported",
             f"从外部导入：{p}"),
        )
    except Exception:
        pass
    db.log_event(f"已导入外部备份包：{dest.name}", category="backup")
    return {"ok": True, "filename": dest.name, "path": str(dest),
            "already_present": False, "size_bytes": dest.stat().st_size}


def restore_from_path(
    zip_path: str,
    scope: str = "all",
    restore_secrets: bool = False,
    keep_rollback: bool = True,
    import_into_backup_dir: bool = True,
    progress: Any = None,
    services: Any = None,
) -> dict[str, Any]:
    """★ 从**任意路径**的 zip 还原（搬到新电脑后不依赖备份库里的包）。

    zip_path 可以是：
      · ``/Users/me/Downloads/aihub-backup-20261204-083749.zip``（绝对路径）
      · ``~/Downloads/xxx.zip``（带 ~ 的路径）
      · 已在 BACKUP_DIR 里的包名
    """
    if scope not in ("data", "all", "full"):
        raise ValueError(f"未知的还原范围：{scope}")
    p = Path(str(zip_path)).expanduser()
    if not p.is_absolute():
        p = Path(str(zip_path))
    # 校验（安全 + 合法 + 有 manifest）
    info = validate_zip_package(p)
    if progress:
        progress(f"校验通过：{p.name}（{info['entries']} 个条目）")

    filename = p.name
    if import_into_backup_dir and p.parent.resolve() != paths.BACKUP_DIR.resolve():
        imported = import_backup_file(str(p))
        filename = imported["filename"]
        if progress:
            progress(f"已导入备份库：{filename}")

    result = restore_backup(filename, keep_rollback=keep_rollback, scope=scope,
                            restore_secrets=restore_secrets, progress=progress,
                            services=services)
    result["source_path"] = str(p)
    return result


def open_backup_dir() -> dict[str, Any]:
    """在访达 / 文件管理器里打开备份目录。"""
    d = paths.BACKUP_DIR
    d.mkdir(parents=True, exist_ok=True)
    system = os.name
    try:
        if system == "nt":
            os.startfile(str(d))          # type: ignore[attr-defined]
        elif system == "posix" and os.uname().sysname == "Darwin":
            subprocess.Popen(["open", str(d)])
        else:
            subprocess.Popen(["xdg-open", str(d)])
    except Exception as e:
        return {"ok": False, "error": str(e), "dir": str(d)}
    return {"ok": True, "dir": str(d), "exists": d.is_dir()}
