"""Метаданные загруженных медиа-файлов.

Сам файл — непрозрачный ciphertext (клиент шифрует AES-GCM до upload).
storage_location: local | vps_pending | peer | missing
"""
from sqlalchemy import Column, String, Integer, DateTime, ForeignKey, BigInteger
from sqlalchemy.sql import func
from app.core.database import Base


class MediaFile(Base):
    __tablename__ = "media_files"

    id = Column(String(36), primary_key=True)  # uuid4
    chat_id = Column(Integer, ForeignKey("chats.id", ondelete="CASCADE"), nullable=False, index=True)
    uploader_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    size_bytes = Column(BigInteger, nullable=False)
    created_at = Column(DateTime(timezone=True), server_default=func.now())

    # Sprint D2
    storage_location = Column(String(32), nullable=False, server_default="local", index=True)
    checksum_sha256 = Column(String(64), nullable=True)
