import base64
import pytest
from sqlalchemy import select
from app.models.chat import ChatMember
from app.models.moderation import Violation
from app.services.automod import check_message
from app.services.commands import handle_command
from app.services.export import export_violations
from app.services.moderation import create_violation
from app.services.quotas import record_admin_action, set_quota


async def _member(db, chat, user):
    return (await db.execute(
        select(ChatMember).where(ChatMember.chat_id == chat.id, ChatMember.user_id == user.id)
    )).scalar_one()


@pytest.mark.asyncio
async def test_start_command(db_session, admin_user, chat):
    m = await _member(db_session, chat, admin_user)
    actions = await handle_command(db_session, admin_user, chat, m, "/start")
    assert actions[0].type == "send_message"
    assert "Привет" in actions[0].text


@pytest.mark.asyncio
async def test_help_shows_mod_commands_for_admin(db_session, admin_user, chat):
    m = await _member(db_session, chat, admin_user)
    actions = await handle_command(db_session, admin_user, chat, m, "/help")
    assert "/warn" in actions[0].text
    assert "/quota" in actions[0].text


@pytest.mark.asyncio
async def test_help_hides_mod_commands_for_member(db_session, member_user, chat):
    m = await _member(db_session, chat, member_user)
    actions = await handle_command(db_session, member_user, chat, m, "/help")
    assert "🔒" in actions[0].text


@pytest.mark.asyncio
async def test_member_cannot_warn(db_session, member_user, chat):
    m = await _member(db_session, chat, member_user)
    actions = await handle_command(db_session, member_user, chat, m, "/warn 1001 спам")
    assert "нет прав" in actions[0].text


@pytest.mark.asyncio
async def test_warn_increments_counter(db_session, admin_user, member_user, chat):
    am = await _member(db_session, chat, admin_user)
    await handle_command(db_session, admin_user, chat, am, "/warn 1002 спам")
    tm = await _member(db_session, chat, member_user)
    assert tm.warnings_count == 1


@pytest.mark.asyncio
async def test_cannot_warn_moderator(db_session, admin_user, chat):
    am = await _member(db_session, chat, admin_user)
    actions = await handle_command(db_session, admin_user, chat, am, "/warn 1001 тест")
    assert "Нельзя" in actions[0].text


@pytest.mark.asyncio
async def test_automod_detects_link(db_session, member_user, chat):
    m = await _member(db_session, chat, member_user)
    actions = await check_message(db_session, member_user, chat, m, "заходи http://spam.ru")
    assert len(actions) >= 1
    assert "предупреждение" in actions[0].text.lower()
    assert m.warnings_count == 1


@pytest.mark.asyncio
async def test_automod_skips_admin(db_session, admin_user, chat):
    m = await _member(db_session, chat, admin_user)
    actions = await check_message(db_session, admin_user, chat, m, "http://link.ru")
    assert actions == []


@pytest.mark.asyncio
async def test_quota_progress(db_session, admin_user, chat):
    await set_quota(db_session, admin_user, chat, 2, 7)
    await record_admin_action(db_session, admin_user, chat, "moderation", "t1")
    q = await record_admin_action(db_session, admin_user, chat, "moderation", "t2")
    assert q.completed_actions == 2


@pytest.mark.asyncio
async def test_export_returns_valid_xlsx(db_session, member_user, chat):
    await create_violation(db_session, member_user.id, chat.id, "spam", "тест", 2, "auto")
    data = await export_violations(db_session, chat.id)
    assert data[:2] == b"PK"


@pytest.mark.asyncio
async def test_export_command_returns_document(db_session, admin_user, chat):
    m = await _member(db_session, chat, admin_user)
    actions = await handle_command(db_session, admin_user, chat, m, "/export violations")
    assert actions[0].type == "send_document"
    assert base64.b64decode(actions[0].file_data)[:2] == b"PK"


@pytest.mark.asyncio
async def test_health_endpoint(client):
    response = await client.get("/health")
    assert response.status_code == 200
    assert response.json()["status"] == "ok"


@pytest.mark.asyncio
async def test_stats_endpoint(client):
    response = await client.get("/api/v1/stats")
    assert response.status_code == 200
    assert "total_users" in response.json()


@pytest.mark.asyncio
async def test_events_idempotency(client):
    payload = {
        "platform": "vk", "user_id": "555001", "chat_id": "777",
        "event_type": "message", "text": "/start", "update_id": "idem_test_1",
    }
    r1 = await client.post("/api/v1/events", json=payload)
    r2 = await client.post("/api/v1/events", json=payload)
    assert r1.status_code == 200
    assert len(r1.json()) >= 1
    assert r2.json() == []