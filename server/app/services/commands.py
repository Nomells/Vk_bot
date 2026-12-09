from sqlalchemy import select, func
from sqlalchemy.ext.asyncio import AsyncSession
from datetime import datetime
import base64
import os

from app.models.user import User
from app.models.todo import TodoItem
from app.models.admin_role import AdminRole
from app.schemas.action import Action
from app.services.fsm import set_state, get_state, reset_state
from app.services.todo import (
    get_todos, get_todo_by_id, set_status,
    STATUS_EMOJIS, STATUS_NAMES, STATUS_LABELS, STATUSES,
)
from app.services.roles import get_user_role, ROLE_LEVELS
from app.services.stats import generate_excel_report
from app.services.automoderation import handle_automod_callback


async def handle_command(db: AsyncSession, user: User, chat_id: str, text: str) -> list[Action]:
    command = text.split()[0].lower()
    
    if command == "/start":
        welcome_text = (
            "👋 Привет! Я бот-помощник для управления задачами и модерации.\n\n"
            "📋 Доступные команды:\n"
            "/start — Перезапустить бота\n"
            "/help — Показать справку\n"
            "/todo — Список ваших задач\n"
            "/add — Добавить новую задачу\n"
            "/settings — Ваши настройки и статистика\n"
            "/mystats — Ваша личная статистика активности\n"
            "/rank — Ваше звание и очки квоты\n"
            "/top — Топ активных пользователей\n"
            "/admin — Панель управления (только для Создателя)\n\n"
            "📝 Статусы задач:\n"
            "📋 В планах → 🔧 В процессе → ⏳ Наполовину → ✅ Сделано\n"
            "❌ Отменено\n\n"
            "🎖️ Система званий:\n"
            "🌱 Новичок → 💬 Активист → 🔥 Завсегдатай → ⭐ Ветеран → 👑 Легенда чата\n\n"
            "Используйте /todo для просмотра задач и изменения их статусов!"
        )
        return [Action(type="send_message", chat_id=chat_id, text=welcome_text)]
        
    elif command == "/help":
        help_text = (
            "📋 Команды:\n"
            "/start — Перезапустить бота\n"
            "/help — Показать это сообщение\n"
            "/todo — Список задач\n"
            "/add — Добавить новую задачу\n"
            "/settings — Ваши настройки и статистика\n"
            "/mystats — Ваша личная статистика\n"
            "/rank — Ваше звание и очки квоты\n"
            "/top [week|month|all] — Топ активных пользователей\n"
            "/export_stats — Excel-отчёт по администрации (только для Вышки+)\n"
            "/admin — Панель управления Создателя\n\n"
            "🛡️ Модерация:\n"
            "/kick @id [причина] — Исключить из беседы\n"
            "/warn @id [причина] — Выдать предупреждение\n"
            "/setrole @id <роль> — Назначить роль\n"
            "/demote @id — Снять роль"
        )
        return [Action(type="send_message", chat_id=chat_id, text=help_text)]
        
    elif command == "/add":
        await set_state(db, user.id, "waiting_todo_text")
        return [Action(type="send_message", chat_id=chat_id, text="✏️ Введите текст новой задачи:")]
        
    elif command == "/todo":
        return await build_todo_list(db, user.id, chat_id)
        
    elif command == "/settings":
        return await build_settings(db, user, chat_id)
        
    elif command == "/mystats":
        return [Action(
            type="send_message",
            chat_id=chat_id,
            text="📊 Используйте команду /mystats для личной статистики или /export_stats для отчёта администрации."
        )]
        
    elif command == "/admin":
        creator_env_id = os.getenv("CREATOR_ID")
        level, role_name, is_active = await get_user_role(db, user.id)
        
        is_creator_by_role = (level == 5 and is_active)
        is_creator_by_env = (
            creator_env_id and 
            str(user.platform_id).strip() == str(creator_env_id).strip()
        )
        
        if not (is_creator_by_role or is_creator_by_env):
            return [Action(
                type="send_message", 
                chat_id=chat_id, 
                text=(
                    f"⛔ Доступ к панели управления запрещён.\n\n"
                    f"📊 Диагностика:\n"
                    f"• Ваш ID: `{user.platform_id}`\n"
                    f"• Ожидаемый ID в .env: `{creator_env_id or 'НЕ ЗАДАН'}`\n"
                    f"• Ваша роль: `{role_name}` (уровень {level})"
                )
            )]
        
        admin_buttons = [
            [
                {"text": "📊 Экспорт Excel", "callback_data": {"cmd": "admin_export_excel"}},
                {"text": "📢 Рассылка", "callback_data": {"cmd": "admin_broadcast"}}
            ],
            [
                {"text": "👥 Список админов", "callback_data": {"cmd": "admin_list_roles"}},
                {"text": "⚙️ Настройки бота", "callback_data": {"cmd": "admin_settings"}}
            ],
            [
                {"text": "❌ Закрыть панель", "callback_data": {"cmd": "close_admin_panel"}}
            ]
        ]
        
        welcome_admin = (
            f"👑 Панель управления Создателя\n\n"
            f"Добро пожаловать, {user.platform_id}!\n"
            f"Здесь вы имеете полный контроль над ботом.\n"
            f"Выберите действие из меню ниже:"
        )
        
        return [Action(
            type="send_buttons",
            chat_id=chat_id,
            text=welcome_admin,
            buttons=admin_buttons
        )]
        
    else:
        return [Action(type="send_message", chat_id=chat_id, text="❓ Неизвестная команда. Напишите /help")]


async def build_todo_list(db: AsyncSession, user_id: int, chat_id: str, message_id: str | None = None) -> list[Action]:
    items = await get_todos(db, user_id)
    if not items:
        return [Action(type="send_message", chat_id=chat_id, text="Список задач пуст. Используйте /add")]
    
    lines = ["📝 Ваши задачи:\n"]
    buttons = []
    for item in items:
        emoji = STATUS_EMOJIS.get(item.status, "❓")
        name = STATUS_NAMES.get(item.status, item.status)
        lines.append(f"{emoji} {item.text} — {name}")
        buttons.append([{
            "text": f"{emoji} {item.text[:30]}",
            "callback_data": {"cmd": f"task_{item.id}"}
        }])
    
    text = "\n".join(lines)
    if message_id:
        return [Action(type="edit_message", chat_id=chat_id, message_id=message_id, text=text, buttons=buttons)]
    else:
        return [Action(type="send_buttons", chat_id=chat_id, text=text, buttons=buttons)]


async def build_task_menu(db: AsyncSession, todo_id: int, chat_id: str, message_id: str | None = None) -> list[Action]:
    item = await get_todo_by_id(db, todo_id)
    if not item:
        return [Action(type="send_message", chat_id=chat_id, text="Задача не найдена.")]
    
    current_emoji = STATUS_EMOJIS.get(item.status, "❓")
    current_name = STATUS_NAMES.get(item.status, item.status)
    
    lines = [
        f"📌 Задача: {item.text}\n",
        f"Текущий статус: {current_emoji} {current_name}\n",
        "Выберите новый статус:",
    ]
    
    buttons = []
    for status in STATUSES:
        emoji = STATUS_EMOJIS[status]
        name = STATUS_NAMES[status]
        marker = "▶ " if status == item.status else ""
        buttons.append([{
            "text": f"{marker}{emoji} {name}",
            "callback_data": {"cmd": f"set_{item.id}_{status}"}
        }])
    
    buttons.append([{"text": "⬅ Назад к списку", "callback_data": {"cmd": "back_to_list"}}])
    
    text = "\n".join(lines)
    if message_id:
        return [Action(type="edit_message", chat_id=chat_id, message_id=message_id, text=text, buttons=buttons)]
    else:
        return [Action(type="send_buttons", chat_id=chat_id, text=text, buttons=buttons)]


async def build_settings(db: AsyncSession, user: User, chat_id: str) -> list[Action]:
    total_tasks = (await db.execute(
        select(func.count(TodoItem.id)).where(TodoItem.user_id == user.id)
    )).scalar() or 0
    
    done_tasks = (await db.execute(
        select(func.count(TodoItem.id)).where(TodoItem.user_id == user.id, TodoItem.status == "done")
    )).scalar() or 0
    
    in_progress_tasks = (await db.execute(
        select(func.count(TodoItem.id)).where(TodoItem.user_id == user.id, TodoItem.status.in_(["in_progress", "half_done"]))
    )).scalar() or 0
    
    created_date = user.created_at.strftime("%d.%m.%Y") if user.created_at else "неизвестно"
    
    text = (
        f"⚙️ Ваши настройки и статистика:\n"
        f"📅 Дата регистрации: {created_date}\n"
        f"🆔 Ваш ID: {user.platform_id}\n"
        f"📝 Всего задач: {total_tasks}\n"
        f"✅ Выполнено: {done_tasks}\n"
        f"🔧 В работе: {in_progress_tasks}\n"
        f"⏳ Осталось: {total_tasks - done_tasks - in_progress_tasks}\n"
        f"Используйте /todo для управления задачами."
    )
    return [Action(type="send_message", chat_id=chat_id, text=text)]


async def build_admins_list(db: AsyncSession) -> str:
    """Формирует текст со списком всех активных администраторов."""
    query = (
        select(
            User.platform_id,
            User.username,
            AdminRole.role_level,
            AdminRole.role_name,
            AdminRole.assigned_at
        )
        .join(User, AdminRole.user_id == User.id)
        .where(AdminRole.is_active == True)
        .order_by(AdminRole.role_level.desc(), AdminRole.assigned_at.desc())
    )
    
    result = await db.execute(query)
    rows = result.fetchall()
    
    if not rows:
        return "👥 Список администраторов:\n\nℹ️ Пока нет активных администраторов."
    
    lines = ["👥 Список администраторов:\n"]
    
    by_level = {}
    for platform_id, username, level, role_name, assigned_at in rows:
        if level not in by_level:
            by_level[level] = []
        by_level[level].append((platform_id, username, role_name, assigned_at))
    
    for level in sorted(by_level.keys(), reverse=True):
        level_name = ROLE_LEVELS.get(level, f"Уровень {level}")
        lines.append(f"\n{level_name} (уровень {level}):")
        for platform_id, username, role_name, assigned_at in by_level[level]:
            display_name = username or f"id{platform_id}"
            date_str = assigned_at.strftime("%d.%m.%Y") if assigned_at else "—"
            lines.append(f"  • [id{platform_id}|{display_name}] — назначен {date_str}")
    
    lines.append(f"\n\n📊 Всего активных администраторов: {len(rows)}")
    return "\n".join(lines)


async def handle_callback(db: AsyncSession, user: User, chat_id: str, callback_data, message_id: str | None = None) -> list[Action]:
    cmd = ""
    if isinstance(callback_data, dict):
        if "command" in callback_data and isinstance(callback_data["command"], dict):
            cmd = callback_data["command"].get("cmd", "")
        else:
            cmd = callback_data.get("cmd", "")
    elif isinstance(callback_data, str):
        cmd = callback_data
    
    print(f"[DEBUG callback] raw={callback_data} -> cmd='{cmd}'")
    
    # === КНОПКИ АВТОМОДЕРАЦИИ ===
    automod_result = await handle_automod_callback(
        db=db,
        user=user,
        chat_id=chat_id,
        cmd=cmd,
        message_id=message_id,
    )
    if automod_result is not None:
        return automod_result
    
    if cmd.startswith("task_"):
        try:
            todo_id = int(cmd.split("_")[1])
            return await build_task_menu(db, todo_id, chat_id, message_id=message_id)
        except (ValueError, IndexError):
            pass
            
    elif cmd.startswith("set_"):
        try:
            parts = cmd.split("_")
            todo_id = int(parts[1])
            status = parts[2]
            await set_status(db, todo_id, status)
            return await build_todo_list(db, user.id, chat_id, message_id=message_id)
        except (ValueError, IndexError):
            pass
            
    elif cmd == "back_to_list":
        return await build_todo_list(db, user.id, chat_id, message_id=message_id)
        
    elif cmd == "admin_export_excel":
        try:
            excel_bytes = await generate_excel_report(db)
            excel_b64 = base64.b64encode(excel_bytes).decode('utf-8')
            filename = f"admin_report_{datetime.now().strftime('%Y%m%d_%H%M%S')}.xlsx"
            
            return [Action(
                type="send_document",
                chat_id=chat_id,
                document_b64=excel_b64,
                filename=filename,
                caption="📊 Отчёт по квотам администрации успешно сформирован!"
            )]
        except Exception as e:
            print(f"[Stats] ❌ Ошибка генерации Excel: {e}")
            return [Action(
                type="send_message",
                chat_id=chat_id,
                text=f"❌ Произошла ошибка при генерации отчёта: {e}"
            )]
    
    elif cmd == "admin_list_roles":
        try:
            text = await build_admins_list(db)
            return [Action(type="send_message", chat_id=chat_id, text=text)]
        except Exception as e:
            print(f"[Admin] ❌ Ошибка списка админов: {e}")
            return [Action(
                type="send_message",
                chat_id=chat_id,
                text=f"❌ Не удалось получить список админов: {e}"
            )]
    
    elif cmd == "admin_broadcast":
        await set_state(db, user.id, "waiting_broadcast_text")
        return [Action(
            type="send_message",
            chat_id=chat_id,
            text=(
                "📢 Режим рассылки активирован\n\n"
                "Введите текст сообщения, которое нужно разослать всем пользователям.\n\n"
                "⚠️ Это сообщение получат все, кто когда-либо писал боту.\n"
                "Чтобы отменить — напишите `/cancel`"
            )
        )]
    
    elif cmd == "broadcast_confirm":
        from app.services.handlers import _broadcast_texts
        broadcast_text = _broadcast_texts.get(user.id, "")
        
        if not broadcast_text:
            await reset_state(db, user.id)
            return [Action(type="send_message", chat_id=chat_id, text="⚠️ Текст рассылки не найден. Начните заново.")]
        
        await reset_state(db, user.id)
        del _broadcast_texts[user.id]
        
        return [Action(
            type="broadcast",
            chat_id=chat_id,
            text=broadcast_text,
            sender_id=user.id
        )]
    
    elif cmd == "broadcast_cancel":
        await reset_state(db, user.id)
        return [Action(type="send_message", chat_id=chat_id, text="✅ Рассылка отменена.")]
        
    elif cmd == "admin_settings":
        return [Action(
            type="send_message",
            chat_id=chat_id,
            text="⚙️ Настройки бота:\n\n• Автомодерация: Включена\n• Логирование: Активно\n• Сброс статистики: Каждые 5 минут\n\n(Полные настройки в разработке)"
        )]
        
    elif cmd == "close_admin_panel":
        if message_id:
            return [Action(
                type="edit_message",
                chat_id=chat_id,
                message_id=message_id,
                text="✅ Панель управления закрыта.",
                buttons=[]
            )]
        else:
            return [Action(
                type="send_message",
                chat_id=chat_id,
                text="✅ Панель управления закрыта."
            )]
    
    return [Action(type="send_message", chat_id=chat_id, text=f"Неизвестное действие кнопки: '{cmd}'")]