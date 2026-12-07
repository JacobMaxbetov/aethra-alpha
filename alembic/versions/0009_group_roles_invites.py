"""Group roles on chat_participants + invite links (Groups 2.0).

Revision ID: 0009_group_roles_invites
Revises: 0008_refresh_jti
Create Date: 2026-07-28
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "0009_group_roles_invites"
down_revision: Union[str, None] = "0008_refresh_jti"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "chat_participants",
        sa.Column(
            "role",
            sa.String(length=20),
            nullable=False,
            server_default="member",
        ),
    )

    # Backfill: MLS group creator → admin
    op.execute(
        """
        UPDATE chat_participants AS cp
        SET role = 'admin'
        FROM mls_groups AS g
        WHERE g.chat_id = cp.chat_id
          AND g.creator_id = cp.user_id
        """
    )

    op.create_table(
        "chat_invites",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column(
            "chat_id",
            sa.Integer(),
            sa.ForeignKey("chats.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("token", sa.String(length=64), nullable=False),
        sa.Column(
            "created_by",
            sa.Integer(),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
        ),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("max_uses", sa.Integer(), nullable=True),
        sa.Column("use_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index("ix_chat_invites_id", "chat_invites", ["id"])
    op.create_index("ix_chat_invites_chat_id", "chat_invites", ["chat_id"])
    op.create_index("ix_chat_invites_token", "chat_invites", ["token"], unique=True)


def downgrade() -> None:
    op.drop_index("ix_chat_invites_token", table_name="chat_invites")
    op.drop_index("ix_chat_invites_chat_id", table_name="chat_invites")
    op.drop_index("ix_chat_invites_id", table_name="chat_invites")
    op.drop_table("chat_invites")
    op.drop_column("chat_participants", "role")
