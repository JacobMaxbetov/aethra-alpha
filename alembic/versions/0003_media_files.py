"""Таблица media_files — метаданные E2EE-вложений (ciphertext на диске).

Revision ID: 0003_media_files
Revises: 0002_user_sessions
Create Date: 2026-07-28
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "0003_media_files"
down_revision: Union[str, None] = "0002_user_sessions"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "media_files",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column("chat_id", sa.Integer(), sa.ForeignKey("chats.id", ondelete="CASCADE"), nullable=False),
        sa.Column("uploader_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("size_bytes", sa.BigInteger(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
    )
    op.create_index("ix_media_files_chat_id", "media_files", ["chat_id"], unique=False)
    op.create_index("ix_media_files_uploader_id", "media_files", ["uploader_id"], unique=False)


def downgrade() -> None:
    op.drop_index("ix_media_files_uploader_id", table_name="media_files")
    op.drop_index("ix_media_files_chat_id", table_name="media_files")
    op.drop_table("media_files")
