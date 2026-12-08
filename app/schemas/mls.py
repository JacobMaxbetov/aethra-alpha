from pydantic import BaseModel, Field
from typing import List, Optional, Literal
from datetime import datetime


class MLSGroupCreate(BaseModel):
    name: Optional[str] = Field(None, max_length=100)
    participant_ids: List[int] = Field(..., min_length=1, max_length=50)


class MLSGroupResponse(BaseModel):
    mls_group_id: str
    chat_id: Optional[int] = None
    name: Optional[str] = None
    participants: List[int]
    creator_id: int
    created_at: datetime


class MLSMessageRelay(BaseModel):
    mls_group_id: str = Field(..., min_length=1, max_length=64)
    payload: str = Field(..., min_length=1, max_length=262_144)
    message_type: Literal["application", "commit", "proposal", "welcome"]
    epoch: Optional[int] = None
    chat_id: Optional[int] = None


class MLSWelcomeRequest(BaseModel):
    mls_group_id: str = Field(..., min_length=1, max_length=64)
    target_user_id: int
    welcome_message: str = Field(..., min_length=1, max_length=262_144)
    ratchet_tree: str = Field(..., min_length=1, max_length=262_144)
    # Leaf, который OpenMLS выдал новому участнику (адден знает его точно,
    # потому что сам выбирает свободный слот). Сервер хранит карту leaf'ов,
    # чтобы Remove мог выполнить любой admin с любого устройства.
    target_leaf_index: Optional[int] = Field(None, ge=0, le=65_535)


class MLSWelcomeResponse(BaseModel):
    id: int
    mls_group_id: str
    welcome_message: str
    ratchet_tree: str
    created_at: datetime


class KeyPackageUpload(BaseModel):
    key_package: str = Field(..., min_length=16, max_length=16_384)
    ecdh_public_key: Optional[str] = Field(None, max_length=4096)


class KeyPackagesRequest(BaseModel):
    user_ids: List[int] = Field(..., min_length=1, max_length=10)
