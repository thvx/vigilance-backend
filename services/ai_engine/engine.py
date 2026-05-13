"""
services/ai_engine/engine.py  (entry point: python -m engine)
──────────────────────────────
Consumes FrameEvent from Redis Streams, runs detection + classification,
publishes DetectionEvent back to Redis.

Performance strategy:
  • asyncio event loop handles I/O (Redis, disk reads).
  • Inference runs in a ThreadPoolExecutor (OpenCV/PyTorch release GIL).
  • Frames are skipped if the inference queue is full (backpressure).
"""
from __future__ import annotations

import asyncio
import logging
import os
import signal
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path

import cv2
import numpy as np

from classifier import CrimeClassifier
from detector import ObjectDetector
from shared.redis_client import RedisStreams
from shared.schemas import (
    ConsumerGroup,
    Detection,
    DetectionEvent,
    FrameEvent,
    StreamKey,
)

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
log = logging.getLogger("ai_engine")

REDIS_URL   = os.environ["REDIS_URL"]
MODEL_PATH  = Path(os.environ.get("MODEL_PATH", "/models"))
CONFIDENCE  = float(os.environ.get("CONFIDENCE_THRESHOLD", "0.55"))
DEVICE      = os.environ.get("DEVICE", "cpu")
WORKERS     = int(os.environ.get("INFERENCE_WORKERS", "2"))   # default conservador
QUEUE_LIMIT = 20   # drop rápido: evita que se acumule trabajo atrasado

# OMP_NUM_THREADS y OMP_WAIT_POLICY llegan del entorno antes del import de torch/ONNX.
# cv2 también respeta OMP; lo forzamos explícitamente por si acaso.
cv2.setNumThreads(int(os.environ.get("OMP_NUM_THREADS", "4")))


class AIEngine:
    def __init__(self) -> None:
        self.redis      = RedisStreams(REDIS_URL)
        self.detector   = ObjectDetector(MODEL_PATH, DEVICE, CONFIDENCE)
        self.classifier = CrimeClassifier()
        self._executor  = ThreadPoolExecutor(max_workers=WORKERS, thread_name_prefix="infer")
        self._queue: asyncio.Queue = asyncio.Queue(maxsize=QUEUE_LIMIT)
        self._running   = True

    async def start(self) -> None:
        await self.redis.connect()
        log.info("AI Engine ready — device=%s workers=%d", DEVICE, WORKERS)

        # Run consumer and inference workers concurrently
        await asyncio.gather(
            self._consume_frames(),
            *[self._inference_worker(i) for i in range(WORKERS)],
        )

    async def stop(self) -> None:
        self._running = False
        self._executor.shutdown(wait=False)
        await self.redis.close()

    # ── Frame consumer ────────────────────────────────────────────
    async def _consume_frames(self) -> None:
        async for msg_id, fields in self.redis.consume(
            StreamKey.FRAMES,
            ConsumerGroup.AI_ENGINE,
            consumer="ai_engine_0",
            count=10,       # lotes más pequeños → presión más suave sobre la cola
            block_ms=100,   # 100ms pause → cede CPU al event loop entre lecturas
        ):
            if not self._running:
                break
            try:
                self._queue.put_nowait(fields)
            except asyncio.QueueFull:
                # Backpressure: drop oldest frame
                try:
                    self._queue.get_nowait()
                    self._queue.put_nowait(fields)
                except asyncio.QueueEmpty:
                    pass

    # ── Inference workers ─────────────────────────────────────────
    async def _inference_worker(self, worker_id: int) -> None:
        loop = asyncio.get_event_loop()
        log.info("Inference worker %d started", worker_id)
        while self._running:
            try:
                fields = await asyncio.wait_for(self._queue.get(), timeout=1.0)
            except asyncio.TimeoutError:
                continue

            try:
                await self._process_frame(loop, fields)
            except Exception as exc:
                log.error("Inference error: %s", exc, exc_info=True)
            finally:
                self._queue.task_done()

    async def _process_frame(self, loop: asyncio.AbstractEventLoop, fields: dict) -> None:
        frame_path  = fields["frame_path"]
        camera_id   = fields["camera_id"]
        timestamp   = fields["timestamp"]
        frame_id    = fields["frame_id"]

        # Load frame in thread (I/O + decode)
        frame = await loop.run_in_executor(self._executor, cv2.imread, frame_path)
        if frame is None:
            return

        # Run detection in thread (releases GIL)
        raw_detections = await loop.run_in_executor(
            self._executor, self.detector.detect, frame
        )

        # Classify (CPU-light, keep in thread for consistency)
        result = await loop.run_in_executor(
            self._executor, self.classifier.classify, raw_detections
        )

        if result is None:
            return  # No crime detected — discard frame

        detections = [
            Detection(
                class_name=d["class_name"],
                confidence=d["confidence"],
                bbox=d["bbox"],
            )
            for d in raw_detections
        ]

        event = DetectionEvent(
            camera_id=camera_id,
            frame_id=frame_id,
            frame_path=frame_path,
            timestamp=timestamp,
            crime_type=result.crime_type,
            confidence=result.confidence,
            detections=detections,
        )

        await self.redis.publish(StreamKey.DETECTIONS, event)
        # Also fan-out to pub/sub for immediate WebSocket delivery
        await self.redis.publish_channel("channel:detections", event)
        log.info(
            "[%s] %s (%.0f%%) — rule: %s",
            camera_id, result.crime_type.value,
            result.confidence * 100, result.matched_rule,
        )


async def main() -> None:
    engine = AIEngine()
    loop = asyncio.get_running_loop()

    def _shutdown(*_: object) -> None:
        asyncio.create_task(engine.stop())

    for sig in (signal.SIGINT, signal.SIGTERM):
        loop.add_signal_handler(sig, _shutdown)

    await engine.start()


if __name__ == "__main__":
    asyncio.run(main())
