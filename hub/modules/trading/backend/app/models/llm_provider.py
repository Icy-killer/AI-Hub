"""
🤖 自定义 LLM 引擎表（v3.4）

虎哥需求：允许设置 LLM 引擎，包括**录入新的模型**。

之前只有硬编码的三档（本地 LM Studio / 在线 MiniMax 1 / 在线 MiniMax 2），
想换模型（比如接 DeepSeek、Kimi、通义、Ollama 别的模型）必须改代码重新打包。

这里存用户自定义引擎：
    name       显示名（"我的 DeepSeek"）
    provider   类型：openai（OpenAI 兼容）/ ollama（本地）/ anthropic
    base_url   接口地址
    model      模型名
    api_key    密钥（★ 存明文是本地应用的取舍，但导出迁移包时必须脱敏）
    enabled    是否启用
    priority   优先级（小的先用）
    slot       显示为「引擎 N」
"""

from datetime import datetime
from typing import Optional

from sqlalchemy import Boolean, Column, DateTime, Integer, String, Text

from app.core.database import Base
from app.core.table_prefix import tbl


class LLMProvider(Base):
    """自定义 LLM 引擎"""

    __tablename__ = tbl("llm_providers")

    id = Column(Integer, primary_key=True, autoincrement=True, comment="主键ID")

    name = Column(String(60), nullable=False, comment="显示名，如 我的DeepSeek")
    provider = Column(
        String(20), default="openai", nullable=False,
        comment="类型：openai(OpenAI兼容) / ollama(本地) / anthropic",
    )
    base_url = Column(String(255), default="", comment="接口地址 Base URL")
    model = Column(String(80), nullable=False, comment="模型名")
    api_key = Column(String(255), default="", comment="API Key（本地存储，导出时脱敏）")
    enabled = Column(Boolean, default=True, comment="是否启用")
    priority = Column(Integer, default=10, comment="优先级，小的优先")
    extra = Column(Text, default="", comment="额外参数（JSON 字符串）")
    created_at = Column(DateTime, default=datetime.utcnow, comment="创建时间")
    updated_at = Column(
        DateTime, default=datetime.utcnow, onupdate=datetime.utcnow, comment="更新时间"
    )

    def to_dict(self, reveal_key: bool = False) -> dict:
        key = self.api_key or ""
        return {
            "id": self.id,
            "name": self.name,
            "provider": self.provider,
            "base_url": self.base_url,
            "model": self.model,
            "api_key_hint": (f"{key[:8]}***{key[-4:]}" if len(key) > 14 else ("***" if key else "")),
            "has_key": bool(key),
            "enabled": bool(self.enabled),
            "priority": self.priority,
            "created_at": self.created_at.isoformat() if self.created_at else None,
        }

    def __repr__(self) -> str:
        return f"<LLMProvider(name={self.name!r}, model={self.model!r}, enabled={self.enabled})>"
