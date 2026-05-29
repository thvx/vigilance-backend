FROM python:3.11-slim

RUN apt-get update && apt-get install -y --no-install-recommends \
    libgl1 \
    libglib2.0-0 \
    libgomp1 \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

COPY services/ai_engine/requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY services/ai_engine .
COPY shared /app/shared

EXPOSE 8001

CMD ["uvicorn", "engine:app", "--host", "0.0.0.0", "--port", "8001", "--log-level", "info"]
