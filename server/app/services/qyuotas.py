from datetime import datetime, timedelta
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from app.models.admin import AdminAction, AdminQuota
from app.models.chat import Chat
from app.models.user import User


async def set_quota(db: AsyncSession, admin_user: User, chat: Chat, required: int, days: int = 7) -> AdminQuota:
    now = datetime.utcnow()
    quota = AdminQuota(
        admin_id=admin_user.id,
        chat_id=chat.id,
        role="admin",
        period_start=now,
        period_end=now + timedelta(days=days),
        required_actions=required,
        completed_actions=0,
    )
    db.add(quota)
    await db.commit()
    await db.refresh(quota)
    return quota


async def _active_quota(db: AsyncSession, admin_id: int, chat_id: int) -> AdminQuota | None:
    result = await db.execute(
        select(AdminQuota).where(
            AdminQuota.admin_id == admin_id,
            AdminQuota.chat_id == chat_id,
            AdminQuota.period_end >= datetime.utcnow(),
        ).order_by(AdminQuota.created_at.desc())
    )
    return result.scalars().first()


async def record_admin_action(db: AsyncSession, admin_user: User, chat: Chat, action_type: str, details: str | None = None):
    db.add(AdminAction(admin_id=admin_user.id, chat_id=chat.id, action_type=action_type, details=details))
    quota = await _active_quota(db, admin_user.id, chat.id)
    if quota:
        quota.completed_actions = (quota.completed_actions or 0) + 1
    await db.commit()
    return quota


async def add_manual_actions(db: AsyncSession, admin_user: User, chat: Chat, count: int):
    db.add(AdminAction(admin_id=admin_user.id, chat_id=chat.id, action_type="manual", details=f"Зачтено вручную: +{count}"))
    quota = await _active_quota(db, admin_user.id, chat.id)
    if quota:
        quota.completed_actions = (quota.completed_actions or 0) + count
    await db.commit()
    return quota


async def quota_status_rows(db: AsyncSession, chat_id: int):
    result = await db.execute(
        select(AdminQuota).where(
            AdminQuota.chat_id == chat_id,
            AdminQuota.period_end >= datetime.utcnow(),
        ).order_by(AdminQuota.created_at.desc())
    )
    seen = {}
    for q in result.scalars().all():
        seen.setdefault(q.admin_id, q)
    rows = []
    for q in seen.values():
        u = (await db.execute(select(User).where(User.id == q.admin_id))).scalar_one_or_none()
        rows.append((q, u))
    return rows