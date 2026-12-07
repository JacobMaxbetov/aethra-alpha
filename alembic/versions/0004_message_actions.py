"""reply_to_id + edited_at для reply/edit; is_deleted уже был.

Revision ID: 0004_message_actions
Revises: 0003_media_files
Create Date: 2026-07-28
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "0004_message_actions"
down_revision: Union[str, None] = "0003_media_files"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "messages",
        sa.Column("reply_to_id", sa.Integer(), sa.ForeignKey("messages.id", ondelete="SET NULL"), nullable=True),
    )
    op.add_column(
        "messages",
        sa.Column("edited_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index("ix_messages_reply_to_id", "messages", ["reply_to_id"], unique=False)


def downgrade() -> None:
    op.drop_index("ix_messages_reply_to_id", table_name="messages")
    op.drop_column("messages", "edited_at")
    op.drop_column("messages", "reply_to_id")
