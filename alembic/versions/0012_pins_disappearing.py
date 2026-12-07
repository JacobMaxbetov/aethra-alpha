"""Pinned messages + disappearing (expires_at) + chat default TTL.

Revision ID: 0012_pins_disappearing
Revises: 0011_reactions_forward
Create Date: 2026-08-24
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "0012_pins_disappearing"
down_revision: Union[str, None] = "0011_reactions_forward"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "messages",
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column(
        "messages",
        sa.Column("pinned_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index("ix_messages_expires_at", "messages", ["expires_at"])
    op.create_index("ix_messages_chat_pinned", "messages", ["chat_id", "pinned_at"])

    op.add_column(
        "chats",
        sa.Column(
            "disappear_after_sec",
            sa.Integer(),
            nullable=True,
            comment="Default TTL for new messages; NULL/0 = off",
        ),
    )


def downgrade() -> None:
    op.drop_column("chats", "disappear_after_sec")
    op.drop_index("ix_messages_chat_pinned", table_name="messages")
    op.drop_index("ix_messages_expires_at", table_name="messages")
    op.drop_column("messages", "pinned_at")
    op.drop_column("messages", "expires_at")
