from __future__ import annotations

import argparse
import shutil
from datetime import datetime, timezone
from pathlib import Path

BACKEND_ROOT = Path(__file__).resolve().parent.parent.parent
PROJECT_ROOT = BACKEND_ROOT.parent

BACKEND_DIRS = ["core", "routers", "repositories", "services", "alembic"]
BACKEND_FILES = [
    "main.py", "config.py", "database.py", "models.py", "auth.py",
    "seed_data.py", "websocket_hub.py", "requirements.txt", "alembic.ini",
]

EXCLUDE_PATTERNS = {
    "__pycache__", ".pyc", ".pyo", ".git", ".env", "venv",
    "node_modules", ".DS_Store", "Thumbs.db",
}


def should_exclude(path: Path) -> bool:
    return any(part in EXCLUDE_PATTERNS or part.endswith((".pyc", ".pyo"))
               for part in path.parts)


def copy_tree(src: Path, dst: Path):
    dst.mkdir(parents=True, exist_ok=True)
    for item in src.rglob("*"):
        if should_exclude(item):
            continue
        rel = item.relative_to(src)
        target = dst / rel
        if item.is_dir():
            target.mkdir(parents=True, exist_ok=True)
        elif item.is_file():
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(item, target)


def build(output_dir: Path, frontend_dist: Path | None):
    if output_dir.exists():
        print(f"Limpiando directorio existente: {output_dir}")
        shutil.rmtree(output_dir)

    print(f"Construyendo en: {output_dir}")
    output_dir.mkdir(parents=True)

    # ── app/ (backend source) ────────────────────────────────

    print("[1/7] Copiando backend...")
    app_dir = output_dir / "app"
    app_dir.mkdir()

    for f in BACKEND_FILES:
        src = BACKEND_ROOT / f
        if src.exists():
            shutil.copy2(src, app_dir / f)

    for d in BACKEND_DIRS:
        src = BACKEND_ROOT / d
        if src.exists():
            copy_tree(src, app_dir / d)

    # ── frontend/ ────────────────────────────────────────────

    print("[2/7] Copiando frontend...")
    if frontend_dist and frontend_dist.exists():
        copy_tree(frontend_dist, output_dir / "frontend")
        print(f"  Frontend copiado desde {frontend_dist}")
    else:
        default_dist = PROJECT_ROOT / "vigilance-frontend" / "dist"
        if default_dist.exists():
            copy_tree(default_dist, output_dir / "frontend")
            print(f"  Frontend copiado desde {default_dist}")
        else:
            (output_dir / "frontend").mkdir()
            print("  AVISO: Frontend dist/ no encontrado. Construye el frontend primero:")
            print("         cd vigilance-frontend && npm run build")

    # ── camera-agent/ ────────────────────────────────────────

    print("[3/7] Copiando camera agent...")
    local_server = PROJECT_ROOT / "local_server"
    camera_agent = output_dir / "camera-agent"

    if local_server.exists():
        camera_agent.mkdir()
        for f in ["main.py", "pa_client.py", "cameras.json", "speakers.json", "requirements.txt"]:
            src = local_server / f
            if src.exists():
                shutil.copy2(src, camera_agent / f)
        print("  Camera agent copiado (local_server -> camera-agent)")
    else:
        camera_agent.mkdir()
        print("  AVISO: local_server/ no encontrado")

    # ── Vigilance.bat (launcher) ────────────────────────────

    launcher = BACKEND_ROOT / "production" / "Vigilance.bat"
    if launcher.exists():
        shutil.copy2(launcher, output_dir / "Vigilance.bat")
        print("  Launcher Vigilance.bat copiado")

    # ── config/ ──────────────────────────────────────────────

    print("[4/7] Copiando configuracion...")
    config_src = BACKEND_ROOT / "production" / "config"
    copy_tree(config_src, output_dir / "config")

    # ── scripts/ ─────────────────────────────────────────────

    print("[5/7] Copiando scripts...")
    scripts_src = BACKEND_ROOT / "production" / "scripts"
    copy_tree(scripts_src, output_dir / "scripts")

    for sh_file in (output_dir / "scripts").glob("*.sh"):
        sh_file.chmod(0o755)

    # ── data/ directories ────────────────────────────────────

    print("[6/7] Creando directorios de datos...")
    for d in ["data/clips", "data/models", "data/pgsql", "data/garnet", "data/pa_audio",
              "logs", "backups", "services"]:
        (output_dir / d).mkdir(parents=True, exist_ok=True)

    pa_audio_readme = BACKEND_ROOT / "data" / "pa_audio" / "README.txt"
    if pa_audio_readme.exists():
        shutil.copy2(pa_audio_readme, output_dir / "data" / "pa_audio" / "README.txt")

    lstm_model = BACKEND_ROOT / "data" / "models" / "lstm_model.pt"
    if lstm_model.exists():
        shutil.copy2(lstm_model, output_dir / "data" / "models" / "lstm_model.pt")
        print("  Modelo LSTM copiado")

    # ── VERSION.txt + README.txt ─────────────────────────────

    print("[7/7] Generando metadatos...")

    version_info = "Vigilance Production Build\n"
    version_info += f"Date: {datetime.now(timezone.utc).strftime('%Y-%m-%d %H:%M:%S UTC')}\n"
    version_info += "Version: 2.0.0\n"
    (output_dir / "VERSION.txt").write_text(version_info)

    readme = """============================================================
 VIGILANCE — Sistema de Vigilancia Distribuida
============================================================

INSTALACION (una sola vez):
  Windows:  powershell -ExecutionPolicy Bypass .\\scripts\\install.ps1
  macOS:    bash scripts/setup.sh

  En Windows, esto descarga las dependencias, configura la base
  de datos, y crea un acceso directo en el Escritorio y Menu Inicio.

USO DIARIO:
  Windows:  Doble clic en "Vigilance" (Escritorio o Menu Inicio)
            Cierra la ventana para detener la aplicacion.
  macOS:    bash scripts/start.sh  /  bash scripts/stop.sh

AUTO-INICIO CON WINDOWS:
  powershell -ExecutionPolicy Bypass .\\scripts\\install.ps1 -AutoStart

  Esto registra Vigilance como servicio de Windows. Inicia
  automaticamente cuando el servidor arranca, como cualquier
  servicio del sistema.

DESINSTALAR:
  Menu Inicio > Vigilance > Desinstalar Vigilance
  O: powershell -ExecutionPolicy Bypass .\\scripts\\uninstall.ps1

BACKUP:
  Windows:  .\\scripts\\backup.ps1
  macOS:    bash scripts/backup.sh

REQUISITOS:
  - Python 3.11 (debe estar en PATH)
  - Conexion a internet (solo para la instalacion)
  - Windows: Visual C++ Redistributable 2015-2022
  - 16GB RAM recomendados

ESTRUCTURA:
  Vigilance.bat   Lanzador de la aplicacion (doble clic)
  app/            Backend FastAPI
  frontend/       Interfaz web React
  camera-agent/   Agente de camaras RTSP
  config/         Configuracion
  scripts/        Scripts de administracion
  services/       PostgreSQL + Garnet (descargados en instalacion)
  data/           Datos persistentes
  logs/           Logs del sistema
  backups/        Backups de base de datos

URLS (cuando esta corriendo):
  Aplicacion: http://localhost:8000/
  API Docs:   http://localhost:8000/api/docs
  Health:     http://localhost:8000/health
"""
    (output_dir / "README.txt").write_text(readme)

    # ── Summary ──────────────────────────────────────────────

    print("")
    print("============================================")
    print(" Build completado")
    print("============================================")
    print(f"  Carpeta: {output_dir}")
    print("")
    print("Siguiente paso:")
    print("  1. Transfiere la carpeta al servidor destino")
    print("  2. Ejecuta el setup:")
    print("     Windows:  .\\scripts\\setup.ps1")
    print("     macOS:    bash scripts/setup.sh")
    print("")


def main():
    parser = argparse.ArgumentParser(description="Build Vigilance production package")
    parser.add_argument("--output", "-o", default=str(PROJECT_ROOT / "vigilance-production"),
                        help="Output directory (default: ../vigilance-production)")
    parser.add_argument("--frontend-dist", "-f", default=None,
                        help="Path to frontend dist/ directory")
    args = parser.parse_args()

    output = Path(args.output).resolve()
    frontend = Path(args.frontend_dist).resolve() if args.frontend_dist else None

    build(output, frontend)


if __name__ == "__main__":
    main()
