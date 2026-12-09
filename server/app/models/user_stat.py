from datetime import date
from sqlalchemy import Column, Integer, Date, ForeignKey
from app.core.database import Base


class UserStat(Base):
    __tablename__ = "user_stats"
    
    user_id = Column(Integer, ForeignKey("users.id"), primary_key=True)
    words_count = Column(Integer, default=0)
    messages_count = Column(Integer, default=0)
    active_days = Column(Integer, default=0)
    admin_actions = Column(Integer, default=0)
    last_active_date = Column(Date, default=date.today)