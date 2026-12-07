"""
ORM-модель для account-level recovery (см. docs/aethra-recovery-design.md).

Одна строка на пользователя: зашифрованная копия его ECDH-приватника (того,
которым заворачиваются history_key_envelope), обёрнутая под ключ, выведенный
из recovery-фразы (BIP39, 12 слов). Сервер хранит только шифротекст — ни
фразу, ни приватник в открытом виде он никогда не видит.
"""
from sqlalchemy import Column, Integer, Text, JSON, DateTime, ForeignKey
from sqlalchemy.sql import func
from app.core.database import Base


class AccountRecoveryBackup(Base):
    __tablename__ = "account_recovery_backup"

    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)

    public_key_jwk = Column(Text, nullable=False)          # JSON JWK, публикуется открыто
    wrapped_private_key = Column(Text, nullable=False)      # base64(AES-GCM(wrap_key, pkcs8(priv)))
    wrap_nonce = Column(Text, nullable=False)               # base64, 12 байт
    kdf_salt = Column(Text, nullable=False)                 # base64, 16 байт
    # {"algo": "PBKDF2-SHA256", "iterations": 600000, "version": 1}
    # Версионируемый JSON специально: чтобы через год поднять iterations (или
    # перейти на Argon2id), не сломав старые бэкапы — см. §6.4 дизайн-документа.
    kdf_params = Column(JSON, nullable=False)

    created_at = Column(DateTime(timezone=True), server_default=func.now())
    rotated_at = Column(DateTime(timezone=True), nullable=True)
