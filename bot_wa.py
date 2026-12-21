import logging
from telegram import Update
from telegram.ext import ApplicationBuilder, CommandHandler, ContextTypes, MessageHandler, filters
from dotenv import load_dotenv
import os
from services.site_checker import SiteChecker

# WebsiteAvailableBot

load_dotenv()

# Токен бота
TOKEN = os.getenv('TOKEN_WA')

logging.basicConfig(
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s',
    level=logging.INFO
)

async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text("Привет! Отправьте /check и ссылку на сайт.")

async def check_site(update: Update, context: ContextTypes.DEFAULT_TYPE):
    # Получаем сообщение от пользователя
    text = update.message.text.split()

    if len(text) != 2 or not text[1].startswith('http'):
        await update.message.reply_text("Неправильный формат команды. Используйте /check http://example.com")
        return

    site_url = text[1]
    
    # Использование сервиса проверки сайта
    checker = SiteChecker()
    is_available, message = await checker.check_url(site_url)
    
    await update.message.reply_text(message)


def main():
    application = ApplicationBuilder().token(TOKEN).build()

    # Добавляем обработчики команд
    application.add_handler(CommandHandler("start", start))
    application.add_handler(CommandHandler("check", check_site))

    # Запускаем бот
    application.run_polling()


if __name__ == '__main__':
    main()
