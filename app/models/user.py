from sqlalchemy import Column, Integer, String, Boolean, DateTime, Text
from sqlalchemy.sql import func
from app.core.database import Base

class User(Base):
    __tablename__ = "users"

    id = Column(Integer, primary_key=True, index=True)
    username = Column(String, unique=True, index=True, nullable=False)
    hashed_password = Column(String, nullable=False)
    
    full_name = Column(String, nullable=True)
    bio = Column(Text, nullable=True)
    avatar_url = Column(String, nullable=True)
    is_verified = Column(Boolean, default=False)

    # Sprint B: last seen / presence privacy
    # everyone | contacts | nobody  (contacts = есть общий private-чат)
    last_seen_at = Column(DateTime(timezone=True), nullable=True)
    last_seen_visibility = Column(String(20), nullable=False, server_default="everyone")

    # Who may start a new chat with me: everyone | contacts | nobody.
    # Blocks always win; existing chats keep working.
    message_privacy = Column(String(20), nullable=False, server_default="everyone")
    
    created_at = Column(DateTime(timezone=True), server_default=func.now())
