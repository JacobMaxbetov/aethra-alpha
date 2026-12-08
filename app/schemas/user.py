from pydantic import BaseModel, Field, ConfigDict
from typing import Optional, Literal
from datetime import datetime

class UserBase(BaseModel):
    username: str
    full_name: Optional[str] = None
    bio: Optional[str] = None
    avatar_url: Optional[str] = None
    is_verified: bool = False

class UserCreate(BaseModel):
    username: str
    password: str = Field(..., min_length=1, max_length=128)
    full_name: Optional[str] = None

class UserResponse(UserBase):
    id: int
    created_at: datetime
    # last_seen_at отдаём только если политика владельца и блок-статус позволяют
    last_seen_at: Optional[datetime] = None
    last_seen_visibility: Optional[str] = None
    message_privacy: Optional[str] = None
    is_blocked_by_me: Optional[bool] = None
    is_blocking_me: Optional[bool] = None

    model_config = ConfigDict(from_attributes=True)

class UserUpdate(BaseModel):
    full_name: Optional[str] = None
    bio: Optional[str] = None
    # avatar_url намеренно отсутствует: только POST /users/me/avatar
    # выставляет путь /static/avatars/... — произвольный URL нельзя (tracking / XSS).


class UsernameCheckResponse(BaseModel):
    available: bool
    reason: Optional[str] = None


class UsernameUpdate(BaseModel):
    # Та же валидация формата, что и при регистрации (app/schemas/auth.py:UserRegister),
    # чтобы смена username не позволяла обойти правила, действующие при создании аккаунта.
    username: str = Field(..., min_length=3, max_length=32, pattern="^[a-zA-Z0-9_]+$")


class SessionResponse(BaseModel):
    id: int
    device_label: Optional[str] = None
    created_at: datetime
    last_seen_at: datetime
    is_current: bool

    model_config = ConfigDict(from_attributes=True)


class DeleteAccountRequest(BaseModel):
    # Требуем пароль в теле запроса, а не только валидный access_token —
    # необратимое действие не должно быть доступно просто украденным
    # токеном без ввода пароля заново (тот же принцип, что и у большинства
    # мессенджеров/почтовых сервисов для "Delete account").
    password: str


LastSeenVisibility = Literal["everyone", "contacts", "nobody"]


class LastSeenPrivacyUpdate(BaseModel):
    last_seen_visibility: LastSeenVisibility


MessagePrivacy = Literal["everyone", "contacts", "nobody"]


class MessagePrivacyUpdate(BaseModel):
    message_privacy: MessagePrivacy


class BlockedUserResponse(BaseModel):
    id: int
    username: str
    full_name: Optional[str] = None
    avatar_url: Optional[str] = None
    blocked_at: datetime

    model_config = ConfigDict(from_attributes=True)
