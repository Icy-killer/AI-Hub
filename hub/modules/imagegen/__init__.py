"""贾虎 AI 工作台 · 本地生图模块。

三块合并成一个模块：
  - ComfyUI 引擎（本体不搬，只做管控：启停、探活、模型清单）
  - AI 生成控制台（51 种中文化风格已吸收为风格库）
  - 雪宝出图（并入「专人专图」标签页，角色档案 + 参考图）

数据全在工作台统一库 ``data/hub.db``，表前缀 ``imagegen_``。
"""
from __future__ import annotations

__all__ = ["paths", "comfy", "workflows", "store", "styles", "characters"]
