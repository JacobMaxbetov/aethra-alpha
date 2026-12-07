"""message_reactions + messages.forwarded_from_* metadata.

Revision ID: 0011_reactions_forward
Revises: 0010_media_storage_location
Create Date: 2026-08-24
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "0011_reactions_forward"
down_revision: Union[str, None] = "0010_media_storage_location"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "message_reactions",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column(
            "message_id",
            sa.Integer(),
            sa.ForeignKey("messages.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "chat_id",
            sa.Integer(),
            sa.ForeignKey("chats.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "user_id",
            sa.Integer(),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("emoji", sa.String(length=16), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=True,
        ),
        sa.UniqueConstraint(
            "message_id", "user_id", "emoji", name="uq_reaction_message_user_emoji"
        ),
    )
    op.create_index("ix_message_reactions_message_id", "message_reactions", ["message_id"])
    op.create_index("ix_message_reactions_chat_id", "message_reactions", ["chat_id"])
    op.create_index("ix_message_reactions_user_id", "message_reactions", ["user_id"])

    op.add_column(
        "messages",
        sa.Column("forwarded_from_message_id", sa.Integer(), nullable=True),
    )
    op.add_column(
        "messages",
        sa.Column("forwarded_from_chat_id", sa.Integer(), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("messages", "forwarded_from_chat_id")
    op.drop_column("messages", "forwarded_from_message_id")
    op.drop_index("ix_message_reactions_user_id", table_name="message_reactions")
    op.drop_index("ix_message_reactions_chat_id", table_name="message_reactions")
    op.drop_index("ix_message_reactions_message_id", table_name="message_reactions")
    op.drop_table("message_reactions")
