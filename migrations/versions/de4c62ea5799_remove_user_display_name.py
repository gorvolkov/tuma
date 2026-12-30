"""remove user display name

Revision ID: de4c62ea5799
Revises: cb27c8b6d3c4
Create Date: 2026-12-30 13:30:00.000000
"""

from collections.abc import Sequence

from alembic import op
import sqlalchemy as sa

revision: str = "de4c62ea5799"
down_revision: str | Sequence[str] | None = "cb27c8b6d3c4"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table("users", schema=None) as batch_op:
        batch_op.drop_column("display_name")


def downgrade() -> None:
    with op.batch_alter_table("users", schema=None) as batch_op:
        batch_op.add_column(
            sa.Column("display_name", sa.String(length=64), nullable=False, server_default="")
        )
