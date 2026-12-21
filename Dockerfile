# Используем базовый образ Python 3.x
FROM python:3.12-slim

# Устанавливаем рабочую директорию
WORKDIR /app

# Копируем требования и устанавливаем их
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# Копируем остальные файлы
COPY . .

# какой порт запускается
EXPOSE 3030

# Устанавливаем права на выполнение для основного скрипта
RUN chmod +x bot_wa.py

# Экспорт переменных окружения из .env
ENV DOTENV_PATH=/app/.env

# Запуск бота
CMD ["python", "-u", "bot_wa.py"]
