from vkbottle.bot import Message

def normalize_message(message: Message) -> dict:
    return {
        "platform": "vk",
        "user_id": str(message.from_id),
        "chat_id": str(message.peer_id),
        "event_type": "message",
        "text": message.text,
        "message_id": str(message.conversation_message_id),
        "update_id": f"vk_msg_{message.from_id}_{message.id}",
    }
