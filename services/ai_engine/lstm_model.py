"""
LSTM classifier — third/final stage of the anomaly pipeline.

Architecture (thesis "anomaly_detection_lima" v2.0.0):
  Input [B, 32, 2048]
  -> L2 Norm
  -> LSTM capa 1 (256u, return_seq=True)  -> [B, 32, 256]
  -> Dropout 0.3
  -> LSTM capa 2 (128u, return_seq=False) -> [B, 128]
  -> Dropout 0.3
  -> Dense(64, ReLU)                      -> [B, 64]
  -> Dense(4)                             -> [B, 4]

Classes: Normal, Violencia, Robo, Incidentes (~560K parámetros entrenables)
"""

from __future__ import annotations

from dataclasses import dataclass

import torch
import torch.nn as nn
import torch.nn.functional as F

LSTM_CLASSES = ["Normal", "Violencia", "Robo", "Incidentes"]


@dataclass
class LSTMModelConfig:
    input_dim:    int = 2048
    hidden_dim_1: int = 256
    hidden_dim_2: int = 128
    num_classes:  int = 4
    dropout:      float = 0.0  # 0.0 at inference


class LSTMClassifier(nn.Module):

    def __init__(self, cfg: LSTMModelConfig):
        super().__init__()
        self.cfg = cfg

        self.lstm1 = nn.LSTM(
            input_size=cfg.input_dim,
            hidden_size=cfg.hidden_dim_1,
            num_layers=1,
            batch_first=True,
        )
        self.dropout1 = nn.Dropout(p=cfg.dropout)

        self.lstm2 = nn.LSTM(
            input_size=cfg.hidden_dim_1,
            hidden_size=cfg.hidden_dim_2,
            num_layers=1,
            batch_first=True,
        )
        self.dropout2 = nn.Dropout(p=cfg.dropout)

        self.classifier = nn.Sequential(
            nn.Linear(cfg.hidden_dim_2, 64),
            nn.ReLU(),
            nn.Dropout(p=cfg.dropout),
            nn.Linear(64, cfg.num_classes),
        )

    def forward(self, x: torch.Tensor) -> torch.Tensor:
        x = F.normalize(x, p=2, dim=-1)

        out1, _ = self.lstm1(x)
        out1 = self.dropout1(out1)

        out2, _ = self.lstm2(out1)
        last_hidden = out2[:, -1, :]
        last_hidden = self.dropout2(last_hidden)

        return self.classifier(last_hidden)

    def predict_proba(self, x: torch.Tensor) -> torch.Tensor:
        with torch.no_grad():
            return torch.softmax(self.forward(x), dim=-1)
