"""
backend_external/models.py
─────────────────────────────────────────────────────────
Modelos SQLAlchemy para base de datos central
"""

from sqlalchemy import Column, String, DateTime, Float, Integer, JSON, Boolean, ForeignKey
from sqlalchemy.ext.declarative import declarative_base
from sqlalchemy.orm import relationship
from datetime import datetime, timezone

Base = declarative_base()


class ServerLocal(Base):
    """Servidor local registrado"""
    __tablename__ = "servers_local"
    
    id = Column(String, primary_key=True)
    name = Column(String, nullable=False)
    ip_address = Column(String, nullable=True)
    status = Column(String, default="offline")
    last_heartbeat = Column(DateTime, default=lambda: datetime.now(timezone.utc))
    created_at = Column(DateTime, default=lambda: datetime.now(timezone.utc))
    
    cameras = relationship("Camera", back_populates="server_local")
    frames = relationship("Frame", back_populates="server_local")


class Camera(Base):
    """Cámara IP"""
    __tablename__ = "cameras"
    
    id = Column(String, primary_key=True)
    name = Column(String, nullable=False)
    server_local_id = Column(String, ForeignKey("servers_local.id"))
    rtsp_url = Column(String, nullable=False)
    resolution = Column(String, default="1920x1080")
    fps = Column(Integer, default=5)
    status = Column(String, default="offline")
    created_at = Column(DateTime, default=lambda: datetime.now(timezone.utc))
    
    server_local = relationship("ServerLocal", back_populates="cameras")
    frames = relationship("Frame", back_populates="camera")
    alerts = relationship("Alert", back_populates="camera")


class Frame(Base):
    """Frame capturado de cámara"""
    __tablename__ = "frames"
    
    id = Column(String, primary_key=True)
    camera_id = Column(String, ForeignKey("cameras.id"))
    server_local_id = Column(String, ForeignKey("servers_local.id"))
    timestamp = Column(DateTime, default=lambda: datetime.now(timezone.utc))
    width = Column(Integer)
    height = Column(Integer)
    s3_path = Column(String, nullable=True)  # Ruta en MinIO/S3
    processed = Column(Boolean, default=False)
    ai_results = Column(JSON, nullable=True)
    
    camera = relationship("Camera", back_populates="frames")
    server_local = relationship("ServerLocal", back_populates="frames")
    alerts = relationship("Alert", back_populates="frame")


class Alert(Base):
    """Alerta generada por IA o evento"""
    __tablename__ = "alerts"
    
    id = Column(String, primary_key=True)
    camera_id = Column(String, ForeignKey("cameras.id"))
    frame_id = Column(String, ForeignKey("frames.id"), nullable=True)
    alert_type = Column(String)  # "person", "vehicle", "intrusion", etc.
    confidence = Column(Float)
    severity = Column(String, default="medium")  # low, medium, high, critical
    description = Column(String)
    alert_metadata = Column("metadata", JSON)
    created_at = Column(DateTime, default=lambda: datetime.now(timezone.utc))
    acknowledged = Column(Boolean, default=False)
    
    camera = relationship("Camera", back_populates="alerts")
    frame = relationship("Frame", back_populates="alerts")


class User(Base):
    """Usuario del sistema"""
    __tablename__ = "users"
    
    id = Column(String, primary_key=True)
    username = Column(String, unique=True, nullable=False)
    email = Column(String, unique=True, nullable=False)
    hashed_password = Column(String)
    role = Column(String, default="viewer")  # admin, operator, viewer
    is_active = Column(Boolean, default=True)
    created_at = Column(DateTime, default=lambda: datetime.now(timezone.utc))
