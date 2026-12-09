import io
import base64
import pandas as pd
from datetime import date, datetime
from sqlalchemy import select, func, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.user_stat import UserStat
from app.models.moderation_log import ModerationLog
from app.models.admin_role import AdminRole
from app.models.user import User
from app.services.roles import ROLE_LEVELS

_stats_buffer = {}


async def update_stats_buffer(user_id: int, text_msg: str):
    today = date.today()
    words = len(text_msg.split()) if text_msg else 0
    
    if user_id not in _stats_buffer:
        _stats_buffer[user_id] = {
            "words": 0,
            "messages": 0,
            "last_date": today
        }
    
    _stats_buffer[user_id]["words"] += words
    _stats_buffer[user_id]["messages"] += 1
    _stats_buffer[user_id]["last_date"] = today


async def flush_stats_to_db(db: AsyncSession):
    if not _stats_buffer:
        return
    
    today = date.today()
    count = len(_stats_buffer)
    
    for user_id, stats in _stats_buffer.items():
        result = await db.execute(select(UserStat).where(UserStat.user_id == user_id))
        user_stat = result.scalar_one_or_none()
        
        if not user_stat:
            user_stat = UserStat(
                user_id=user_id,
                words_count=stats["words"],
                messages_count=stats["messages"],
                active_days=1,
                last_active_date=today
            )
            db.add(user_stat)
        else:
            user_stat.words_count += stats["words"]
            user_stat.messages_count += stats["messages"]
            
            if user_stat.last_active_date != today:
                user_stat.active_days += 1
                user_stat.last_active_date = today
    
    await db.commit()
    
    # Очищаем буфер ПОСЛЕ успешного коммита и print
    _stats_buffer.clear()
    print(f"[Stats] ✅ Статистика сброшена в БД ({count} пользователей)")


async def get_user_stats(db: AsyncSession, user_id: int) -> dict:
    result = await db.execute(select(UserStat).where(UserStat.user_id == user_id))
    stat = result.scalar_one_or_none()
    
    if not stat:
        return {
            "words_count": 0,
            "messages_count": 0,
            "active_days": 0,
            "admin_actions": 0
        }
    
    return {
        "words_count": stat.words_count or 0,
        "messages_count": stat.messages_count or 0,
        "active_days": stat.active_days or 0,
        "admin_actions": stat.admin_actions or 0
    }


def calculate_quota_score(words: int, messages: int, active_days: int, admin_actions: int) -> int:
    return (words // 100) + (messages * 2) + (active_days * 10) + (admin_actions * 50)


async def generate_excel_report(db: AsyncSession) -> bytes:
    query = """
        SELECT 
            u.platform_id,
            u.username,
            ar.role_level,
            ar.role_name,
            us.words_count,
            us.messages_count,
            us.active_days,
            us.admin_actions
        FROM users u
        JOIN admin_roles ar ON u.id = ar.user_id
        LEFT JOIN user_stats us ON u.id = us.user_id
        WHERE ar.is_active = 1
        ORDER BY ar.role_level DESC, us.admin_actions DESC
    """
    
    # ВАЖНО: используем text() для сырых SQL-запросов в SQLAlchemy 2.0+
    result = await db.execute(text(query))
    rows = result.fetchall()
    
    data = []
    for row in rows:
        platform_id, username, role_level, role_name, words, messages, active_days, admin_actions = row
        data.append({
            "ID": platform_id,
            "Имя": username or "Не указано",
            "Роль": role_name or ROLE_LEVELS.get(role_level, "Неизвестно"),
            "Уровень": role_level,
            "Слов написано": words or 0,
            "Сообщений": messages or 0,
            "Дней активности": active_days or 0,
            "Действий модерации": admin_actions or 0,
            "Очки квоты": calculate_quota_score(words or 0, messages or 0, active_days or 0, admin_actions or 0)
        })
    
    df_admins = pd.DataFrame(data)
    
    violations_query = """
        SELECT ml.target_id, COUNT(*) as violations_count
        FROM moderation_logs ml
        GROUP BY ml.target_id
        ORDER BY violations_count DESC
        LIMIT 20
    """
    result_violations = await db.execute(text(violations_query))
    violations_rows = result_violations.fetchall()
    
    violations_data = [{"ID нарушителя": row[0], "Кол-во нарушений": row[1]} for row in violations_rows]
    df_violations = pd.DataFrame(violations_data)
    
    logs_query = """
        SELECT 
            u1.username as moderator_name,
            u1.platform_id as moderator_id,
            ml.target_id,
            ml.action_type,
            ml.reason,
            ml.duration_minutes,
            ml.timestamp
        FROM moderation_logs ml
        JOIN users u1 ON ml.moderator_id = u1.id
        ORDER BY ml.timestamp DESC
        LIMIT 100
    """
    result_logs = await db.execute(text(logs_query))
    logs_rows = result_logs.fetchall()
    
    logs_data = [
        {
            "Модератор": row[0] or f"id{row[1]}",
            "ID модератора": row[1],
            "ID нарушителя": row[2],
            "Действие": row[3],
            "Причина": row[4] or "Не указана",
            "Длительность (мин)": row[5] or "-",
            "Дата и время": row[6].strftime("%Y-%m-%d %H:%M") if row[6] else "-"
        }
        for row in logs_rows
    ]
    df_logs = pd.DataFrame(logs_data)
    
    output = io.BytesIO()
    with pd.ExcelWriter(output, engine='xlsxwriter') as writer:
        df_admins.to_excel(writer, sheet_name='Квота Админов', index=False)
        df_violations.to_excel(writer, sheet_name='Топ Нарушителей', index=False)
        df_logs.to_excel(writer, sheet_name='История Модераций', index=False)
        
        workbook = writer.book
        header_format = workbook.add_format({
            'bold': True,
            'bg_color': '#4472C4',
            'font_color': 'white',
            'border': 1
        })
        
        for sheet_name in ['Квота Админов', 'Топ Нарушителей', 'История Модераций']:
            worksheet = writer.sheets[sheet_name]
            cols = df_admins.columns if sheet_name == 'Квота Админов' else (
                   df_violations.columns if sheet_name == 'Топ Нарушителей' else df_logs.columns)
            
            for col_num, value in enumerate(cols):
                worksheet.write(0, col_num, value, header_format)
            worksheet.set_column('A:Z', 18)
    
    output.seek(0)
    return output.getvalue()