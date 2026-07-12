"""Add validation_status/validated_at to alerts (replaces boolean-only acknowledged)

Revision ID: 005
Revises: 004
Create Date: 2026-07-12
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "005"
down_revision: Union[str, None] = "004"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "alerts",
        sa.Column("validation_status", sa.String(), nullable=False, server_default="pending"),
    )
    op.add_column(
        "alerts",
        sa.Column("validated_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.execute(
        "UPDATE alerts SET validation_status = 'confirmed', validated_at = created_at "
        "WHERE acknowledged = true"
    )
    op.drop_index("ix_alerts_active", table_name="alerts")
    op.create_index("ix_alerts_validation_status", "alerts", ["validation_status", "created_at"])


def downgrade() -> None:
    op.drop_index("ix_alerts_validation_status", table_name="alerts")
    op.create_index("ix_alerts_active", "alerts", ["acknowledged", "created_at"])
    op.drop_column("alerts", "validated_at")
    op.drop_column("alerts", "validation_status")
