#!/usr/bin/env python3
"""★ 工作台打包脚本（★ 2026-12-08）。

★★ 目标
--------
★★ ★ **macOS → .dmg** ★ ★
★★ ★ **Windows → .exe** ★ ★（★ ★ 只能在 Windows 上出，★ ★ 用 GitHub Actions）
★★ ★ 安装包含：★ ★ 运行代码 + ★ 历史数据 + ★ 模型 / API 配置 ★ ★

★★ 产物结构
------------
★ ``dist/AI-Hub-<version>-macos-arm64.dmg``
★ ``dist/AI-Hub-<version>-macos-x64.dmg``（★ ★ 可选，★ ★ 需要在 x64 上构建）
★ ``dist/AI-Hub-<version>-windows-x64.exe``（★ ★ GitHub Actions 出）

★★ ★ 分层策略（★ ★ 关键：★ ★ 别把 1GB+ 全塞进包）★★
----------------------------------------------
★★ ★ **进包（★★ ~200-300MB）★★
★   · ``hub/`` 代码（★ ★ 但**排除**大体积运行时垃圾）
★   · ``registry.yaml`` ★ 前端静态资源
★   · ``assets/``（★ ★ 字体 / 纸张 / 牌库 / 图标）
★   · ★ **模型 / API 配置**（★ ★ 从 db 里导出成 JSON，★ ★ 不带明文 key）★★
★★ ★ **不进包（★ ★ 体积大且可再生）★★
★   · ``.venv/``（★ ★ 装包时重建或由 PyInstaller 打包）
★   · 大模型权重（★ ★ FLUX / SD / ★ ★ 在项目外）
★   · ``logs/``
★★ ★ **可选带（★ ★ 由 ``--with-data`` 控制）★★
★   · ``data/``（★ ★ 数据库 + 历史，★ ★ 默认不带，★ ★ 由用户选择）

★★ ★ 为什么要 Electron
----------------------
★ ★ 一个 ``electron-builder`` 配置同时出 dmg 和 exe，★ ★ 跨平台一套代码
★ ★ 而 Python 后端用 PyInstaller 打 onedir（★ ★ mac 版本地出，★ ★ win 版 CI 出）
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

# ★ ★ ★ ROOT 自动推导（★ 2026-12-08）★★★ ★
# ★ ★ ★ 原来写死 ``/Users/jiahu/AI-Hub``，★ ★ ★ CI 上没有这个路径 ★ ★ ★
# ★ ★ ★ ⇒ ★ 报 FileNotFoundError，★ ★ ★ macOS runner 卡在「打包后端」★★ ★ ★
def _find_root() -> Path:
    """★ ★ 从脚本位置往上找项目根（★ ★ 判据：★ ★ 有 hub/ 与 registry.yaml）★★ ★"""
    here = Path(__file__).resolve()
    for cand in [here.parent.parent.parent, *here.parents]:
        if (cand / "hub" / "__init__.py").exists() and (cand / "registry.yaml").exists():
            return cand
    # ★ ★ 兜底：★ ★ 退回脚本的上三级 ★ ★
    return here.parent.parent.parent


ROOT = _find_root()

# ★ ★ ★ 2026-12-08：★ ★ ★ Windows 控制台是 GBK（★ ★ ★ charmap），★ ★ ★
# ★ ★ ★ 脚本里全是中文，★ ★ ★ 直接 print 会 UnicodeEncodeError ★ ★ ★
# ★ ★ ★ ⇒ ★ ★ ★ 强制 UTF-8 输出 ★ ★ ★
try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")
except Exception:      # noqa: BLE001
    pass

DIST = ROOT / "dist"
STAGE = DIST / "_stage"

VERSION = "1.0.0"
APP_NAME = "AI-Hub"
APP_ID = "com.jiahu.aihub"

# ══════════════════════════════════════════════════════════════════════
#  排除清单（★ ★ 别把运行时垃圾打进包 ★ ★）
# ══════════════════════════════════════════════════════════════════════

EXCLUDE_DIRS = {
    ".venv", "venv", "node_modules", "__pycache__", ".git",
    "dist", "build", "logs", "backups", ".DS_Store",
    ".pytest_cache", ".mypy_cache", ".ruff_cache",
    "htmlcov", ".ipynb_checkpoints",
}

#: ★ ★ 排除的目录名（★ ★ 任意层级）★★
EXCLUDE_NAMES = {
    "__pycache__", ".pytest_cache", ".mypy_cache", ".ruff_cache",
    ".DS_Store", "node_modules", ".venv", "venv",
    # ★ ★ 备份文件（★ ★ 本项目没 git，★ ★ 备份很多）
    # ★ 打包时统一用下面的 glob 规则
}

#: ★ ★ 排除的扩展名（★ ★ 编译产物 / 日志 / 临时文件）★★
EXCLUDE_SUFFIX = {
    ".pyc", ".pyo", ".pyd", ".log", ".tmp", ".swp",
    ".bak", ".orig", ".rej", ".sqlite-wal", ".sqlite-shm",
}

#: ★ ★ 大文件排除（★ ★ 单文件超过这个大小就不进包）★★
MAX_FILE_MB = 40


def _human(n: float) -> str:
    for u in ("B", "KB", "MB", "GB"):
        if n < 1024:
            return f"{n:.1f}{u}"
        n /= 1024
    return f"{n:.1f}TB"


def copy_tree(src: Path, dst: Path, *, skip_data: bool = True) -> tuple[int, int]:
    """★ ★ 按排除清单拷贝，★ ★ 返回 (文件数, 字节数)。"""
    nfiles = 0
    nbytes = 0
    dst.mkdir(parents=True, exist_ok=True)
    for p in src.rglob("*"):
        rel = p.relative_to(src)
        # ★ ★ 排除规则
        if any(part in EXCLUDE_DIRS for part in rel.parts):
            continue
        if any(part in EXCLUDE_NAMES for part in rel.parts):
            continue
        if p.suffix in EXCLUDE_SUFFIX:
            continue
        # ★ ★ 备份文件与备份目录（★ ★ ``name.bak-1207-1557`` 这类）
        base = p.name
        if ".bak-" in base or base.endswith(".bak") or ".bak-" in str(rel):
            continue
        # ★ ★ 明确排除的备份目录名
        if any(".bak" in part for part in rel.parts):
            continue
        if p.is_dir():
            continue
        try:
            size = p.stat().st_size
        except OSError:
            continue
        if size > MAX_FILE_MB * 1024 * 1024:
            print(f"    ★ 跳过大文件 {rel} ({_human(size)})")
            continue
        target = dst / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        try:
            shutil.copy2(p, target)
            nfiles += 1
            nbytes += size
        except Exception as e:      # noqa: BLE001
            print(f"    ★ 拷贝失败 {rel}: {e}")
    return nfiles, nbytes


def export_config(stage: Path) -> Path:
    """★ ★ 把模型 / API 配置导出成 JSON（★ ★ **不含明文 key**）★★。

    ★ ★ API key 走环境变量（``api_key_env``），★ ★ 所以只需导出变量名 ★ ★
    ★ ★ 用户装好后在自己的 shell 里设好环境变量即可 ★ ★
    """
    import sqlite3
    sys.path.insert(0, str(ROOT))
    from hub import paths

    dbp = Path(paths.ROOT) / "data" / "hub.db"
    out = {
        "version": VERSION,
        "exported_at": time.strftime("%Y-%m-%d %H:%M:%S"),
        "settings": {},
    }
    if dbp.exists():
        con = sqlite3.connect(str(dbp))
        try:
            for k, v in con.execute("SELECT key, value FROM hub_settings"):
                out["settings"][k] = v
        finally:
            con.close()

    # ★ ★ 脱敏：★ ★ 任何看起来像密钥的值替换成占位
    def scrub(obj):
        if isinstance(obj, dict):
            out2 = {}
            for k, v in obj.items():
                kl = k.lower()
                if isinstance(v, str) and (
                        "key" in kl and "env" not in kl
                        or kl in ("token", "secret", "password", "cookie")
                        or (len(v) > 24 and v.count(".") >= 2 and " " not in v
                            and kl not in ("base_url", "url", "model", "label"))):
                    out2[k] = "<在设置里填写>"
                else:
                    out2[k] = scrub(v)
            return out2
        if isinstance(obj, list):
            return [scrub(x) for x in obj]
        return obj

    out["settings"] = scrub(out["settings"])
    dst = stage / "config" / "settings.json"
    dst.parent.mkdir(parents=True, exist_ok=True)
    dst.write_text(json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")

    # ★ ★ 同时导出 API key 的环境变量清单（★ ★ 告诉用户要设哪些）
    ai = out["settings"].get("ai")
    envs: list[str] = []
    if isinstance(ai, str):
        try:
            ai = json.loads(ai)
        except Exception:      # noqa: BLE001
            ai = None
    if isinstance(ai, dict):
        for p in ai.get("providers") or []:
            e = p.get("api_key_env")
            if e and e not in envs:
                envs.append(e)
    (stage / "config" / "required_env.txt").write_text(
        "\n".join(envs) + ("\n" if envs else ""), encoding="utf-8")
    print(f"  ★ 配置已导出：{dst.name}（★ API key 环境变量 {len(envs)} 个）")
    return dst


def stage_payload(with_data: bool, slim: bool = False) -> Path:
    """★ ★ 组装待打包内容 ★ ★"""
    if STAGE.exists():
        shutil.rmtree(STAGE)
    STAGE.mkdir(parents=True, exist_ok=True)

    app = STAGE / "app"
    app.mkdir(parents=True, exist_ok=True)

    print("  ★ 拷贝代码 hub/ …")
    n1, b1 = copy_tree(ROOT / "hub", app / "hub")
    print(f"    {n1} 个文件 · {_human(b1)}")

    print("  ★ 拷贝 registry.yaml …")
    shutil.copy2(ROOT / "registry.yaml", app / "registry.yaml")

    for extra in ("requirements.txt", "pyproject.toml", "README.md"):
        p = ROOT / extra
        if p.exists():
            shutil.copy2(p, app / extra)

    if (ROOT / "assets").exists():
        print("  ★ 拷贝 assets/ …")
        n3, b3 = copy_tree(ROOT / "assets", app / "assets")
        print(f"    {n3} 个文件 · {_human(b3)}")

        # ★ ★ ★ **排除本地大模型**（★ ★ 用户明确：★ ★ 「本地生图和生视频的模型
        # ★ ★ ★ 可以不用打包进去」★★★ ★）
        # ★ ★ whisper 权重（★ 4.7GB 已被大文件规则拦掉，★ ★ 这里再排掉空壳目录）★★
        models_dir = app / "assets" / "models"
        if models_dir.exists():
            shutil.rmtree(models_dir, ignore_errors=True)
            print("    ★ 已排除 assets/models（★ 本地模型走用户自备目录）")

    if with_data:
        print("  ★ 拷贝 data/（★ 含历史数据）…")
        n4, b4 = copy_tree(ROOT / "data", app / "data")
        print(f"    {n4} 个文件 · {_human(b4)}")

    print("  ★ 导出模型 / API 配置 …")
    export_config(app)

    # ★ ★ 注入 API key（★ ★ ★ 用户要求「key 要写进去」★★★ ★）
    # ★ ★ key 从本机密钥文件读，★ ★ 只进安装包，★ ★ **不进 git** ★ ★
    try:
        from inject_api_keys import inject as inject_keys
        r = inject_keys()
        if r.get("ok"):
            n = len(r.get("injected") or [])
            print(f"  ★ API key 已注入 {n} 个 provider"
                  f"{'：' + ', '.join(r['injected']) if n else ''}")
            if not n:
                print("    ★ 未找到本机 key 文件，★ 用户可在「设置 → AI 引擎」里填")
        else:
            print(f"    ★ key 注入跳过：{r.get('error')}")
    except Exception as e:      # noqa: BLE001
        print(f"    ★ key 注入异常：{e}")

    # ★ ★ 字体许可说明 + 精简模式
    try:
        from package_fonts import apply_slim, write_license_note
        write_license_note(app)
        if slim:
            apply_slim(app)
    except Exception as e:      # noqa: BLE001
        print(f"    ★ 字体处理跳过：{e}")

    # ★ ★ 写一个「首次运行」说明
    (app / "首次运行说明.md").write_text(
        "# 贾虎 AI 工作台 · 安装后\n\n"
        "## 一、AI 引擎（★ 已配好）\n\n"
        "安装包已经内置了在线模型（MiniMax）的 API Key，★ ★ **开箱即用**。\n"
        "如果要用别的 provider，去工作台「设置 → AI 引擎」里加。\n\n"
        "## 二、本地模型（★ 需要自己指定目录）\n\n"
        "**生图、生视频的大模型没有放进安装包**（★ ★ FLUX 等权重几十 GB，★ ★ "
        "打包后没法用）。\n\n"
        "把「设置 → 资料位置 → 模型目录」指向你本机的 ComfyUI 目录即可，★ ★ 例如：\n\n"
        "```\n"
        "/Users/你的用户名/Documents/AI use/Mod/comfyui\n"
        "```\n\n"
        "没有 ComfyUI 的话，★ ★ 在线功能不受影响，★ ★ 只有生图生视频用不了。\n\n"
        "## 三、数据存在哪\n\n"
        "- macOS：`~/Library/Application Support/AI-Hub/`\n"
        "- Windows：`%APPDATA%\\AI-Hub\\`\n\n"
        "数据库、产出、日志都在这里。★ ★ **卸载应用不会删它**，★ ★ "
        "想彻底清空用「设置 → 清空历史」。\n\n"
        "## 四、启动\n\n"
        "双击应用即可。首次启动会自动拉起后端。\n",
        encoding="utf-8")
    return app


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--with-data", action="store_true",
                    help="★ 把历史数据也打进包")
    ap.add_argument("--stage-only", action="store_true",
                    help="★ 只组装，★ 不调用 electron-builder")
    ap.add_argument("--slim", action="store_true",
                    help="★ 精简模式：★ 只带常用字体，★ 省约 400MB")
    ap.add_argument("--backend", action="store_true",
                    help="★ 同时用 PyInstaller 打后端")
    args = ap.parse_args()

    DIST.mkdir(parents=True, exist_ok=True)
    print("═" * 62)
    print(f"  贾虎 AI 工作台 · 打包 v{VERSION}")
    print("═" * 62)

    app = stage_payload(args.with_data, slim=args.slim)
    total = sum(f.stat().st_size for f in app.rglob("*") if f.is_file())
    print(f"\n  ★ 打包内容：{_human(total)} → {app}")

    if args.backend:
        print("\n  ★ 用 PyInstaller 打后端 …")
        r = subprocess.run([sys.executable,
                            str(ROOT / "hub" / "tools" / "build_backend.py")],
                           cwd=str(ROOT))
        if r.returncode != 0:
            print(f"  ★ 后端打包失败（exit {r.returncode}）")
            return r.returncode

    if args.stage_only:
        print("  ★ --stage-only：跳过 electron-builder")
        return 0

    # ★ ★ electron-builder
    eb = ROOT / "desktop" / "node_modules" / ".bin" / "electron-builder"
    if not eb.exists():
        print("\n  ★ electron-builder 未安装，★ 先跑：")
        print("    cd desktop && npm install")
        return 2

    target = "dmg" if sys.platform == "darwin" else "win"
    print(f"\n  ★ electron-builder --{target} …")
    cmd = [str(eb), "--" + target,
           "--config", str(ROOT / "desktop" / "electron-builder.yml")]
    if args.with_data:
        cmd.append("--publish")
        cmd.append("never")
    r = subprocess.run(cmd, cwd=str(ROOT / "desktop"))
    if r.returncode != 0:
        print(f"  ★ electron-builder 失败（★ exit {r.returncode}）")
        return r.returncode
    print("\n  ✅ 产物：")
    for p in sorted(DIST.glob("*.dmg")) + sorted(DIST.glob("*.exe")):
        print(f"    {p.name}  {_human(p.stat().st_size)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
