"""Блокировки пользователей (Sprint B: privacy).

blocker_id блокирует blocked_id:
- blocked не может создать новый чат с blocker
- blocked не может писать в уже существующий 1:1
- профили друг друга остаются видимыми (как в большинстве мессенджеров),
  но статус «онлайн / last seen» скрывается с обеих сторон
"""
from sqlalchemy import Column, Integer, DateTime, ForeignKey, UniqueConstraint
from sqlalchemy.sql import func
from app.core.database import Base


class UserBlock(Base):
    __tablename__ = "user_blocks"
    __table_args__ = (
        UniqueConstraint("blocker_id", "blocked_id", name="uq_user_block"),
    )

    id = Column(Integer, primary_key=True, index=True)
    blocker_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    blocked_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now())
