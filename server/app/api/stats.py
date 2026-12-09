from fastapi import APIRouter, Depends
from sqlalchemy import select, func
from sqlalchemy.ext.asyncio import AsyncSession
from app.core.database import get_db
from app.models.user import User
from app.models.message import Message

router = APIRouter(prefix="/api/v1", tags=["stats"])

@router.get("/stats")
async def get_stats(db: AsyncSession = Depends(get_db)):
    users_count = (await db.execute(select(func.count(User.id)))).scalar() or 0
    messages_count = (await db.execute(select(func.count(Message.id)))).scalar() or 0
    return {"total_users": users_count, "total_messages": messages_count}

@router.get("/users/{user_id}")
async def get_user(user_id: str, db: AsyncSession = Depends(get_db)):
    result = await db.execute(select(User).where(User.platform_id == user_id))
    user = result.scalar_one_or_none()
    if not user:
        return {"error": "User not found"}
    return {
        "id": user.id,
        "platform": user.platform,
        "platform_id": user.platform_id,
        "created_at": str(user.created_at),
    }
