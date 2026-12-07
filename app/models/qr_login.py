"""
Вход по QR-коду (см. docs/aethra-qr-login-design.md).

Одна строка — одна попытка входа с нового устройства ("Device A"). Сервер —
слепой релей: хранит только эфемерные публичные ключи и AEAD-шифротекст,
который заворачивает Device B ("уже авторизованное" устройство) под ключ
Device A. Расшифровать payload сервер не может — тот же принцип, что и в
app/routers/recovery.py (account-level recovery).

`expires_at` переиспользуется под дедлайн ТЕКУЩЕГО состояния, а не только
изначального: при создании — дедлайн на scan+confirm (90с), при переходе в
confirmed — дедлайн на exchange (ещё 30с). См. §3, §6 дизайн-документа.
"""
from sqlalchemy import Column, String, Text, DateTime, Integer, ForeignKey
from sqlalchemy.sql import func
from app.core.database import Base


class QrLoginSession(Base):
    __tablename__ = "qr_login_sessions"

    id = Column(String, primary_key=True)          # session_id, uuid4 — публичный идентификатор сессии (зашит в QR)
    status = Column(String, default="pending", nullable=False)  # pending | scanned | confirmed | denied | consumed | expired

    # Security fix: session_id зашивается в сам QR-код и потому виден каждому, кто
    # его сфотографирует/перехватит на экране — использовать его же как единственный
    # capability-токен для /exchange небезопасно. exchange_token — отдельный секрет,
    # который отдаётся Device A ТОЛЬКО в теле HTTP-ответа /create (никогда не
    # кодируется в QR, не транслируется по WS/status). Храним хеш, не plaintext.
    exchange_token_hash = Column(String, nullable=False)

    client_pubkey_jwk = Column(Text, nullable=False)   # эфемерный ECDH-ключ Device A (JWK), приходит в /create
    client_fp = Column(String, nullable=False)         # base64(sha256(client_pubkey_jwk))[:6] — сверка на Device B

    confirmed_user_id = Column(Integer, ForeignKey("users.id"), nullable=True)

    payload_ciphertext = Column(Text, nullable=True)   # см. §5, шифрует Device B под client_pubkey
    payload_nonce = Column(Text, nullable=True)
    server_pubkey_jwk = Column(Text, nullable=True)    # эфемерный ключ Device B для ECDH (§5)

    created_at = Column(DateTime(timezone=True), server_default=func.now())
    expires_at = Column(DateTime(timezone=True), nullable=False)
    consumed_at = Column(DateTime(timezone=True), nullable=True)
