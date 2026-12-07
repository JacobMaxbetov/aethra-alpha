"""Channel server-held key for offline distribution.

Revision ID: 0014_channel_server_key
Revises: 0013_channels
Create Date: 2026-09-19
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "0014_channel_server_key"
down_revision: Union[str, None] = "0013_channels"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # Server-held channel AES key (base64). Trusted server model:
    # any subscriber can fetch after ACL check; admin does not need to be online.
    op.create_table(
        "channel_keys",
        sa.Column("chat_id", sa.Integer(), sa.ForeignKey("chats.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("key_b64", sa.Text(), nullable=False, comment="AES-256 key, base64"),
        sa.Column("key_version", sa.Integer(), nullable=False, server_default="1"),
        sa.Column(
            "updated_by",
            sa.Integer(),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
    )


def downgrade() -> None:
    op.drop_table("channel_keys")
