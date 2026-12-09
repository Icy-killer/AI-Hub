#!/usr/bin/env python3
"""★ 用 PyInstaller 把 hub 后端打成独立可执行（★ 2026-12-08）。

★★ 产物
--------
★ ``dist/backend/aihub-backend/``（★ ★ macOS：★ 可执行 + 依赖）
★ ``dist/backend/aihub-backend.exe`` + ``_internal/``（★ ★ Windows：★ CI 出）

★★ 为什么用 onedir 而不是 onefile
--------------------------------
★ ★ onefile 每次启动都要解压到临时目录，★ ★ **启动要 10-30 秒** ★ ★
★ ★ onedir 直接加载，★ ★ 启动 <1 秒，★ ★ ★ 而且好排查（★ ★ 缺依赖一眼看见）★★

★★ 收集哪些依赖（★ ★ 与工作台实际用到的一致）★★
--------------------------------------
★ · fastapi / uvicorn / starlette / pydantic / jinja2
★ · httpx / requests / aiohttp
★ · numpy / pillow / opencv-python-headless / onnxruntime
★ · python-docx / python-pptx / openpyxl / pymupdf / pikepdf
★ · sqlalchemy / pyyaml / psutil / websockets
★ ★ ★ **不含** torch / diffusers（★ ★ 出图走 ComfyUI HTTP，★ ★ 本地不需要）

★★ ★ ★ Windows 版必须在 Windows 上跑 ★ ★ ★
--------------------------------------
★ ★ macOS 上**不能**生成 Windows 可执行（★ ★ 没有 Docker/Wine，★ ★ 且
★ ★ ★ Windows 版 Python 依赖含 onnxruntime / playwright，★ ★ 交叉编译不可靠）★★
★ ⇒ ★ 用 GitHub Actions 的 ``windows-latest`` runner 出 exe
"""
from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import sys
from pathlib import Path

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

OUT = ROOT / "dist" / "backend"
NAME = "aihub-backend"

#: ★ ★ hiddenimports（★ ★ PyInstaller 静态分析看不到的动态导入）★★
HIDDEN = [
    "uvicorn.logging",
    "uvicorn.loops",
    "uvicorn.loops.auto",
    "uvicorn.protocols",
    "uvicorn.protocols.http",
    "uvicorn.protocols.http.auto",
    "uvicorn.protocols.websockets",
    "uvicorn.protocols.websockets.auto",
    "uvicorn.lifespan",
    "uvicorn.lifespan.on",
    "uvicorn.lifespan.off",
    "anyio",
    "httptools",
    "websockets",
    "watchfiles",
    "python_multipart",
    "email_validator",
    "jinja2.ext",
    "pydantic.email",
    "PIL",
    "PIL.Image",
    "PIL.ImageFont",
    "cv2",
    "onnxruntime",
    "docx",
    "pptx",
    "openpyxl",
    "fitz",
    "pikepdf",
    "yaml",
    "sqlalchemy.dialects.sqlite",
    "psutil",
    "numpy",
    "scipy.special",
    "sklearn",
    "sklearn.feature_extraction.text",
    "sklearn.metrics.pairwise",
    "sklearn.preprocessing",
    "rapidocr_onnxruntime",
]

#: ★ ★ 排除的大依赖（★ ★ 本工作台用不到，★ ★ 别让包胖）★★
EXCLUDE = [
    "tkinter",
    "matplotlib",
    "IPython",
    "jupyter",
    "notebook",
    "pytest",
    "sphinx",
    "torch",
    "torchvision",
    "torchaudio",
    "diffusers",
    "transformers",
    "datasets",
    "tensorboard",
    "playwright",
    "tensorrt",
    "nvidia",
    # ★ ★ whisper 的 torch 后端（★ ★ 权重不在包里，★ ★ 库也不必）
    "faster_whisper",
    "whisper",
]


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--name", default=NAME)
    ap.add_argument("--clean", action="store_true")
    args = ap.parse_args()

    # ★ ★ 用项目自己的 .venv（★ ★ 依赖最全）
    # ★ ★ ★ 2026-12-08：★ ★ ★ CI 里**没有 .venv**（★ ★ ★ 它被 .gitignore 排除）★★★ ★ ★
    # ★ ★ ★ ⇒ ★ 找不到就回退到**当前解释器**（★ ★ ★ CI 里就是 pip 装依赖用的那个）★★★ ★ ★
    _venv_py = ROOT / ".venv" / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
    py = _venv_py if _venv_py.exists() else Path(sys.executable)
    if not _venv_py.exists():
        print("    ★ 用当前解释器（★ CI 无 .venv）：", py)
    if not py.exists():
        print(f"  ★ 找不到 {py}")
        return 1

    try:
        import PyInstaller  # noqa: F401
    except ImportError:
        print("  ★ 安装 PyInstaller …")
        r = subprocess.run([str(py), "-m", "pip", "install", "pyinstaller"],
                           capture_output=True, text=True)
        if r.returncode != 0:
            print(r.stdout[-800:], r.stderr[-800:])
            return 1

    OUT.mkdir(parents=True, exist_ok=True)
    build_dir = ROOT / "dist" / "_pyi"
    _cleanup_dirs: list[Path] = []

    cmd = [
        str(py), "-m", "PyInstaller",
        "--noconfirm",
        "--clean" if args.clean else "--noconfirm",
        "--name", args.name,
        "--distpath", str(OUT),
        "--workpath", str(build_dir),
        "--specpath", str(build_dir),
        # ★ ★ 入口：★ 做一个薄壳来启动 uvicorn ★ ★
        str(ROOT / "hub" / "tools" / "_pyi_entry.py"),
    ]

    # ★ ★ ★ 把所有模块的 server.py / 主模块加进 hiddenimports ★ ★ ★
    # ★ ★ ★ （★ ★ PyInstaller 静态分析看不到「运行时按路径加载」的模块）★★ ★ ★
    mod_imports = []
    mods_dir = ROOT / "hub" / "modules"
    if mods_dir.exists():
        for md in sorted(mods_dir.iterdir()):
            if not md.is_dir() or md.name.startswith("."):
                continue
            init = md / "__init__.py"
            if not init.exists():
                continue
            # ★ ★ 模块包本身 + 它的 server（★ ★ 服务入口）★★ ★
            mod_imports.append(f"hub.modules.{md.name}")
            srv = md / "server.py"
            if srv.exists():
                mod_imports.append(f"hub.modules.{md.name}.server")
            # ★ ★ 还要它的其它子模块（★ ★ charts / engine / store…）★★ ★
            for py in sorted(md.glob("*.py")):
                if py.stem == "__init__":
                    continue
                mod_imports.append(f"hub.modules.{md.name}.{py.stem}")

    for m in HIDDEN + mod_imports:
        cmd += ["--hidden-import", m]
    print(f"    hidden-import: {len(HIDDEN)} 个固定 + {len(mod_imports)} 个模块")
    for m in EXCLUDE:
        cmd += ["--exclude-module", m]

    # ★ ★ 数据文件（★ ★ ★ 改成**按文件列表**（★ ★ 精确控制，★ ★ 不把 .bak 带进去）★★ ★ ★
    def add_tree(src: Path, dest: str, *, skip_dirs=(), skip_suffixes=(),
                 skip_names=(), max_mb: float = 1e9) -> int:
        """★ ★ 逐文件 add-data（★ ★ 排除规则全在这里）★★"""
        nonlocal cmd          # ★ ★ ★ 必须 nonlocal，★ ★ 否则 cmd 被当局部变量 ★ ★ ★
        if not src.exists():
            return 0
        n = 0
        for f in src.rglob("*"):
            if not f.is_file():
                continue
            rel = f.relative_to(src)
            if set(rel.parts) & set(skip_dirs):
                continue
            if f.suffix.lower() in set(skip_suffixes):
                continue
            if any(sk in f.name for sk in skip_names):
                continue
            try:
                if f.stat().st_size > max_mb * 1024 * 1024:
                    continue
            except OSError:
                continue
            cmd += ["--add-data", f"{f}{os.pathsep}{Path(dest) / rel}"]
            n += 1
        return n

    # ★ ★ ★ 统一排除规则 ★ ★ ★
    SKIP_DIRS = ("__pycache__", "node_modules", ".git", "_work", "data")
    SKIP_SUF = (".pyc", ".pyo", ".log", ".tmp", ".bak", ".onnx", ".bin")
    SKIP_NAMES = (".auto.bak", ".bak-")

    n = add_tree(ROOT / "hub" / "web", "hub/web",
                 skip_dirs=SKIP_DIRS, skip_suffixes=SKIP_SUF,
                 skip_names=SKIP_NAMES)
    print(f"    hub/web: {n} 个文件")

    # ★ ★ ★ 关键：★ ★ ★ **不 add-data .py 文件** ★ ★ ★
    # ★ ★ ★ PyInstaller 已经把 hub/modules/**/*.py 收成模块了（★ ★ ★ 在 _internal 里）★★★ ★ ★
    # ★ ★ ★ 再 add-data 一遍 → ★ ★ ★ 路径冲突 → ★ ★ ★
    # ★ ★ ★ ★ ★ ``_internal/hub/modules/fortune/server.py`` 变成**目录** ★ ★ ★ ★ ★
    # ★ ★ ★ ★ ★ ⇒ ★ ★ ★ 模块服务起不来（★ ★ ★ IsADirectoryError）★★ ★ ★ ★ ★
    # ★ ★ ★ ⇒ ★ 只 add-data **非 .py 的资源**（★ ★ 模板 / 字体 / 文档 / assets）★★ ★
    n = add_tree(ROOT / "hub" / "modules", "hub/modules",
                 skip_dirs=SKIP_DIRS,
                 skip_suffixes=SKIP_SUF + (".py", ".pyc"),
                 skip_names=SKIP_NAMES)
    print(f"    hub/modules（★ 非 .py 资源）: {n} 个文件")

    if (ROOT / "registry.yaml").exists():
        cmd += ["--add-data", f"{ROOT / 'registry.yaml'}{os.pathsep}."]

    # ★ ★★ assets：★ ★ **只带必需的子目录** ★ ★
    # ★ ★ 上一版整个 assets 带进去 → **5.4GB**（★ ★ 其中 4.7GB 是 whisper 权重）★★
    assets = ROOT / "assets"
    if assets.exists():
        # ★ ★ **不要带整个 models**（★ ★ 里面有 4.7GB whisper 权重）★★
        for sub in ("icons", "banners", "face_models"):
            d = assets / sub
            if d.exists():
                cmd += ["--add-data", f"{d}{os.pathsep}assets/{sub}"]
        # ★ ★ 字体：★ ★ **只带精简后的那份**（★ ★ dist/_stage 里的已删过）★★
        staged_font = ROOT / "dist" / "_stage" / "app" / "assets" / "fonts"
        if staged_font.exists():
            cmd += ["--add-data", f"{staged_font}{os.pathsep}assets/fonts"]
        else:
            cmd += ["--add-data", f"{assets / 'fonts'}{os.pathsep}assets/fonts"]
        # ★ ★ meeting 模型目录：★ ★ 只带非权重文件（★ ★ 排除 *.bin / *.onnx）
        mdl = assets / "models" / "meeting"
        if mdl.is_dir():
            tmp = ROOT / "dist" / "_meeting_assets"
            if tmp.exists():
                shutil.rmtree(tmp, ignore_errors=True)
            # ★ ★ shutil.copytree 要 ignore 目录，★ ★ 这里直接逐个拷非权重文件
            tmp.mkdir(parents=True, exist_ok=True)
            n = 0
            for f in mdl.rglob("*"):
                if not f.is_file():
                    continue
                if f.suffix.lower() in (".bin", ".onnx"):
                    continue
                rel = f.relative_to(mdl)
                dst = tmp / rel
                dst.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(f, dst)
                n += 1
            if n:
                cmd += ["--add-data", f"{tmp}{os.pathsep}assets/models/meeting"]
                # ★ ★ **不能在这里删**（★ ★ PyInstaller 是**构建时**才读这个目录的）★★
                # ★ ★ 删了就会报「Unable to find ... when adding binary and data files」★★
                _cleanup_dirs.append(tmp)
            else:
                shutil.rmtree(tmp, ignore_errors=True)

    print("  ★ PyInstaller 开始（★ 这一步要几分钟）…")
    r = subprocess.run(cmd, cwd=str(ROOT))
    # ★ ★ 清理临时目录（★ ★ 必须在构建**之后**★★）
    for d in _cleanup_dirs:
        shutil.rmtree(d, ignore_errors=True)
    if r.returncode != 0:
        print(f"  ★ PyInstaller 失败（exit {r.returncode}）")
        return r.returncode

    out_dir = OUT / args.name
    if out_dir.exists():
        size = sum(f.stat().st_size for f in out_dir.rglob("*") if f.is_file())
        print(f"  ✅ 产物 {out_dir} · {size/1024/1024:.0f} MB")
    return 0


if __name__ == "__main__":
    sys.exit(main())
