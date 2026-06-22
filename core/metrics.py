"""
Performance metrics with sliding window for accurate recent stats.
"""

import asyncio
import time
import logging
from collections import deque
from datetime import datetime, timezone
from functools import wraps
from typing import Callable, Any

log = logging.getLogger("metrics")

WINDOW_SIZE = 300


class PerformanceMetrics:

    def __init__(self):
        self.frames_received = 0
        self.frames_processed = 0
        self.alerts_generated = 0
        self.total_latency_ms = 0
        self.start_time = datetime.now(timezone.utc)
        self._recent_latencies: deque[float] = deque(maxlen=WINDOW_SIZE)

    def record_frame_received(self):
        self.frames_received += 1

    def record_frame_processed(self, latency_ms: float):
        self.frames_processed += 1
        self.total_latency_ms += latency_ms
        self._recent_latencies.append(latency_ms)

    def record_alert_generated(self):
        self.alerts_generated += 1

    def get_avg_latency_ms(self) -> float:
        if not self._recent_latencies:
            return 0
        return sum(self._recent_latencies) / len(self._recent_latencies)

    def get_p95_latency_ms(self) -> float:
        if not self._recent_latencies:
            return 0
        sorted_latencies = sorted(self._recent_latencies)
        idx = int(len(sorted_latencies) * 0.95)
        return sorted_latencies[min(idx, len(sorted_latencies) - 1)]

    def get_fps(self) -> float:
        elapsed = (datetime.now(timezone.utc) - self.start_time).total_seconds()
        if elapsed == 0:
            return 0
        return self.frames_processed / elapsed

    def get_stats(self) -> dict:
        return {
            "frames_received": self.frames_received,
            "frames_processed": self.frames_processed,
            "alerts_generated": self.alerts_generated,
            "avg_latency_ms": round(self.get_avg_latency_ms(), 2),
            "p95_latency_ms": round(self.get_p95_latency_ms(), 2),
            "fps": round(self.get_fps(), 2),
            "uptime_seconds": (datetime.now(timezone.utc) - self.start_time).total_seconds(),
        }


metrics = PerformanceMetrics()


def measure_latency(func: Callable) -> Callable:
    if asyncio.iscoroutinefunction(func):
        @wraps(func)
        async def wrapper(*args, **kwargs) -> Any:
            start = time.time()
            result = await func(*args, **kwargs)
            latency_ms = (time.time() - start) * 1000
            log.debug("%s latency: %.2fms", func.__name__, latency_ms)
            return result
        return wrapper

    @wraps(func)
    def wrapper(*args, **kwargs) -> Any:
        start = time.time()
        result = func(*args, **kwargs)
        latency_ms = (time.time() - start) * 1000
        log.debug("%s latency: %.2fms", func.__name__, latency_ms)
        return result
    return wrapper
