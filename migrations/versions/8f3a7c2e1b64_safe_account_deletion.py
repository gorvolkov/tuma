"""keep messages and invites safe when users are deleted

Revision ID: 8f3a7c2e1b64
Revises: de4c62ea5799
Create Date: 2026-12-30 18:00:00.000000
"""

from collections.abc import Sequence

from alembic import op
import sqlalchemy as sa

revision: str = "8f3a7c2e1b64"
down_revision: str | Sequence[str] | None = "de4c62ea5799"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    fk_names = {
        "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s"
    }
    with op.batch_alter_table(
        "messages", schema=None, naming_convention=fk_names
    ) as batch_op:
        batch_op.drop_constraint("fk_messages_from_id_users", type_="foreignkey")
        batch_op.alter_column(
            "from_id", existing_type=sa.Integer(), nullable=True
        )
        batch_op.create_foreign_key(
            "fk_messages_from_id_users",
            "users",
            ["from_id"],
            ["id"],
            ondelete="SET NULL",
        )

    with op.batch_alter_table(
        "invites", schema=None, naming_convention=fk_names
    ) as batch_op:
        batch_op.drop_constraint("fk_invites_created_by_users", type_="foreignkey")
        batch_op.alter_column(
            "created_by", existing_type=sa.Integer(), nullable=True
        )
        batch_op.create_foreign_key(
            "fk_invites_created_by_users",
            "users",
            ["created_by"],
            ["id"],
            ondelete="SET NULL",
        )


def downgrade() -> None:
    with op.batch_alter_table("invites", schema=None) as batch_op:
        batch_op.drop_constraint(
            "fk_invites_created_by_users", type_="foreignkey"
        )
        batch_op.create_foreign_key(
            "fk_invites_created_by_users", "users", ["created_by"], ["id"]
        )
        batch_op.alter_column(
            "created_by", existing_type=sa.Integer(), nullable=False
        )

    with op.batch_alter_table("messages", schema=None) as batch_op:
        batch_op.drop_constraint(
            "fk_messages_from_id_users", type_="foreignkey"
        )
        batch_op.create_foreign_key(
            "fk_messages_from_id_users",
            "users",
            ["from_id"],
            ["id"],
            ondelete="CASCADE",
        )
        batch_op.alter_column(
            "from_id", existing_type=sa.Integer(), nullable=False
        )
