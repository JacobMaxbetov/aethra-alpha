"""users.message_privacy — who may start a new chat with me

Revision ID: 0016_message_privacy
Revises: 0015_chat_kicks
Create Date: 2026-12-08
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "0016_message_privacy"
down_revision: Union[str, None] = "0015_chat_kicks"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "users",
        sa.Column(
            "message_privacy",
            sa.String(length=20),
            nullable=False,
            server_default="everyone",
        ),
    )


def downgrade() -> None:
    op.drop_column("users", "message_privacy")
