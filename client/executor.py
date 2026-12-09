import time
import io
import base64
import os
import asyncio
import aiohttp
from vkbottle import Keyboard, Text, Callback
from vkbottle.tools import DocMessagesUploader

def _rid() -> int:
    return int(time.time() * 1000) % (231)

def _get_actual_chat_id(peer_id: int) -> int:
    return peer_id - 2000000000 if peer_id >= 2000000000 else peer_id

async def execute_actions(bot, actions: list[dict]):
    for act in actions:
        atype = act.get("type")
        chat_id = act.get("chat_id")
        
        try:
            if atype == "send_message":
                await bot.api.messages.send(
                    peer_id=int(chat_id),
                    message=act.get("text", ""),
                    random_id=_rid(),
                )
                
            elif atype == "send_buttons":
                kb = _build_keyboard(act.get("buttons", []))
                await bot.api.messages.send(
                    peer_id=int(chat_id),
                    message=act.get("text", ""),
                    keyboard=kb.get_json(),
                    random_id=_rid(),
                )
                
            elif atype == "edit_message":
                kb = _build_keyboard(act.get("buttons", []))
                await bot.api.messages.edit(
                    peer_id=int(chat_id),
                    conversation_message_id=int(act.get("message_id")),
                    message=act.get("text", ""),
                    keyboard=kb.get_json(),
                )
                
            elif atype == "moderate":
                target_id = int(act.get("target_id"))
                mod_action = act.get("action")
                actual_chat_id = _get_actual_chat_id(int(chat_id))
                
                if mod_action in ("kick", "ban", "mute"):
                    await bot.api.messages.remove_chat_user(
                        chat_id=actual_chat_id, 
                        member_id=target_id
                    )
                    print(f"[VK] ✅ Пользователь {target_id} исключён из беседы {actual_chat_id}")
                    
            elif atype == "send_document":
                raw_b64 = act.get("document_b64")
                filename = act.get("filename", "report.xlsx")
                caption = act.get("caption", "📊 Отчёт")
                
                if raw_b64:
                    file_bytes = base64.b64decode(raw_b64)
                    uploader = DocMessagesUploader(bot.api)
                    doc = await uploader.upload(
                        file_source=io.BytesIO(file_bytes),
                        title=filename,
                        peer_id=int(chat_id)
                    )
                    await bot.api.messages.send(
                        peer_id=int(chat_id),
                        message=caption,
                        attachment=doc,
                        random_id=_rid(),
                    )
                    print(f"[VK] ✅ Документ {filename} успешно отправлен в чат {chat_id}")
            
            elif atype == "broadcast":
                broadcast_text = act.get("text", "")
                
                try:
                    server_url = os.getenv("SERVER_URL", "http://localhost:8000")
                    async with aiohttp.ClientSession() as session:
                        async with session.get(f"{server_url}/api/v1/users/all") as resp:
                            if resp.status == 200:
                                data = await resp.json()
                                user_ids = data.get("user_ids", [])
                                sent = 0
                                failed = 0
                                for uid in user_ids:
                                    try:
                                        await bot.api.messages.send(
                                            peer_id=int(uid),
                                            message=broadcast_text,
                                            random_id=_rid(),
                                        )
                                        sent += 1
                                        await asyncio.sleep(0.05)  # Защита от лимитов VK API
                                    except Exception:
                                        failed += 1
                                
                                await bot.api.messages.send(
                                    peer_id=int(chat_id),
                                    message=f"📢 Рассылка завершена!\n\n✅ Отправлено: {sent}\n❌ Ошибок: {failed}\n📊 Всего получателей: {len(user_ids)}",
                                    random_id=_rid(),
                                )
                                print(f"[VK] ✅ Рассылка: {sent} успешно, {failed} ошибок")
                            else:
                                await bot.api.messages.send(
                                    peer_id=int(chat_id),
                                    message="❌ Не удалось получить список пользователей для рассылки.",
                                    random_id=_rid(),
                                )
                except Exception as e:
                    print(f"[VK] ❌ Ошибка рассылки: {e}")
                    await bot.api.messages.send(
                        peer_id=int(chat_id),
                        message=f"❌ Ошибка при рассылке: {e}",
                        random_id=_rid(),
                    )
                
            else:
                print(f"[executor] ⚠️ Неизвестный тип действия: {atype}")
                
        except Exception as e:
            print(f"[executor] ❌ Ошибка при выполнении действия '{atype}': {e}")


def _build_keyboard(buttons: list[list[dict]]) -> Keyboard:
    """Сборка клавиатуры из структуры, переданной сервером"""
    kb = Keyboard(inline=True)
    for row in buttons:
        for btn in row:
            if "callback_data" in btn:
                kb.add(Callback(btn["text"], payload=btn["callback_data"]))
            else:
                kb.add(Text(btn["text"]))
        kb.row()
    return kb