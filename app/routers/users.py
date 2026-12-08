from fastapi import APIRouter, Depends, HTTPException, UploadFile, File
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, delete, update, func
from datetime import datetime, timezone
import asyncio
import os
from uuid import uuid4

import json

from app.core.database import get_db
from app.core.deps import get_current_user
from app.core.security import verify_password, get_token_claims
from app.core.rate_limit import revoke_token, check_rate_limit
from app.models.user import User
from app.models.mls_key_package import MLSKeyPackage  # noqa: F401 — используется в остальных роутах файла
from app.models.recovery import AccountRecoveryBackup
from app.models.chat import Chat, chat_participants
from app.models.mls import MLSGroup
from app.models.qr_login import QrLoginSession
from app.models.session import UserSession
from app.schemas.user import (
    UserResponse, UserUpdate, UsernameCheckResponse, UsernameUpdate,
    SessionResponse, DeleteAccountRequest, LastSeenPrivacyUpdate, BlockedUserResponse,
    MessagePrivacyUpdate,
)
from app.models.block import UserBlock
from app.ws_manager import manager
from app.services.privacy import (
    is_blocked_by, can_see_last_seen,
)
import re

router = APIRouter(prefix="/users", tags=["users"])
_bearer = HTTPBearer()

UPLOAD_DIR = "app/static/avatars"
os.makedirs(UPLOAD_DIR, exist_ok=True)

_USERNAME_RE = re.compile(r"^[a-zA-Z0-9_]{3,32}$")


@router.get("/me", response_model=UserResponse)
async def get_current_user_profile(current_user: User = Depends(get_current_user)):
    """Получить свой профиль"""
    return UserResponse(
        id=current_user.id,
        username=current_user.username,
        full_name=current_user.full_name,
        bio=current_user.bio,
        avatar_url=current_user.avatar_url,
        is_verified=bool(current_user.is_verified),
        created_at=current_user.created_at,
        last_seen_at=current_user.last_seen_at,
        last_seen_visibility=getattr(current_user, "last_seen_visibility", None) or "everyone",
        message_privacy=getattr(current_user, "message_privacy", None) or "everyone",
        is_blocked_by_me=False,
        is_blocking_me=False,
    )


@router.get("/username-available/{username}", response_model=UsernameCheckResponse)
async def check_username_available(
    username: str,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Проверка username. Throttle жёстче; reason не палит taken vs format
    для чужих имён (anti-enumeration)."""
    import asyncio
    allowed = await check_rate_limit(
        f"username_check:{current_user.id}", 10, 60
    )
    if not allowed:
        raise HTTPException(429, detail="Слишком много проверок username")
    # постоянная задержка ~150ms снижает выгоду от тайминга
    await asyncio.sleep(0.15)

    if username == current_user.username:
        return UsernameCheckResponse(available=False, reason="same")

    if not _USERNAME_RE.match(username):
        return UsernameCheckResponse(available=False, reason="unavailable")

    result = await db.execute(select(User).where(User.username == username))
    if result.scalar_one_or_none():
        return UsernameCheckResponse(available=False, reason="unavailable")

    return UsernameCheckResponse(available=True)


@router.patch("/me/username", response_model=UserResponse)
async def update_username(
    data: UsernameUpdate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Смена username (пункт 4 макета). Повторяет проверки из /register:
    формат уже валидируется схемой UsernameUpdate, здесь дополнительно
    проверяем уникальность прямо перед записью — между live-проверкой на
    фронте и сохранением кто-то другой мог успеть занять то же имя."""
    if data.username == current_user.username:
        raise HTTPException(400, detail="Это уже ваш username")

    result = await db.execute(select(User).where(User.username == data.username))
    if result.scalar_one_or_none():
        raise HTTPException(400, detail="Username уже занят")

    current_user.username = data.username
    await db.commit()
    await db.refresh(current_user)
    return current_user


@router.get("/me/sessions", response_model=list[SessionResponse])
async def list_sessions(
    credentials: HTTPAuthorizationCredentials = Depends(_bearer),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Настройки → Устройства → «Активные сессии». Заменяет собой прежнюю
    заглушку, показывавшую только текущую вкладку через navigator.userAgent —
    теперь это реальный список из user_sessions (см. app/models/session.py),
    пополняемый при каждом login/register/qr-exchange (app/core/sessions.py)."""
    claims = get_token_claims(credentials.credentials)
    current_jti = claims.get("jti") if claims else None

    result = await db.execute(
        select(UserSession)
        .where(UserSession.user_id == current_user.id, UserSession.revoked_at.is_(None))
        .order_by(UserSession.last_seen_at.desc())
    )
    now = datetime.now(timezone.utc)
    # Не показываем строки, которые истекли сами по себе (по exp) — они и так
    # больше не проходят decode_access_token, оставлять их в списке было бы
    # обманом ("активная сессия", которая на деле уже не работает).
    return [
        SessionResponse(
            id=s.id,
            device_label=s.device_label,
            created_at=s.created_at,
            last_seen_at=s.last_seen_at,
            is_current=(s.jti == current_jti),
        )
        for s in result.scalars().all()
        if s.expires_at > now
    ]


@router.post("/me/sessions/{session_id}/revoke", status_code=204)
async def revoke_session(
    session_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Отозвать одну сессию (в т.ч. можно отозвать и текущую — фронт для
    текущей сессии использует отдельную кнопку «Выйти на этом устройстве»,
    которая явно чистит локальный токен, но сам эндпоинт не различает их)."""
    result = await db.execute(
        select(UserSession).where(UserSession.id == session_id, UserSession.user_id == current_user.id)
    )
    session_row = result.scalar_one_or_none()
    if not session_row:
        raise HTTPException(404, detail="Сессия не найдена")

    if not session_row.revoked_at:
        ttl = int((session_row.expires_at - datetime.now(timezone.utc)).total_seconds())
        if ttl > 0:
            await revoke_token(session_row.jti, ttl)
            if session_row.refresh_jti:
                await revoke_token(session_row.refresh_jti, ttl)
        session_row.revoked_at = datetime.now(timezone.utc)
        await db.commit()
    return None


@router.post("/me/sessions/revoke-all", status_code=204)
async def revoke_all_other_sessions(
    credentials: HTTPAuthorizationCredentials = Depends(_bearer),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """«Выйти везде» — отзывает все сессии, КРОМЕ той, с которой пришёл сам
    запрос (иначе кнопка обрывала бы собственный вызов). Тот же принцип, что
    и в большинстве мессенджеров ("terminate all other sessions")."""
    claims = get_token_claims(credentials.credentials)
    current_jti = claims.get("jti") if claims else None

    result = await db.execute(
        select(UserSession).where(UserSession.user_id == current_user.id, UserSession.revoked_at.is_(None))
    )
    now = datetime.now(timezone.utc)
    for session_row in result.scalars().all():
        if session_row.jti == current_jti:
            continue
        ttl = int((session_row.expires_at - now).total_seconds())
        if ttl > 0:
            await revoke_token(session_row.jti, ttl)
            if session_row.refresh_jti:
                await revoke_token(session_row.refresh_jti, ttl)
        session_row.revoked_at = now
    await db.commit()
    return None


@router.delete("/me", status_code=204)
async def delete_account(
    data: DeleteAccountRequest,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Необратимое удаление аккаунта (Настройки → Продвинутые). Требует пароль
    в теле запроса — украденного access_token одного недостаточно.

    Большинство связанных таблиц уже настроены с ondelete="CASCADE" на
    users.id (messages, mls_key_packages, mls_group_members,
    mls_welcome_messages, history_key_envelopes, account_recovery_backup,
    user_sessions) и удалятся сами при удалении строки User ниже. Три
    исключения без каскада на уровне БД обрабатываем явно, до удаления
    пользователя, иначе будет FK-violation:
      1. chat_participants (FK и на chat_id, и на user_id — без ondelete)
      2. mls_groups.creator_id (FK на users.id — без ondelete)
      3. qr_login_sessions.confirmed_user_id (FK на users.id — без ondelete,
         но nullable, поэтому просто отвязываем)
    """
    allowed = await check_rate_limit(
        f"delete_account:{current_user.id}", 5, 60 * 60
    )
    if not allowed:
        raise HTTPException(429, detail="Слишком много попыток удаления аккаунта")

    if not verify_password(data.password, current_user.hashed_password):
        raise HTTPException(403, detail="Неверный пароль")

    user_id = current_user.id

    # 1. Выходим из всех чатов.
    result = await db.execute(
        select(chat_participants.c.chat_id).where(chat_participants.c.user_id == user_id)
    )
    participant_chat_ids = [row[0] for row in result.all()]
    await db.execute(delete(chat_participants).where(chat_participants.c.user_id == user_id))

    # 2. Чаты, где после этого не осталось ни одного участника — удаляем
    #    целиком (messages/mls_groups по ним уйдут каскадом на chat_id).
    for chat_id in participant_chat_ids:
        remaining = await db.execute(
            select(chat_participants.c.user_id).where(chat_participants.c.chat_id == chat_id)
        )
        if not remaining.first():
            await db.execute(delete(Chat).where(Chat.id == chat_id))

    # 3. MLS-группы, которые этот пользователь создал. Если у чата ещё есть
    #    другие участники — передаём "создателя" одному из них, чтобы не
    #    удалить рабочую группу шифрования у оставшихся людей. Иначе
    #    (чат уже удалён выше, либо группа без чата) — такая группа сама
    #    больше никому не нужна, удаляем.
    result = await db.execute(select(MLSGroup).where(MLSGroup.creator_id == user_id))
    for group in result.scalars().all():
        new_creator_id = None
        if group.chat_id:
            r = await db.execute(
                select(chat_participants.c.user_id).where(chat_participants.c.chat_id == group.chat_id)
            )
            row = r.first()
            if row:
                new_creator_id = row[0]
        if new_creator_id:
            group.creator_id = new_creator_id
        else:
            await db.execute(delete(MLSGroup).where(MLSGroup.id == group.id))

    # 4. Отвязываем незавершённые QR-логин-сессии от этого аккаунта.
    await db.execute(
        update(QrLoginSession)
        .where(QrLoginSession.confirmed_user_id == user_id)
        .values(confirmed_user_id=None)
    )

    # 5. Отзываем jti всех ещё не отозванных сессий немедленно (не дожидаясь,
    #    пока decode_access_token сам обнаружит, что User пропал) — защита от
    #    состояния гонки, если у человека прямо сейчас открыта вкладка на
    #    другом устройстве с ещё не истёкшим токеном.
    sessions_result = await db.execute(
        select(UserSession).where(UserSession.user_id == user_id, UserSession.revoked_at.is_(None))
    )
    now = datetime.now(timezone.utc)
    for session_row in sessions_result.scalars().all():
        ttl = int((session_row.expires_at - now).total_seconds())
        if ttl > 0:
            await revoke_token(session_row.jti, ttl)

    # 6. Файл аватарки на диске каскадом не удалится.
    if current_user.avatar_url and current_user.avatar_url.startswith("/static/avatars/"):
        avatar_path = os.path.join("app", current_user.avatar_url.lstrip("/"))
        if os.path.isfile(avatar_path):
            try:
                os.remove(avatar_path)
            except OSError:
                pass

    await db.delete(current_user)
    await db.commit()
    return None


@router.patch("/me", response_model=UserResponse)
async def update_current_user_profile(
    user_update: UserUpdate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    """Обновить только свой профиль"""
    if user_update.full_name is not None:
        current_user.full_name = user_update.full_name
    if user_update.bio is not None:
        current_user.bio = user_update.bio
    # avatar_url только через POST /me/avatar

    await db.commit()
    await db.refresh(current_user)
    return current_user


@router.post("/me/avatar", response_model=UserResponse)
async def upload_avatar(
    file: UploadFile = File(...),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    """Загрузка аватарки только для себя.

    Security: лимит размера, magic bytes (не доверяем Content-Type/расширению имени).
    """
    MAX_AVATAR_BYTES = 2 * 1024 * 1024  # 2 MiB

    data = bytearray()
    while True:
        chunk = await file.read(64 * 1024)
        if not chunk:
            break
        data.extend(chunk)
        if len(data) > MAX_AVATAR_BYTES:
            raise HTTPException(413, detail="Аватар слишком большой (макс. 2 МБ)")

    if len(data) < 12:
        raise HTTPException(400, detail="Файл слишком маленький или пустой")

    head = bytes(data[:16])
    ext = None
    if head.startswith(b"\xff\xd8\xff"):
        ext = "jpg"
    elif head.startswith(b"\x89PNG\r\n\x1a\n"):
        ext = "png"
    elif head.startswith(b"RIFF") and bytes(data[8:12]) == b"WEBP":
        ext = "webp"
    else:
        raise HTTPException(400, detail="Только JPEG/PNG/WebP (по содержимому файла)")

    # Strip EXIF / GPS / text metadata (JPEG APP*, PNG tEXt/iTXt/…) — PII hygiene.
    from app.core.image_util import strip_image_metadata

    cleaned = await asyncio.to_thread(strip_image_metadata, bytes(data), ext)
    if len(cleaned) < 12:
        raise HTTPException(400, detail="Файл повреждён после очистки метаданных")

    if current_user.avatar_url and current_user.avatar_url.startswith("/static/avatars/"):
        old_path = os.path.join("app", current_user.avatar_url.lstrip("/"))

        def _remove_old_avatar() -> None:
            if os.path.isfile(old_path):
                try:
                    os.remove(old_path)
                except OSError:
                    pass

        await asyncio.to_thread(_remove_old_avatar)

    filename = f"{uuid4()}.{ext}"
    file_path = os.path.join(UPLOAD_DIR, filename)

    def _write_avatar() -> None:
        with open(file_path, "wb") as buffer:
            buffer.write(cleaned)

    await asyncio.to_thread(_write_avatar)

    current_user.avatar_url = f"/static/avatars/{filename}"
    await db.commit()
    await db.refresh(current_user)
    return current_user


@router.get("/by-username/{username}", response_model=UserResponse)
async def get_user_by_username(
    username: str,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Поиск пользователя по @username для создания чата.

    Принимает username с ведущим @ или без. Формат тот же, что при регистрации
    (латиница/цифры/_, 3–32 символа). Регистр сохраняется как в БД.
    """
    username = username.lstrip("@").strip()
    if not username or not _USERNAME_RE.match(username):
        raise HTTPException(400, detail="Некорректный username")

    result = await db.execute(select(User).where(User.username == username))
    user = result.scalar_one_or_none()
    if not user:
        # Пользователи набирают @username в любом регистре; точное совпадение
        # выше сохраняет приоритет, fallback не падает на case-коллизии.
        result = await db.execute(
            select(User)
            .where(func.lower(User.username) == username.lower())
            .order_by(User.id)
            .limit(1)
        )
        user = result.scalar_one_or_none()
    if not user:
        raise HTTPException(404, detail="Пользователь не найден")
    return user


@router.get("/{user_id}/recovery_public_key")
async def get_user_recovery_public_key(
    user_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    """Account-level ECDH public key для history-envelope.

    Источники (по приоритету):
      1. AccountRecoveryBackup — стабильный ключ после recovery setup
      2. Последний MLSKeyPackage.ecdh_public_key — публикуется на каждом логине
    """
    import base64
    from sqlalchemy import select, desc

    backup = await db.get(AccountRecoveryBackup, user_id)
    if backup:
        return {"public_key_jwk": json.loads(backup.public_key_jwk)}

    result = await db.execute(
        select(MLSKeyPackage)
        .where(
            MLSKeyPackage.user_id == user_id,
            MLSKeyPackage.ecdh_public_key.isnot(None),
        )
        .order_by(desc(MLSKeyPackage.created_at))
        .limit(1)
    )
    kp = result.scalar_one_or_none()
    if kp and kp.ecdh_public_key:
        raw = kp.ecdh_public_key.strip()
        try:
            if raw.startswith("{"):
                jwk = json.loads(raw)
            else:
                jwk = json.loads(base64.b64decode(raw).decode())
            if isinstance(jwk, str):
                jwk = json.loads(jwk)
            return {"public_key_jwk": jwk}
        except Exception as e:
            raise HTTPException(404, f"ECDH ключ повреждён: {e}")

    raise HTTPException(404, "Нет ECDH-ключа — пользователь ещё не открывал приложение")



@router.get("/{user_id}/presence")
async def get_user_presence(
    user_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Сервер — источник правды: online = есть активный WebSocket.
    last_seen_at отдаём только если политика/блок позволяют (как в профиле).
    """
    result = await db.execute(select(User).where(User.id == user_id))
    user = result.scalar_one_or_none()
    if not user:
        raise HTTPException(404, detail="Пользователь не найден")

    show = await can_see_last_seen(db, current_user.id, user)
    online = False
    if show:
        online = await manager.is_online_async(int(user_id))

    return {
        "user_id": user_id,
        "online": online,
        "last_seen_at": user.last_seen_at.isoformat() if (show and user.last_seen_at) else None,
    }


@router.get("/{user_id}", response_model=UserResponse)
async def get_user_by_id(
    user_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    """Просмотр профиля любого пользователя (только чтение)"""
    result = await db.execute(select(User).where(User.id == user_id))
    user = result.scalar_one_or_none()

    if not user:
        raise HTTPException(status_code=404, detail="Пользователь не найден")

    show_ls = await can_see_last_seen(db, current_user.id, user)
    blocked_by_me = await is_blocked_by(db, current_user.id, user.id)
    blocking_me = await is_blocked_by(db, user.id, current_user.id)
    return UserResponse(
        id=user.id,
        username=user.username,
        full_name=user.full_name,
        bio=user.bio,
        avatar_url=user.avatar_url,
        is_verified=bool(user.is_verified),
        created_at=user.created_at,
        last_seen_at=user.last_seen_at if show_ls else None,
        last_seen_visibility=user.last_seen_visibility if user.id == current_user.id else None,
        message_privacy=(
            getattr(user, "message_privacy", None) or "everyone"
        ) if user.id == current_user.id else None,
        is_blocked_by_me=blocked_by_me,
        is_blocking_me=blocking_me,
    )


@router.patch("/me/privacy/last-seen", response_model=UserResponse)
async def update_last_seen_privacy(
    data: LastSeenPrivacyUpdate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    current_user.last_seen_visibility = data.last_seen_visibility
    await db.commit()
    await db.refresh(current_user)
    return UserResponse(
        id=current_user.id,
        username=current_user.username,
        full_name=current_user.full_name,
        bio=current_user.bio,
        avatar_url=current_user.avatar_url,
        is_verified=bool(current_user.is_verified),
        created_at=current_user.created_at,
        last_seen_at=current_user.last_seen_at,
        last_seen_visibility=current_user.last_seen_visibility,
        message_privacy=getattr(current_user, "message_privacy", None) or "everyone",
        is_blocked_by_me=False,
        is_blocking_me=False,
    )


@router.patch("/me/privacy/messages", response_model=UserResponse)
async def update_message_privacy(
    data: MessagePrivacyUpdate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Кто может начать со мной новый чат: everyone | contacts | nobody.

    Блокировки проверяются отдельно и всегда сильнее этой настройки; уже
    существующие чаты продолжают работать.
    """
    current_user.message_privacy = data.message_privacy
    await db.commit()
    await db.refresh(current_user)
    return UserResponse(
        id=current_user.id,
        username=current_user.username,
        full_name=current_user.full_name,
        bio=current_user.bio,
        avatar_url=current_user.avatar_url,
        is_verified=bool(current_user.is_verified),
        created_at=current_user.created_at,
        last_seen_at=current_user.last_seen_at,
        last_seen_visibility=current_user.last_seen_visibility,
        message_privacy=current_user.message_privacy,
        is_blocked_by_me=False,
        is_blocking_me=False,
    )


@router.get("/me/blocked", response_model=list[BlockedUserResponse])
async def list_blocked_users(
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    result = await db.execute(
        select(UserBlock, User)
        .join(User, User.id == UserBlock.blocked_id)
        .where(UserBlock.blocker_id == current_user.id)
        .order_by(UserBlock.created_at.desc())
    )
    out = []
    for block, user in result.all():
        out.append(BlockedUserResponse(
            id=user.id,
            username=user.username,
            full_name=user.full_name,
            avatar_url=user.avatar_url,
            blocked_at=block.created_at,
        ))
    return out


@router.post("/me/block/{user_id}", status_code=204)
async def block_user(
    user_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    if user_id == current_user.id:
        raise HTTPException(400, detail="Нельзя заблокировать себя")
    target = await db.get(User, user_id)
    if not target:
        raise HTTPException(404, detail="Пользователь не найден")
    if await is_blocked_by(db, current_user.id, user_id):
        return None
    db.add(UserBlock(blocker_id=current_user.id, blocked_id=user_id))
    await db.commit()
    return None


@router.delete("/me/block/{user_id}", status_code=204)
async def unblock_user(
    user_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    result = await db.execute(
        select(UserBlock).where(
            UserBlock.blocker_id == current_user.id,
            UserBlock.blocked_id == user_id,
        )
    )
    row = result.scalar_one_or_none()
    if row:
        await db.delete(row)
        await db.commit()
    return None
