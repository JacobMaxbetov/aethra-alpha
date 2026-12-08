"""
ORM-модели для MLS-групп (SQLAlchemy).

Важно: это слой БД (таблицы), а не Pydantic-схемы запросов/ответов —
те находятся в app/schemas/mls.py. Раньше этот файл по ошибке содержал
дубликат Pydantic-схем вместо настоящих ORM-моделей, из-за чего
mls_service.py и routers/chats.py не могли импортировать
MLSGroup / MLSGroupMember (ImportError).
"""

from sqlalchemy import Column, Integer, String, ForeignKey, DateTime, JSON, UniqueConstraint, Text
from sqlalchemy.orm import relationship
from sqlalchemy.sql import func
from app.core.database import Base

# Реальная таблица KeyPackage уже определена в models/mls_key_package.py.
# mls_service.py ожидает импортировать её из models.mls — ре-экспортируем,
# чтобы не плодить два класса на одну и ту же таблицу "mls_key_packages".
from app.models.mls_key_package import MLSKeyPackage  # noqa: F401


class MLSGroup(Base):
    __tablename__ = "mls_groups"

    id = Column(Integer, primary_key=True, index=True)
    mls_group_id = Column(String(64), unique=True, index=True, nullable=False)
    chat_id = Column(Integer, ForeignKey("chats.id", ondelete="CASCADE"), nullable=True, index=True)
    name = Column(String(100), nullable=True)
    creator_id = Column(Integer, ForeignKey("users.id"), nullable=False)

    # Состояние MLS-протокола со стороны bridge (сервер хранит только
    # непрозрачный blob — открытый текст он не видит, см. TODO заметку).
    group_context = Column(JSON, nullable=True)
    public_state = Column(JSON, nullable=True)

    created_at = Column(DateTime(timezone=True), server_default=func.now())

    members = relationship("MLSGroupMember", back_populates="group", cascade="all, delete-orphan")


class MLSGroupMember(Base):
    __tablename__ = "mls_group_members"
    __table_args__ = (
        UniqueConstraint("mls_group_id", "user_id", name="uq_mls_group_member"),
        # Один leaf MLS-дерева не может принадлежать двум участникам.
        # NULL (ещё не известен) не участвует в ограничении и в Postgres, и в SQLite.
        UniqueConstraint("mls_group_id", "leaf_index", name="uq_mls_group_leaf"),
    )

    id = Column(Integer, primary_key=True, index=True)
    mls_group_id = Column(Integer, ForeignKey("mls_groups.id", ondelete="CASCADE"), nullable=False, index=True)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    # Индекс leaf в MLS-дереве (0 = основатель). Нужен, чтобы Remove работал с
    # любого устройства/админа, а не только с того, что добавляло участника.
    leaf_index = Column(Integer, nullable=True)
    joined_at = Column(DateTime(timezone=True), server_default=func.now())

    group = relationship("MLSGroup", back_populates="members")


class MLSWelcomeMessage(Base):
    """Welcome-сообщения MLS (нужны новому участнику, чтобы вступить в группу)."""
    __tablename__ = "mls_welcome_messages"

    id = Column(Integer, primary_key=True, index=True)
    mls_group_id = Column(Integer, ForeignKey("mls_groups.id", ondelete="CASCADE"), nullable=False, index=True)
    target_user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    welcome_data = Column(Text, nullable=False)        # base64-encoded Welcome blob
    ratchet_tree_data = Column(Text, nullable=False)   # base64-encoded RatchetTree, нужен для Group.join
    created_at = Column(DateTime(timezone=True), server_default=func.now())


class HistoryKeyEnvelope(Base):
    """
    Зашифрованный конверт с AES-ключом истории для конкретного участника.
    Основатель шифрует AES-ключ истории через ECDH-HKDF + AES-GCM под
    публичный ключ каждого участника. Сервер хранит непрозрачный шифртекст —
    открытый ключ истории он не видит.
    """
    __tablename__ = "history_key_envelopes"
    __table_args__ = (
        UniqueConstraint("mls_group_id", "user_id", name="uq_history_key_envelope"),
    )

    id = Column(Integer, primary_key=True, index=True)
    mls_group_id = Column(String(64), nullable=False, index=True)  # строковый id, не FK
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    # base64(ephemeral_pub_key || nonce || ciphertext) — всё в одном поле для простоты
    encrypted_key = Column(Text, nullable=False)
    created_at = Column(DateTime(timezone=True), server_default=func.now())
