"""Channels: description, is_public, channel_key_envelopes.

Revision ID: 0013_channels
Revises: 0012_pins_disappearing
Create Date: 2026-09-19
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "0013_channels"
down_revision: Union[str, None] = "0012_pins_disappearing"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "chats",
        sa.Column(
            "description",
            sa.String(500),
            nullable=True,
            comment="Channel / group description",
        ),
    )
    op.add_column(
        "chats",
        sa.Column(
            "is_public",
            sa.Boolean(),
            nullable=False,
            server_default=sa.text("false"),
            comment="Public channel — future; private channels start false",
        ),
    )
    op.add_column(
        "chats",
        sa.Column(
            "subscriber_count",
            sa.Integer(),
            nullable=False,
            server_default="0",
            comment="Denormalized member count for channels",
        ),
    )

    op.create_table(
        "channel_key_envelopes",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column(
            "chat_id",
            sa.Integer(),
            sa.ForeignKey("chats.id", ondelete="CASCADE"),
            nullable=False,
            index=True,
        ),
        sa.Column(
            "user_id",
            sa.Integer(),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            nullable=False,
            index=True,
        ),
        sa.Column("encrypted_key", sa.Text(), nullable=False),
        sa.Column(
            "key_version",
            sa.Integer(),
            nullable=False,
            server_default="1",
            comment="Increments on channel key rotation",
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.UniqueConstraint(
            "chat_id", "user_id", "key_version", name="uq_channel_key_envelope"
        ),
    )
    op.create_index(
        "ix_channel_key_envelopes_chat_user",
        "channel_key_envelopes",
        ["chat_id", "user_id"],
    )


def downgrade() -> None:
    op.drop_index("ix_channel_key_envelopes_chat_user", table_name="channel_key_envelopes")
    op.drop_table("channel_key_envelopes")
    op.drop_column("chats", "subscriber_count")
    op.drop_column("chats", "is_public")
    op.drop_column("chats", "description")
