FROM python:3.11-slim

RUN apt-get update && apt-get install -y --no-install-recommends \
    ffmpeg \
    libgl1 \
    libglib2.0-0 \
    git \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

COPY services/training/requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY services/training .
COPY shared /app/shared

# Datos y modelos en volúmenes externos
VOLUME ["/app/data", "/app/data/models"]

ENV PYTHONPATH=/app
ENV OMP_NUM_THREADS=4
ENV OMP_WAIT_POLICY=PASSIVE

# Por defecto corre el pipeline completo
CMD ["python", "pipeline.py"]
