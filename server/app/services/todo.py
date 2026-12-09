from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from app.models.todo import TodoItem

STATUSES = ["planned", "in_progress", "half_done", "done", "cancelled"]

STATUS_EMOJIS = {
    "planned": "📋",
    "in_progress": "🔧",
    "half_done": "⏳",
    "done": "✅",
    "cancelled": "❌",
}

STATUS_NAMES = {
    "planned": "В планах",
    "in_progress": "В процессе",
    "half_done": "Наполовину",
    "done": "Сделано",
    "cancelled": "Отменено",
}

STATUS_LABELS = {
    "planned": "📋 В планах",
    "in_progress": "🔧 В процессе",
    "half_done": "⏳ Наполовину",
    "done": "✅ Сделано",
    "cancelled": "❌ Отменено",
}

async def add_todo(db: AsyncSession, user_id: int, text: str):
    db.add(TodoItem(user_id=user_id, text=text, status="planned"))
    await db.commit()

async def get_todos(db: AsyncSession, user_id: int) -> list[TodoItem]:
    result = await db.execute(
        select(TodoItem).where(TodoItem.user_id == user_id).order_by(TodoItem.created_at.desc())
    )
    return list(result.scalars().all())

async def get_todo_by_id(db: AsyncSession, todo_id: int) -> TodoItem | None:
    result = await db.execute(select(TodoItem).where(TodoItem.id == todo_id))
    return result.scalar_one_or_none()

async def set_status(db: AsyncSession, todo_id: int, status: str):
    item = await get_todo_by_id(db, todo_id)
    if item and status in STATUSES:
        item.status = status
        await db.commit()

async def cycle_status(db: AsyncSession, todo_id: int):
    item = await get_todo_by_id(db, todo_id)
    if item:
        current_idx = STATUSES.index(item.status)
        next_idx = (current_idx + 1) % len(STATUSES)
        item.status = STATUSES[next_idx]
        await db.commit()
