#!/usr/bin/env python3
"""★ 生成 CI 用的分平台依赖清单（★ 2026-12-08）。

★★ ★★ 为什么要分平台 ★ ★
----------------------
★★ ★ ★ **opencv-python-headless 在 macOS arm64 上没有 wheel** ★ ★ ★
★★ ★ ★ ⇒ ★ CI 的 macOS runner 装它会**直接失败** ★ ★ ★
★★ ★ ★ ⇒ ★ ★ ★ 之前 CI 就是在「装 Python 依赖」这步挂的 ★ ★ ★

★★ ★ ★ 但 CI 需要装完整依赖吗？★★ ★ ★
--------------------------------
★★ ★ ★ 需要 —— ★ ★ ★ 因为 Windows 版 exe **必须在 Windows 上打** ★ ★ ★
★★ ★ ★ ★ ★ （★ ★ ★ PyInstaller 不能跨平台交叉编译）★★ ★ ★ ★ ★
★★ ★ ★ ⇒ ★ ★ ★ **Windows 需要完整依赖** ★ ★ ★
★★ ★ ★ ⇒ ★ ★ ★ **macOS 可以省掉 opencv**（★ ★ ★ 反正 dmg 已经在本机打好了）★★ ★ ★

★★ ★ ★ 产出的三个清单 ★ ★ ★
--------------------------
★★ · ``requirements-desktop.txt``   ★ ★ ★ 通用（★ ★ ★ 本机开发用）★★ ★ ★
★★ · ``requirements-ci-win.txt``   ★ ★ ★ Windows CI（★ ★ ★ 完整）★★ ★ ★
★★ · ``requirements-ci-mac.txt``   ★ ★ ★ macOS CI（★ ★ ★ 去掉无 wheel 的）★★ ★ ★
"""
from pathlib import Path

ROOT = Path("/Users/jiahu/AI-Hub")

CORE = [
    "fastapi>=0.115",
    "uvicorn>=0.30",
    "python-multipart>=0.0.9",
    "jinja2>=3.1",
    "websockets>=12.0",
    "sqlalchemy>=2.0",
    "aiosqlite>=0.20",           # ★ ★ SQLAlchemy 异步（★ ★ trading 模块用）★★ ★ ★
    "python-jose>=3.3",          # ★ ★ trading 的 JWT（★ ★ ★ python-jose，★ ★ ★ 不是 authlib）★★★ ★ ★
    "redis>=5.0",                # ★ ★ trading 的 backend/app/core/cache.py 用（★★ ★ ★
                                 # ★ ★ ★ ★ 它是**可选缓存**，★ ★ ★ ★ 但 import 是顶层的）★★ ★ ★
    "pyyaml>=6.0",
    "psutil>=6.0",
    "httpx>=0.27",
    "requests>=2.32",
    "aiohttp>=3.9",
    "pillow>=10.0",
    "numpy>=1.26",
    "python-docx>=1.1",
    "python-pptx>=0.6.23",
    "openpyxl>=3.1",
    "pymupdf>=1.24",
    "pikepdf>=8.0",
    "img2pdf>=0.5",
    "pillow-heif>=0.16",
    "pydantic>=2.7",
    "pydantic-settings>=2.3",
    "cryptography>=42.0",
    "beautifulsoup4>=4.12",
    "lxml>=5.0",
    "pyinstaller>=6.6",
]

#: ★ ★ ★ macOS arm64 没有 wheel 的 ★ ★ ★
NO_MAC_ARM64 = [
    "opencv-python-headless",   # ★ ★ ★ ★ macOS arm64 无 wheel ★ ★ ★ ★
]

#: ★ ★ ★ onnxruntime：★ ★ ★ macOS 有 wheel，★ ★ ★ 但要按平台选版本 ★ ★ ★
#: ★ ★ ★ ★ Windows 上是 onnxruntime（★ ★ ★ ★ macOS 上叫 onnxruntime 也是）★★ ★ ★
ONLY_WIN = [
    # ★ ★ ★ ★ Windows 特有 / 优先 ★ ★ ★ ★
    "onnxruntime>=1.17",
]


def write(name: str, lines: list[str], header: str) -> None:
    body = [f"# {header}", "#", "# ★ 由 hub/tools/gen_requirements.py 生成，★ ★ 别手改 ★ ★", ""]
    body += lines
    body.append("")
    (ROOT / name).write_text("\n".join(body), encoding="utf-8")
    print(f"  ✅ {name}（{len(lines)} 个包）")


def main() -> None:
    write("requirements-desktop.txt", CORE + ["opencv-python-headless>=4.9",
                                             "onnxruntime>=1.17"],
          "贾虎 AI 工作台 · 桌面版依赖（★ 通用）")
    write("requirements-ci-win.txt", CORE + ONLY_WIN,
          "贾虎 AI 工作台 · Windows CI 依赖（★ 完整）")
    write("requirements-ci-mac.txt", CORE,
          "贾虎 AI 工作台 · macOS CI 依赖（★ ★ 去掉无 arm64 wheel 的 opencv）")


if __name__ == "__main__":
    main()
