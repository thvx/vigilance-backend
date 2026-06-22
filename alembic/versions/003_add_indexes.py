"""Add missing indexes for query optimization

Revision ID: 003
Revises: 002
Create Date: 2026-06-21
"""
from typing import Sequence, Union

from alembic import op

revision: str = "003"
down_revision: Union[str, None] = "002"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_index("ix_frames_processed", "frames", ["processed", "camera_id"])
    op.create_index("ix_alerts_camera_created", "alerts", ["camera_id", "created_at"])


def downgrade() -> None:
    op.drop_index("ix_alerts_camera_created", table_name="alerts")
    op.drop_index("ix_frames_processed", table_name="frames")
