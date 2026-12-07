from sqlalchemy import (
    Column,
    Integer,
    String,
    ForeignKey,
    Table,
    DateTime,
    Boolean,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import relationship
from sqlalchemy.sql import func
from app.core.database import Base

chat_participants = Table(
    "chat_participants",
    Base.metadata,
    Column("chat_id", Integer, ForeignKey("chats.id"), primary_key=True),
    Column("user_id", Integer, ForeignKey("users.id"), primary_key=True),
    Column("role", String(20), nullable=False, server_default="member"),
)


class Chat(Base):
    __tablename__ = "chats"

    id = Column(Integer, primary_key=True, index=True)
    name = Column(String(100), nullable=True)
    chat_type = Column(String(20), default="private")
    created_at = Column(DateTime(timezone=True), server_default=func.now())
    disappear_after_sec = Column(Integer, nullable=True)
    description = Column(String(500), nullable=True)
    is_public = Column(Boolean, nullable=False, server_default="false")
    subscriber_count = Column(Integer, nullable=False, server_default="0")

    participants = relationship(
        "User", secondary=chat_participants, back_populates="chats"
    )


class ChatInvite(Base):
    __tablename__ = "chat_invites"

    id = Column(Integer, primary_key=True, index=True)
    chat_id = Column(
        Integer, ForeignKey("chats.id", ondelete="CASCADE"), nullable=False, index=True
    )
    token = Column(String(64), unique=True, nullable=False, index=True)
    created_by = Column(
        Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    created_at = Column(DateTime(timezone=True), server_default=func.now())
    expires_at = Column(DateTime(timezone=True), nullable=True)
    max_uses = Column(Integer, nullable=True)
    use_count = Column(Integer, nullable=False, server_default="0")
    revoked_at = Column(DateTime(timezone=True), nullable=True)


class ChannelKeyEnvelope(Base):
    __tablename__ = "channel_key_envelopes"
    __table_args__ = (
        UniqueConstraint(
            "chat_id", "user_id", "key_version", name="uq_channel_key_envelope"
        ),
    )

    id = Column(Integer, primary_key=True, index=True)
    chat_id = Column(
        Integer, ForeignKey("chats.id", ondelete="CASCADE"), nullable=False, index=True
    )
    user_id = Column(
        Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    encrypted_key = Column(Text, nullable=False)
    key_version = Column(Integer, nullable=False, server_default="1")
    created_at = Column(DateTime(timezone=True), server_default=func.now())


from app.models.user import User



class ChannelKey(Base):
    """Server-held shared AES key for a channel (distribution without admin online).

    Trade-off: server can decrypt channel messages if it uses this key.
    Product choice for reliable multi-device / offline-admin subscribe.
    """

    __tablename__ = "channel_keys"

    chat_id = Column(
        Integer, ForeignKey("chats.id", ondelete="CASCADE"), primary_key=True
    )
    key_b64 = Column(Text, nullable=False)
    key_version = Column(Integer, nullable=False, server_default="1")
    updated_by = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    updated_at = Column(DateTime(timezone=True), server_default=func.now())


User.chats = relationship(
    "Chat", secondary=chat_participants, back_populates="participants"
)
