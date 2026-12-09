import os

files = {}

# ===== SERVER =====
files["server/app/__init__.py"] = ""
files["server/app/core/__init__.py"] = ""
files["server/app/models/__init__.py"] = ""
files["server/app/schemas/__init__.py"] = ""
files["server/app/api/__init__.py"] = ""
files["server/app/services/__init__.py"] = ""

files["server/app/main.py"] = '''from contextlib import asynccontextmanager
from fastapi import FastAPI
from app.api import events
from app.api.stats import router as stats_router
from app.core.database import engine, Base
from app.models.base import Base
from app.models.user import User
from app.models.state import UserState
from app.models.message import Message
from app.models.processed_update import ProcessedUpdate
from app.models.todo import TodoItem

@asynccontextmanager
async def lifespan(app: FastAPI):
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    yield
    await engine.dispose()

app = FastAPI(title="Bot Business Logic Server", lifespan=lifespan)
app.include_router(events.router, prefix="/api/v1", tags=["events"])
app.include_router(stats_router)

@app.get("/health")
async def health():
    return {"status": "ok"}
'''

files["server/app/core/database.py"] = '''from sqlalchemy.ext.asyncio import create_async_engine, async_sessionmaker, AsyncSession
from sqlalchemy.orm import DeclarativeBase
import os

DATABASE_URL = os.getenv("DATABASE_URL", "sqlite+aiosqlite:///./app.db")
engine = create_async_engine(DATABASE_URL, echo=False)
async_session = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)

class Base(DeclarativeBase):
    pass

async def get_db():
    async with async_session() as session:
        yield session
'''

files["server/app/models/base.py"] = '''from app.core.database import Base
'''

files["server/app/models/user.py"] = '''from datetime import datetime
from sqlalchemy import Column, Integer, String, DateTime
from app.models.base import Base

class User(Base):
    __tablename__ = "users"
    id = Column(Integer, primary_key=True)
    platform = Column(String, nullable=False)
    platform_id = Column(String, nullable=False, unique=True, index=True)
    username = Column(String, nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow)
'''

files["server/app/models/state.py"] = '''from sqlalchemy import Column, Integer, String, ForeignKey
from sqlalchemy.dialects.sqlite import JSON
from app.models.base import Base

class UserState(Base):
    __tablename__ = "user_states"
    user_id = Column(Integer, ForeignKey("users.id"), primary_key=True)
    state = Column(String, default="idle")
    data = Column(JSON, default=dict)
'''

files["server/app/models/message.py"] = '''from datetime import datetime
from sqlalchemy import Column, Integer, String, Text, DateTime, ForeignKey
from app.models.base import Base

class Message(Base):
    __tablename__ = "messages"
    id = Column(Integer, primary_key=True)
    user_id = Column(Integer, ForeignKey("users.id"))
    text = Column(Text)
    direction = Column(String)
    created_at = Column(DateTime, default=datetime.utcnow)
'''

files["server/app/models/todo.py"] = '''from datetime import datetime
from sqlalchemy import Column, Integer, String, DateTime, ForeignKey
from app.models.base import Base

class TodoItem(Base):
    __tablename__ = "todo_items"
    id = Column(Integer, primary_key=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False)
    text = Column(String, nullable=False)
    status = Column(String, default="planned", nullable=False)
    created_at = Column(DateTime, default=datetime.utcnow)
'''

files["server/app/models/processed_update.py"] = '''from datetime import datetime
from sqlalchemy import Column, String, DateTime
from app.models.base import Base

class ProcessedUpdate(Base):
    __tablename__ = "processed_updates"
    update_id = Column(String, primary_key=True)
    processed_at = Column(DateTime, default=datetime.utcnow)
'''

files["server/app/schemas/event.py"] = '''from typing import Any, Literal, Optional
from pydantic import BaseModel

class EventIn(BaseModel):
    platform: str
    user_id: str
    chat_id: str
    event_type: Literal["message", "callback"]
    text: Optional[str] = None
    callback_data: Optional[Any] = None
    message_id: Optional[str] = None
    update_id: Optional[str] = None
'''

files["server/app/schemas/action.py"] = '''from typing import Any, Literal, Optional
from pydantic import BaseModel

class Action(BaseModel):
    type: Literal["send_message", "send_buttons", "edit_message", "set_state"]
    chat_id: str
    text: Optional[str] = None
    buttons: Optional[list[list[dict[str, Any]]]] = None
    state: Optional[str] = None
    message_id: Optional[str] = None
'''

files["server/app/api/events.py"] = '''from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession
from app.core.database import get_db
from app.schemas.event import EventIn
from app.schemas.action import Action
from app.services.handlers import process_event

router = APIRouter()

@router.post("/events", response_model=list[Action])
async def events_endpoint(event: EventIn, db: AsyncSession = Depends(get_db)):
    return await process_event(db, event)
'''

files["server/app/api/stats.py"] = '''from fastapi import APIRouter, Depends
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
'''

files["server/app/services/fsm.py"] = '''from sqlalchemy import select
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
'''

files["server/app/services/todo.py"] = '''from sqlalchemy import select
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
'''

files["server/app/services/commands.py"] = '''from sqlalchemy import select, func
from sqlalchemy.ext.asyncio import AsyncSession
from app.models.user import User
from app.models.todo import TodoItem
from app.schemas.action import Action
from app.services.fsm import set_state
from app.services.todo import (
    get_todos, get_todo_by_id, set_status,
    STATUS_EMOJIS, STATUS_NAMES, STATUS_LABELS, STATUSES,
)

async def handle_command(db: AsyncSession, user: User, chat_id: str, text: str) -> list[Action]:
    command = text.split()[0].lower()
    if command == "/start":
        return [Action(
            type="send_message",
            chat_id=chat_id,
            text="👋 Привет! Я бот-помощник.\\nНапиши /help для списка команд."
        )]
    elif command == "/help":
        return [Action(
            type="send_message",
            chat_id=chat_id,
            text="📋 Команды:\\n/start — Перезапустить бота\\n/help — Показать это сообщение\\n/todo — Список задач\\n/add — Добавить новую задачу\\n/settings — Ваши настройки и статистика\\n/stats — Общая статистика"
        )]
    elif command == "/add":
        await set_state(db, user.id, "waiting_todo_text")
        return [Action(
            type="send_message",
            chat_id=chat_id,
            text="✏️ Введите текст новой задачи:"
        )]
    elif command == "/todo":
        return await build_todo_list(db, user.id, chat_id)
    elif command == "/settings":
        return await build_settings(db, user, chat_id)
    elif command == "/stats":
        return [Action(
            type="send_message",
            chat_id=chat_id,
            text="📊 Статистика пока недоступна (см. эндпоинт /api/v1/stats)"
        )]
    else:
        return [Action(
            type="send_message",
            chat_id=chat_id,
            text="❓ Неизвестная команда. Напишите /help"
        )]

async def build_todo_list(db: AsyncSession, user_id: int, chat_id: str, message_id: str | None = None) -> list[Action]:
    items = await get_todos(db, user_id)
    if not items:
        return [Action(type="send_message", chat_id=chat_id, text="Список задач пуст. Используйте /add")]
    lines = ["📝 Ваши задачи:\\n"]
    buttons = []
    for item in items:
        emoji = STATUS_EMOJIS.get(item.status, "❓")
        name = STATUS_NAMES.get(item.status, item.status)
        lines.append(f"{emoji} {item.text} — {name}")
        buttons.append([{
            "text": f"{emoji} {item.text[:30]}",
            "callback_data": {"cmd": f"task_{item.id}"}
        }])
    text = "\\n".join(lines)
    if message_id:
        return [Action(
            type="edit_message",
            chat_id=chat_id,
            message_id=message_id,
            text=text,
            buttons=buttons,
        )]
    else:
        return [Action(
            type="send_buttons",
            chat_id=chat_id,
            text=text,
            buttons=buttons,
        )]

async def build_task_menu(db: AsyncSession, todo_id: int, chat_id: str, message_id: str | None = None) -> list[Action]:
    item = await get_todo_by_id(db, todo_id)
    if not item:
        return [Action(type="send_message", chat_id=chat_id, text="Задача не найдена.")]
    current_emoji = STATUS_EMOJIS.get(item.status, "❓")
    current_name = STATUS_NAMES.get(item.status, item.status)
    lines = [
        f"📌 Задача: {item.text}\\n",
        f"Текущий статус: {current_emoji} {current_name}\\n",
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
    buttons.append([{
        "text": "⬅ Назад к списку",
        "callback_data": {"cmd": "back_to_list"}
    }])
    text = "\\n".join(lines)
    if message_id:
        return [Action(
            type="edit_message",
            chat_id=chat_id,
            message_id=message_id,
            text=text,
            buttons=buttons,
        )]
    else:
        return [Action(
            type="send_buttons",
            chat_id=chat_id,
            text=text,
            buttons=buttons,
        )]

async def build_settings(db: AsyncSession, user: User, chat_id: str) -> list[Action]:
    total_tasks = (await db.execute(
        select(func.count(TodoItem.id)).where(TodoItem.user_id == user.id)
    )).scalar() or 0
    done_tasks = (await db.execute(
        select(func.count(TodoItem.id)).where(
            TodoItem.user_id == user.id,
            TodoItem.status == "done"
        )
    )).scalar() or 0
    in_progress_tasks = (await db.execute(
        select(func.count(TodoItem.id)).where(
            TodoItem.user_id == user.id,
            TodoItem.status.in_(["in_progress", "half_done"])
        )
    )).scalar() or 0
    created_date = user.created_at.strftime("%d.%m.%Y") if user.created_at else "неизвестно"
    text = (
        f"⚙️ Ваши настройки и статистика:\\n"
        f"📅 Дата регистрации: {created_date}\\n"
        f"🆔 Ваш ID: {user.platform_id}\\n"
        f"📝 Всего задач: {total_tasks}\\n"
        f"✅ Выполнено: {done_tasks}\\n"
        f"🔧 В работе: {in_progress_tasks}\\n"
        f"⏳ Осталось: {total_tasks - done_tasks - in_progress_tasks}\\n"
        f"Используйте /todo для управления задачами."
    )
    return [Action(type="send_message", chat_id=chat_id, text=text)]

async def handle_callback(db: AsyncSession, user: User, chat_id: str, callback_data, message_id: str | None = None) -> list[Action]:
    if isinstance(callback_data, dict):
        cmd = callback_data.get("cmd", "")
    elif isinstance(callback_data, str):
        cmd = callback_data
    else:
        cmd = ""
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
    return [Action(type="send_message", chat_id=chat_id, text="Неизвестное действие кнопки")]
'''

files["server/app/services/handlers.py"] = '''from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from app.models.message import Message
from app.models.processed_update import ProcessedUpdate
from app.models.user import User
from app.schemas.action import Action
from app.schemas.event import EventIn
from app.services.commands import handle_command, handle_callback
from app.services.fsm import get_state, reset_state
from app.services.todo import add_todo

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
        if event.event_type == "message" and event.text:
            db.add(Message(user_id=user.id, text=event.text, direction="in"))
            await db.commit()
        actions = await _dispatch(db, user, event)
        if event.update_id:
            db.add(ProcessedUpdate(update_id=event.update_id))
            await db.commit()
        return actions
    except Exception as e:
        await db.rollback()
        print(f"Ошибка: {e}")
        import traceback
        traceback.print_exc()
        return []

async def _dispatch(db: AsyncSession, user: User, event: EventIn) -> list[Action]:
    chat_id = event.chat_id
    if event.event_type == "callback":
        return await handle_callback(db, user, chat_id, event.callback_data, message_id=event.message_id)
    text = (event.text or "").strip()
    state = await get_state(db, user.id)
    if text.startswith("/"):
        await reset_state(db, user.id)
        return await handle_command(db, user, chat_id, text)
    if state == "waiting_todo_text":
        if not text:
            return [Action(type="send_message", chat_id=chat_id, text="Пустая задача. Введите текст:")]
        await add_todo(db, user.id, text)
        await reset_state(db, user.id)
        return [Action(type="send_message", chat_id=chat_id, text=f"✅ Задача добавлена: {text}")]
    return [Action(type="send_message", chat_id=chat_id, text="Используйте /help для списка команд.")]
'''

# ===== CLIENT =====
files["client/adapter.py"] = '''from vkbottle.bot import Message

def normalize_message(message: Message) -> dict:
    return {
        "platform": "vk",
        "user_id": str(message.from_id),
        "chat_id": str(message.peer_id),
        "event_type": "message",
        "text": message.text,
        "message_id": str(message.conversation_message_id),
        "update_id": f"vk_msg_{message.from_id}_{message.id}",
    }
'''

files["client/executor.py"] = '''import time
from vkbottle import Callback, Keyboard, Text

def _rid() -> int:
    return int(time.time() * 1000) % (231)

async def execute_actions(bot, actions: list[dict]):
    for act in actions:
        atype = act.get("type")
        chat_id = act.get("chat_id")
        try:
            if atype == "send_message":
                await bot.api.messages.send(
                    peer_id=int(chat_id),
                    message=act.get("text", ""),
                    random_id=_rid(),
                )
            elif atype == "send_buttons":
                kb = _build_keyboard(act.get("buttons", []))
                await bot.api.messages.send(
                    peer_id=int(chat_id),
                    message=act.get("text", ""),
                    keyboard=kb.get_json(),
                    random_id=_rid(),
                )
            elif atype == "edit_message":
                kb = _build_keyboard(act.get("buttons", []))
                await bot.api.messages.edit(
                    peer_id=int(chat_id),
                    conversation_message_id=int(act.get("message_id")),
                    message=act.get("text", ""),
                    keyboard=kb.get_json(),
                )
        except Exception as e:
            print(f"[executor] error on {atype}: {e}")

def _build_keyboard(buttons: list[list[dict]]) -> Keyboard:
    kb = Keyboard(inline=True)
    for row in buttons:
        for btn in row:
            if "callback_data" in btn:
                kb.add(Callback(btn["text"], payload=btn["callback_data"]))
            else:
                kb.add(Text(btn["text"]))
        kb.row()
    return kb
'''

files["client/bot.py"] = '''import os
import asyncio
import aiohttp
from dotenv import load_dotenv
from vkbottle.bot import Bot
from vkbottle import API
from vkbottle.http import AiohttpClient
from adapter import normalize_message
from executor import execute_actions

load_dotenv()
BOT_TOKEN = os.getenv("VK_BOT_TOKEN")
SERVER_URL = os.getenv("SERVER_URL", "http://localhost:8000")

if not BOT_TOKEN or BOT_TOKEN == "вставьте_сюда_ваш_токен_из_ВК":
    raise RuntimeError("Пожалуйста, укажите VK_BOT_TOKEN в файле client/.env")

async def main():
    connector = aiohttp.TCPConnector(ssl=False)
    session = aiohttp.ClientSession(connector=connector)
    http_client = AiohttpClient(session=session)
    api = API(token=BOT_TOKEN, http_client=http_client)
    bot = Bot(api=api)

    async def send_to_server(event: dict) -> list[dict]:
        local_connector = aiohttp.TCPConnector(ssl=False)
        async with aiohttp.ClientSession(connector=local_connector) as local_session:
            async with local_session.post(f"{SERVER_URL}/api/v1/events", json=event) as resp:
                resp.raise_for_status()
                return await resp.json()

    @bot.on.message()
    async def handle_message(message):
        try:
            event = normalize_message(message)
            print(f"[VK] Новое сообщение: {event['text']}")
            actions = await send_to_server(event)
            await execute_actions(bot, actions)
        except Exception as e:
            print(f"[bot] Ошибка при обработке сообщения: {e}")

    @bot.on.raw_event("message_event")
    async def handle_callback(event):
        try:
            obj = event.get("object", event)
            event_id = obj.get("event_id", "")
            normalized = {
                "platform": "vk",
                "user_id": str(obj["user_id"]),
                "chat_id": str(obj["peer_id"]),
                "event_type": "callback",
                "callback_data": obj.get("payload"),
                "message_id": str(obj.get("conversation_message_id", "")),
                "update_id": f"vk_cb_{event_id}",
            }
            print(f"[VK] Нажата кнопка: {normalized['callback_data']} (EventID: {event_id})")
            actions = await send_to_server(normalized)
            if actions:
                print(f"[VK] Сервер вернул действий: {len(actions)}, тип: {actions[0].get('type')}")
                await execute_actions(bot, actions)
            else:
                print("[VK] Сервер вернул пустой ответ (дубль)")
            await bot.api.messages.send_message_event_answer(
                event_id=obj["event_id"],
                user_id=obj["user_id"],
                peer_id=obj["peer_id"],
            )
        except Exception as e:
            print(f"[bot] Ошибка при обработке кнопки: {e}")
            import traceback
            traceback.print_exc()

    print("🚀 Клиент ВК запускается...")
    try:
        await bot.run_polling()
    finally:
        await session.close()

if __name__ == "__main__":
    asyncio.run(main())
'''

files["client/requirements.txt"] = '''vkbottle
aiohttp
python-dotenv
truststore
loguru
'''

files["server/requirements.txt"] = '''fastapi
uvicorn[standard]
pydantic
pydantic-settings
sqlalchemy[asyncio]
aiosqlite
alembic
python-dotenv
httpx
pytest
pytest-asyncio
'''

# Записываем все файлы
for filepath, content in files.items():
    os.makedirs(os.path.dirname(filepath), exist_ok=True)
    with open(filepath, "w", encoding="utf-8") as f:
        f.write(content)
    print(f"✅ {filepath}")

print("\n🎉 Откат завершён!")
print("\nСледующие шаги:")
print("1. cd server")
print("2. python -m pip install -r requirements.txt")
print("3. python -m uvicorn app.main:app --reload")
print("4. В другом терминале: cd client && python bot.py")