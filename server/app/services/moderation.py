from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.moderation_log import ModerationLog
from app.models.user_stat import UserStat
from app.schemas.action import Action
from app.services.roles import (
    get_user_role, get_or_create_user_by_vk_id, is_creator_platform_id,
)

MODERATION_PERMISSIONS = {"warn": 1, "kick": 2, "mute": 2, "ban": 3, "unban": 3}

ACTION_NAMES = {
    "warn": "Предупреждение",
    "kick": "Исключение из беседы",
    "mute": "Временное исключение (мут)",
    "ban": "Бан",
    "unban": "Разбан",
}


async def apply_moderation(
    db: AsyncSession,
    moderator_id: int,       # внутренний id модератора
    target_vk_id: int,       # VK ID нарушителя
    action: str,
    reason: str | None = None,
    duration_minutes: int | None = None,
) -> tuple[bool, str]:
    level, role_name, active = await get_user_role(db, moderator_id)
    required = MODERATION_PERMISSIONS.get(action, 99)

    if not active or level < required:
        return False, (f"⛔ Недостаточно прав для «{ACTION_NAMES.get(action, action)}».\n"
                       f"Ваша роль: {role_name} (нужен уровень {required})")

    target = await get_or_create_user_by_vk_id(db, target_vk_id)

    if target.id == moderator_id:
        return False, "⛔ Нельзя применить меру к самому себе."
    if is_creator_platform_id(target.platform_id):
        return False, "⛔ Нельзя применить меру к Создателю."

    target_level, target_name, _ = await get_user_role(db, target.id)
    if target_level > 0 and target_level >= level:
        return False, f"⛔ Нельзя применить меру к «{target_name}» — его уровень не ниже вашего."

    db.add(ModerationLog(
        moderator_id=moderator_id,
        target_id=target_vk_id,
        action_type=action,
        reason=reason,
        duration_minutes=duration_minutes,
    ))

    stat = (await db.execute(select(UserStat).where(UserStat.user_id == moderator_id))).scalar_one_or_none()
    if stat:
        stat.admin_actions = (stat.admin_actions or 0) + 1
    else:
        db.add(UserStat(user_id=moderator_id, admin_actions=1))

    await db.commit()

    reason_text = f"\nПричина: {reason}" if reason else ""
    return True, (f"✅ {ACTION_NAMES.get(action, action)} → id{target_vk_id}{reason_text}\n"
                  f"Модератор: {role_name}")


def get_moderation_actions(target_vk_id: int, action: str, chat_id: str, reason: str | None = None) -> list[Action]:
    if action in ("kick", "ban", "mute"):
        return [Action(type="moderate", chat_id=chat_id, target_id=target_vk_id, action="kick")]
    if action == "warn":
        text = f"⚠️ Предупреждение пользователю id{target_vk_id}"
        if reason:
            text += f"\nПричина: {reason}"
        return [Action(type="send_message", chat_id=chat_id, text=text)]
    if action == "unban":
        return [Action(type="send_message", chat_id=chat_id,
                       text=f"ℹ️ id{target_vk_id} разбанен. Вернуться можно по приглашению.")]
    return []