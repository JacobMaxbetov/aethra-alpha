"""mls_group_members.leaf_index — leaf registry for reliable MLS Remove

Revision ID: 0017_mls_leaf_index
Revises: 0016_message_privacy
Create Date: 2026-12-08
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "0017_mls_leaf_index"
down_revision: Union[str, None] = "0016_message_privacy"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    with op.batch_alter_table("mls_group_members") as batch_op:
        batch_op.add_column(sa.Column("leaf_index", sa.Integer(), nullable=True))
        batch_op.create_unique_constraint(
            "uq_mls_group_leaf", ["mls_group_id", "leaf_index"]
        )


def downgrade() -> None:
    with op.batch_alter_table("mls_group_members") as batch_op:
        batch_op.drop_constraint("uq_mls_group_leaf", type_="unique")
        batch_op.drop_column("leaf_index")
