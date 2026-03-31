"""
shared/redis_client.py
──────────────────────
Thin async Redis wrapper with Stream helpers.
Keeps all stream I/O in one place so services stay clean.
"""
from __future__ import annotations

import json
import logging
from dataclasses import asdict
from typing import Any, AsyncIterator

import redis.asyncio as aioredis

log = logging.getLogger(__name__)


class RedisStreams:
    """Async Redis Streams client with consumer-group support."""

    def __init__(self, url: str) -> None:
        self._url = url
        self._client: aioredis.Redis | None = None

    async def connect(self) -> None:
        self._client = await aioredis.from_url(
            self._url,
            encoding="utf-8",
            decode_responses=True,
            socket_keepalive=True,
            socket_connect_timeout=5,
            retry_on_timeout=True,
        )
        log.info("Redis connected: %s", self._url)

    async def close(self) -> None:
        if self._client:
            await self._client.aclose()

    @property
    def client(self) -> aioredis.Redis:
        assert self._client, "Redis not connected — call connect() first"
        return self._client

    # ── Publish ───────────────────────────────────────────────────
    async def publish(self, stream: str, payload: Any) -> str:
        """Serialize dataclass → JSON fields and XADD to stream."""
        data = asdict(payload) if hasattr(payload, "__dataclass_fields__") else payload
        flat = {k: json.dumps(v) if not isinstance(v, str) else v for k, v in data.items()}
        msg_id = await self.client.xadd(stream, flat, maxlen=10_000, approximate=True)
        return msg_id

    # ── Consumer group bootstrap ──────────────────────────────────
    async def ensure_group(self, stream: str, group: str) -> None:
        try:
            await self.client.xgroup_create(stream, group, id="0", mkstream=True)
        except aioredis.ResponseError as e:
            if "BUSYGROUP" not in str(e):
                raise

    # ── Consume ───────────────────────────────────────────────────
    async def consume(
        self,
        stream: str,
        group: str,
        consumer: str,
        count: int = 10,
        block_ms: int = 100,
    ) -> AsyncIterator[tuple[str, dict]]:
        """
        Yields (message_id, fields) from the stream.
        ACKs automatically after yield returns.
        """
        await self.ensure_group(stream, group)
        while True:
            results = await self.client.xreadgroup(
                groupname=group,
                consumername=consumer,
                streams={stream: ">"},
                count=count,
                block=block_ms,
            )
            if not results:
                continue
            for _, messages in results:
                for msg_id, raw in messages:
                    # Deserialize JSON fields back to Python types
                    fields: dict[str, Any] = {}
                    for k, v in raw.items():
                        try:
                            fields[k] = json.loads(v)
                        except (json.JSONDecodeError, TypeError):
                            fields[k] = v
                    yield msg_id, fields
                    await self.client.xack(stream, group, msg_id)

    # ── Simple pub/sub channel (for WebSocket fan-out) ────────────
    async def publish_channel(self, channel: str, data: Any) -> None:
        payload = json.dumps(
            asdict(data) if hasattr(data, "__dataclass_fields__") else data
        )
        await self.client.publish(channel, payload)

    async def subscribe_channel(self, channel: str) -> AsyncIterator[dict]:
        pubsub = self.client.pubsub()
        await pubsub.subscribe(channel)
        async for message in pubsub.listen():
            if message["type"] == "message":
                yield json.loads(message["data"])
