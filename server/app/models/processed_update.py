from datetime import datetime
from sqlalchemy import Column, String, DateTime
from app.models.base import Base

class ProcessedUpdate(Base):
    __tablename__ = "processed_updates"
    update_id = Column(String, primary_key=True)
    processed_at = Column(DateTime, default=datetime.utcnow)
