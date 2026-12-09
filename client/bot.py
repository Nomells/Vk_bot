import os
import asyncio
import aiohttp
import logging
from pathlib import Path
from dotenv import load_dotenv
from vkbottle.bot import Bot, Message
from vkbottle import API
from vkbottle.http import AiohttpClient
from adapter import normalize_message
from executor import execute_actions

# НАСТРОЙКА ЛОГИРОВАНИЯ В ФАЙЛ
log_dir = Path("logs")
log_dir.mkdir(exist_ok=True)

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
    handlers=[
        logging.FileHandler(log_dir / "client.log", encoding="utf-8"),
        logging.StreamHandler()
    ]
)
logger = logging.getLogger("VkBotClient")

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
    async def handle_message(message: Message):
        # 1. ПРОВЕРКА: Бота добавили в беседу? (Системное сообщение)
        if message.action and message.action.type == "chat_invite_user":
            if message.action.member_id < 0:  # member_id < 0 означает, что добавили группу (бота)
                try:
                    welcome_text = (
                        "👋 Привет! Я бот-помощник для управления задачами и модерации.\n\n"
                        "🔒 Чтобы я мог использовать команды модерации (/kick, /warn), "
                        "пожалуйста, назначьте меня администратором беседы.\n\n"
                        "📋 Мои основные команды:\n"
                        "/help — Список всех команд\n"
                        "/start — Личное меню\n\n"
                        "🛡️ Команды для администраторов:\n"
                        "/setrole @id роль — Назначить роль\n"
                        "/kick @id [причина] — Исключить нарушителя"
                    )
                    await bot.api.messages.send(
                        peer_id=message.peer_id,
                        message=welcome_text,
                        random_id=0,
                    )
                    print(f"[VK] ✅ Бот добавлен в беседу {message.peer_id}")
                    return  # Прерываем обработку, чтобы не отправлять системное сообщение на сервер
                except Exception as e:
                    print(f"[VK] ❌ Ошибка при приветствии в беседе: {e}")

        # 2. ОБЫЧНАЯ ОБРАБОТКА СООБЩЕНИЙ
        try:
            event = normalize_message(message)
            print(f"[VK] Новое сообщение: {event.get('text', '[системное]')}")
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