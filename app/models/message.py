from sqlalchemy import Column, Integer, String, ForeignKey, DateTime, Text
from sqlalchemy.sql import func
from app.core.database import Base

class Message(Base):
    __tablename__ = "messages"

    id = Column(Integer, primary_key=True, index=True)
    chat_id = Column(Integer, ForeignKey("chats.id", ondelete="CASCADE"), nullable=False)
    from_user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False)

    encrypted_payload = Column(Text, nullable=False)   # MLS-зашифрованное сообщение (base64)
    nonce = Column(String(64), nullable=True)

    history_payload = Column(Text, nullable=True)
    history_nonce = Column(String(64), nullable=True)

    message_type = Column(String(20), default="text")
    created_at = Column(DateTime(timezone=True), server_default=func.now())
    is_deleted = Column(Integer, default=0)            # soft delete (for all)

    # Reply / edit metadata (сервер видит только id, не plaintext)
    reply_to_id = Column(Integer, ForeignKey("messages.id", ondelete="SET NULL"), nullable=True, index=True)
    client_msg_id = Column(String(64), nullable=True)
    edited_at = Column(DateTime(timezone=True), nullable=True)

    status = Column(String(20), default="sent")          # sent, delivered, read
    delivered_at = Column(DateTime(timezone=True), nullable=True)
    read_at = Column(DateTime(timezone=True), nullable=True)

    # Forward metadata only (plaintext lives in ciphertext on client)
    forwarded_from_message_id = Column(Integer, nullable=True)
    forwarded_from_chat_id = Column(Integer, nullable=True)

    # Disappearing: server crypto-shreds after expires_at (background job)
    expires_at = Column(DateTime(timezone=True), nullable=True, index=True)
    # Pins: non-null pinned_at means pinned (order by pinned_at)
    pinned_at = Column(DateTime(timezone=True), nullable=True)
