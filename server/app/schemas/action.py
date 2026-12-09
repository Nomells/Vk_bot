from typing import Any, Literal, Optional
from pydantic import BaseModel, ConfigDict

class Action(BaseModel):
    # Разрешаем любые дополнительные поля, чтобы не ломать валидацию
    model_config = ConfigDict(extra="allow")
    
    type: Literal["send_message", "send_buttons", "edit_message", "set_state", "moderate", "send_document","broadcast"]
    chat_id: str
    text: Optional[str] = None
    buttons: Optional[list[list[dict[str, Any]]]] = None
    state: Optional[str] = None
    message_id: Optional[str] = None
    
    # Поля для модерации
    target_id: Optional[int] = None
    action: Optional[str] = None
    
    # Поля для отправки документов (Excel)
    document_b64: Optional[str] = None
    filename: Optional[str] = None
    caption: Optional[str] = None