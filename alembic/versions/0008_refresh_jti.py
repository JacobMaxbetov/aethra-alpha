"""user_sessions.refresh_jti for refresh-token rotation.

Revision ID: 0008_refresh_jti
Revises: 0007_client_msg_id
Create Date: 2026-07-28
"""
from typing import Sequence, Union
from alembic import op
import sqlalchemy as sa

revision: str = "0008_refresh_jti"
down_revision: Union[str, None] = "0007_client_msg_id"
branch_labels = None
depends_on = None

def upgrade() -> None:
    op.add_column("user_sessions", sa.Column("refresh_jti", sa.String(length=64), nullable=True))
    op.create_index("ix_user_sessions_refresh_jti", "user_sessions", ["refresh_jti"], unique=True)

def downgrade() -> None:
    op.drop_index("ix_user_sessions_refresh_jti", table_name="user_sessions")
    op.drop_column("user_sessions", "refresh_jti")
