"""
models.py — ORM models with optimized indexes for query performance.
"""

from sqlalchemy import (
    Boolean, Column, DateTime, Float, ForeignKey, Index, Integer, JSON, String, func,
)
from sqlalchemy.orm import DeclarativeBase, relationship


class Base(DeclarativeBase):
    pass


class ServerLocal(Base):
    __tablename__ = "servers_local"

    id = Column(String, primary_key=True)
    name = Column(String, nullable=False)
    ip_address = Column(String, nullable=True)
    status = Column(String, default="offline")
    last_heartbeat = Column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())
    created_at = Column(DateTime(timezone=True), server_default=func.now())

    cameras = relationship("Camera", back_populates="server_local")
    frames = relationship("Frame", back_populates="server_local")


class Camera(Base):
    __tablename__ = "cameras"
    __table_args__ = (
        Index("ix_cameras_server_local_id", "server_local_id"),
        Index("ix_cameras_status", "status"),
    )

    id = Column(String, primary_key=True)
    name = Column(String, nullable=True)
    location = Column(String, nullable=True)
    server_local_id = Column(String, ForeignKey("servers_local.id"))
    resolution = Column(String, default="1920x1080")
    fps = Column(Integer, default=15)
    status = Column(String, default="offline")
    created_at = Column(DateTime(timezone=True), server_default=func.now())

    server_local = relationship("ServerLocal", back_populates="cameras")
    frames = relationship("Frame", back_populates="camera")
    alerts = relationship("Alert", back_populates="camera")


class Frame(Base):
    __tablename__ = "frames"
    __table_args__ = (
        Index("ix_frames_timestamp_desc", "timestamp", postgresql_using="btree"),
        Index("ix_frames_camera_id", "camera_id"),
        Index("ix_frames_camera_ts", "camera_id", "timestamp"),
        Index("ix_frames_processed", "processed", "camera_id"),
    )

    id = Column(String, primary_key=True)
    camera_id = Column(String, ForeignKey("cameras.id"))
    server_local_id = Column(String, ForeignKey("servers_local.id"))
    timestamp = Column(DateTime(timezone=True), server_default=func.now())
    width = Column(Integer)
    height = Column(Integer)
    s3_path = Column(String, nullable=True)
    processed = Column(Boolean, default=False)
    ai_results = Column(JSON, nullable=True)

    camera = relationship("Camera", back_populates="frames")
    server_local = relationship("ServerLocal", back_populates="frames")
    alerts = relationship("Alert", back_populates="frame")


class Alert(Base):
    __tablename__ = "alerts"
    __table_args__ = (
        Index("ix_alerts_created_at_desc", "created_at", postgresql_using="btree"),
        Index("ix_alerts_camera_id", "camera_id"),
        Index("ix_alerts_validation_status", "validation_status", "created_at"),
        Index("ix_alerts_type", "alert_type"),
        Index("ix_alerts_camera_created", "camera_id", "created_at"),
    )

    id = Column(String, primary_key=True)
    camera_id = Column(String, ForeignKey("cameras.id"))
    frame_id = Column(String, ForeignKey("frames.id"), nullable=True)
    alert_type = Column(String)
    confidence = Column(Float)
    severity = Column(String, default="medium")
    description = Column(String)
    alert_metadata = Column("metadata", JSON)
    clip_url = Column(String, nullable=True)
    thumbnail_url = Column(String, nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now())
    acknowledged = Column(Boolean, default=False)
    # "pending" | "confirmed" | "false_positive" — acknowledged se mantiene
    # en sync (True si != "pending") para no romper el indice existente.
    validation_status = Column(String, default="pending", nullable=False)
    validated_at = Column(DateTime(timezone=True), nullable=True)

    camera = relationship("Camera", back_populates="alerts")
    frame = relationship("Frame", back_populates="alerts")


class Speaker(Base):
    __tablename__ = "speakers"
    __table_args__ = (
        Index("ix_speakers_camera_id", "camera_id"),
    )

    id = Column(String, primary_key=True)
    camera_id = Column(String, ForeignKey("cameras.id"), nullable=True)
    name = Column(String, nullable=False)
    ip = Column(String, nullable=False)
    port = Column(Integer, default=80)
    server_local_id = Column(String, ForeignKey("servers_local.id"), nullable=True)
    enabled = Column(Boolean, default=False)
    status = Column(String, default="unknown")
    last_ping_ms = Column(Float, nullable=True)
    last_ping_at = Column(DateTime(timezone=True), nullable=True)
    volume = Column(Integer, default=100)
    created_at = Column(DateTime(timezone=True), server_default=func.now())

    camera = relationship("Camera")


class User(Base):
    __tablename__ = "users"

    id = Column(String, primary_key=True)
    username = Column(String, unique=True, nullable=False)
    email = Column(String, unique=True, nullable=False)
    first_name = Column(String, nullable=True)
    last_name = Column(String, nullable=True)
    hashed_password = Column(String)
    role = Column(String, default="viewer")
    is_active = Column(Boolean, default=True)
    force_password_change = Column(Boolean, default=True, nullable=False)
    password_changed_at = Column(DateTime(timezone=True), nullable=True)
    last_login = Column(DateTime(timezone=True), nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now())
