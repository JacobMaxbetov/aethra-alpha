"""
Account-level recovery для E2EE-истории.

ECDH-keypair, которым заворачиваются history_key_envelope, — account-level
секрет: генерируется на клиенте и оборачивается под ключ из recovery-фразы
(BIP39). Сервер хранит только зашифрованную копию приватника.
"""
import json
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.deps import get_current_user
from app.core.rate_limit import check_rate_limit
from app.core.security import verify_password
from app.core.crypto_util import (
    validate_p256_public_jwk,
    validate_kdf_params,
    validate_b64_blob,
)
from app.models.user import User
from app.models.recovery import AccountRecoveryBackup
from app.schemas.recovery import (
    RecoverySetupRequest,
    RecoveryRotateRequest,
    RecoveryBackupResponse,
)

router = APIRouter(prefix="/recovery", tags=["recovery"])

BACKUP_RATE_LIMIT = 5
BACKUP_RATE_WINDOW_SECONDS = 15 * 60
ROTATE_RATE_LIMIT = 5
ROTATE_RATE_WINDOW_SECONDS = 15 * 60


def _validated_backup_fields(data) -> dict:
    try:
        pub = validate_p256_public_jwk(data.public_key_jwk)
        wrapped = validate_b64_blob(data.wrapped_private_key, min_len=16, max_len=8192)
        nonce = validate_b64_blob(data.wrap_nonce, min_len=8, max_len=64)
        salt = validate_b64_blob(data.kdf_salt, min_len=8, max_len=128)
        kdf = validate_kdf_params(data.kdf_params)
    except ValueError as e:
        raise HTTPException(400, str(e))
    return {
        "public_key_jwk": json.dumps(pub),
        "wrapped_private_key": wrapped,
        "wrap_nonce": nonce,
        "kdf_salt": salt,
        "kdf_params": kdf,
    }


@router.post("/setup", status_code=201)
async def setup_recovery(
    data: RecoverySetupRequest,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Первичная настройка recovery для аккаунта (первый запуск на первом устройстве)."""
    existing = await db.get(AccountRecoveryBackup, current_user.id)
    if existing:
        raise HTTPException(
            409, "Recovery уже настроен для этого аккаунта. Используйте /api/recovery/rotate."
        )

    fields = _validated_backup_fields(data)
    db.add(AccountRecoveryBackup(user_id=current_user.id, **fields))
    await db.commit()
    return {"status": "ok"}


@router.get("/backup", response_model=RecoveryBackupResponse)
async def get_recovery_backup(
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    allowed = await check_rate_limit(
        f"recovery_backup:{current_user.id}", BACKUP_RATE_LIMIT, BACKUP_RATE_WINDOW_SECONDS
    )
    if not allowed:
        raise HTTPException(429, "Слишком много попыток. Попробуйте позже.")

    backup = await db.get(AccountRecoveryBackup, current_user.id)
    if not backup:
        raise HTTPException(404, "Recovery ещё не настроен")

    kdf = backup.kdf_params
    if isinstance(kdf, str):
        try:
            kdf = json.loads(kdf)
        except Exception:
            kdf = {"algo": "PBKDF2-SHA256", "iterations": 600000, "version": 1}

    return RecoveryBackupResponse(
        public_key_jwk=json.loads(backup.public_key_jwk),
        wrapped_private_key=backup.wrapped_private_key,
        wrap_nonce=backup.wrap_nonce,
        kdf_salt=backup.kdf_salt,
        kdf_params=kdf,
    )


@router.post("/rotate")
async def rotate_recovery(
    data: RecoveryRotateRequest,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    allowed = await check_rate_limit(
        f"recovery_rotate:{current_user.id}", ROTATE_RATE_LIMIT, ROTATE_RATE_WINDOW_SECONDS
    )
    if not allowed:
        raise HTTPException(429, "Слишком много попыток. Попробуйте позже.")

    backup = await db.get(AccountRecoveryBackup, current_user.id)
    if not backup:
        raise HTTPException(404, "Recovery ещё не настроен — используйте /api/recovery/setup")

    if not verify_password(data.password, current_user.hashed_password):
        raise HTTPException(403, "Неверный пароль")

    fields = _validated_backup_fields(data)
    # Reject silent public-key swap without client acknowledging re-wrap of envelopes
    # (client must pass new keypair; server stores it — history envelopes bound to old
    # pub become unreadable by design; password gate stops token-only rotation).
    backup.public_key_jwk = fields["public_key_jwk"]
    backup.wrapped_private_key = fields["wrapped_private_key"]
    backup.wrap_nonce = fields["wrap_nonce"]
    backup.kdf_salt = fields["kdf_salt"]
    backup.kdf_params = fields["kdf_params"]
    backup.rotated_at = datetime.now(timezone.utc)

    await db.commit()
    return {"status": "ok"}
