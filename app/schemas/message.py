from pydantic import BaseModel, Field, ConfigDict
from datetime import datetime
from typing import Optional

# Opaque ciphertext bounds (base64). Медиа идёт отдельно через /media.
_MAX_PAYLOAD = 262_144   # ~256 KiB
_MAX_NONCE = 128
_MAX_MSG_TYPE = 32


class MessageCreate(BaseModel):
    chat_id: int
    encrypted_payload: str = Field(..., min_length=1, max_length=_MAX_PAYLOAD)
    nonce: Optional[str] = Field(None, max_length=_MAX_NONCE)
    message_type: str = Field("text", max_length=_MAX_MSG_TYPE)
    history_payload: Optional[str] = Field(None, max_length=_MAX_PAYLOAD)
    history_nonce: Optional[str] = Field(None, max_length=_MAX_NONCE)
    reply_to_id: Optional[int] = None
    client_msg_id: Optional[str] = Field(None, max_length=64)
    forwarded_from_message_id: Optional[int] = None
    forwarded_from_chat_id: Optional[int] = None


class MessageEdit(BaseModel):
    encrypted_payload: str = Field(..., min_length=1, max_length=_MAX_PAYLOAD)
    history_payload: Optional[str] = Field(None, max_length=_MAX_PAYLOAD)
    history_nonce: Optional[str] = Field(None, max_length=_MAX_NONCE)
    message_type: Optional[str] = Field(None, max_length=_MAX_MSG_TYPE)


class MessageResponse(BaseModel):
    id: int
    chat_id: int
    from_user_id: int
    encrypted_payload: str
    nonce: Optional[str] = None
    message_type: str
    history_payload: Optional[str] = None
    history_nonce: Optional[str] = None
    created_at: datetime
    is_deleted: int = 0
    reply_to_id: Optional[int] = None
    edited_at: Optional[datetime] = None
    client_msg_id: Optional[str] = None
    forwarded_from_message_id: Optional[int] = None
    forwarded_from_chat_id: Optional[int] = None
    expires_at: Optional[datetime] = None
    pinned_at: Optional[datetime] = None

    status: str = "sent"
    delivered_at: Optional[datetime] = None
    read_at: Optional[datetime] = None

    model_config = ConfigDict(from_attributes=True)


# --- Reactions (Sprint E) ---
ALLOWED_REACTION_EMOJIS = frozenset({
    "👍", "👎", "❤️", "🔥", "😂", "😮", "😢", "🎉", "👏", "🤔",
})


class ReactionToggle(BaseModel):
    emoji: str = Field(..., min_length=1, max_length=16)


class ReactionItem(BaseModel):
    emoji: str
    user_id: int
    created_at: Optional[datetime] = None

    model_config = ConfigDict(from_attributes=True)


class ReactionSummary(BaseModel):
    message_id: int
    chat_id: int
    reactions: list[dict]  # [{emoji, count, user_ids, me}]
