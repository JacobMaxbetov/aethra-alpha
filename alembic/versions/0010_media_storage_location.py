"""media_files.storage_location + checksum (Sprint D2 offload).

Revision ID: 0010_media_storage_location
Revises: 0009_group_roles_invites
Create Date: 2026-07-31
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "0010_media_storage_location"
down_revision: Union[str, None] = "0009_group_roles_invites"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "media_files",
        sa.Column(
            "storage_location",
            sa.String(length=32),
            nullable=False,
            server_default="local",
        ),
    )
    # local | vps_pending | peer | missing
    op.add_column(
        "media_files",
        sa.Column("checksum_sha256", sa.String(length=64), nullable=True),
    )
    op.create_index(
        "ix_media_files_storage_location",
        "media_files",
        ["storage_location"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index("ix_media_files_storage_location", table_name="media_files")
    op.drop_column("media_files", "checksum_sha256")
    op.drop_column("media_files", "storage_location")
