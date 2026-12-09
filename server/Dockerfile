FROM python:3.11-slim

WORKDIR /app

# Копируем requirements из папки server
COPY server/requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# Копируем ВСЁ содержимое папки server в /app
COPY server/ .

# Создаём директории для логов и бэкапов
RUN mkdir -p logs backups

# Возвращаем нормальную команду запуска
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]