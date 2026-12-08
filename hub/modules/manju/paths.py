#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""贾虎 AI 工作台 · 本地漫剧 · 路径。

全部从 ``hub.paths`` 推导，不写死绝对路径。
"""
from __future__ import annotations

import sys
from pathlib import Path

_HUB_ROOT = Path(__file__).resolve().parent.parent.parent.parent
if str(_HUB_ROOT) not in sys.path:
    sys.path.insert(0, str(_HUB_ROOT))

from hub import paths as hub_paths  # noqa: E402

MODULE_DIR = Path(__file__).resolve().parent          # hub/modules/manju
ENGINE_DIR = MODULE_DIR / "engine"
TEMPLATES_DIR = MODULE_DIR / "templates"
ASSETS_DIR = MODULE_DIR / "assets"
DOCS_DIR = MODULE_DIR / "docs"
PROMPTS_DIR = MODULE_DIR / "prompts"
SKILLS_DIR = MODULE_DIR / "skills"

# 引擎运行时的数据根（项目/成片/模型）—— 不在模块目录里，避免搬动大文件。
if str(ENGINE_DIR) not in sys.path:
    sys.path.insert(0, str(ENGINE_DIR))

from manju import config as manju_config  # noqa: E402

RUNTIME_ROOT = manju_config.ROOT
PROJECTS_DIR = manju_config.DIRS["projects"]
OUTPUT_DIR = manju_config.DIRS["output"]
MODELS_DIR = manju_config.MLX_MODELS_DIR

# 引擎解释器：优先工作台 .venv（依赖装在工作台），回落引擎自带 .venv
HUB_VENV_PYTHON = hub_paths.venv_python()
ENGINE_VENV_PYTHON = ENGINE_DIR / ".venv" / "bin" / "python"


def python_exe() -> str:
    if Path(HUB_VENV_PYTHON).exists():
        return HUB_VENV_PYTHON
    if ENGINE_VENV_PYTHON.exists():
        return str(ENGINE_VENV_PYTHON)
    return sys.executable
