"""messages.client_msg_id — идемпотентность исходящих (outbox retry).

Revision ID: 0007_client_msg_id
Revises: 0006_blocks_last_seen
Create Date: 2026-07-28
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "0007_client_msg_id"
down_revision: Union[str, None] = "0006_blocks_last_seen"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "messages",
        sa.Column("client_msg_id", sa.String(length=64), nullable=True),
    )
    # PostgreSQL: UNIQUE допускает несколько NULL — старые строки без client_msg_id OK.
    op.create_index(
        "uq_messages_from_client_msg",
        "messages",
        ["from_user_id", "client_msg_id"],
        unique=True,
    )


def downgrade() -> None:
    op.drop_index("uq_messages_from_client_msg", table_name="messages")
    op.drop_column("messages", "client_msg_id")
