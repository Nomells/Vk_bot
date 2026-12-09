import os
import time
from collections import defaultdict, deque

from sqlalchemy import select, func
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.user import User
from app.models.moderation_log import ModerationLog
from app.schemas.action import Action
from app.services.moderation import apply_moderation, get_moderation_actions


# key: (chat_id, user_vk_id) -> timestamps
_flood_messages = defaultdict(deque)

# key: (chat_id, user_vk_id) -> last_alert_time
_flood_alert_cooldown = {}


def _env_int(name: str, default: int) -> int:
    try:
        return int(os.getenv(name, str(default)))
    except Exception:
        return default


def _env_bool(name: str, default: bool = False) -> bool:
    raw = os.getenv(name)
    if raw is None:
        return default
    return raw.strip().lower() in {"1", "true", "yes", "on", "да"}


def is_group_chat(chat_id: str | int) -> bool:
    """
    VK peer_id беседы: 2000000000 + chat_id.
    ЛС пользователя — обычный user_id.
    """
    try:
        return int(chat_id) >= 2_000_000_000
    except Exception:
        return False


def automod_enabled() -> bool:
    return _env_bool("AUTOMOD_ENABLED", True)


def get_moderator_chat_id(default_chat_id: str) -> str:
    return os.getenv("MODERATOR_CHAT_ID") or default_chat_id


async def count_warnings(db: AsyncSession, target_vk_id: int) -> int:
    result = await db.execute(
        select(func.count(ModerationLog.id)).where(
            ModerationLog.target_id == int(target_vk_id),
            ModerationLog.action_type == "warn",
        )
    )
    return int(result.scalar() or 0)


async def check_flood(
    db: AsyncSession,
    user: User,
    chat_id: str,
    text: str,
) -> list[Action]:
    """
    Проверяет флуд.
    ВАЖНО: не наказывает автоматически.
    Только отправляет модераторам уведомление с кнопками.
    """
    if not automod_enabled():
        return []

    if not is_group_chat(chat_id):
        return []

    if not text or text.startswith("/"):
        return []

    # создателя не трогаем
    from app.services.roles import is_creator_platform_id, get_user_role

    if is_creator_platform_id(user.platform_id):
        return []

    level, _, active = await get_user_role(db, user.id)
    if active and level >= 3:
        return []

    now = time.time()
    window = _env_int("FLOOD_SECONDS", 3)
    limit = _env_int("FLOOD_MESSAGES", 5)
    cooldown = _env_int("AUTOMOD_ALERT_COOLDOWN", 60)

    key = (str(chat_id), str(user.platform_id))
    q = _flood_messages[key]
    q.append(now)

    while q and now - q[0] > window:
        q.popleft()

    if len(q) < limit:
        return []

    last_alert = _flood_alert_cooldown.get(key, 0)
    if now - last_alert < cooldown:
        return []

    _flood_alert_cooldown[key] = now
    q.clear()

    target_vk_id = int(user.platform_id)
    alert_chat_id = get_moderator_chat_id(chat_id)

    buttons = [
        [
            {
                "text": "⚠️ Warn",
                "callback_data": {"cmd": f"automod_warn_{target_vk_id}"},
            },
            {
                "text": "👢 Kick",
                "callback_data": {"cmd": f"automod_kick_{target_vk_id}"},
            },
        ],
        [
            {
                "text": "✅ Игнорировать",
                "callback_data": {"cmd": f"automod_ignore_{target_vk_id}"},
            }
        ],
    ]

    text_alert = (
        "🚨 Возможное нарушение: флуд\n\n"
        f"Пользователь: [id{target_vk_id}|id{target_vk_id}]\n"
        f"Сообщений за {window} сек.: {limit}+\n"
        f"Чат: {chat_id}\n\n"
        "Выберите действие:"
    )

    return [
        Action(
            type="send_buttons",
            chat_id=alert_chat_id,
            text=text_alert,
            buttons=buttons,
        )
    ]


async def build_warn_limit_actions(
    db: AsyncSession,
    moderator_id: int,
    target_vk_id: int,
    chat_id: str,
) -> list[Action]:
    """
    Если warn достиг лимита — автоматически кикаем.
    Это единственное автоматическое наказание.
    """
    if not _env_bool("WARN_AUTO_KICK", True):
        return []

    warn_limit = _env_int("WARN_LIMIT", 3)
    warns = await count_warnings(db, target_vk_id)

    if warns < warn_limit:
        return [
            Action(
                type="send_message",
                chat_id=chat_id,
                text=f"⚠️ Предупреждений у id{target_vk_id}: {warns}/{warn_limit}",
            )
        ]

    db.add(
        ModerationLog(
            moderator_id=moderator_id,
            target_id=int(target_vk_id),
            action_type="kick",
            reason=f"Автокик: достигнут лимит предупреждений {warn_limit}/{warn_limit}",
            duration_minutes=None,
        )
    )
    await db.commit()

    return [
        Action(
            type="moderate",
            chat_id=chat_id,
            target_id=int(target_vk_id),
            action="kick",
        ),
        Action(
            type="send_message",
            chat_id=chat_id,
            text=(
                f"👢 Пользователь id{target_vk_id} автоматически исключён.\n"
                f"Причина: лимит предупреждений {warn_limit}/{warn_limit}."
            ),
        ),
    ]


async def handle_automod_callback(
    db: AsyncSession,
    user: User,
    chat_id: str,
    cmd: str,
    message_id: str | None = None,
) -> list[Action] | None:
    """
    Обработка кнопок автомодерации.
    Возвращает None, если callback не относится к автомодерации.
    """
    if not cmd.startswith("automod_"):
        return None

    parts = cmd.split("_")
    if len(parts) < 3:
        return [
            Action(
                type="send_message",
                chat_id=chat_id,
                text="⚠️ Некорректная кнопка автомодерации.",
            )
        ]

    action = parts[1]
    try:
        target_vk_id = int(parts[2])
    except ValueError:
        return [
            Action(
                type="send_message",
                chat_id=chat_id,
                text="⚠️ Не удалось определить ID пользователя.",
            )
        ]

    if action == "ignore":
        if message_id:
            return [
                Action(
                    type="edit_message",
                    chat_id=chat_id,
                    message_id=message_id,
                    text=f"✅ Нарушение по id{target_vk_id} проигнорировано модератором id{user.platform_id}.",
                    buttons=[],
                )
            ]
        return [
            Action(
                type="send_message",
                chat_id=chat_id,
                text=f"✅ Нарушение по id{target_vk_id} проигнорировано.",
            )
        ]

    if action == "warn":
        ok, message = await apply_moderation(
            db=db,
            moderator_id=user.id,
            target_vk_id=target_vk_id,
            action="warn",
            reason="Флуд / нарушение активности",
        )

        if not ok:
            return [Action(type="send_message", chat_id=chat_id, text=message)]

        actions = get_moderation_actions(
            target_vk_id=target_vk_id,
            action="warn",
            chat_id=chat_id,
            reason="Флуд / нарушение активности",
        )
        actions.append(Action(type="send_message", chat_id=chat_id, text=message))
        actions.extend(
            await build_warn_limit_actions(
                db=db,
                moderator_id=user.id,
                target_vk_id=target_vk_id,
                chat_id=chat_id,
            )
        )
        return actions

    if action == "kick":
        ok, message = await apply_moderation(
            db=db,
            moderator_id=user.id,
            target_vk_id=target_vk_id,
            action="kick",
            reason="Флуд / решение модератора",
        )

        if not ok:
            return [Action(type="send_message", chat_id=chat_id, text=message)]

        actions = get_moderation_actions(
            target_vk_id=target_vk_id,
            action="kick",
            chat_id=chat_id,
            reason="Флуд / решение модератора",
        )
        actions.append(Action(type="send_message", chat_id=chat_id, text=message))
        return actions

    return [
        Action(
            type="send_message",
            chat_id=chat_id,
            text=f"⚠️ Неизвестное действие автомодерации: {action}",
        )
    ]