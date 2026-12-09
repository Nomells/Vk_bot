import os
import re
from datetime import datetime

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.admin_role import AdminRole
from app.models.user import User

ROLE_LEVELS = {
    0: "Пользователь",
    1: "Младший модератор",
    2: "Модератор",
    3: "Вышка",
    4: "Зам. создателя",
    5: "Создатель",
}

ROLE_NAME_MAP = {
    "мл.модератор": 1, "младший": 1, "junior": 1,
    "модератор": 2, "модер": 2,
    "вышка": 3,
    "зам": 4, "заместитель": 4,
    "создатель": 5, "creator": 5,
}

# Резервный ID создателя, если .env не загрузился.
# Можно указать несколько через запятую в .env: CREATOR_ID=572560846,123456
FALLBACK_CREATOR_IDS = {"572560846"}


def get_creator_ids() -> set[str]:
    raw = (os.getenv("CREATOR_ID") or "").replace(";", ",")
    ids = {x.strip() for x in raw.split(",") if x.strip()}
    return ids or set(FALLBACK_CREATOR_IDS)


def is_creator_platform_id(platform_id) -> bool:
    """Проверка по VK ID (то, что приходит из ВК)."""
    return str(platform_id).strip() in get_creator_ids()


def parse_target_id(text: str) -> int | None:
    """Понимает [id572560846|@name], @id572560846, id572560846, 572560846."""
    if not text:
        return None
    for pattern in (r"\[id(\d+)\|", r"(?:@|id)(\d+)", r"^(\d+)$"):
        m = re.search(pattern, text.strip(), flags=re.IGNORECASE)
        if m:
            return int(m.group(1))
    return None


async def get_or_create_user_by_vk_id(db: AsyncSession, vk_id: int, platform: str = "vk") -> User:
    """VK ID -> запись в таблице users (внутренний id)."""
    result = await db.execute(select(User).where(User.platform_id == str(vk_id)))
    user = result.scalar_one_or_none()
    if not user:
        user = User(platform=platform, platform_id=str(vk_id))
        db.add(user)
        await db.commit()
        await db.refresh(user)
    return user


async def get_user_role(db: AsyncSession, user_id: int) -> tuple[int, str, bool]:
    """user_id — ВНУТРЕННИЙ id из таблицы users."""
    result = await db.execute(select(AdminRole).where(AdminRole.user_id == user_id))
    role = result.scalar_one_or_none()
    if not role or not role.is_active:
        return 0, ROLE_LEVELS[0], False
    return role.role_level, ROLE_LEVELS.get(role.role_level, "Неизвестно"), True


async def set_role(db: AsyncSession, target_user_id: int, new_level: int, assigned_by: int):
    result = await db.execute(select(AdminRole).where(AdminRole.user_id == target_user_id))
    role = result.scalar_one_or_none()
    name = ROLE_LEVELS.get(new_level, "Администратор")

    if role:
        role.role_level = new_level
        role.role_name = name
        role.assigned_by = assigned_by
        role.assigned_at = datetime.utcnow()
        role.is_active = True
    else:
        db.add(AdminRole(
            user_id=target_user_id,
            role_level=new_level,
            role_name=name,
            assigned_by=assigned_by,
            is_active=True,
        ))
    await db.commit()


async def demote_user(db: AsyncSession, target_user_id: int) -> bool:
    result = await db.execute(select(AdminRole).where(AdminRole.user_id == target_user_id))
    role = result.scalar_one_or_none()
    if role and role.is_active:
        role.is_active = False
        role.role_level = 0
        role.role_name = ROLE_LEVELS[0]
        await db.commit()
        return True
    return False


async def ensure_creator_role(db: AsyncSession, user: User):
    """Бутстрап: если VK ID в списке создателей — всегда уровень 5."""
    if is_creator_platform_id(user.platform_id):
        level, _, active = await get_user_role(db, user.id)
        if level != 5 or not active:
            await set_role(db, user.id, 5, user.id)