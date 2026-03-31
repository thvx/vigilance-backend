"""
services/ingestion/health_checker.py
──────────────────────────────────────
Background task that:
  1. Consumes METRICS stream from Redis
  2. Caches per-camera status as Redis hash (camera:status:{id})
     → used by the API to serve live metrics without DB round-trips
  3. Runs alongside stream_manager
"""
from __future__ import annotations

import asyncio
import json
import logging

from shared.redis_client import RedisStreams
from shared.schemas import ConsumerGroup, StreamKey

log = logging.getLogger("health_checker")

CACHE_TTL = 30   # Seconds before a camera is considered stale/offline


async def run_metrics_cache(redis: RedisStreams) -> None:
    """Consumes metrics events and writes them into Redis hashes."""
    log.info("Metrics cache writer started")
    async for _msg_id, fields in redis.consume(
        StreamKey.METRICS,
        ConsumerGroup.API,
        consumer="metrics_cache_writer",
        count=50,
        block_ms=200,
    ):
        camera_id = fields.get("camera_id")
        if not camera_id:
            continue
        key = f"camera:status:{camera_id}"
        await redis.client.hset(key, mapping={
            "status":     fields.get("status", "unknown"),
            "fps":        fields.get("fps", "0"),
            "latency_ms": fields.get("latency_ms", "0"),
            "updated_at": fields.get("timestamp", ""),
        })
        # TTL: if no update arrives within CACHE_TTL, status goes stale
        await redis.client.expire(key, CACHE_TTL * 3)
