"""Add auth fields to users table

Revision ID: 002
Revises: 001
Create Date: 2026-06-21
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "002"
down_revision: Union[str, None] = "001"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("users", sa.Column("first_name", sa.String(), nullable=True))
    op.add_column("users", sa.Column("last_name", sa.String(), nullable=True))
    op.add_column("users", sa.Column("force_password_change", sa.Boolean(), nullable=False, server_default="true"))
    op.add_column("users", sa.Column("password_changed_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("users", sa.Column("last_login", sa.DateTime(timezone=True), nullable=True))

    # All existing users must change their password on next login
    op.execute("UPDATE users SET force_password_change = true")


def downgrade() -> None:
    op.drop_column("users", "last_login")
    op.drop_column("users", "password_changed_at")
    op.drop_column("users", "force_password_change")
    op.drop_column("users", "last_name")
    op.drop_column("users", "first_name")
