"""
Redis Pub/Sub event bus for inter-service communication.

Channels:
  - vigilance:anomaly_detected — AI pipeline publishes, alert_service subscribes
  - vigilance:alert_created — alert_service publishes after persisting
  - vigilance:frame_ingested — ingestion_service publishes per batch
"""

from __future__ import annotations

import asyncio
import json
import logging
from typing import Any, Callable, Coroutine

import redis.asyncio as aioredis

log = logging.getLogger("events")

_redis: aioredis.Redis | None = None
_subscribers: dict[str, list[Callable]] = {}
_listener_task: asyncio.Task | None = None


async def init_event_bus(redis_url: str) -> None:
    global _redis
    try:
        _redis = await aioredis.from_url(redis_url, decode_responses=True)
        log.info("Event bus Redis conectado")
    except Exception as e:
        log.warning("Event bus Redis no disponible: %s", e)
        _redis = None


async def close_event_bus() -> None:
    global _redis, _listener_task
    if _listener_task and not _listener_task.done():
        _listener_task.cancel()
        try:
            await _listener_task
        except asyncio.CancelledError:
            pass
    if _redis:
        await _redis.close()
        _redis = None


async def publish(channel: str, data: Any) -> int:
    if not _redis:
        log.debug("Event bus no disponible, evento %s descartado", channel)
        return 0
    try:
        payload = json.dumps(data, default=str)
        return await _redis.publish(channel, payload)
    except Exception as e:
        log.error("Error publicando en %s: %s", channel, e)
        return 0


def subscribe(channel: str, handler: Callable[..., Coroutine]) -> None:
    _subscribers.setdefault(channel, []).append(handler)


async def start_listening() -> None:
    global _listener_task
    if not _redis or not _subscribers:
        return
    _listener_task = asyncio.create_task(_listen_loop())


async def _listen_loop() -> None:
    if not _redis:
        return
    pubsub = _redis.pubsub()
    channels = list(_subscribers.keys())
    await pubsub.subscribe(*channels)
    log.info("Escuchando en canales: %s", channels)

    try:
        async for message in pubsub.listen():
            if message["type"] != "message":
                continue
            channel = message["channel"]
            try:
                data = json.loads(message["data"])
            except (json.JSONDecodeError, TypeError):
                continue

            for handler in _subscribers.get(channel, []):
                try:
                    await handler(data)
                except Exception as e:
                    log.error("Error en handler de %s: %s", channel, e)
    except asyncio.CancelledError:
        pass
    finally:
        await pubsub.unsubscribe(*channels)
        await pubsub.close()
