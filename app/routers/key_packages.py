from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.ext.asyncio import AsyncSession
from pydantic import BaseModel, Field

from app.core.database import get_db
from app.core.deps import get_current_user
from app.core.rate_limit import check_rate_limit
from app.models.user import User
from app.schemas.mls import KeyPackageUpload
from app.services.mls_service import mls_service

router = APIRouter(prefix="/key_packages", tags=["mls"])


@router.post("/")
async def upload_key_package(
    data: KeyPackageUpload,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    allowed = await check_rate_limit(f"kp_upload:{current_user.id}", 20, 60)
    if not allowed:
        raise HTTPException(429, "Слишком много публикаций KeyPackage")
    await mls_service.upload_key_package(db, current_user.id, data.key_package, data.ecdh_public_key)
    return {"status": "published", "message": "KeyPackage успешно сохранён"}


@router.get("/")
async def fetch_key_packages(
    user_ids: str = Query(..., description="user_ids=1,2,3"),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    """Peek one unused KP per user — does NOT mark used (avoids DoS burn)."""
    allowed = await check_rate_limit(f"kp_fetch:{current_user.id}", 15, 60)
    if not allowed:
        raise HTTPException(429, "Слишком много запросов KeyPackage")
    try:
        ids = [int(x.strip()) for x in user_ids.split(",") if x.strip()]
    except ValueError:
        raise HTTPException(400, "Неверный формат user_ids")
    if not ids:
        raise HTTPException(400, "user_ids пуст")
    if len(ids) > 5:
        raise HTTPException(400, "Не больше 5 user_ids за запрос")

    packages = await mls_service.get_key_packages(db, ids)
    return packages


class ConsumeKPRequest(BaseModel):
    key_package_id: int = Field(..., ge=1)
    owner_user_id: int = Field(..., ge=1)


@router.post("/consume")
async def consume_key_package(
    data: ConsumeKPRequest,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Mark KP used after successful MLS Welcome (caller is adder, not owner)."""
    allowed = await check_rate_limit(f"kp_consume:{current_user.id}", 30, 60)
    if not allowed:
        raise HTTPException(429, "Слишком много consume")
    ok = await mls_service.consume_key_package(
        db, data.key_package_id, owner_user_id=data.owner_user_id
    )
    if not ok:
        raise HTTPException(404, "KeyPackage не найден или уже использован")
    return {"status": "consumed"}
