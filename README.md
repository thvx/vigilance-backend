# Sistema de Vigilancia Municipal — Backend

Arquitectura de microservicios event-driven para monitoreo en tiempo real
de ~20 cámaras IP Hanwha/Dahua distribuidas en un distrito municipal.

---

## Estructura del proyecto

```
vigilancia/
├── docker-compose.yml
├── .env.example
├── mediamtx/mediamtx.yml          # Config RTSP relay (20 cámaras)
├── nginx/nginx.conf               # Reverse proxy
├── data/
│   ├── cameras.json               # Catálogo de cámaras (editar IPs y nombres)
│   └── models/                    # Pesos de modelos IA
├── shared/
│   ├── schemas.py                 # Contratos de eventos entre servicios
│   └── redis_client.py            # Cliente Redis Streams compartido
├── services/
│   ├── ingestion/                 # Captura de frames RTSP → Redis
│   ├── ai_engine/                 # Detección + clasificación de delitos
│   ├── alert_engine/              # Persistencia + PA + correlación
│   └── api/                       # FastAPI REST + WebSocket
└── frontend-integration/
    └── vigilancia-client.js       # SDK JS para el frontend
```

---

## Inicio rápido

### 1. Configurar variables de entorno

```bash
cp .env.example .env
# Editar .env: contraseñas, SECRET_KEY
```

### 2. Configurar cámaras

Editar `data/cameras.json` con IPs, nombres y ubicaciones reales.
Editar `mediamtx/mediamtx.yml` con las credenciales de cada cámara.

Formato URL por modelo:
- **Hanwha XNP-6370RH**: `rtsp://admin:PASS@IP/profile2/media.smp`
- **Dahua SD5A825GA-HNR**: `rtsp://admin:PASS@IP/cam/realmonitor?channel=1&subtype=0`

### 3. Colocar modelos de IA

```
data/models/
├── yolov8n.pt          # Detección base (se descarga automáticamente si no existe)
└── yolov8n.onnx        # Exportación ONNX para CPU (más rápido)
```

Para exportar ONNX desde PyTorch:
```python
from ultralytics import YOLO
model = YOLO("yolov8n.pt")
model.export(format="onnx", dynamic=True, simplify=True)
```

### 4. Levantar el sistema

```bash
docker compose up -d
```

Servicios disponibles:
| Servicio         | URL                          |
|------------------|------------------------------|
| API REST         | http://localhost/api/        |
| Swagger UI       | http://localhost/api/docs    |
| Streams HLS      | http://localhost/hls/cam_01/index.m3u8 |
| MinIO Console    | http://localhost:9001        |

---

## API Reference

### Autenticación
```
POST /api/auth/token
  body: form-data { username, password }
  → { access_token, token_type, role, username }
```

### Cámaras
```
GET  /api/cameras              → Lista todas las cámaras con estado live
GET  /api/cameras/{id}         → Detalle de una cámara
```

### Alertas
```
GET  /api/alerts/active        → Alertas activas (últimas 24h, sin validar)
GET  /api/alerts               → Histórico con filtros avanzados
     ?camera_id=cam_01
     &crime_type=robbery&crime_type=assault
     &severity=critical&severity=high
     &validation=pending&validation=confirmed
     &date_from=2024-01-01&date_to=2024-01-31
     &search=plaza
     &page=1&page_size=50
GET  /api/alerts/{id}          → Detalle de alerta
PATCH /api/alerts/{id}/validate → { status: "confirmed" | "false_positive" }
```

### Métricas
```
GET /api/metrics/system        → Dashboard: FPS, latencia, uptime, precisión
GET /api/metrics/cameras       → Métricas por cámara
```

### Exportación
```
GET /api/export/alerts/excel   → XLSX con los mismos filtros que /api/alerts
GET /api/export/alerts/{id}/zip → ZIP con metadata JSON + thumbnail
```

### WebSocket
```
WS  /ws/live?token=<jwt>

Mensajes recibidos:
  { "type": "alerts",       "data": { AlertEvent } }
  { "type": "camera_state", "data": { CameraStateEvent } }
  { "type": "ping" }
```

---

## Integración con el frontend

```javascript
import { VigilanciaAPI, VigilanciaWS } from './frontend-integration/vigilancia-client';

// Login
const { access_token, role } = await VigilanciaAPI.login('http://SERVER_IP', 'admin', 'password');

// REST
const api = new VigilanciaAPI('http://SERVER_IP', access_token);
const cameras = await api.getCameras();
const metrics = await api.getSystemMetrics();

// WebSocket en tiempo real
const ws = new VigilanciaWS('http://SERVER_IP', access_token);
ws.on('alerts',       alert => console.log('Nueva alerta:', alert));
ws.on('camera_state', state => console.log('Estado cámara:', state));
ws.connect();

// Exportar Excel con filtros
api.exportAlertsExcel({ severity: ['critical', 'high'], date_from: '2024-01-01' });

// Exportar ZIP de una alerta
api.exportAlertZip('alert-uuid-here');
```

---

## Flujo de datos

```
Cámara RTSP
    ↓ (TCP, pull)
MediaMTX (relay)
    ↓ (RTSP interno localhost:8554)
ingestion/camera_worker.py   [1 worker por cámara, asyncio]
    ↓ Redis Stream: stream:frames
ai_engine/engine.py          [ThreadPoolExecutor, ONNX/PyTorch]
    ↓ Redis Stream: stream:detections
    ↓ Redis Pub/Sub: channel:detections   (WebSocket fan-out inmediato)
alert_engine/engine.py       [PostgreSQL, MinIO, correlación]
    ↓ Redis Stream: stream:alerts
    ↓ Redis Pub/Sub: channel:alerts       (WebSocket fan-out)
api/ws/live_feed.py          [fan-out a todos los clientes WS]
    ↓ WebSocket
Frontend
```

---

## Configuración de hardware recomendada

| Escenario       | CPU          | RAM   | Notas                            |
|-----------------|--------------|-------|----------------------------------|
| Sin GPU (ONNX)  | 16 cores     | 16 GB | ~3–5 FPS/cámara con YOLOv8n ONNX |
| Con GPU         | 8 cores      | 16 GB | ~15–25 FPS/cámara con YOLOv8n    |

Para el servidor virtual municipal sin GPU, el sistema procesará en modo
ONNX Runtime CPU. Con 20 cámaras a 5 FPS cada una = 100 inferencias/seg.
Un servidor de 16 cores puede manejarlo con YOLOv8n (modelo nano).

---

## Variables de entorno

| Variable                   | Por defecto | Descripción                          |
|----------------------------|-------------|--------------------------------------|
| `POSTGRES_*`               | ver .env    | Credenciales PostgreSQL              |
| `MINIO_USER/PASSWORD`      | minioadmin  | Credenciales MinIO                   |
| `SECRET_KEY`               | —           | Clave JWT (cambiar en producción)    |
| `AI_DEVICE`                | cpu         | `cpu` o `cuda:0`                     |
| `CONFIDENCE_THRESHOLD`     | 0.55        | Confianza mínima para detección      |
| `CORRELATION_WINDOW_SECONDS` | 30        | Ventana para correlación multi-cámara |
| `TARGET_FPS`               | 5           | FPS de muestreo por cámara           |

---

## Roles de usuario

| Rol        | Puede hacer                                       |
|------------|---------------------------------------------------|
| operator   | Ver cámaras, alertas, métricas, exportar          |
| supervisor | Todo lo anterior + validar/rechazar alertas       |
| admin      | Todo lo anterior + gestionar usuarios             |

Usuario por defecto: `admin` / `admin123` — **cambiar en producción**.
