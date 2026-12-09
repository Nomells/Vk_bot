from datetime import datetime
from sqlalchemy import Column, Integer, Boolean, DateTime, ForeignKey, String
from app.core.database import Base

class AdminRole(Base):
    __tablename__ = "admin_roles"
    
    id = Column(Integer, primary_key=True, autoincrement=True)
    user_id = Column(Integer, ForeignKey("users.id"), unique=True, index=True)
    role_level = Column(Integer, nullable=False, default=0)
    role_name = Column(String, nullable=True)              
    assigned_by = Column(Integer, nullable=True)            
    assigned_at = Column(DateTime, default=datetime.utcnow)
    is_active = Column(Boolean, default=True)