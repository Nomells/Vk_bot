from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession
from app.core.database import get_db
from app.schemas.event import EventIn
from app.schemas.action import Action
from app.services.handlers import process_event

router = APIRouter()

@router.post("/events", response_model=list[Action])
async def events_endpoint(event: EventIn, db: AsyncSession = Depends(get_db)):
    return await process_event(db, event)
