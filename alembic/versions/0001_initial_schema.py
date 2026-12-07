"""Baseline schema — снимок того, что раньше создавалось через
Base.metadata.create_all(), зафиксированный как первая версионированная
миграция (TODO #2). Для существующих БД, где схема уже создана
create_all-ом, накатить эту ревизию не пытаясь пересоздать таблицы:

    alembic stamp 0001_initial_schema

Для новой БД — как обычно:

    alembic upgrade head

Revision ID: 0001_initial_schema
Revises:
Create Date: 2026-07-20

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

# revision identifiers, used by Alembic.
revision: str = "0001_initial_schema"
down_revision: Union[str, None] = None
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "users",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("username", sa.String(), nullable=False),
        sa.Column("hashed_password", sa.String(), nullable=False),
        sa.Column("full_name", sa.String(), nullable=True),
        sa.Column("bio", sa.Text(), nullable=True),
        sa.Column("avatar_url", sa.String(), nullable=True),
        sa.Column("is_verified", sa.Boolean(), nullable=True, server_default=sa.false()),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
    )
    op.create_index("ix_users_username", "users", ["username"], unique=True)
    op.create_index("ix_users_id", "users", ["id"], unique=False)

    op.create_table(
        "chats",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("name", sa.String(length=100), nullable=True),
        sa.Column("chat_type", sa.String(length=20), nullable=True, server_default="private"),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
    )
    op.create_index("ix_chats_id", "chats", ["id"], unique=False)

    op.create_table(
        "chat_participants",
        sa.Column("chat_id", sa.Integer(), sa.ForeignKey("chats.id"), primary_key=True),
        sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id"), primary_key=True),
    )

    op.create_table(
        "messages",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("chat_id", sa.Integer(), sa.ForeignKey("chats.id", ondelete="CASCADE"), nullable=False),
        sa.Column("from_user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("encrypted_payload", sa.Text(), nullable=False),
        sa.Column("nonce", sa.String(length=64), nullable=True),
        sa.Column("history_payload", sa.Text(), nullable=True),
        sa.Column("history_nonce", sa.String(length=64), nullable=True),
        sa.Column("message_type", sa.String(length=20), nullable=True, server_default="text"),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
        sa.Column("is_deleted", sa.Integer(), nullable=True, server_default="0"),
        sa.Column("status", sa.String(length=20), nullable=True, server_default="sent"),
        sa.Column("delivered_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("read_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index("ix_messages_id", "messages", ["id"], unique=False)

    op.create_table(
        "mls_key_packages",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("key_package_data", sa.Text(), nullable=False),
        sa.Column("ecdh_public_key", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(), server_default=sa.func.now()),
        sa.Column("expires_at", sa.DateTime(), nullable=True),
        sa.Column("used", sa.Integer(), nullable=True, server_default="0"),
    )
    op.create_index("ix_mls_key_packages_id", "mls_key_packages", ["id"], unique=False)

    op.create_table(
        "mls_groups",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("mls_group_id", sa.String(length=64), nullable=False),
        sa.Column("chat_id", sa.Integer(), sa.ForeignKey("chats.id", ondelete="CASCADE"), nullable=True),
        sa.Column("name", sa.String(length=100), nullable=True),
        sa.Column("creator_id", sa.Integer(), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("group_context", sa.JSON(), nullable=True),
        sa.Column("public_state", sa.JSON(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
    )
    op.create_index("ix_mls_groups_id", "mls_groups", ["id"], unique=False)
    op.create_index("ix_mls_groups_mls_group_id", "mls_groups", ["mls_group_id"], unique=True)
    op.create_index("ix_mls_groups_chat_id", "mls_groups", ["chat_id"], unique=False)

    op.create_table(
        "mls_group_members",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("mls_group_id", sa.Integer(), sa.ForeignKey("mls_groups.id", ondelete="CASCADE"), nullable=False),
        sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("joined_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
        sa.UniqueConstraint("mls_group_id", "user_id", name="uq_mls_group_member"),
    )
    op.create_index("ix_mls_group_members_id", "mls_group_members", ["id"], unique=False)
    op.create_index("ix_mls_group_members_mls_group_id", "mls_group_members", ["mls_group_id"], unique=False)
    op.create_index("ix_mls_group_members_user_id", "mls_group_members", ["user_id"], unique=False)

    op.create_table(
        "mls_welcome_messages",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("mls_group_id", sa.Integer(), sa.ForeignKey("mls_groups.id", ondelete="CASCADE"), nullable=False),
        sa.Column("target_user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("welcome_data", sa.Text(), nullable=False),
        sa.Column("ratchet_tree_data", sa.Text(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
    )
    op.create_index("ix_mls_welcome_messages_id", "mls_welcome_messages", ["id"], unique=False)
    op.create_index("ix_mls_welcome_messages_mls_group_id", "mls_welcome_messages", ["mls_group_id"], unique=False)
    op.create_index("ix_mls_welcome_messages_target_user_id", "mls_welcome_messages", ["target_user_id"], unique=False)

    op.create_table(
        "history_key_envelopes",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("mls_group_id", sa.String(length=64), nullable=False),
        sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("encrypted_key", sa.Text(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
        sa.UniqueConstraint("mls_group_id", "user_id", name="uq_history_key_envelope"),
    )
    op.create_index("ix_history_key_envelopes_id", "history_key_envelopes", ["id"], unique=False)
    op.create_index("ix_history_key_envelopes_mls_group_id", "history_key_envelopes", ["mls_group_id"], unique=False)
    op.create_index("ix_history_key_envelopes_user_id", "history_key_envelopes", ["user_id"], unique=False)

    op.create_table(
        "account_recovery_backup",
        sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("public_key_jwk", sa.Text(), nullable=False),
        sa.Column("wrapped_private_key", sa.Text(), nullable=False),
        sa.Column("wrap_nonce", sa.Text(), nullable=False),
        sa.Column("kdf_salt", sa.Text(), nullable=False),
        sa.Column("kdf_params", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
        sa.Column("rotated_at", sa.DateTime(timezone=True), nullable=True),
    )

    op.create_table(
        "qr_login_sessions",
        sa.Column("id", sa.String(), primary_key=True),
        sa.Column("status", sa.String(), nullable=False, server_default="pending"),
        sa.Column("exchange_token_hash", sa.String(), nullable=False),
        sa.Column("client_pubkey_jwk", sa.Text(), nullable=False),
        sa.Column("client_fp", sa.String(), nullable=False),
        sa.Column("confirmed_user_id", sa.Integer(), sa.ForeignKey("users.id"), nullable=True),
        sa.Column("payload_ciphertext", sa.Text(), nullable=True),
        sa.Column("payload_nonce", sa.Text(), nullable=True),
        sa.Column("server_pubkey_jwk", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("consumed_at", sa.DateTime(timezone=True), nullable=True),
    )


def downgrade() -> None:
    op.drop_table("qr_login_sessions")
    op.drop_table("account_recovery_backup")
    op.drop_table("history_key_envelopes")
    op.drop_table("mls_welcome_messages")
    op.drop_table("mls_group_members")
    op.drop_table("mls_groups")
    op.drop_table("mls_key_packages")
    op.drop_table("messages")
    op.drop_table("chat_participants")
    op.drop_table("chats")
    op.drop_table("users")
