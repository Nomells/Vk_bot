from datetime import datetime, timedelta
from sqlalchemy import select, func
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.user import User
from app.models.user_stat import UserStat
from app.services.stats import calculate_quota_score


# Система званий
RANKS = [
    (0, "🌱 Новичок"),
    (100, "💬 Активист"),
    (500, "🔥 Завсегдатай"),
    (1500, "⭐ Ветеран"),
    (5000, "👑 Легенда чата"),
]


def get_rank_name(score: int) -> str:
    """Возвращает название звания по очкам квоты."""
    current_rank = RANKS[0][1]
    for threshold, rank_name in RANKS:
        if score >= threshold:
            current_rank = rank_name
    return current_rank


async def get_top_users(
    db: AsyncSession,
    period: str = "week",
    limit: int = 10,
) -> list[dict]:
    """
    Возвращает топ пользователей за период.
    period: 'week', 'month', 'all'
    """
    now = datetime.now()
    
    if period == "week":
        date_from = now - timedelta(days=7)
    elif period == "month":
        date_from = now - timedelta(days=30)
    else:
        date_from = None
    
    # Базовый запрос
    query = (
        select(
            User.platform_id,
            User.username,
            UserStat.words_count,
            UserStat.messages_count,
            UserStat.active_days,
            UserStat.admin_actions,
        )
        .join(UserStat, User.id == UserStat.user_id)
    )
    
    # Если указан период, фильтруем по дате последней активности
    if date_from:
        query = query.where(UserStat.last_active_date >= date_from.date())
    
    query = query.order_by(
        UserStat.messages_count.desc(),
        UserStat.words_count.desc()
    ).limit(limit)
    
    result = await db.execute(query)
    rows = result.fetchall()
    
    top_users = []
    for platform_id, username, words, messages, active_days, admin_actions in rows:
        score = calculate_quota_score(
            words or 0,
            messages or 0,
            active_days or 0,
            admin_actions or 0
        )
        rank = get_rank_name(score)
        
        top_users.append({
            "platform_id": platform_id,
            "username": username or f"id{platform_id}",
            "words": words or 0,
            "messages": messages or 0,
            "active_days": active_days or 0,
            "admin_actions": admin_actions or 0,
            "score": score,
            "rank": rank,
        })
    
    return top_users


async def get_user_rank(db: AsyncSession, user_id: int) -> dict:
    """Возвращает звание и статистику пользователя."""
    result = await db.execute(
        select(UserStat).where(UserStat.user_id == user_id)
    )
    stat = result.scalar_one_or_none()
    
    if not stat:
        return {
            "rank": "🌱 Новичок",
            "score": 0,
            "words": 0,
            "messages": 0,
            "active_days": 0,
        }
    
    score = calculate_quota_score(
        stat.words_count or 0,
        stat.messages_count or 0,
        stat.active_days or 0,
        stat.admin_actions or 0
    )
    
    return {
        "rank": get_rank_name(score),
        "score": score,
        "words": stat.words_count or 0,
        "messages": stat.messages_count or 0,
        "active_days": stat.active_days or 0,
    }