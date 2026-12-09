import os
import asyncio
import shutil
import logging
from datetime import datetime
from pathlib import Path
from contextlib import asynccontextmanager
from dotenv import load_dotenv
from fastapi import FastAPI

# 1. НАСТРОЙКА ЛОГИРОВАНИЯ В ФАЙЛ
log_dir = Path("logs")
log_dir.mkdir(exist_ok=True)

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
    handlers=[
        logging.FileHandler(log_dir / "server.log", encoding="utf-8"),
        logging.StreamHandler()
    ]
)
logger = logging.getLogger("VkBotServer")

# Загружаем .env из текущей директории (в Docker это /app, локально - папка server)
load_dotenv()

from app.api import events
from app.api import users as users_api
from app.core.database import engine, Base

from app.models.user import User
from app.models.state import UserState
from app.models.message import Message
from app.models.processed_update import ProcessedUpdate
from app.models.todo import TodoItem
from app.models.admin_role import AdminRole
from app.models.moderation_log import ModerationLog
from app.models.user_stat import UserStat

from app.services.stats import flush_stats_to_db

try:
    from app.api.stats import router as stats_router
except Exception:
    stats_router = None


async def _periodic_flush_stats():
    from app.core.database import async_session
    while True:
        await asyncio.sleep(300)
        try:
            async with async_session() as db:
                await flush_stats_to_db(db)
        except Exception as e:
            logger.error(f"Ошибка сброса статистики: {e}")


async def _periodic_db_backup():
    """Фоновая задача: создаёт резервную копию БД каждые 24 часа."""
    db_path = Path("app.db")
    backup_dir = Path("backups")
    backup_dir.mkdir(exist_ok=True)
    
    while True:
        await asyncio.sleep(86400)  # 24 часа
        try:
            if db_path.exists():
                timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
                backup_path = backup_dir / f"app_backup_{timestamp}.db"
                shutil.copy2(db_path, backup_path)
                logger.info(f"✅ Резервная копия БД создана: {backup_path.name}")
                
                # Удаляем старые бэкапы (оставляем только последние 5)
                backups = sorted(backup_dir.glob("app_backup_*.db"))
                for old_backup in backups[:-5]:
                    old_backup.unlink()
                    logger.info(f"🗑️ Удалён старый бэкап: {old_backup.name}")
        except Exception as e:
            logger.error(f"Ошибка при создании бэкапа БД: {e}")


@asynccontextmanager
async def lifespan(app: FastAPI):
    logger.info("🚀 Запуск сервера...")
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    logger.info("✅ Таблицы базы данных проверены/созданы.")

    flush_task = asyncio.create_task(_periodic_flush_stats())
    backup_task = asyncio.create_task(_periodic_db_backup())
    
    yield
    
    logger.info("🛑 Остановка сервера...")
    flush_task.cancel()
    backup_task.cancel()
    try:
        await flush_task
        await backup_task
    except asyncio.CancelledError:
        pass
    await engine.dispose()
    logger.info("✅ Сервер успешно остановлен.")


app = FastAPI(title="Bot Business Logic Server", lifespan=lifespan)
app.include_router(events.router, prefix="/api/v1", tags=["events"])
app.include_router(users_api.router)

if stats_router is not None:
    app.include_router(stats_router)


@app.get("/health")
async def health():
    return {"status": "ok"}