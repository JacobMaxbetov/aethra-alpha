from pydantic import BaseModel, Field, ConfigDict
from typing import List, Optional
from datetime import datetime


class ChatCreate(BaseModel):
    participant_ids: List[int]
    name: Optional[str] = Field(None, max_length=100)


class ChannelCreate(BaseModel):
    name: str = Field(..., min_length=1, max_length=100)
    description: Optional[str] = Field(None, max_length=500)


class ChannelUpdate(BaseModel):
    name: Optional[str] = Field(None, min_length=1, max_length=100)
    description: Optional[str] = Field(None, max_length=500)


class ChatResponse(BaseModel):
    id: int
    mls_group_id: Optional[str] = None
    creator_id: Optional[int] = None
    name: Optional[str] = None
    chat_type: str
    participants: List[int]
    peer_id: Optional[int] = None
    created_at: datetime
    my_role: Optional[str] = None
    disappear_after_sec: Optional[int] = None
    description: Optional[str] = None
    is_public: bool = False
    subscriber_count: Optional[int] = None

    model_config = ConfigDict(from_attributes=True)


DISAPPEAR_TTL_ALLOWED = frozenset({0, 30, 60, 300, 3600, 86400, 604800})


class ChatDisappearUpdate(BaseModel):
    disappear_after_sec: Optional[int] = Field(None)


class ChatMemberResponse(BaseModel):
    id: int
    username: str
    full_name: Optional[str] = None
    avatar_url: Optional[str] = None
    is_admin: bool = False
    role: str = "member"


class ChatAddMembers(BaseModel):
    participant_ids: List[int] = Field(..., min_length=1)


class ChatRename(BaseModel):
    name: str = Field(..., min_length=1, max_length=100)


class ChatMemberRoleUpdate(BaseModel):
    role: str = Field(..., pattern="^(admin|member)$")


class ChatInviteCreate(BaseModel):
    expires_in_hours: Optional[int] = Field(168, ge=1, le=24 * 30)
    max_uses: Optional[int] = Field(None, ge=1, le=10000)


class ChatInviteResponse(BaseModel):
    id: int
    chat_id: int
    token: str
    invite_url: str
    created_at: datetime
    expires_at: Optional[datetime] = None
    max_uses: Optional[int] = None
    use_count: int = 0
    revoked_at: Optional[datetime] = None


class ChatInvitePreview(BaseModel):
    chat_id: int
    chat_name: str
    member_count: int
    valid: bool
    detail: Optional[str] = None
    chat_type: Optional[str] = None
    description: Optional[str] = None


class ChannelKeyEnvelopeUpload(BaseModel):
    user_id: int
    encrypted_key: str = Field(..., min_length=1, max_length=16384)
    key_version: int = Field(1, ge=1)


class ChannelKeyEnvelopeBatch(BaseModel):
    envelopes: list[ChannelKeyEnvelopeUpload] = Field(..., min_length=1, max_length=100)


class ChannelKeyEnvelopeResponse(BaseModel):
    chat_id: int
    user_id: int
    encrypted_key: str
    key_version: int
    created_at: datetime

    model_config = ConfigDict(from_attributes=True)


class ChannelServerKeyUpload(BaseModel):
    key_b64: str = Field(..., min_length=40, max_length=128, description="AES-256 key base64")
    key_version: int = Field(1, ge=1)


class ChannelServerKeyResponse(BaseModel):
    chat_id: int
    key_b64: str
    key_version: int
