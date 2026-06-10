"""
backend_external/core/cache.py
─────────────────────────────────────────────────────────
Cache con Redis para baja latencia
"""

import redis.asyncio as redis
from typing import Optional, Any
import json
import logging

log = logging.getLogger("cache")


class CacheManager:
    """Gestor de cache con Redis"""
    
    def __init__(self, redis_url: str):
        self.redis_url = redis_url
        self.redis: Optional[redis.Redis] = None
    
    async def connect(self):
        """Conectar a Redis"""
        self.redis = await redis.from_url(self.redis_url, decode_responses=True)
        log.info("✓ Redis conectado")
    
    async def disconnect(self):
        """Desconectar de Redis"""
        if self.redis:
            await self.redis.close()
    
    async def get(self, key: str) -> Optional[Any]:
        """Obtener del cache"""
        if not self.redis:
            return None
        try:
            value = await self.redis.get(key)
            if value:
                return json.loads(value)
            return None
        except Exception as e:
            log.error(f"Cache get error: {e}")
            return None
    
    async def set(self, key: str, value: Any, ttl: int = 3600) -> bool:
        """Guardar en cache"""
        if not self.redis:
            return False
        try:
            await self.redis.setex(key, ttl, json.dumps(value))
            return True
        except Exception as e:
            log.error(f"Cache set error: {e}")
            return False
    
    async def delete(self, key: str) -> bool:
        """Eliminar del cache"""
        if not self.redis:
            return False
        try:
            await self.redis.delete(key)
            return True
        except Exception as e:
            log.error(f"Cache delete error: {e}")
            return False
    
    async def get_cameras_cache(self, server_id: str) -> Optional[list]:
        """Obtener cámaras en cache"""
        return await self.get(f"cameras:{server_id}")
    
    async def set_cameras_cache(self, server_id: str, cameras: list):
        """Cachear cámaras (TTL: 1 hora)"""
        await self.set(f"cameras:{server_id}", cameras, ttl=3600)
    
    async def get_alerts_cache(self, limit: int = 50) -> Optional[list]:
        """Obtener alertas recientes en cache"""
        return await self.get(f"alerts:recent:{limit}")
    
    async def set_alerts_cache(self, alerts: list, limit: int = 50):
        """Cachear alertas recientes (TTL: 5 min)"""
        await self.set(f"alerts:recent:{limit}", alerts, ttl=300)
    
    async def publish_alert(self, channel: str, alert: dict) -> int:
        """Publicar alerta en Redis Pub/Sub"""
        if not self.redis:
            return 0
        try:
            return await self.redis.publish(channel, json.dumps(alert))
        except Exception as e:
            log.error(f"Publish error: {e}")
            return 0


# Singleton global
cache_manager: Optional[CacheManager] = None


def get_cache_manager() -> CacheManager:
    """Obtener instancia global de cache"""
    global cache_manager
    if not cache_manager:
        raise RuntimeError("Cache no inicializado")
    return cache_manager


async def init_cache(redis_url: str):
    """Inicializar cache"""
    global cache_manager
    cache_manager = CacheManager(redis_url)
    await cache_manager.connect()


async def close_cache():
    """Cerrar cache"""
    global cache_manager
    if cache_manager:
        await cache_manager.disconnect()
