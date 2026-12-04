from __future__ import annotations

from fastapi import Depends
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.models import CreditLedger, User

DEFAULT_LAN_USERNAME = "local_creator"


async def ensure_default_user(db: AsyncSession) -> User:
    stmt = select(User).where(User.username == DEFAULT_LAN_USERNAME)
    result = await db.execute(stmt)
    user = result.scalar_one_or_none()
    if user is None:
        user = User(
            username=DEFAULT_LAN_USERNAME,
            display_name="Local Studio Creator",
            credit_balance=10000,
        )
        db.add(user)
        await db.commit()
        await db.refresh(user)
    return user


async def get_current_user(db: AsyncSession = Depends(get_db)) -> User:
    """
    MVP LAN mode: auto-resolves default workspace user without login friction.
    # TODO(auth): Inspect Authorization Bearer JWT / Cookie session when multi-user auth is enabled.
    """
    return await ensure_default_user(db)


async def record_credit_transaction(
    db: AsyncSession,
    user: User,
    delta: int,
    reason: str,
    idempotency_key: str,
    task_id: str | None = None,
) -> CreditLedger:
    existing = await db.execute(
        select(CreditLedger).where(CreditLedger.idempotency_key == idempotency_key)
    )
    found = existing.scalar_one_or_none()
    if found is not None:
        return found

    user.credit_balance = max(0, user.credit_balance + delta)
    tx = CreditLedger(
        user_id=user.id,
        task_id=task_id,
        delta=delta,
        reason=reason,
        idempotency_key=idempotency_key,
    )
    db.add(tx)
    await db.flush()
    return tx
