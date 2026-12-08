"""
缓存层模块

提供行情数据缓存与情报事件去重能力。

设计要点：
1. 双层缓存：内存缓存（进程内，零依赖、毫秒级）+ Redis（可选，跨进程共享）
2. Redis 不可用时自动降级到纯内存模式，不影响主流程
3. 布隆过滤器用于情报事件去重（Redis 可用时生效，否则退化为内存集合）
"""

import json
import hashlib
import time
from typing import Optional, Any, Dict, List
from collections import OrderedDict

import redis.asyncio as aioredis

from app.core.config import settings


# ==================== Redis 连接池 ====================
redis_client: Optional[aioredis.Redis] = None
_redis_available: bool = False


async def get_redis() -> Optional[aioredis.Redis]:
    """获取 Redis 客户端（单例模式），不可用时返回 None"""
    global redis_client, _redis_available
    if not _redis_available:
        return None
    if redis_client is None:
        redis_client = aioredis.from_url(
            settings.REDIS_URL,
            encoding="utf-8",
            decode_responses=True,
        )
    return redis_client


async def close_redis():
    """关闭 Redis 连接"""
    global redis_client, _redis_available
    if redis_client:
        await redis_client.close()
        redis_client = None
    _redis_available = False


# ==================== 内存缓存（LRU + TTL）====================
class MemoryCache:
    """进程内 LRU 缓存，带 TTL 过期"""

    def __init__(self, max_size: int = 1000):
        self.max_size = max_size
        self._store: "OrderedDict[str, tuple]" = OrderedDict()

    def get(self, key: str) -> Optional[Any]:
        item = self._store.get(key)
        if item is None:
            return None
        value, expire_at = item
        if expire_at and expire_at < time.time():
            self._store.pop(key, None)
            return None
        self._store.move_to_end(key)
        return value

    def set(self, key: str, value: Any, ttl: int = 60):
        expire_at = time.time() + ttl if ttl > 0 else None
        self._store[key] = (value, expire_at)
        self._store.move_to_end(key)
        while len(self._store) > self.max_size:
            self._store.popitem(last=False)

    def delete(self, key: str):
        self._store.pop(key, None)

    def clear(self):
        self._store.clear()


memory_cache = MemoryCache(max_size=2000)


# ==================== 通用缓存工具 ====================
def _make_cache_key(prefix: str, *args) -> str:
    """生成规范化缓存键"""
    raw = f"{prefix}:" + ":".join(str(a) for a in args)
    return hashlib.md5(raw.encode()).hexdigest()


async def cache_get(key: str) -> Optional[Any]:
    """读取缓存（Redis 优先，降级内存）"""
    client = await get_redis()
    if client is not None:
        try:
            data = await client.get(key)
            if data is not None:
                return json.loads(data)
        except Exception:
            pass
    return memory_cache.get(key)


async def cache_set(key: str, value: Any, ttl: int = 60) -> bool:
    """写入缓存（Redis 优先，降级内存）"""
    client = await get_redis()
    if client is not None:
        try:
            serialized = json.dumps(value, ensure_ascii=False, default=str)
            await client.setex(key, ttl, serialized)
            return True
        except Exception:
            pass
    memory_cache.set(key, value, ttl)
    return True


async def cache_delete(key: str) -> bool:
    """删除缓存"""
    client = await get_redis()
    if client is not None:
        try:
            await client.delete(key)
        except Exception:
            pass
    memory_cache.delete(key)
    return True


# ==================== 行情数据缓存 ====================
class MarketCache:
    """行情数据缓存管理器"""

    # 单只股票行情缓存 TTL（秒）- 5秒，保证实时性
    QUOTE_TTL = 5
    # 批量行情缓存 TTL（秒）
    BATCH_QUOTE_TTL = 10
    # 缓存键前缀
    PREFIX_QUOTE = "market:quote"
    PREFIX_BATCH = "market:batches"

    @classmethod
    async def get_quote(cls, stock_code: str) -> Optional[Dict]:
        """获取单只股票行情缓存"""
        key = _make_cache_key(cls.PREFIX_QUOTE, stock_code)
        return await cache_get(key)

    @classmethod
    async def set_quote(
        cls, stock_code: str, data: Dict, ttl: Optional[int] = None
    ) -> bool:
        """写入单只股票行情缓存"""
        key = _make_cache_key(cls.PREFIX_QUOTE, stock_code)
        return await cache_set(key, data, ttl=ttl or cls.QUOTE_TTL)

    @classmethod
    async def delete_quote(cls, stock_code: str) -> bool:
        """删除单只股票行情缓存"""
        key = _make_cache_key(cls.PREFIX_QUOTE, stock_code)
        return await cache_delete(key)


# ==================== 情报事件去重 ====================
class BloomFilter:
    """
    简易布隆过滤器（Bloom Filter）用于情报事件去重

    Redis 可用时用 SETBIT 实现；不可用时退化为内存集合（精确去重）。
    """

    PREFIX = "bloom:intelligence"
    DEFAULT_SIZE = 1_000_000
    DEFAULT_HASH_COUNT = 3

    def __init__(self, name: str):
        self.key = f"{self.PREFIX}:{name}"
        self.n_bits = self.DEFAULT_SIZE
        self.n_hashes = self.DEFAULT_HASH_COUNT
        self._mem: set = set()  # Redis 不可用时的内存降级

    def _hashes(self, item: str) -> List[int]:
        """生成多个哈希值"""
        hashes = []
        for i in range(self.n_hashes):
            h = hashlib.sha256(f"{i}:{item}".encode()).hexdigest()
            hashes.append(int(h, 16) % self.n_bits)
        return hashes

    async def exists(self, item: str) -> bool:
        """检查元素是否可能已存在"""
        client = await get_redis()
        if client is None:
            return item in self._mem
        try:
            hashes = self._hashes(item)
            pipe = client.pipeline()
            for h in hashes:
                pipe.getbit(self.key, h)
            bits = await pipe.execute()
            return all(b == 1 for b in bits)
        except Exception:
            return item in self._mem

    async def add(self, item: str) -> bool:
        """添加元素"""
        client = await get_redis()
        if client is None:
            self._mem.add(item)
            return True
        try:
            hashes = self._hashes(item)
            pipe = client.pipeline()
            for h in hashes:
                pipe.setbit(self.key, h, 1)
            await pipe.execute()
            return True
        except Exception:
            self._mem.add(item)
            return True

    async def check_and_add(self, item: str) -> bool:
        """
        检查并添加：如果不存在则添加返回 True；已存在返回 False。
        """
        if await self.exists(item):
            return False
        await self.add(item)
        return True


# ==================== 初始化哨兵 ====================
async def init_cache():
    """初始化缓存层（应用启动时调用）"""
    global _redis_available
    if not settings.REDIS_ENABLED:
        print("[Cache] Redis disabled by config, using memory cache only")
        return
    try:
        client = aioredis.from_url(
            settings.REDIS_URL, encoding="utf-8", decode_responses=True
        )
        await client.ping()
        redis_client = client
        _redis_available = True
        print("[Cache] Redis connection OK")
    except Exception as e:
        _redis_available = False
        print(f"[Cache] Redis unavailable ({e}), falling back to memory cache")
