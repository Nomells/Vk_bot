from datetime import datetime
from sqlalchemy import Column, Integer, String, DateTime, ForeignKey
from app.core.database import Base

class ModerationLog(Base):
    __tablename__ = "moderation_logs"
    
    id = Column(Integer, primary_key=True, autoincrement=True)
    moderator_id = Column(Integer, ForeignKey("users.id"), nullable=False)
    target_id = Column(Integer, nullable=False)
    action_type = Column(String, nullable=False)
    reason = Column(String, nullable=True)
    duration_minutes = Column(Integer, nullable=True)
    timestamp = Column(DateTime, default=datetime.utcnow, index=True)