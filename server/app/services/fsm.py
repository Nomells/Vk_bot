from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from app.models.state import UserState

async def get_state(db: AsyncSession, user_id: int) -> str | None:
    result = await db.execute(select(UserState).where(UserState.user_id == user_id))
    state_obj = result.scalar_one_or_none()
    return state_obj.state if state_obj else None

async def set_state(db: AsyncSession, user_id: int, state: str, data: dict | None = None):
    result = await db.execute(select(UserState).where(UserState.user_id == user_id))
    state_obj = result.scalar_one_or_none()
    if state_obj:
        state_obj.state = state
        state_obj.data = data or {}
    else:
        db.add(UserState(user_id=user_id, state=state, data=data or {}))
    await db.commit()

async def reset_state(db: AsyncSession, user_id: int):
    await set_state(db, user_id, "idle")
