# server/app/api/users.py
from fastapi import APIRouter, Depends
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from app.core.database import get_db
from app.models.user import User

router = APIRouter()

@router.get("/api/v1/users/all")
async def get_all_users(db: AsyncSession = Depends(get_db)):
    """Возвращает список всех platform_id пользователей для рассылки."""
    result = await db.execute(select(User.platform_id))
    rows = result.fetchall()
    return {"user_ids": [str(row[0]) for row in rows]}