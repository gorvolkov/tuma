"""add message replies and reactions

Revision ID: 71df5a4fa36a
Revises: d5e7b24308c6
Create Date: 2026-12-30 20:00:00.000000
"""

from collections.abc import Sequence

from alembic import op
import sqlalchemy as sa

revision: str = "71df5a4fa36a"
down_revision: str | Sequence[str] | None = "d5e7b24308c6"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    fk_names = {
        "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s"
    }
    with op.batch_alter_table(
        "messages", schema=None, naming_convention=fk_names
    ) as batch_op:
        batch_op.add_column(sa.Column("reply_to_id", sa.Integer(), nullable=True))
        batch_op.add_column(
            sa.Column("reply_from_login", sa.String(length=64), nullable=True)
        )
        batch_op.add_column(sa.Column("reply_text", sa.Text(), nullable=True))
        batch_op.create_foreign_key(
            "fk_messages_reply_to_id_messages",
            "messages",
            ["reply_to_id"],
            ["id"],
            ondelete="SET NULL",
        )

    op.create_table(
        "message_reactions",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("message_id", sa.Integer(), nullable=False),
        sa.Column("user_id", sa.Integer(), nullable=False),
        sa.Column("emoji", sa.String(length=16), nullable=False),
        sa.ForeignKeyConstraint(
            ["message_id"],
            ["messages.id"],
            ondelete="CASCADE",
            name="fk_message_reactions_message_id_messages",
        ),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
            ondelete="CASCADE",
            name="fk_message_reactions_user_id_users",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "message_id",
            "user_id",
            "emoji",
            name="uq_message_reactions_message_user_emoji",
        ),
    )


def downgrade() -> None:
    op.drop_table("message_reactions")
    fk_names = {
        "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s"
    }
    with op.batch_alter_table(
        "messages", schema=None, naming_convention=fk_names
    ) as batch_op:
        batch_op.drop_constraint(
            "fk_messages_reply_to_id_messages", type_="foreignkey"
        )
        batch_op.drop_column("reply_text")
        batch_op.drop_column("reply_from_login")
        batch_op.drop_column("reply_to_id")
