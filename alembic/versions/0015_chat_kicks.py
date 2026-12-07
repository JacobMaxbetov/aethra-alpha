"""chat_kicks — ban rejoin after group kick

Revision ID: 0015_chat_kicks
Revises: 0014_channel_server_key
Create Date: 2026-10-03
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "0015_chat_kicks"
down_revision: Union[str, None] = "0014_channel_server_key"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "chat_kicks",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("chat_id", sa.Integer(), sa.ForeignKey("chats.id", ondelete="CASCADE"), nullable=False),
        sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("kicked_by", sa.Integer(), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.UniqueConstraint("chat_id", "user_id", name="uq_chat_kick"),
    )
    op.create_index("ix_chat_kicks_chat_id", "chat_kicks", ["chat_id"])
    op.create_index("ix_chat_kicks_user_id", "chat_kicks", ["user_id"])


def downgrade() -> None:
    op.drop_table("chat_kicks")
