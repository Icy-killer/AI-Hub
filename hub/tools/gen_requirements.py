#!/usr/bin/env python3
"""★ 生成 requirements-desktop.txt（★ 2026-12-08）。

★★ 为什么不用 pip freeze
----------------------
★ ★ 本项目的 .venv **没有装 pip**（★ ★ uv 建的），★ ★ 且 pip freeze 会把
★ ★ ★ 所有依赖（包括传递依赖）全列出来，★ ★ ★ 在 Windows CI 上会冲突 ★ ★

★ ⇒ ★ **手写「顶层依赖」清单**：★ ★ 只列工作台直接用到的包，
★ ★ ★ 让 pip 自己解析传递依赖 ★ ★

★ ★ 刻意排除的
--------------
★ · torch / diffusers / transformers（★ ★ 出图走 ComfyUI HTTP，★ ★ 本地不需要）
★ · playwright（★ ★ 浏览器自动化只用于开发期测试）
★ · faster-whisper（★ ★ 模型文件 4.7GB，★ ★ 走按需下载）
"""
from __future__ import annotations

from pathlib import Path

ROOT = Path("/Users/jiahu/AI-Hub")

#: ★ ★ 顶层依赖（★ ★ 按工作台实际用到整理）★★
CORE = [
    # ★ Web 框架
    "fastapi>=0.115",
    "uvicorn[standard]>=0.30",
    "python-multipart>=0.0.9",
    "jinja2>=3.1",
    "websockets>=12.0",
    # ★ 数据
    "sqlalchemy>=2.0",
    "pyyaml>=6.0",
    "psutil>=6.0",
    # ★ 网络
    "httpx>=0.27",
    "requests>=2.32",
    "aiohttp>=3.9",
    # ★ 图像
    "pillow>=10.0",
    "numpy>=1.26",
    "opencv-python-headless>=4.9",
    "onnxruntime>=1.17",
    # ★ 文档
    "python-docx>=1.1",
    "python-pptx>=0.6.23",
    "openpyxl>=3.1",
    "pymupdf>=1.24",
    "pikepdf>=8.0",
    "img2pdf>=0.5",
    "pillow-heif>=0.16",
    # ★ 其它
    "pydantic>=2.7",
    "pydantic-settings>=2.3",
    "cryptography>=42.0",
    "beautifulsoup4>=4.12",
    "lxml>=5.0",
]

DEV = [
    "pyinstaller>=6.6",
]


def main() -> None:
    lines = [
        "# ★ 贾虎 AI 工作台 · 桌面版依赖（★ 2026-12-08）",
        "#",
        "# ★ 由 hub/tools/gen_requirements.py 生成，★ ★ 别手改 ★ ★",
        "# ★ 刻意不含 torch / diffusers / playwright / faster-whisper",
        "# ★ （★ 出图走 ComfyUI HTTP；★ 语音模型按需下载）",
        "",
    ]
    lines += CORE
    lines += ["", "# ---- 打包用 ----", ""]
    lines += DEV
    lines.append("")

    dst = ROOT / "requirements-desktop.txt"
    dst.write_text("\n".join(lines), encoding="utf-8")
    print(f"  ✅ 已生成 {dst.name}（{len(CORE)} 个核心 + {len(DEV)} 个打包依赖）")

    # ★ ★ 同时给一个「开发环境全量」清单（★ 本地复现用）
    dev_lines = [
        "# ★ 贾虎 AI 工作台 · 完整开发环境（★ 2026-12-08）",
        "# ★ ★ 用 uv 或 pip 装：★ ★",
        "# ★   uv pip install -r requirements-full.txt --python .venv/bin/python",
        "",
    ]
    dev_lines += CORE
    dev_lines += ["", "# ---- 开发/测试 ----", ""]
    dev_lines += [
        "pytest>=8.0",
        "pytest-asyncio>=0.23",
        "ruff>=0.5",
        "mypy>=1.10",
    ]
    dev_lines.append("")
    (ROOT / "requirements-full.txt").write_text("\n".join(dev_lines), encoding="utf-8")
    print("  ✅ 已生成 requirements-full.txt")


if __name__ == "__main__":
    main()
