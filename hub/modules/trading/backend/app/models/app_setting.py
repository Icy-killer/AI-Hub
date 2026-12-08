"""
⚙️ 应用设置表（通用 KV 配置）

为什么需要：
    以前多个模块的配置是「改了不保存」（intelligence_service 里就写着 TODO）。
    各种配置散在各处、各自实现持久化，很乱。
    这里做一张通用的 key-value 表 —— 任何模块都能用，
    且随数据库一起迁移（换机器不丢配置）。

用法：
    from app.services.settings_service import settings_service

    await settings_service.get("intelligence.config", default={...})
    await settings_service.set("intelligence.config", {...})
"""

from datetime import datetime
from typing import Any, Dict, Optional

from sqlalchemy import Column, DateTime, Index, Integer, JSON, String, Text

from app.core.database import Base
from app.core.table_prefix import tbl


class AppSetting(Base):
    """应用设置（key-value）"""

    __tablename__ = tbl("app_settings")

    id = Column(Integer, primary_key=True, autoincrement=True, comment="主键ID")

    # 配置键（唯一），如 intelligence.config / ui.theme
    key = Column(String(100), unique=True, index=True, nullable=False, comment="配置键")

    # 配置值（JSON，支持任意结构）
    value = Column(JSON, nullable=False, comment="配置值（JSON）")

    # 可选的用户维度（NULL = 全局配置）
    user_id = Column(Integer, index=True, nullable=True, comment="用户ID，NULL 表示全局配置")

    # 说明（便于维护者理解这个键干什么）
    description = Column(Text, nullable=True, comment="说明")

    updated_at = Column(
        DateTime,
        default=datetime.utcnow,
        onupdate=datetime.utcnow,
        comment="最后更新时间",
    )

    __table_args__ = (
        Index("ix_app_settings_key_user", "key", "user_id"),
    )

    def to_dict(self) -> Dict[str, Any]:
        return {
            "key": self.key,
            "value": self.value,
            "user_id": self.user_id,
            "description": self.description,
            "updated_at": self.updated_at.isoformat() if self.updated_at else None,
        }

    def __repr__(self) -> str:
        return f"<AppSetting(key={self.key}, user_id={self.user_id})>"
