"""
情报事件模型模块

存储五源数据采集中心抓取的所有情报事件，包括宏观经济、新闻资讯、公司公告、资金流向和技术信号。
每条事件包含情感评分和影响评分，供智能筛选引擎作为初筛条件。
"""

from datetime import datetime
from typing import Optional, Dict

from sqlalchemy import String, Float, DateTime, Integer, JSON, Enum
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base
from app.core.table_prefix import tbl
import enum


class SourceType(str, enum.Enum):
    """数据来源类型枚举"""
    MACRO = "macro"           # 宏观经济数据（GDP、CPI、PMI等）
    NEWS = "news"             # 财经新闻与舆情
    ANNOUNCEMENT = "announcement"  # 上市公司公告
    FLOW = "fund_flow"        # 资金流向（北向资金、主力净流入等）
    TECH_SIGNAL = "tech_signal"   # 技术信号（金叉/死叉、突破支撑阻力位等）


class IntelligenceEvent(Base):
    """情报事件表 - 存储所有采集的情报数据"""

    __tablename__ = tbl("intelligence_events")

    # ==================== 基础字段 ====================
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True, comment="主键ID")

    # ==================== 事件分类 ====================
    source_type: Mapped[SourceType] = mapped_column(
        Enum(SourceType),
        index=True,
        nullable=False,
        comment="数据来源类型"
    )

    title: Mapped[str] = mapped_column(String(500), nullable=False, comment="事件标题")

    # content 使用 TEXT 类型，存储完整内容摘要（可能很长）
    content: Mapped[str] = mapped_column(JSON, default=dict, comment="事件详情 {summary, raw_url, related_stocks} ")

    # ==================== 评分字段 ====================
    sentiment_score: Mapped[Optional[float]] = mapped_column(
        Float, comment="情感评分（-1.0=利空 ~ +1.0=利好）"
    )
    impact_score: Mapped[Optional[float]] = mapped_column(
        Float, comment="影响评分（0.0=无影响 ~ 10.0=重大事件）"
    )

    # ==================== 时间戳 ====================
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, comment="采集时间")

    # ==================== 扩展信息 ====================
    extra_info: Mapped[Dict] = mapped_column(JSON, default=dict, comment="额外元数据 {source_url, author, tags}")

    def __repr__(self):
        return f"<IntelligenceEvent(type={self.source_type.value}, title='{self.title[:20]}...')>"
