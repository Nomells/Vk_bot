from sqlalchemy import Column, Integer, String, ForeignKey
from sqlalchemy.dialects.sqlite import JSON
from app.models.base import Base

class UserState(Base):
    __tablename__ = "user_states"
    user_id = Column(Integer, ForeignKey("users.id"), primary_key=True)
    state = Column(String, default="idle")
    data = Column(JSON, default=dict)
