"""
Список активных сессий пользователя (Настройки → Устройства) + возможность
отозвать одну сессию или все разом ("Выйти везде").

До этого у нас был только TTL-блэклист конкретных jti в Redis (см.
app/core/rate_limit.py) — этого достаточно, чтобы отозвать токен, но
недостаточно, чтобы ПОКАЗАТЬ пользователю список его устройств: Redis тут
используется как write-only множество отозванных jti, перечислить "все
выданные, ещё не отозванные" токены по нему нельзя.

Эта таблица — источник правды о том, какие устройства вообще залогинены;
отзыв конкретной сессии по-прежнему делает revoke_token()/is_token_revoked()
из rate_limit.py (kладёт jti в блэклист) — сама эта таблица ничего не
запрещает, а только даёт список для UI и "какие jti отозвать при revoke-all".
"""
from sqlalchemy import Column, Integer, String, DateTime, ForeignKey
from sqlalchemy.sql import func
from app.core.database import Base


class UserSession(Base):
    __tablename__ = "user_sessions"

    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)

    # jti самого access_token (см. app/core/security.py:create_access_token) —
    # уникален на каждый login/register, по нему сессия отзывается.
    jti = Column(String(64), unique=True, index=True, nullable=False)
    # jti refresh-токена той же сессии (ротация при /auth/refresh)
    refresh_jti = Column(String(64), unique=True, index=True, nullable=True)

    # Грубое описание устройства из User-Agent запроса на /login или /register —
    # честный аналог того, что фронт делает локально в describeCurrentDevice()
    # для ТЕКУЩЕЙ вкладки, только теперь считается на сервере и переживает
    # переустановку/другой браузер того же человека.
    device_label = Column(String(255), nullable=True)
    ip_address = Column(String(64), nullable=True)

    created_at = Column(DateTime(timezone=True), server_default=func.now())
    last_seen_at = Column(DateTime(timezone=True), server_default=func.now())
    expires_at = Column(DateTime(timezone=True), nullable=False)
    revoked_at = Column(DateTime(timezone=True), nullable=True)
