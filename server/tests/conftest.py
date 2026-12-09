import pytest_asyncio
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from app.core.database import Base, get_db
from app.main import app
from app.models import *
from app.models.chat import Chat, ChatMember
from app.models.user import User

TEST_DB_URL = "sqlite+aiosqlite:///./test.db"


@pytest_asyncio.fixture
async def db_engine():
    engine = create_async_engine(TEST_DB_URL, echo=False)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.drop_all)
        await conn.run_sync(Base.metadata.create_all)
    yield engine
    await engine.dispose()


@pytest_asyncio.fixture
async def db_session(db_engine):
    maker = async_sessionmaker(db_engine, class_=AsyncSession, expire_on_commit=False)
    async with maker() as session:
        yield session


@pytest_asyncio.fixture
async def chat(db_session):
    c = Chat(platform_chat_id="vk_9990001", title="Test chat")
    db_session.add(c)
    await db_session.commit()
    await db_session.refresh(c)
    return c


@pytest_asyncio.fixture
async def admin_user(db_session, chat):
    u = User(platform="vk", platform_id="1001", first_name="Admin")
    db_session.add(u)
    await db_session.commit()
    await db_session.refresh(u)
    db_session.add(ChatMember(chat_id=chat.id, user_id=u.id, role="admin"))
    await db_session.commit()
    return u


@pytest_asyncio.fixture
async def member_user(db_session, chat):
    u = User(platform="vk", platform_id="1002", first_name="User")
    db_session.add(u)
    await db_session.commit()
    await db_session.refresh(u)
    db_session.add(ChatMember(chat_id=chat.id, user_id=u.id, role="member"))
    await db_session.commit()
    return u


@pytest_asyncio.fixture
async def client(db_engine):
    maker = async_sessionmaker(db_engine, class_=AsyncSession, expire_on_commit=False)

    async def override_get_db():
        async with maker() as session:
            yield session

    app.dependency_overrides[get_db] = override_get_db
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
        yield ac
    app.dependency_overrides.clear()