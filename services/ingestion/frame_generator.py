"""
services/ingestion/frame_generator.py
─────────────────────────────────────
Genera frames de prueba (test patterns) cuando no hay cámaras reales disponibles.
Simula una cámara de vigilancia con:
  - Timestamp en tiempo real
  - Nivel de "actividad" simulado (cambios en patrones)
  - Múltiples patrones para cada cámara (para testing)
"""
from __future__ import annotations

import numpy as np
import cv2
from datetime import datetime, timezone
from pathlib import Path


class MockFrameGenerator:
    """Genera frames de prueba para testing sin cámaras reales."""

    def __init__(self, camera_id: str, width: int = 1920, height: int = 1080):
        self.camera_id = camera_id
        self.width = width
        self.height = height
        self.frame_count = 0
        # Extraer número de cámara para variar el patrón
        try:
            self.cam_num = int(camera_id.split('_')[1])
        except (IndexError, ValueError):
            self.cam_num = 1

    def generate_frame(self) -> np.ndarray:
        """
        Genera un frame de test con:
        - Fondo base con patrón por cámara
        - Timestamp en vivo
        - Simulación de movimiento/actividad
        """
        # Crear frame base (degradado de color por cámara)
        frame = np.zeros((self.height, self.width, 3), dtype=np.uint8)
        
        # Colores base por número de cámara (para diferenciar visualmente)
        colors = [
            (50, 120, 200),    # Azul
            (50, 200, 120),    # Verde
            (200, 120, 50),    # Naranja
            (200, 50, 120),    # Magenta
            (120, 200, 50),    # Lime
        ]
        color = colors[self.cam_num % len(colors)]
        
        # Llenar con color base
        frame[:] = color
        
        # Simular "movimiento" con rectángulos que aparecen y desaparecen
        activity_level = (self.frame_count // 30) % 5  # Cambia cada 30 frames
        for i in range(activity_level):
            x = 200 + i * 300 + ((self.frame_count * 5 + i * 50) % 500)
            y = 200 + ((self.frame_count * 3) % 400)
            cv2.rectangle(
                frame,
                (x, y),
                (x + 100, y + 100),
                (255, 255, 255),
                -1
            )
        
        # Agregar grid de referencia (ayuda en testing)
        for i in range(0, self.width, 200):
            cv2.line(frame, (i, 0), (i, self.height), (100, 100, 100), 1)
        for i in range(0, self.height, 200):
            cv2.line(frame, (0, i), (self.width, i), (100, 100, 100), 1)
        
        # Timestamp en vivo
        now = datetime.now(timezone.utc)
        timestamp_str = now.strftime("%Y-%m-%d %H:%M:%S.%f")[:-3]
        cv2.putText(
            frame,
            f"{self.camera_id} [{timestamp_str}]",
            (50, 80),
            cv2.FONT_HERSHEY_DUPLEX,
            2.0,
            (255, 255, 255),
            2,
        )
        
        # Frame counter para debug
        cv2.putText(
            frame,
            f"Frame: {self.frame_count}",
            (50, self.height - 50),
            cv2.FONT_HERSHEY_SIMPLEX,
            1.5,
            (255, 255, 255),
            2,
        )
        
        self.frame_count += 1
        return frame

    def save_frame_jpeg(self, output_dir: Path) -> Path:
        """Genera un frame y lo guarda como JPEG."""
        output_dir.mkdir(parents=True, exist_ok=True)
        
        frame = self.generate_frame()
        
        # Guardar con timestamp en el nombre para debug
        filename = output_dir / f"frame_{self.frame_count:06d}.jpg"
        success = cv2.imwrite(str(filename), frame, [cv2.IMWRITE_JPEG_QUALITY, 85])
        
        if not success:
            raise RuntimeError(f"Failed to save JPEG to {filename}")
        
        return filename
