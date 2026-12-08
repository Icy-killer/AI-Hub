"""
情报服务模块

负责情报事件的管理和采集配置。
核心功能：
1. 事件列表查询（支持按来源类型和影响评分筛选）
2. 采集配置管理（启用的数据源、采集间隔）
3. 布隆过滤器去重

注意：实际的数据采集爬虫将在独立的任务调度器中运行，本服务主要负责数据存储和查询。
"""

from typing import Optional, List, Dict, Any, Tuple

from sqlalchemy import select, func
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import async_session_factory
from app.models.intelligence_event import IntelligenceEvent, SourceType
from app.schemas.intelligence import IntelligenceConfigUpdate


class IntelligenceService:
    """情报服务 - 事件管理和采集配置"""

    # ==================== 默认采集配置 ====================
    DEFAULT_CONFIG = {
        "enabled_sources": [st.value for st in SourceType],
        "fetch_interval_minutes": 5,
    }

    # 持久化配置键（存 app_settings 表）
    CONFIG_KEY = "intelligence.config"

    def __init__(self):
        self._bloom_filter = None  # Lazy import

    async def list_events(
        self,
        source_type: Optional[SourceType] = None,
        min_impact: Optional[float] = None,
        page: int = 1,
        page_size: int = 20,
    ) -> Tuple[List[Dict[str, Any]], int]:
        """
        查询情报事件列表（支持筛选和分页）

        Args:
            source_type: 数据来源类型筛选
            min_impact: 最低影响评分
            page: 页码
            page_size: 每页数量

        Returns:
            (事件列表, 总数)
        """
        async with async_session_factory() as session:
            # 构建查询
            query = select(IntelligenceEvent)
            count_query = select(func.count(IntelligenceEvent.id))

            # 应用筛选条件
            if source_type:
                query = query.where(IntelligenceEvent.source_type == source_type)
                count_query = count_query.where(IntelligenceEvent.source_type == source_type)

            if min_impact is not None:
                query = query.where(IntelligenceEvent.impact_score >= min_impact)
                count_query = count_query.where(IntelligenceEvent.impact_score >= min_impact)

            # 获取总数
            total_result = await session.execute(count_query)
            total = total_result.scalar_one()

            # 应用分页和排序（按时间倒序）
            query = query.order_by(IntelligenceEvent.created_at.desc())
            query = query.offset((page - 1) * page_size).limit(page_size)

            result = await session.execute(query)
            events = result.scalars().all()

            return [self._event_to_dict(e) for e in events], total

    async def get_event(self, event_id: int) -> Optional[Dict[str, Any]]:
        """获取单个情报事件详情"""
        try:
            async with async_session_factory() as session:
                event = await session.get(IntelligenceEvent, event_id)
                if not event:
                    return None
                return self._event_to_dict(event)
        except Exception as e:
            print(f"[IntelligenceService] Failed to get event {event_id}: {e}")
            return None

    async def get_config(self) -> Dict[str, Any]:
        """
        获取采集配置

        ★ v3.2：从数据库持久化读取（改完能保存了，不再是「改了就没」）
        """
        from app.services.settings_service import settings_service

        try:
            stored = await settings_service.get(self.CONFIG_KEY, default=None)
        except Exception as e:
            print(f"[IntelligenceService] 配置读取失败，用默认值: {e}")
            stored = None

        config = dict(self.DEFAULT_CONFIG)   # 浅拷贝副本，避免污染类属性
        if isinstance(stored, dict):
            config.update(stored)
        return config

    async def update_config(
        self,
        config_data: IntelligenceConfigUpdate,
    ) -> Dict[str, Any]:
        """
        更新采集配置

        Args:
            config_data: 新配置数据

        Returns:
            更新后的配置
        """
        current_config = await self.get_config()

        if config_data.enabled_sources is not None:
            current_config["enabled_sources"] = [st.value for st in config_data.enabled_sources]

        if config_data.fetch_interval_minutes is not None:
            current_config["fetch_interval_minutes"] = config_data.fetch_interval_minutes

        # ★ v3.2：持久化到数据库（原来这里只是 TODO，改了不保存）
        try:
            from app.services.settings_service import settings_service

            await settings_service.set(
                self.CONFIG_KEY, current_config,
                description="情报采集配置：启用的数据源 + 采集间隔（分钟）",
            )
        except Exception as e:
            print(f"[IntelligenceService] 配置保存失败: {e}")

        return current_config

    async def add_event(self, event_data: Dict[str, Any]) -> bool:
        """
        添加情报事件（数据采集器调用）

        Args:
            event_data: 事件数据字典

        Returns:
            True=成功添加，False=重复已存在
        """
        try:
            # 1. 布隆过滤器去重
            bloom_key = f"{event_data.get('source_type', 'unknown')}:{event_data.get('title', '')[:50]}"
            if self._bloom_filter:
                exists = await self._bloom_filter.check_and_add(bloom_key)
                if not exists:
                    return False  # 已存在，跳过

            # 2. 写入数据库
            async with async_session_factory() as session:
                event = IntelligenceEvent(
                    source_type=SourceType(event_data.get("source_type", "news")),
                    title=event_data.get("title", ""),
                    content=event_data.get("content", {}),
                    sentiment_score=event_data.get("sentiment_score"),
                    impact_score=event_data.get("impact_score"),
                )
                session.add(event)
                await session.commit()
                return True
        except Exception as e:
            print(f"[IntelligenceService] Failed to add event: {e}")
            return False

    def _event_to_dict(self, event: IntelligenceEvent) -> Dict[str, Any]:
        """将事件 ORM 对象转换为字典"""
        source_type_val = event.source_type.value if isinstance(event.source_type, SourceType) else event.source_type
        return {
            "id": event.id,
            "source_type": source_type_val,
            "title": event.title,
            "content": event.content or {},
            "sentiment_score": event.sentiment_score,
            "impact_score": event.impact_score,
            "created_at": event.created_at,
        }
