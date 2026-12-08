import logging

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select

from app.core.database import get_db
from app.core.deps import get_current_user
from app.models.user import User
from app.schemas.mls import (
    MLSGroupCreate,
    MLSMessageRelay,
    MLSWelcomeRequest,
)
from app.services.mls_service import mls_service

router = APIRouter(prefix="/mls", tags=["mls"])
log = logging.getLogger("aethra.mls")

# KeyPackage publish/fetch lives in app/routers/key_packages.py only.
# `/api/mls/key_packages` was a duplicate surface and has been removed;
# the web client now uses `/api/key_packages/`.


@router.post("/relay")
async def relay_mls_message(
    data: MLSMessageRelay,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    if not await mls_service.is_user_in_group(db, data.mls_group_id, current_user.id):
        raise HTTPException(403, "Вы не участник группы")

    log.info(
        "MLS relay → group=%s type=%s from=%s",
        data.mls_group_id,
        data.message_type,
        current_user.id,
    )

    return {
        "status": "delivered",
        "mls_group_id": data.mls_group_id,
        "message_type": data.message_type,
        "epoch": data.epoch
    }


@router.post("/welcome")
async def send_welcome_message(
    data: MLSWelcomeRequest,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    from app.models.mls import MLSWelcomeMessage, MLSGroup, MLSGroupMember

    if not await mls_service.is_user_in_group(db, data.mls_group_id, current_user.id):
        raise HTTPException(403, "Доступ запрещён")

    if not await mls_service.is_user_in_group(db, data.mls_group_id, data.target_user_id):
        raise HTTPException(400, "target_user_id не является участником этой MLS-группы")

    result = await db.execute(
        select(MLSGroup.id).where(MLSGroup.mls_group_id == data.mls_group_id)
    )
    group_pk = result.scalar_one_or_none()
    if group_pk is None:
        raise HTTPException(404, "MLS-группа не найдена")

    # Leaf registry: store the slot OpenMLS assigned to the new member so that
    # Remove works later from any admin device (not only the adder's).
    if data.target_leaf_index is not None:
        target_res = await db.execute(
            select(MLSGroupMember).where(
                MLSGroupMember.mls_group_id == group_pk,
                MLSGroupMember.user_id == data.target_user_id,
            )
        )
        target = target_res.scalar_one_or_none()
        if target is None:
            raise HTTPException(400, "target_user_id не является участником этой MLS-группы")
        clash = await db.execute(
            select(MLSGroupMember.id).where(
                MLSGroupMember.mls_group_id == group_pk,
                MLSGroupMember.leaf_index == int(data.target_leaf_index),
                MLSGroupMember.user_id != data.target_user_id,
            )
        )
        if clash.scalar_one_or_none() is not None:
            raise HTTPException(409, "leaf_index уже занят другим участником")
        target.leaf_index = int(data.target_leaf_index)

    welcome = MLSWelcomeMessage(
        mls_group_id=group_pk,
        target_user_id=data.target_user_id,
        welcome_data=data.welcome_message,
        ratchet_tree_data=data.ratchet_tree,
    )
    db.add(welcome)
    await db.commit()
    await db.refresh(welcome)

    log.info(
        "MLS welcome #%s → user=%s group=%s leaf=%s",
        welcome.id,
        data.target_user_id,
        data.mls_group_id,
        data.target_leaf_index,
    )
    return {"status": "welcome_sent", "welcome_id": welcome.id}


@router.get("/group/{mls_group_id}/welcome")
async def get_welcome_messages(
    mls_group_id: str,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    from app.models.mls import MLSWelcomeMessage, MLSGroup

    if not await mls_service.is_user_in_group(db, mls_group_id, current_user.id):
        raise HTTPException(403, "Доступ запрещён")

    result = await db.execute(
        select(MLSGroup.id).where(MLSGroup.mls_group_id == mls_group_id)
    )
    group_pk = result.scalar_one_or_none()
    if group_pk is None:
        raise HTTPException(404, "MLS-группа не найдена")

    rows = await db.execute(
        select(MLSWelcomeMessage)
        .where(
            MLSWelcomeMessage.mls_group_id == group_pk,
            MLSWelcomeMessage.target_user_id == current_user.id,
        )
        .order_by(MLSWelcomeMessage.created_at.desc(), MLSWelcomeMessage.id.desc())
    )
    messages = rows.scalars().all()
    return [
        {
            "id": m.id,
            "mls_group_id": mls_group_id,
            "welcome_message": m.welcome_data,
            "ratchet_tree": m.ratchet_tree_data,
            "created_at": m.created_at,
        }
        for m in messages
    ]


@router.get("/group/{mls_group_id}/leaves")
async def get_group_leaves(
    mls_group_id: str,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    """Leaf registry of an MLS group (member-only).

    Lets any member rebuild the userId → leaf map after F5 or on a second
    device, so `propose_and_commit_remove` targets the right member. Leaf
    indices are public tree metadata; no key material is exposed.
    """
    from app.models.mls import MLSGroup, MLSGroupMember

    if not await mls_service.is_user_in_group(db, mls_group_id, current_user.id):
        raise HTTPException(403, "Доступ запрещён")

    rows = await db.execute(
        select(MLSGroupMember.user_id, MLSGroupMember.leaf_index)
        .join(MLSGroup, MLSGroup.id == MLSGroupMember.mls_group_id)
        .where(
            MLSGroup.mls_group_id == mls_group_id,
            MLSGroupMember.leaf_index.is_not(None),
        )
        .order_by(MLSGroupMember.leaf_index)
    )
    return {
        "mls_group_id": mls_group_id,
        "leaves": [
            {"user_id": int(uid), "leaf_index": int(leaf)}
            for uid, leaf in rows.all()
        ],
    }


@router.post("/group")
async def create_mls_group(
    data: MLSGroupCreate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    """Deprecated: MLS groups are created with chats via POST /api/chats.

    Direct create allowed anyone to attach arbitrary participant_ids to an
    orphan MLS group (ACL for history envelopes / welcome). Closed in audit.
    """
    raise HTTPException(
        410,
        "POST /api/mls/group закрыт. Создавайте чат через POST /api/chats — "
        "MLS-группа создаётся вместе с ним.",
    )
