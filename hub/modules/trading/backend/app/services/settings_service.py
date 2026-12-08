"""
⚙️ 通用设置服务（KV 配置持久化）

把「改了不保存」的配置项统一收口到这里：
    · 读：优先查用户级配置，回退全局配置，再回退默认值
    · 写： upsert（存在则更新，不存在则插入）
    · 删：删指定键

设计要点：
    · 用独立 session（不依赖请求的 db session）→ 任何地方都能调
    · 内存缓存 + 短 TTL（5 秒）→ 高频读取不压库
    · 写操作立即失效缓存
"""
import time
from typing import Any, Dict, List, Optional

from sqlalchemy import select

from app.core.database import async_session_factory
from app.models.app_setting import AppSetting

# 内存缓存：key(user_id,配置键) → (值, 落盘时间)
_CACHE: Dict[str, Any] = {}
_CACHE_TTL = 5.0


def _ck(user_id: Optional[int], key: str) -> str:
    return f"{user_id or 0}|{key}"


class SettingsService:
    """通用设置服务"""

    async def get(self, key: str, default: Any = None,
                  user_id: Optional[int] = None) -> Any:
        """
        读取配置

        优先级：用户级 → 全局级 → default
        """
        ck = _ck(user_id, key)
        hit = _CACHE.get(ck)
        if hit and (time.time() - hit[1]) < _CACHE_TTL:
            return hit[0]

        async with async_session_factory() as session:
            row = None
            if user_id is not None:
                res = await session.execute(
                    select(AppSetting).where(
                        AppSetting.key == key, AppSetting.user_id == user_id)
                )
                row = res.scalar_one_or_none()
            if row is None:
                res = await session.execute(
                    select(AppSetting).where(
                        AppSetting.key == key, AppSetting.user_id.is_(None))
                )
                row = res.scalar_one_or_none()

        if row is None:
            _CACHE[ck] = (default, time.time())
            return default

        _CACHE[ck] = (row.value, time.time())
        return row.value

    async def set(self, key: str, value: Any,
                  user_id: Optional[int] = None,
                  description: Optional[str] = None) -> Dict[str, Any]:
        """写入（upsert）配置"""
        async with async_session_factory() as session:
            res = await session.execute(
                select(AppSetting).where(
                    AppSetting.key == key, AppSetting.user_id == user_id)
            )
            row = res.scalar_one_or_none()
            if row is None:
                row = AppSetting(key=key, value=value, user_id=user_id,
                                 description=description)
                session.add(row)
            else:
                row.value = value
                if description:
                    row.description = description
            await session.commit()
            await session.refresh(row)
            out = row.to_dict()

        self.invalidate(key, user_id)
        self.invalidate(key, None)
        return out

    async def delete(self, key: str, user_id: Optional[int] = None) -> bool:
        """删除配置"""
        async with async_session_factory() as session:
            res = await session.execute(
                select(AppSetting).where(
                    AppSetting.key == key, AppSetting.user_id == user_id)
            )
            row = res.scalar_one_or_none()
            if row is None:
                return False
            await session.delete(row)
            await session.commit()
        self.invalidate(key, user_id)
        self.invalidate(key, None)
        return True

    async def list_all(self, user_id: Optional[int] = None) -> List[Dict[str, Any]]:
        """列出全部配置项"""
        async with async_session_factory() as session:
            res = await session.execute(
                select(AppSetting).where(
                    (AppSetting.user_id == user_id) | (AppSetting.user_id.is_(None))
                ).order_by(AppSetting.key)
            )
            rows = res.scalars().all()
        return [r.to_dict() for r in rows]

    @staticmethod
    def invalidate(key: str, user_id: Optional[int] = None) -> None:
        """清缓存"""
        _CACHE.pop(_ck(user_id, key), None)

    @staticmethod
    def clear_cache() -> None:
        _CACHE.clear()


settings_service = SettingsService()
