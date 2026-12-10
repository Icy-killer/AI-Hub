"""★ PyInstaller 打包（★ 2026-12-08 重构：★ ★ 改用 spec 文件 ★ ★）。

★★ ★★ 为什么不用命令行 ★ ★
----------------------
★★ ★ ★ 原来每个文件一个 ``--add-data``：★ ★ ★
★★ ★ ★ ★ ★ 1389 个文件 → ★ ★ ★ 命令行长度 **几十万字符** ★ ★ ★
★★ ★ ★ ★ ★ ⇒ ★ ★ ★ Windows 上报 ``WinError 206``（★ ★ ★ 命令行太长）★★★ ★ ★
★★ ★ ★ ★ ★ ⇒ ★ ★ ★ macOS 能过（★ ★ ★ argv 上限大得多），★ ★ ★ Windows 必挂 ★ ★ ★

★★ ★★ 改用 spec 文件 ★ ★
----------------------
★★ ★ ★ PyInstaller 的 spec 文件是 **Python 代码**，★ ★ ★
★★ ★ ★ ⇒ ★ ★ ★ 数据文件在代码里列，★ ★ ★ **不占命令行** ★ ★ ★
★★ ★ ★ ⇒ ★ ★ ★ Windows / macOS 行为完全一致 ★ ★ ★
"""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path


def _find_root() -> Path:
    """★ ★ 从脚本位置往上找项目根（★ ★ 判据：★ ★ 有 hub/ 与 registry.yaml）★★ ★"""
    here = Path(__file__).resolve()
    for cand in [here.parent.parent.parent, *here.parents]:
        if (cand / "hub" / "__init__.py").exists() and (cand / "registry.yaml").exists():
            return cand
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


# ── 排除规则 ──────────────────────────────────────────────────
SKIP_DIRS = ("__pycache__", "node_modules", ".git", "_work", "data")
SKIP_SUF = (".pyc", ".pyo", ".log", ".tmp", ".bak", ".onnx", ".bin")
SKIP_NAMES = (".auto.bak", ".bak-")


def _collect(src: Path, dest: str, *, skip_dirs=SKIP_DIRS, skip_suffixes=SKIP_SUF,
             skip_names=SKIP_NAMES, max_mb: float = 1e9) -> list[tuple[str, str]]:
    """★ ★ 收集要打包的数据文件（★ ★ 返回 (源, 目标) 对）★★ ★"""
    out: list[tuple[str, str]] = []
    if not src.exists():
        return out
    sd, ss, sn = set(skip_dirs), {s.lower() for s in skip_suffixes}, skip_names
    for f in sorted(src.rglob("*")):
        if not f.is_file():
            continue
        rel = f.relative_to(src)
        if set(rel.parts) & sd:
            continue
        if f.suffix.lower() in ss:
            continue
        if any(sk in f.name for sk in sn):
            continue
        try:
            if f.stat().st_size > max_mb * 1024 * 1024:
                continue
        except OSError:
            continue
        out.append((str(f), str(Path(dest) / rel)))
    return out


def _hidden_imports() -> list[str]:
    """★ ★ 模块的 hidden-imports（★ ★ PyInstaller 静态分析看不到它们）★★ ★"""
    # ★ ★ ★ 运行时动态 import 的第三方包（★ ★ ★ PyInstaller 静态分析看不到）★★★ ★ ★
    # ★ ★ ★ pydantic_settings：★ ★ ★ trading 等模块在运行时 import，★★ ★ ★
    # ★ ★ ★ 不加 hidden-import 就会报 ModuleNotFoundError ★ ★ ★
    # ★ ★ ★ 运行时动态 import 的第三方包（★ ★ ★ PyInstaller 静态分析看不到）★★★ ★ ★
    # ★ ★ ★ 这些是模块在**运行时**才 import 的，★ ★ ★
    # ★ ★ ★ 不加 hidden-import 就会报 ModuleNotFoundError ★ ★ ★
    # ★ ★ ★ ★ pydantic_settings 就是这样挂的（★ ★ trading 模块）★★★ ★ ★
    out = [
        "hub.modules.fortune.server",
        # ★ ★ 配置与校验 ★ ★
        "pydantic", "pydantic_settings", "dotenv", "email_validator",
        # ★ ★ 网络 ★ ★
        "httpx", "httpcore", "h11", "aiohttp", "requests", "urllib3",
        "websockets", "wsproto", "anyio", "certifi",
        # ★ ★ Web 框架（★ ★ uvicorn 的循环/协议要显式列）★★ ★
        "uvicorn.logging", "uvicorn.loops.auto", "uvicorn.loops.asyncio",
        "uvicorn.protocols.http.auto", "uvicorn.protocols.http.h11_impl",
        "uvicorn.protocols.websockets.auto",
        "uvicorn.protocols.websockets.websockets_impl",
        "uvicorn.lifespan.on", "uvicorn.lifespan.off",
        # ★ ★ 文档与图片处理 ★ ★
        "PIL", "PIL.Image", "PIL.ImageDraw", "PIL.ImageFont",
        "numpy", "cv2", "fontTools", "fitz", "pymupdf",
        "docx", "pptx", "openpyxl", "img2pdf",
        "pypdf", "pypdfium2", "pdfminer", "PyPDF2",
        "lxml", "bs4",
        # ★ ★ 语音/识别（★ ★ 只在装了对应模块时才有）★★ ★
        "onnxruntime", "rapidocr_onnxruntime",
        # ★ ★ 数据与工具 ★ ★
        "psutil", "scipy", "pytesseract",
        # ★ ★ 数据库（★ ★ ★ SQLAlchemy 异步方言）★★★ ★ ★
        "aiosqlite", "sqlalchemy.dialects.sqlite.aiosqlite",
        # ★ ★ trading 的 backend/app（★ ★ ★ 双层架构，★ ★ ★ 里面还有一堆子包）★★★ ★ ★
        "redis", "redis.asyncio",
        "jose", "jose.jwt",
        # ★ ★ ★ 2026-12-09：★ ★ ★ 全量数据备份工具（★ ★ ★ 服务端按模块名 import）★★★ ★ ★
        "hub.tools.backup_data",
        # 各模块内部新增的辅助模块（冻结后按模块名 import）
        "hub.modules.fortune.paipan_layers",
        "hub.cloud_backup",
        "app", "app.core", "app.core.config", "app.core.cache",
        "app.models", "app.api",
    ]
    mods_dir = ROOT / "hub" / "modules"
    if mods_dir.exists():
        for md in sorted(mods_dir.iterdir()):
            if not md.is_dir() or md.name.startswith("."):
                continue
            if not (md / "__init__.py").exists():
                continue
            out.append(f"hub.modules.{md.name}")
            for py in sorted(md.glob("*.py")):
                stem = py.stem
                if stem == "__init__":
                    continue
                # ★ ★ ★ 2026-12-09 修：★ ★ ★ 跳过测试脚本与私有模块 ★ ★ ★
                # ★ ★ ★ （★ ★ ★ travel 的 _test_localmode_report.py import 时
                # ★ ★ ★ ★ ★ 会发 HTTP 请求，★ ★ ★ ★ ★ 不跳过会卡死整个模块）★★★ ★ ★
                if stem.startswith("_"):
                    continue
                if stem.startswith("test") or stem.endswith("_test"):
                    continue
                out.append(f"hub.modules.{md.name}.{stem}")
    return out


def build_spec(spec_path: Path) -> Path:
    """★ ★ 生成 PyInstaller 的 spec 文件 ★ ★"""
    datas: list[tuple[str, str]] = []

    # ── hub 包（★ ★ .py 由 PyInstaller 收成模块，★ ★ 这里只放**非 .py 资源**）──
    # ★ ★ ★ 关键：★ ★ 再 add-data 一遍 .py 会让 ``hub/modules/fortune/server.py``
    # ★ ★ ★ 在打包后变成**目录**，★ ★ ★ 模块服务就起不来 ★ ★ ★
    for src, dest in _collect(ROOT / "hub", "hub",
                              skip_suffixes=SKIP_SUF + (".py",)):
        datas.append((src, dest))

    # ── registry / 配置 ──
    for name in ("registry.yaml",):
        p = ROOT / name
        if p.exists():
            datas.append((str(p), name))

    # ── assets（★ ★ 排除 models 目录，★ ★ 本地大模型不进包）──
    assets = ROOT / "assets"
    if assets.exists():
        for src, dest in _collect(assets, "assets",
                                  skip_dirs=SKIP_DIRS + ("models",)):
            datas.append((src, dest))

    # ── 手写字体（★ ★ 瘦身后的）──
    fonts = ROOT / "hub" / "assets" / "fonts" / "handwriting"
    if fonts.exists():
        for src, dest in _collect(fonts, "hub/assets/fonts/handwriting"):
            datas.append((src, dest))

    # ★ ★ ★ spec 是在 PyInstaller 自己的上下文里执行的，★ ★ ★
    # ★ ★ ★ 外面脚本的 ROOT 变量**它看不到**（★ ★ ★ NameError）★★ ★ ★
    # ★ ★ ★ ⇒ ★ ★ ★ 全部写成**字面量** ★ ★ ★
    entry = str(ROOT / "hub" / "tools" / "_pyi_entry.py")
    lines = [
        "# ★ ★ ★ 自动生成的 PyInstaller spec（★ ★ ★ 别手改 ★ ★ ★）★★★ ★ ★",
        "# ★ ★ ★ 2026-12-08：★ ★ ★ 改用 spec 是为了避开 Windows 的命令行长度限制 ★ ★ ★",
        "from PyInstaller.utils.hooks import collect_data_files",
        "",
        "a = Analysis(",
        f"    [{entry!r}],",
        f"    pathex=[{str(ROOT)!r}],",
        "    binaries=[],",
        f"    datas={datas!r},",
        "    hiddenimports=%r," % (_hidden_imports(),),
        "    hookspath=[],",
        "    hooksconfig={},",
        "    runtime_hooks=[],",
        # ★ ★ ★ 排除重量的/本包不带的（★ ★ ★ 免得 PyInstaller 找不到时报错）★★★ ★ ★
        "    excludes=['tkinter', 'matplotlib', 'IPython', 'pytest', 'notebook',"
        "              'torch', 'torchvision', 'diffusers', 'transformers',"
        "              'faster_whisper', 'whisper', 'playwright', 'mediapipe',"
        "              'paddleocr', 'speech_recognition', 'tensorboard'],",
        "    noarchive=False,",
        "    optimize=0,",
        ")",
        "pyz = PYZ(a.pure)",
        "exe = EXE(",
        "    pyz, a.scripts, [], exclude_binaries=True,",
        "    name='aihub-backend',",
        "    debug=False,",
        "    bootloader_ignore_signals=False,",
        "    strip=False,",
        "    upx=False,",
        "    console=True,",
        "    disable_windowed_traceback=False,",
        "    argv_emulation=False,",
        "    target_arch=None,",
        "    codesign_identity=None,",
        "    entitlements_file=None,",
        ")",
        "coll = COLLECT(",
        "    exe, a.binaries, a.datas,",
        "    strip=False, upx=False, upx_exclude=[], name='aihub-backend',",
        ")",
    ]
    spec_path.write_text("\n".join(lines), encoding="utf-8")
    return spec_path


def main() -> int:
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("--clean", action="store_true", help="先删旧的产物")
    ap.add_argument("--out", default="dist/backend")
    args = ap.parse_args()

    out_dir = (ROOT / args.out).resolve()
    work = out_dir / "aihub-backend"

    if args.clean and work.exists():
        print(f"  ★ 清掉旧的 {work}")
        shutil.rmtree(work, ignore_errors=True)

    # ★ ★ 用当前解释器（★ ★ CI 无 .venv）★★ ★
    _venv_py = ROOT / ".venv" / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
    py = _venv_py if _venv_py.exists() else Path(sys.executable)
    if not _venv_py.exists():
        print(f"  ★ 用当前解释器（★ CI 无 .venv）：{py}")

    spec_path = ROOT / "hub" / "tools" / "aihub-backend.spec"
    print("  ★ 生成 spec …")
    build_spec(spec_path)
    print(f"    {spec_path}")

    cmd = [str(py), "-m", "PyInstaller", str(spec_path),
           "--distpath", str(out_dir), "--workpath", str(out_dir / "_build"),
           "--noconfirm", "--clean"]
    print("  ★ PyInstaller 开始（★ 这一步要几分钟）…")
    r = subprocess.run(cmd, cwd=str(ROOT))
    if r.returncode != 0:
        print(f"  ★ PyInstaller 失败（返回码 {r.returncode}）")
        return r.returncode

    exe = work / ("aihub-backend.exe" if os.name == "nt" else "aihub-backend")
    if not exe.exists():
        print(f"  ★ 没找到产物：{exe}")
        return 1
    size = exe.stat().st_size
    total = sum(f.stat().st_size for f in work.rglob("*") if f.is_file())
    print(f"  ✅ 产物 {exe}（可执行 {size/1024/1024:.0f}MB · 整包 {total/1024/1024:.0f}MB）")

    # ★ ★ ★ 2026-12-10 加：★ ★ ★ **打包后前端资源自检** ★ ★ ★
    # ★ ★ ★ 背景：★ ★ ★ PyInstaller 会把静态文件变成「同名目录」，★★ ★ ★
    # ★ ★ ★ 而各模块解析前端目录的方式**不一样**，★★ ★ ★
    # ★ ★ ★ trading 曾经解析到 bundle 根的 ``web/``（压根不存在）★★ ★ ★
    # ★ ★ ★ ⇒ 静态中间件没挂上 ⇒ ``GET /`` 404 ⇒ ★ ★ 「服务起不来」★★ ★ ★
    # ★ ★ ★ 这个自检**在打包后就地验证**，★ ★ ★ 别等用户点开才发现。★★ ★
    if _check_bundled_frontends(work) != 0:
        return 1
    return 0


def _check_bundled_frontends(work: Path) -> int:
    """
    ★ ★ ★ 检查打包产物里**每个模块的前端**是不是真的能当页面用 ★ ★ ★

    ★ ★ ★ 只检查「**依赖静态 index.html**」的模块。★★ ★
    有些模块是**服务端渲染**的（fortune 直接 `_render()` 出 HTML），★ ★ ★
    或者用 Jinja 模板（news 用 ``templates/``），★ ★ ★
    ★ ★ ★ 它们**本来就没有**静态 index.html，★★ ★ ★ 检查它们属于误报。★★★ ★

    判据（对每个模块）：
      · 存在一个目录，里面能找到 ``index.html``（★ ★ ★ 可能是同名目录里那个 ★ ★ ★）

    ★ ★ ★ 返回非 0 表示有问题（★ ★ ★ 打包应当失败，别把坏包发出去 ★ ★ ★）。★★ ★
    """
    internal = work / "_internal"
    modules_dir = internal / "hub" / "modules"
    if not modules_dir.is_dir():
        print("  ★ 自检跳过：找不到 _internal/hub/modules")
        return 0

    # ★ ★ ★ 服务端渲染 / 模板渲染的模块：★ ★ ★ 不查静态 index.html ★ ★ ★
    SERVER_RENDERED = {
        "fortune",           # 直接 _render() 出 HTML
        "fortune.bak-1207-1557",
        "meeting",           # 根目录放 index.html，web/ 里没有
        "news",              # templates/ + web/，不靠静态首页
    }

    problems: list[str] = []
    checked = 0
    for md in sorted(modules_dir.iterdir()):
        if not md.is_dir() or md.name.startswith("."):
            continue
        if md.name in SERVER_RENDERED:
            continue
        # 候选前端目录：模块下的 frontend/src、web、templates
        for rel in ("frontend/src", "web", "templates"):
            d = md / rel
            if not d.is_dir():
                continue
            idx = d / "index.html"
            ok = idx.is_file() or (idx.is_dir() and (idx / "index.html").is_file())
            if ok:
                checked += 1
                break
        else:
            has_any = any((md / r).is_dir() for r in ("frontend/src", "web", "templates"))
            if has_any:
                problems.append(f"{md.name}: 找不到可用的 index.html")

    print(f"  ★ 前端自检：{checked} 个模块的 index.html 就位")
    if problems:
        print("  ★ ★ ★ 前端自检发现下列问题（★ ★ ★ 这些模块在打包版里会 404 ★ ★ ★）：★★ ★")
        for p in problems:
            print(f"      - {p}")
        print("  ★ ★ ★ ⇒ 修好后再打包，★ ★ ★ 别把坏包发出去。★★ ★")
        return 1
    print("  ✅ 前端自检通过")
    return 0


if __name__ == "__main__":
    sys.exit(main())
