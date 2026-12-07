from sqlalchemy import Column, Integer, ForeignKey, DateTime, Text
from sqlalchemy.sql import func
from app.core.database import Base

class MLSKeyPackage(Base):
    __tablename__ = "mls_key_packages"

    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    key_package_data = Column(Text, nullable=False)   # base64
    ecdh_public_key = Column(Text, nullable=True)     # base64(JWK) — для шифрования конверта истории
    created_at = Column(DateTime, server_default=func.now())
    expires_at = Column(DateTime, nullable=True)
    used = Column(Integer, default=0)