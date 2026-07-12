"""
Circular buffer of MobileNetV2 embeddings — one per camera.

Accumulates the last `size` embeddings; once full, feeds the LSTM
a [1, size, feature_dim] chronologically-ordered sequence.
"""

from __future__ import annotations

import threading

import torch


class CircularFeatureBuffer:

    def __init__(self, size: int = 32, feature_dim: int = 2048):
        self.size = size
        self.feature_dim = feature_dim
        self.buffer = torch.zeros(size, feature_dim)
        self.count = 0
        self.write_pos = 0
        self._lock = threading.Lock()

    def push(self, embedding: torch.Tensor) -> None:
        with self._lock:
            self.buffer[self.write_pos] = embedding.detach().cpu()
            self.write_pos = (self.write_pos + 1) % self.size
            self.count = min(self.count + 1, self.size)

    def is_ready(self) -> bool:
        return self.count >= self.size

    def get_sequence(self) -> torch.Tensor:
        """Returns [1, size, feature_dim] in chronological order."""
        with self._lock:
            if self.count < self.size:
                seq = self.buffer[:self.count].clone()
                pad = self.buffer[self.count - 1].unsqueeze(0).expand(
                    self.size - self.count, -1
                )
                seq = torch.cat([seq, pad], dim=0)
            else:
                idx = [(self.write_pos + i) % self.size for i in range(self.size)]
                seq = self.buffer[idx].clone()
            return seq.unsqueeze(0)  # [1, size, feature_dim]

    def reset(self) -> None:
        with self._lock:
            self.buffer.zero_()
            self.count = 0
            self.write_pos = 0
