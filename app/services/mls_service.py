from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone
from typing import List

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.mls import MLSGroup, MLSGroupMember, MLSKeyPackage
from app.schemas.mls import MLSGroupCreate


class MLSService:
    @staticmethod
    async def create_group(db: AsyncSession, data: MLSGroupCreate, creator_id: int):
        mls_group_id = f"mls_{uuid.uuid4().hex[:16]}"

        # Group crypto is client-side OpenMLS-WASM. The legacy Rust bridge was
        # never built into the image and its fields were unused, so no
        # subprocess work belongs on the async request path.
        mls_group = MLSGroup(
            mls_group_id=mls_group_id,
            name=data.name or f"Group {mls_group_id[-6:]}",
            creator_id=creator_id,
        )

        db.add(mls_group)
        await db.flush()

        participants = list(set([creator_id] + data.participant_ids))
        for user_id in participants:
            # Основатель всегда занимает leaf 0 (Group.create_new). Остальные
            # получат leaf при добавлении (Welcome → target_leaf_index).
            db.add(
                MLSGroupMember(
                    mls_group_id=mls_group.id,
                    user_id=user_id,
                    leaf_index=0 if int(user_id) == int(creator_id) else None,
                )
            )

        await db.commit()
        await db.refresh(mls_group)
        return mls_group

    @staticmethod
    async def upload_key_package(db: AsyncSession, user_id: int, key_package_b64: str, ecdh_public_key: str = None):
        kp = MLSKeyPackage(
            user_id=user_id,
            key_package_data=key_package_b64,
            ecdh_public_key=ecdh_public_key,
            expires_at=datetime.now(timezone.utc).replace(tzinfo=None) + timedelta(days=14)
        )
        db.add(kp)
        await db.commit()
        await db.refresh(kp)
        return kp

    # Баг #1 fix: метод get_key_packages реализован
    @staticmethod
    async def get_key_packages(db: AsyncSession, user_ids: List[int]) -> List[dict]:
        """Возвращает по одному свежему неиспользованному KeyPackage на каждого пользователя.

        Security fix: раньше SELECT и последующая пометка used=1 не были защищены
        блокировкой строки — два конкурентных запроса (например, два человека
        одновременно начинают чат с одним и тем же пользователем) могли прочитать
        один и тот же ещё-не-закоммиченный KeyPackage, оба пометить его used и оба
        получить ОДИН И ТОТ ЖЕ one-time KeyPackage. Для MLS это не косметическая
        проблема: KeyPackage предполагается использованным ровно один раз, и его
        повторное использование в двух разных Welcome-сообщениях ослабляет свойства
        протокола (в частности forward secrecy инициального рукопожатия).
        `SELECT ... FOR UPDATE` сериализует конкурентный доступ к строке: под
        Postgres/READ COMMITTED вторая транзакция дождётся коммита первой и заново
        перепроверит WHERE (used == 0) уже над обновлённой строкой, так что вторым
        запросом та же строка возвращена не будет.
        """
        now = datetime.now(timezone.utc).replace(tzinfo=None)
        result = []
        for uid in user_ids:
            row = await db.execute(
                select(MLSKeyPackage)
                .where(
                    MLSKeyPackage.user_id == uid,
                    MLSKeyPackage.used == 0,
                    MLSKeyPackage.expires_at > now,
                )
                .order_by(MLSKeyPackage.created_at.desc())
                .limit(1)
                .with_for_update()
            )
            kp = row.scalar_one_or_none()
            if kp:
                # Peek only — do NOT mark used here.
                # Marking on GET allowed any auth user to burn others' one-time KPs
                # (DoS: victim cannot be invited until they publish a new package).
                # Consumer calls consume_key_package(id) after successful MLS Welcome.
                result.append({
                    "user_id": uid,
                    "key_package": kp.key_package_data,
                    "key_package_id": kp.id,
                    "ecdh_public_key": kp.ecdh_public_key,
                })
        return result

    @staticmethod
    async def consume_key_package(
        db: AsyncSession, key_package_id: int, *, owner_user_id: int
    ) -> bool:
        """Mark a one-time KP used after a successful MLS Welcome.

        ``owner_user_id`` is the user the package belongs to (the invitee),
        not the caller. It is keyword-only so the call site cannot silently
        pass the wrong value positionally.
        """
        row = await db.execute(
            select(MLSKeyPackage)
            .where(
                MLSKeyPackage.id == int(key_package_id),
                MLSKeyPackage.user_id == int(owner_user_id),
                MLSKeyPackage.used == 0,
            )
            .with_for_update()
        )
        kp = row.scalar_one_or_none()
        if not kp:
            return False
        kp.used = 1
        await db.commit()
        return True

    @staticmethod
    async def is_user_in_group(db: AsyncSession, mls_group_id: str, user_id: int) -> bool:
        result = await db.execute(
            select(MLSGroupMember)
            .join(MLSGroup, MLSGroup.id == MLSGroupMember.mls_group_id)
            .where(MLSGroup.mls_group_id == mls_group_id, MLSGroupMember.user_id == user_id)
        )
        return result.scalar_one_or_none() is not None

    @staticmethod
    async def get_group_members(db: AsyncSession, mls_group_id: str) -> List[int]:
        result = await db.execute(
            select(MLSGroupMember.user_id)
            .join(MLSGroup, MLSGroup.id == MLSGroupMember.mls_group_id)
            .where(MLSGroup.mls_group_id == mls_group_id)
        )
        return [row[0] for row in result.all()]


mls_service = MLSService()