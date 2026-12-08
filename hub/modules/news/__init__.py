"""新闻讯息 —— 贾虎 AI 工作台模块。

原项目：~/WorkBuddy/AI综合办公台/assets/news
迁入位置：~/AI-Hub/hub/modules/news

要点：
  - 数据在工作台统一库 `data/hub.db`（表前缀 `news_`）
  - 输出 **HTML 页面**（不是 PNG），A3 横版 · 左右并列
  - AI 走 `hub.ai`，模块自己不读 .env
  - 报头品牌中性，**不再出现旧品牌名**
"""
from __future__ import annotations

__all__ = ["paths", "store", "render", "ai_helper", "collector", "service"]
