@echo off
chcp 65001 >nul
echo Запуск сервера и клиента...

:: Запускаем сервер в отдельном окне
start "FastAPI Server" cmd /k "cd server && call .venv\Scripts\activate.bat && uvicorn app.main:app --reload"

:: Запускаем клиента (бота) в другом окне
start "VK Bot" cmd /k "cd client && call .venv\Scripts\activate.bat && python bot.py"

exit