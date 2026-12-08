"""
LLM 决策模型模块

存储 AI 决策中枢的完整推演过程，包括：
- 7维雷达评分（技术面、基本面、资金面、情绪面、政策面、行业面、市场面）
- LLM 最终决策（买入/卖出/持有）
- 置信度和推理逻辑链

这些记录用于后续策略复盘和模型迭代优化。
"""

from datetime import datetime
from typing import Optional, Dict

from sqlalchemy import String, Float, Integer, DateTime, JSON, ForeignKey, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base
from app.core.table_prefix import tbl


class LLMDecision(Base):
    """LLM 推演记录表 - 存储 AI 决策过程"""

    __tablename__ = tbl("llm_decisions")

    # ==================== 基础字段 ====================
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True, comment="主键ID")

    # ==================== 推演标的 ====================
    stock_code: Mapped[str] = mapped_column(String(20), index=True, nullable=False, comment="股票代码")

    # ==================== 推演轮次 ====================
    round_number: Mapped[int] = mapped_column(Integer, default=1, nullable=False, comment="推演轮次编号（从1开始递增）")

    # ==================== 7维雷达评分 ====================
    dimension_scores: Mapped[Dict] = mapped_column(
        JSON,
        nullable=False,
        comment="7维评分 {technical, fundamental, fund_flow, sentiment, policy, industry, market}"
    )

    # ==================== 决策结果 ====================
    decision: Mapped[str] = mapped_column(String(10), nullable=False, comment="决策：buy/sell/hold")

    # ==================== 置信度 ====================
    confidence: Mapped[float] = mapped_column(Float, comment="置信度（0.0-1.0）")

    # ==================== 推理链 ====================
    reasoning: Mapped[str] = mapped_column(
        JSON,
        default=dict,
        comment="详细推理过程 {summary, key_factors, risks}"
    )

    # ==================== 反面证据 ====================
    opposite_evidence: Mapped[Optional[str]] = mapped_column(
        Text,
        nullable=True,
        comment="反面证据：该决策可能错误的原因",
    )

    # ==================== 使用的引擎 ====================
    engine: Mapped[Optional[str]] = mapped_column(
        String(20),
        nullable=True,
        comment="推理引擎：local(Ollama Qwen3.6-35B)/cloud(MiniMax M3)/rule_engine",
    )

    # ==================== 关联用户 ====================
    user_id: Mapped[Optional[int]] = mapped_column(
        Integer,
        ForeignKey(tbl("users") + ".id", ondelete="SET NULL"),
        nullable=True,
        index=True,
        comment="关联用户ID（多用户隔离）",
    )

    # ==================== 时间戳 ====================
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, comment="创建时间")

    # ==================== 唯一约束 ====================
    __table_args__ = (
        UniqueConstraint("stock_code", "round_number", name="uq_stock_round"),  # 同一股票同一轮次只能有一个决策
    )

    def __repr__(self):
        return f"<LLMDecision(code={self.stock_code}, round={self.round_number}, decision={self.decision})>"
