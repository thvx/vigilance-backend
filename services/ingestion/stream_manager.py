"""
services/ingestion/stream_manager.py
─────────────────────────────────────
Supervisor that starts one CameraWorker per camera and restarts
failed workers automatically.  Entry point for the ingestion service.
"""
from __future__ import annotations

import asyncio
import json
import logging
import os
import signal
import sys
from pathlib import Path

from camera_worker import CameraWorker
from shared.redis_client import RedisStreams

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
log = logging.getLogger("stream_manager")

REDIS_URL      = os.environ["REDIS_URL"]
CAMERAS_CONFIG = os.environ["CAMERAS_CONFIG"]


class StreamManager:
    """
    Starts N camera workers concurrently.
    Each worker is an independent asyncio task — one failure never
    affects the others.
    """

    def __init__(self, cameras: list[dict], redis: RedisStreams) -> None:
        self._cameras = cameras
        self._redis   = redis
        self._tasks: list[asyncio.Task] = []

    async def start(self) -> None:
        log.info("Starting %d camera workers", len(self._cameras))
        for camera in self._cameras:
            worker = CameraWorker(camera, self._redis)
            task = asyncio.create_task(
                self._supervised(worker),
                name=f"worker:{camera['id']}",
            )
            self._tasks.append(task)

        # Run until cancelled
        await asyncio.gather(*self._tasks, return_exceptions=True)

    async def stop(self) -> None:
        log.info("Stopping all workers…")
        for task in self._tasks:
            task.cancel()
        await asyncio.gather(*self._tasks, return_exceptions=True)

    @staticmethod
    async def _supervised(worker: CameraWorker) -> None:
        """Wraps worker.run() so a crash is logged but doesn't propagate."""
        try:
            await worker.run()
        except asyncio.CancelledError:
            log.info("[%s] Worker cancelled", worker.cam_id)
        except Exception as exc:
            log.error("[%s] Worker crashed: %s", worker.cam_id, exc, exc_info=True)


async def main() -> None:
    cameras_path = Path(CAMERAS_CONFIG)
    cameras: list[dict] = json.loads(cameras_path.read_text())
    log.info("Loaded %d cameras from %s", len(cameras), cameras_path)

    redis = RedisStreams(REDIS_URL)
    await redis.connect()

    manager = StreamManager(cameras, redis)

    loop = asyncio.get_running_loop()

    def _shutdown(*_: object) -> None:
        log.info("Shutdown signal received")
        asyncio.create_task(manager.stop())

    for sig in (signal.SIGINT, signal.SIGTERM):
        loop.add_signal_handler(sig, _shutdown)

    try:
        await manager.start()
    finally:
        await redis.close()


if __name__ == "__main__":
    asyncio.run(main())
