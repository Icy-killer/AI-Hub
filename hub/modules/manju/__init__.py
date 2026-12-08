"""贾虎 AI 工作台 · 本地漫剧模块。

原项目 `~/Documents/AI 漫剧`（交付归档）+ `~/.manju`（运行数据根）迁入工作台：
  - 代码   → ``hub/modules/manju/engine/``（引擎）、``hub/modules/manju/plugin/``（DSH 插件）
  - 资源   → ``hub/modules/manju/{prompts,skills,docs,assets,workflows}``
  - 数据   → 工作台统一库 ``data/hub.db``，表前缀 ``manju_``
  - 产物   → 仍留在原处（``~/.manju/projects``、``~/.manju/output``），库里存路径

**这是一个半成品模块**（用户明说「稍后再迭代」）。
`manju_stage_status` 表如实记录每个阶段「实现了没有」，
界面直接照着显示，不硬凑功能。
"""
from __future__ import annotations

__all__ = ["paths", "store", "doctor", "server"]
