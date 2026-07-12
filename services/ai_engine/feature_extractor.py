"""
Feature extractor — MobileNetV2, second stage of the anomaly pipeline.

Turns a person crop into a [2048] embedding (1280 native + linear
projection) that feeds the LSTM's circular buffer. Frozen backbone,
no gradients.
"""

from __future__ import annotations

import cv2
import torch
import torch.nn as nn
import torchvision.models as models
import torchvision.transforms as T


class MobileNetV2Extractor(nn.Module):

    def __init__(self, output_dim: int = 2048):
        super().__init__()

        backbone = models.mobilenet_v2(weights=models.MobileNet_V2_Weights.DEFAULT)
        self.features = backbone.features
        self.pool = nn.AdaptiveAvgPool2d(1)

        # MobileNetV2 produces 1280 features; project to output_dim for LSTM compatibility
        self.projection = nn.Linear(1280, output_dim)

        for param in self.features.parameters():
            param.requires_grad = False

        self.transform = T.Compose([
            T.Resize((224, 224)),
            T.ConvertImageDtype(torch.float32),
            T.Normalize(mean=[0.485, 0.456, 0.406], std=[0.229, 0.224, 0.225]),
        ])

    def forward(self, x: torch.Tensor) -> torch.Tensor:
        with torch.no_grad():
            feat = self.features(x)
            feat = self.pool(feat).flatten(1)  # [B, 1280]
        return self.projection(feat)  # [B, output_dim]

    def extract_from_frame(self, frame_bgr) -> torch.Tensor:
        frame_rgb = cv2.cvtColor(frame_bgr, cv2.COLOR_BGR2RGB)
        tensor = torch.from_numpy(frame_rgb).permute(2, 0, 1)  # [3, H, W]
        tensor = self.transform(tensor).unsqueeze(0)  # [1, 3, 224, 224]
        tensor = tensor.to(next(self.parameters()).device)
        with torch.no_grad():
            feat = self(tensor)
        return feat.squeeze(0)  # [output_dim]
