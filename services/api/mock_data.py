import random
from datetime import datetime, timedelta

# ─────────────────────────────────────────────
# 🧠 MAPEO ESPAÑOL ↔ INGLÉS (CLAVE)
# ─────────────────────────────────────────────
CRIME_MAP = {
    "robo": "robbery",
    "hurto": "theft",
    "agresion": "assault",
    "vandalismo": "vandalism",

    "robbery": "robbery",
    "theft": "theft",
    "assault": "assault",
    "vandalism": "vandalism",
}

# 🔥 tipos base (en español)
CRIME_TYPES = ["robo", "hurto", "agresion", "vandalismo"]

SEVERITIES = ["low", "medium", "high"]
VALIDATIONS = ["pending", "confirmed", "false_positive"]


# ─────────────────────────────────────────────
# 📹 MOCK CAMERAS
# ─────────────────────────────────────────────
def generate_mock_cameras():
    return [
        {
            "id": "CAM-001",
            "name": "Av. Túpac Amaru - Km 5",
            "location": "Cruce con Av. Izaguirre",
            "zone": "Sector Norte",
            "status": "online",
            "fps": 30,
            "lat": -11.9901,
            "lng": -77.0578
        },
        {
            "id": "CAM-002",
            "name": "Plaza Cívica de Independencia",
            "location": "Frente a Municipalidad",
            "zone": "Centro Cívico",
            "status": "online",
            "fps": 28,
            "lat": -11.9915,
            "lng": -77.0560
        },
        {
            "id": "CAM-003",
            "name": "Mercado de Productores",
            "location": "Av. Gerardo Unger",
            "zone": "Mercado Central",
            "status": "online",
            "fps": 32,
            "lat": -11.9921,
            "lng": -77.0544
        },
        {
            "id": "CAM-004",
            "name": "MegaPlaza - Entrada Principal",
            "location": "Av. Alfredo Mendiola",
            "zone": "Zona Comercial",
            "status": "warning",
            "fps": 24,
            "lat": -11.9930,
            "lng": -77.0521
        },
        {
            "id": "CAM-005",
            "name": "Parque El Naranjal",
            "location": "Urb. El Naranjal",
            "zone": "Zona Residencial",
            "status": "online",
            "fps": 29,
            "lat": -11.9940,
            "lng": -77.0510
        },
        {
            "id": "CAM-006",
            "name": "Estación Naranjal - Metro",
            "location": "Metropolitano",
            "zone": "Transporte",
            "status": "online",
            "fps": 35,
            "lat": -11.9950,
            "lng": -77.0500
        },
        {
            "id": "CAM-007",
            "name": "IE República de Colombia",
            "location": "Av. Carlos Izaguirre",
            "zone": "Zona Escolar",
            "status": "offline",
            "fps": 0,
            "lat": -11.9960,
            "lng": -77.0490
        },
        {
            "id": "CAM-008",
            "name": "Paradero Payet",
            "location": "Av. Túpac Amaru Km 6.5",
            "zone": "Transporte",
            "status": "online",
            "fps": 31,
            "lat": -11.9970,
            "lng": -77.0480
        }
    ]


# ─────────────────────────────────────────────
# 🚨 MOCK ALERTS (AHORA COMPATIBLE FRONT + BACK)
# ─────────────────────────────────────────────
def generate_mock_alerts(total=100):

    alerts = []
    cameras = generate_mock_cameras()

    for i in range(total):

        camera = random.choice(cameras)

        # 🔥 elegimos crimen en español
        crime_es = random.choice(CRIME_TYPES)

        # 🔥 lo convertimos a formato estándar (inglés)
        crime = CRIME_MAP[crime_es]

        # 🔥 severidad coherente
        if crime in ["robbery", "assault"]:
            severity = "high"
        elif crime == "theft":
            severity = "medium"
        else:
            severity = "low"

        alerts.append({
            "id": f"ALT-{i}-{random.randint(1000,9999)}",
            "camera_id": camera["id"],
            "camera_name": camera["name"],
            "location": camera["location"],

            # 🔥 AHORA SIEMPRE CONSISTENTE
            "crime_type": crime,
            "severity": severity,

            "confidence": round(random.uniform(0.75, 0.98), 2),

            "timestamp": (
                datetime.now() - timedelta(minutes=i)
            ).isoformat(),

            "thumbnail_url": None,
            "clip_url": None,
            "pa_triggered": False,

            "validation_status": random.choice(VALIDATIONS),
            "validated_by": None,
            "validated_at": None
        })

    return alerts


# ─────────────────────────────────────────────
# 🧠 MOCK PREDICTION
# ─────────────────────────────────────────────
def generate_mock_prediction():

    cameras = generate_mock_cameras()
    camera = random.choice(cameras)

    crime_es = random.choice(CRIME_TYPES)
    crime = CRIME_MAP[crime_es]

    return {
        "prediction": crime,
        "confidence": round(random.uniform(0.75, 0.98), 2),
        "camera_id": camera["id"],
        "timestamp": datetime.now().isoformat()
    }