from sqlalchemy import select, func
from sqlalchemy.ext.asyncio import AsyncSession
from app.models.activity import ActivityLog


async def log_message(
    db: AsyncSession,
    user_id: int,
    chat_id: int,
    message_text: str | None = None,
    message_id: str | None = None,
):
    log = ActivityLog(
        user_id=user_id,
        chat_id=chat_id,
        message_text=message_text,
        message_id=message_id,
    )
    db.add(log)
    await db.commit()
    await db.refresh(log)
    return log


async def get_user_activity_count(
    db: AsyncSession,
    user_id: int,
    chat_id: int | None = None,
    since=None,
) -> int:
    query = select(func.count(ActivityLog.id)).where(ActivityLog.user_id == user_id)
    if chat_id:
        query = query.where(ActivityLog.chat_id == chat_id)
    if since:
        query = query.where(ActivityLog.created_at >= since)
    result = await db.execute(query)
    return result.scalar() or 0


async def get_chat_activity_stats(db: AsyncSession, chat_id: int) -> dict:
    total_messages = (
        await db.execute(
            select(func.count(ActivityLog.id)).where(ActivityLog.chat_id == chat_id)
        )
    ).scalar() or 0

    unique_users = (
        await db.execute(
            select(func.count(func.distinct(ActivityLog.user_id))).where(
                ActivityLog.chat_id == chat_id
            )
        )
    ).scalar() or 0

    return {
        "total_messages": total_messages,
        "unique_users": unique_users,
    }