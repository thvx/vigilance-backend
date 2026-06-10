"""
backend_external/core/metrics.py
─────────────────────────────────────────────────────────
Métricas para monitoreo de latencia y performance
"""

import time
import logging
from typing import Callable, Any
from functools import wraps
from datetime import datetime, timezone

log = logging.getLogger("metrics")


class PerformanceMetrics:
    """Rastreador de métricas de performance"""
    
    def __init__(self):
        self.frames_received = 0
        self.frames_processed = 0
        self.alerts_generated = 0
        self.total_latency_ms = 0
        self.start_time = datetime.now(timezone.utc)
    
    def record_frame_received(self):
        """Registrar frame recibido"""
        self.frames_received += 1
    
    def record_frame_processed(self, latency_ms: float):
        """Registrar frame procesado con latencia"""
        self.frames_processed += 1
        self.total_latency_ms += latency_ms
    
    def record_alert_generated(self):
        """Registrar alerta generada"""
        self.alerts_generated += 1
    
    def get_avg_latency_ms(self) -> float:
        """Obtener latencia promedio"""
        if self.frames_processed == 0:
            return 0
        return self.total_latency_ms / self.frames_processed
    
    def get_fps(self) -> float:
        """Obtener FPS promedio"""
        elapsed = (datetime.now(timezone.utc) - self.start_time).total_seconds()
        if elapsed == 0:
            return 0
        return self.frames_processed / elapsed
    
    def get_stats(self) -> dict:
        """Obtener estadísticas completas"""
        return {
            "frames_received": self.frames_received,
            "frames_processed": self.frames_processed,
            "alerts_generated": self.alerts_generated,
            "avg_latency_ms": round(self.get_avg_latency_ms(), 2),
            "fps": round(self.get_fps(), 2),
            "uptime_seconds": (datetime.now(timezone.utc) - self.start_time).total_seconds()
        }


# Singleton global
metrics = PerformanceMetrics()


def measure_latency(func: Callable) -> Callable:
    """Decorator para medir latencia de funciones"""
    @wraps(func)
    async def async_wrapper(*args, **kwargs) -> Any:
        start = time.time()
        try:
            result = await func(*args, **kwargs)
            latency_ms = (time.time() - start) * 1000
            log.debug(f"{func.__name__} latency: {latency_ms:.2f}ms")
            return result
        except Exception as e:
            log.error(f"Error en {func.__name__}: {e}")
            raise
    
    @wraps(func)
    def sync_wrapper(*args, **kwargs) -> Any:
        start = time.time()
        try:
            result = func(*args, **kwargs)
            latency_ms = (time.time() - start) * 1000
            log.debug(f"{func.__name__} latency: {latency_ms:.2f}ms")
            return result
        except Exception as e:
            log.error(f"Error en {func.__name__}: {e}")
            raise
    
    if asyncio.iscoroutinefunction(func):
        return async_wrapper
    else:
        return sync_wrapper


import asyncio
