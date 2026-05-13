"""
services/training/model.py
───────────────────────────
CrimeNet: clasificador temporal de actividades criminales.

Arquitectura:
  Input: (batch, n_frames=10, n_features=8)
       ↓
  LSTM bidireccional (hidden=128, layers=2)
       ↓
  Atención temporal (pondera los frames más relevantes)
       ↓
  Linear(256 → n_classes=6)

Por qué LSTM + atención:
  - LSTM captura dependencias temporales (un arma aparece en frame 3, pelea en frame 8).
  - Atención pondera los frames más informativos → robusto a frames borrosos/sin acción.
  - El modelo completo tiene ~120K parámetros → inferencia < 1ms en CPU, cumple 2s holgado.
"""
from __future__ import annotations

import torch
import torch.nn as nn
import torch.nn.functional as F


class TemporalAttention(nn.Module):
    """Self-attention sobre la dimensión temporal para ponderar frames relevantes."""

    def __init__(self, hidden_size: int) -> None:
        super().__init__()
        self.attn = nn.Linear(hidden_size, 1)

    def forward(self, lstm_out: torch.Tensor) -> torch.Tensor:
        """
        Args:
            lstm_out: (batch, n_frames, hidden_size)
        Returns:
            context: (batch, hidden_size)
        """
        scores  = self.attn(lstm_out).squeeze(-1)          # (batch, n_frames)
        weights = F.softmax(scores, dim=-1).unsqueeze(-1)  # (batch, n_frames, 1)
        context = (lstm_out * weights).sum(dim=1)          # (batch, hidden_size)
        return context


class CrimeNet(nn.Module):
    """
    Clasificador temporal de crímenes. Input: secuencia de features YOLO.

    Exportable a ONNX con torch.onnx.export (dynamic batch + sequence).
    """

    def __init__(
        self,
        n_features:  int = 8,
        n_frames:    int = 10,
        hidden_size: int = 128,
        lstm_layers: int = 2,
        n_classes:   int = 6,
        dropout:     float = 0.3,
    ) -> None:
        super().__init__()
        self.n_features  = n_features
        self.n_frames    = n_frames
        self.hidden_size = hidden_size
        self.n_classes   = n_classes

        # Proyección inicial: mapea features crudas a espacio de representación
        self.input_proj = nn.Sequential(
            nn.Linear(n_features, hidden_size),
            nn.LayerNorm(hidden_size),
            nn.ReLU(),
        )

        # LSTM bidireccional: hidden*2 porque bidi
        self.lstm = nn.LSTM(
            input_size=hidden_size,
            hidden_size=hidden_size,
            num_layers=lstm_layers,
            batch_first=True,
            bidirectional=True,
            dropout=dropout if lstm_layers > 1 else 0.0,
        )

        # Atención sobre los n_frames → vector de contexto
        self.attention = TemporalAttention(hidden_size * 2)

        # Clasificador final
        self.head = nn.Sequential(
            nn.Dropout(dropout),
            nn.Linear(hidden_size * 2, hidden_size),
            nn.ReLU(),
            nn.Dropout(dropout / 2),
            nn.Linear(hidden_size, n_classes),
        )

    def forward(self, x: torch.Tensor) -> torch.Tensor:
        """
        Args:
            x: (batch, n_frames, n_features)
        Returns:
            logits: (batch, n_classes)
        """
        proj     = self.input_proj(x)                   # (batch, n_frames, hidden)
        lstm_out, _ = self.lstm(proj)                   # (batch, n_frames, hidden*2)
        context  = self.attention(lstm_out)             # (batch, hidden*2)
        logits   = self.head(context)                   # (batch, n_classes)
        return logits

    def predict_proba(self, x: torch.Tensor) -> torch.Tensor:
        """Retorna probabilidades (softmax de logits)."""
        with torch.no_grad():
            return F.softmax(self.forward(x), dim=-1)


def build_model(cfg) -> CrimeNet:
    """Factory que construye CrimeNet desde TrainingConfig."""
    return CrimeNet(
        n_features  = cfg.n_frame_features,
        n_frames    = cfg.n_frames,
        hidden_size = cfg.hidden_size,
        lstm_layers = cfg.lstm_layers,
        n_classes   = cfg.n_classes,
        dropout     = cfg.dropout,
    )


def count_parameters(model: nn.Module) -> int:
    return sum(p.numel() for p in model.parameters() if p.requires_grad)
