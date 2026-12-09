from datetime import datetime

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.message import Message
from app.models.processed_update import ProcessedUpdate
from app.models.user import User
from app.schemas.action import Action
from app.schemas.event import EventIn
from app.services.commands import handle_command, handle_callback
from app.services.fsm import get_state, reset_state, set_state
from app.services.todo import add_todo
from app.services.roles import (
    get_user_role, set_role, demote_user, parse_target_id,
    get_or_create_user_by_vk_id, ensure_creator_role, is_creator_platform_id,
    ROLE_LEVELS, ROLE_NAME_MAP,
)
from app.services.moderation import apply_moderation, get_moderation_actions
from app.services.stats import (
    update_stats_buffer, get_user_stats, generate_excel_report, calculate_quota_score,
)
from app.services.automoderation import (
    check_flood,
    is_group_chat,
    build_warn_limit_actions,
)
from app.services.leaderboard import get_top_users, get_user_rank


# Временное хранение текста рассылки
_broadcast_texts = {}


async def get_or_create_user(db: AsyncSession, platform: str, platform_id: str) -> User:
    result = await db.execute(select(User).where(User.platform_id == platform_id))
    user = result.scalar_one_or_none()
    if not user:
        user = User(platform=platform, platform_id=platform_id)
        db.add(user)
        await db.commit()
        await db.refresh(user)
    return user


async def process_event(db: AsyncSession, event: EventIn) -> list[Action]:
    try:
        if event.update_id:
            existing = await db.execute(
                select(ProcessedUpdate).where(ProcessedUpdate.update_id == event.update_id)
            )
            if existing.scalar_one_or_none():
                return []

        user = await get_or_create_user(db, event.platform, event.user_id)

        # Создатель получает уровень 5 автоматически
        await ensure_creator_role(db, user)

        if event.event_type == "message" and event.text:
            db.add(Message(user_id=user.id, text=event.text, direction="in"))
            await db.commit()
            await update_stats_buffer(user.id, event.text)

        actions = await _dispatch(db, user, event)

        if event.update_id:
            db.add(ProcessedUpdate(update_id=event.update_id))
            await db.commit()

        return actions

    except Exception as e:
        await db.rollback()
        print(f"❌ Ошибка в process_event: {e}")
        import traceback
        traceback.print_exc()
        return []


async def _dispatch(db: AsyncSession, user: User, event: EventIn) -> list[Action]:
    chat_id = event.chat_id

    if event.event_type == "callback":
        return await handle_callback(
            db,
            user,
            chat_id,
            event.callback_data,
            message_id=event.message_id,
        )

    text = (event.text or "").strip()

    # Команды
    if text.startswith("/"):
        # Отмена FSM
        if text.lower() == "/cancel":
            await reset_state(db, user.id)
            _broadcast_texts.pop(user.id, None)
            return [
                Action(
                    type="send_message",
                    chat_id=chat_id,
                    text="✅ Действие отменено.",
                )
            ]

        await reset_state(db, user.id)

        for handler in (
            _handle_moderation_command,
            _handle_admin_command,
            _handle_stats_command,
            _handle_leaderboard_command,
        ):
            result = await handler(db, user, chat_id, text)
            if result is not None:
                return result

        return await handle_command(db, user, chat_id, text)

    # Антифлуд проверяем только на обычных сообщениях
    automod_actions = await check_flood(db, user, chat_id, text)
    if automod_actions:
        return automod_actions

    # FSM: ввод задачи
    state = await get_state(db, user.id)

    if state == "waiting_todo_text":
        if not text:
            return [
                Action(
                    type="send_message",
                    chat_id=chat_id,
                    text="Пустая задача. Введите текст:",
                )
            ]
        await add_todo(db, user.id, text)
        await reset_state(db, user.id)
        return [
            Action(
                type="send_message",
                chat_id=chat_id,
                text=f"✅ Задача добавлена: {text}",
            )
        ]

    # FSM: ввод текста рассылки
    if state == "waiting_broadcast_text":
        if len(text) < 3:
            return [
                Action(
                    type="send_message",
                    chat_id=chat_id,
                    text="⚠️ Текст слишком короткий. Введите более содержательное сообщение.",
                )
            ]

        _broadcast_texts[user.id] = text
        await set_state(db, user.id, "waiting_broadcast_confirm")

        confirm_buttons = [
            [
                {
                    "text": "✅ Да, разослать всем",
                    "callback_data": {"cmd": "broadcast_confirm"},
                },
                {
                    "text": "❌ Отменить",
                    "callback_data": {"cmd": "broadcast_cancel"},
                },
            ]
        ]

        return [
            Action(
                type="send_buttons",
                chat_id=chat_id,
                text=(
                    "📢 Подтверждение рассылки\n\n"
                    "Вы собираетесь отправить это сообщение всем пользователям:\n\n"
                    f"«{text}»\n\n"
                    "Подтвердите действие:"
                ),
                buttons=confirm_buttons,
            )
        ]

    # В больших беседах не спамим подсказкой на каждое сообщение
    if is_group_chat(chat_id):
        return []

    return [
        Action(
            type="send_message",
            chat_id=chat_id,
            text="Используйте /help для списка команд.",
        )
    ]


def _msg(chat_id: str, text: str) -> list[Action]:
    return [Action(type="send_message", chat_id=chat_id, text=text)]


async def _handle_admin_command(
    db: AsyncSession,
    user: User,
    chat_id: str,
    text: str,
) -> list[Action] | None:
    low = text.lower()
    is_setrole = low.startswith("/setrole")
    is_demote = low.startswith("/demote")
    is_roles = low.startswith("/roles")

    if not (is_setrole or is_demote or is_roles):
        return None

    caller_level, caller_name, _ = await get_user_role(db, user.id)

    if is_roles:
        return _msg(
            chat_id,
            f"👤 Ваша роль: {caller_name} (уровень {caller_level})\n"
            f"Ваш VK ID: {user.platform_id}",
        )

    if caller_level < 3:
        return _msg(
            chat_id,
            f"⛔ Управление ролями доступно с уровня «Вышка».\nВаша роль: {caller_name}",
        )

    if is_setrole:
        parts = text.split(maxsplit=2)
        if len(parts) < 3:
            return _msg(
                chat_id,
                "⚠️ Использование: /setrole @id123 <роль>\nРоли: "
                + ", ".join(sorted(set(ROLE_NAME_MAP))),
            )

        vk_id = parse_target_id(parts[1])
        role_input = parts[2].strip().lower()

        if not vk_id:
            return _msg(
                chat_id,
                "⚠️ Не удалось распознать ID. Пример: /setrole [id572560846|@user] модератор",
            )

        new_level = ROLE_NAME_MAP.get(role_input)
        if new_level is None:
            try:
                new_level = int(role_input)
                if new_level not in ROLE_LEVELS:
                    raise ValueError
            except ValueError:
                return _msg(
                    chat_id,
                    "⚠️ Неверная роль. Доступно: "
                    + ", ".join(sorted(set(ROLE_NAME_MAP))),
                )

        target = await get_or_create_user_by_vk_id(db, vk_id)

        if is_creator_platform_id(target.platform_id) and target.id != user.id:
            return _msg(chat_id, "⛔ Роль Создателя нельзя изменить.")

        target_level, target_name, _ = await get_user_role(db, target.id)

        if caller_level < 5:
            if new_level >= caller_level:
                return _msg(
                    chat_id,
                    f"⛔ Нельзя выдать роль «{ROLE_LEVELS[new_level]}» — она не ниже вашей.",
                )
            if target_level >= caller_level and target.id != user.id:
                return _msg(
                    chat_id,
                    f"⛔ Нельзя менять роль пользователя «{target_name}».",
                )

        await set_role(db, target.id, new_level, user.id)
        return _msg(
            chat_id,
            f"✅ id{vk_id} → роль «{ROLE_LEVELS[new_level]}»\nВыдал: {caller_name}",
        )

    # /demote
    parts = text.split(maxsplit=1)
    if len(parts) < 2:
        return _msg(chat_id, "⚠️ Использование: /demote @id123")

    vk_id = parse_target_id(parts[1])
    if not vk_id:
        return _msg(chat_id, "⚠️ Не удалось распознать ID пользователя.")

    target = await get_or_create_user_by_vk_id(db, vk_id)

    if is_creator_platform_id(target.platform_id):
        return _msg(chat_id, "⛔ Снять роль с Создателя невозможно.")

    target_level, target_name, active = await get_user_role(db, target.id)

    if not active or target_level == 0:
        return _msg(chat_id, "ℹ️ У пользователя нет активной роли.")

    if caller_level < 5 and target_level >= caller_level:
        return _msg(
            chat_id,
            f"⛔ Нельзя снять роль «{target_name}» — она не ниже вашей.",
        )

    await demote_user(db, target.id)
    return _msg(chat_id, f"✅ Роль «{target_name}» снята с id{vk_id}.")


async def _handle_moderation_command(
    db: AsyncSession,
    user: User,
    chat_id: str,
    text: str,
) -> list[Action] | None:
    commands = {
        "/kick": "kick",
        "/warn": "warn",
        "/mute": "mute",
        "/ban": "ban",
        "/unban": "unban",
    }

    low = text.lower()
    cmd = low.split()[0]
    action_type = commands.get(cmd)

    if not action_type:
        return None

    parts = text.split(maxsplit=2)

    if len(parts) < 2:
        return _msg(chat_id, f"⚠️ Использование: {cmd} @id123 [причина]")

    vk_id = parse_target_id(parts[1])
    if not vk_id:
        return _msg(chat_id, "⚠️ Не удалось распознать ID пользователя.")

    reason = parts[2] if len(parts) > 2 else None

    ok, message = await apply_moderation(
        db=db,
        moderator_id=user.id,
        target_vk_id=vk_id,
        action=action_type,
        reason=reason,
    )

    if not ok:
        return _msg(chat_id, message)

    actions = get_moderation_actions(
        target_vk_id=vk_id,
        action=action_type,
        chat_id=chat_id,
        reason=reason,
    )
    actions.append(Action(type="send_message", chat_id=chat_id, text=message))

    # Если это warn — проверяем лимит предупреждений
    if action_type == "warn":
        actions.extend(
            await build_warn_limit_actions(
                db=db,
                moderator_id=user.id,
                target_vk_id=vk_id,
                chat_id=chat_id,
            )
        )

    return actions


async def _handle_stats_command(
    db: AsyncSession,
    user: User,
    chat_id: str,
    text: str,
) -> list[Action] | None:
    low = text.lower()

    if low.startswith("/export_stats"):
        level, name, _ = await get_user_role(db, user.id)

        if level < 3:
            return _msg(
                chat_id,
                f"⛔ Экспорт доступен с уровня «Вышка». Ваша роль: {name}",
            )

        try:
            excel_bytes = await generate_excel_report(db)
            import base64

            return [
                Action(
                    type="send_document",
                    chat_id=chat_id,
                    document_b64=base64.b64encode(excel_bytes).decode(),
                    filename=f"admin_report_{datetime.now():%Y%m%d_%H%M%S}.xlsx",
                    caption="📊 Отчёт по квотам администрации",
                )
            ]
        except Exception as e:
            print(f"[Stats] ❌ Ошибка Excel: {e}")
            return _msg(chat_id, "❌ Не удалось сформировать отчёт (см. лог сервера).")

    if low.startswith("/mystats"):
        s = await get_user_stats(db, user.id)
        score = calculate_quota_score(
            s["words_count"],
            s["messages_count"],
            s["active_days"],
            s["admin_actions"],
        )

        return _msg(
            chat_id,
            "📊 Ваша статистика:\n"
            f"📝 Слов: {s['words_count']}\n"
            f"💬 Сообщений: {s['messages_count']}\n"
            f"📅 Дней активности: {s['active_days']}\n"
            f"🛡️ Действий модерации: {s['admin_actions']}\n"
            f"🏆 Очки квоты: {score}",
        )

    return None


async def _handle_leaderboard_command(
    db: AsyncSession,
    user: User,
    chat_id: str,
    text: str,
) -> list[Action] | None:
    """Обработка команд /top и /rank"""
    low = text.lower()

    # /top [week|month|all]
    if low.startswith("/top"):
        parts = text.split(maxsplit=1)
        period = parts[1].strip().lower() if len(parts) > 1 else "week"

        if period not in ("week", "month", "all"):
            period = "week"

        period_names = {
            "week": "неделю",
            "month": "месяц",
            "all": "всё время",
        }

        top_users = await get_top_users(db, period=period, limit=10)

        if not top_users:
            return _msg(
                chat_id,
                f"🏆 Топ активных пользователей за {period_names[period]}:\n\n"
                "ℹ️ Пока нет данных.",
            )

        lines = [f"🏆 Топ-10 активных за {period_names[period]}:\n"]

        for i, u in enumerate(top_users, 1):
            if i == 1:
                medal = "🥇"
            elif i == 2:
                medal = "🥈"
            elif i == 3:
                medal = "🥉"
            else:
                medal = f"{i}."

            lines.append(
                f"{medal} [id{u['platform_id']}|{u['username']}] — {u['rank']}\n"
                f"   💬 {u['messages']} сообщ. | 📝 {u['words']} слов | 🏅 {u['score']} очков"
            )

        return _msg(chat_id, "\n".join(lines))

    # /rank — показать своё звание
    if low.startswith("/rank"):
        rank_data = await get_user_rank(db, user.id)

        text_response = (
            f"🎖️ Ваше звание: {rank_data['rank']}\n\n"
            f"🏅 Очки квоты: {rank_data['score']}\n"
            f"💬 Сообщений: {rank_data['messages']}\n"
            f"📝 Слов: {rank_data['words']}\n"
            f"📅 Дней активности: {rank_data['active_days']}"
        )

        if rank_data['next_rank']:
            text_response += (
                f"\n\n💡 До следующего звания «{rank_data['next_rank']}» "
                f"осталось {rank_data['points_to_next']} очков!"
            )
        else:
            text_response += "\n\n🏆 Вы достигли максимального звания!"

        return _msg(chat_id, text_response)

    return None