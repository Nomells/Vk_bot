from typing import Any, Literal, Optional
from pydantic import BaseModel

class EventIn(BaseModel):
    platform: str
    user_id: str
    chat_id: str
    event_type: Literal["message", "callback"]
    text: Optional[str] = None
    callback_data: Optional[Any] = None
    message_id: Optional[str] = None
    update_id: Optional[str] = None
