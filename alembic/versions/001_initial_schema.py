"""Initial schema baseline

Revision ID: 001
Revises: None
Create Date: 2026-06-21
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "001"
down_revision: Union[str, None] = None
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "servers_local",
        sa.Column("id", sa.String(), primary_key=True),
        sa.Column("name", sa.String(), nullable=False),
        sa.Column("ip_address", sa.String(), nullable=True),
        sa.Column("status", sa.String(), server_default="offline"),
        sa.Column("last_heartbeat", sa.DateTime(timezone=True), server_default=sa.func.now()),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
    )

    op.create_table(
        "cameras",
        sa.Column("id", sa.String(), primary_key=True),
        sa.Column("name", sa.String(), nullable=True),
        sa.Column("location", sa.String(), nullable=True),
        sa.Column("server_local_id", sa.String(), sa.ForeignKey("servers_local.id")),
        sa.Column("resolution", sa.String(), server_default="1920x1080"),
        sa.Column("fps", sa.Integer(), server_default="15"),
        sa.Column("status", sa.String(), server_default="offline"),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
    )
    op.create_index("ix_cameras_server_local_id", "cameras", ["server_local_id"])
    op.create_index("ix_cameras_status", "cameras", ["status"])

    op.create_table(
        "frames",
        sa.Column("id", sa.String(), primary_key=True),
        sa.Column("camera_id", sa.String(), sa.ForeignKey("cameras.id")),
        sa.Column("server_local_id", sa.String(), sa.ForeignKey("servers_local.id")),
        sa.Column("timestamp", sa.DateTime(timezone=True), server_default=sa.func.now()),
        sa.Column("width", sa.Integer()),
        sa.Column("height", sa.Integer()),
        sa.Column("s3_path", sa.String(), nullable=True),
        sa.Column("processed", sa.Boolean(), server_default="false"),
        sa.Column("ai_results", sa.JSON(), nullable=True),
    )
    op.create_index("ix_frames_timestamp_desc", "frames", ["timestamp"])
    op.create_index("ix_frames_camera_id", "frames", ["camera_id"])
    op.create_index("ix_frames_camera_ts", "frames", ["camera_id", "timestamp"])

    op.create_table(
        "alerts",
        sa.Column("id", sa.String(), primary_key=True),
        sa.Column("camera_id", sa.String(), sa.ForeignKey("cameras.id")),
        sa.Column("frame_id", sa.String(), sa.ForeignKey("frames.id"), nullable=True),
        sa.Column("alert_type", sa.String()),
        sa.Column("confidence", sa.Float()),
        sa.Column("severity", sa.String(), server_default="medium"),
        sa.Column("description", sa.String()),
        sa.Column("metadata", sa.JSON()),
        sa.Column("clip_url", sa.String(), nullable=True),
        sa.Column("thumbnail_url", sa.String(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
        sa.Column("acknowledged", sa.Boolean(), server_default="false"),
    )
    op.create_index("ix_alerts_created_at_desc", "alerts", ["created_at"])
    op.create_index("ix_alerts_camera_id", "alerts", ["camera_id"])
    op.create_index("ix_alerts_active", "alerts", ["acknowledged", "created_at"])
    op.create_index("ix_alerts_type", "alerts", ["alert_type"])

    op.create_table(
        "users",
        sa.Column("id", sa.String(), primary_key=True),
        sa.Column("username", sa.String(), unique=True, nullable=False),
        sa.Column("email", sa.String(), unique=True, nullable=False),
        sa.Column("hashed_password", sa.String()),
        sa.Column("role", sa.String(), server_default="viewer"),
        sa.Column("is_active", sa.Boolean(), server_default="true"),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
    )


def downgrade() -> None:
    op.drop_table("alerts")
    op.drop_table("frames")
    op.drop_table("cameras")
    op.drop_table("servers_local")
    op.drop_table("users")
