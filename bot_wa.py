#!/usr/bin/env python
import asyncio  # для параллельной проверки сайтов через asyncio.gather
import datetime as dt  # для run_daily(time=dt.time(...))
import logging
import os

from dotenv import load_dotenv
from telegram import Update, BotCommand
from telegram.ext import ApplicationBuilder, CommandHandler, ContextTypes
from telegram.error import TimedOut, NetworkError

from services.site_checker import SiteChecker
from services.site_store import MAX_FAILS, SiteStore

# Загружаем .env (TOKEN_WA). Если запускать из корня проекта — найдётся.
load_dotenv()
TOKEN = os.getenv('TOKEN_WA')

logging.basicConfig(
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s',
    level=logging.INFO
)

# Отключаем спам INFO-сообщений о каждом HTTP-запросе (включая getUpdates и sendMessage)
logging.getLogger("httpx").setLevel(logging.WARNING)

logger = logging.getLogger(__name__)

# Интервал проверки активных сайтов — 15 минут (в секундах).
ONE_MINUTE = 60
CHECK_INTERVAL = 15 * ONE_MINUTE

# Первый запуск через 5 секунд
FIRST_CHECK_INTERVAL = 5

# Время запуска revive_job каждый день в 10:00 (run_daily)
REVIVE_TIME = dt.time(hour=10, minute=0)

# Имена job'ов в JobQueue. Нужны, чтобы находить и снимать их
# при повторном /start_monitor или /stop_monitor.
JOB_NAME = "site_monitor"
REVIVE_JOB_NAME = "revive_broken"

# Глобальные объекты: хранилище и чекер (создаются один раз на процесс).
store = SiteStore()
checker = SiteChecker()

# Чат, куда шлём уведомления. Запоминается при /start_monitor.
# Нужен, потому что revive_job может сработать, когда контекст job'а
# не содержит chat_id (хотя мы его передаём — это подстраховка).
monitor_chat_id = None

# ----------------------------------------------------------------------
# Повторная отправка сообщений с защитой цикла проверки от прерывания
# при сетевом сбое
# ----------------------------------------------------------------------
async def send_message_with_retry(
    bot,
    chat_id: int | str,
    text: str,
    retries: int = 3,
    delay: float = 2.0,
    **kwargs,
) -> bool:
    """
    Отправляет сообщение с повторными попытками при сетевых таймаутах.
    Возвращает True при успехе и False, если все попытки исчерпаны.
    """
    for attempt in range(1, retries + 1):
        try:
            await bot.send_message(chat_id=chat_id, text=text, **kwargs)
            return True
        except (TimedOut, NetworkError) as e:
            if attempt == retries:
                logger.error(
                    f"Не удалось отправить уведомление в чат {chat_id} "
                    f"после {retries} попыток: {e}"
                )
                return False

            wait_time = delay * attempt
            logger.warning(
                f"Таймаут Telegram API (попытка {attempt}/{retries}). "
                f"Повтор через {wait_time} сек..."
            )
            await asyncio.sleep(wait_time)
    return False        

# ----------------------------------------------------------------------
# Команды
# ----------------------------------------------------------------------
async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Приветствие и список доступных команд."""
    bot_name = context.bot.username
    await update.message.reply_text(
        f"Привет), я бот @{bot_name}, вот краткое описание моих команд\n"
        "\n"
        "Команды:\n"
        "/add <url> — добавить сайт\n"
        "/remove <url> — удалить сайт\n"
        "/list — активные сайты\n"
        "/broken — сломанные сайты\n"
        "/restore <url> — вернуть сайт из сломанных\n"
        "/timeout <сек> — таймаут проверки ответа сайта, после чего он считается не доступным (сейчас: "
        f"{store.get_timeout()} с)\n"
        "/start_monitor — запустить мониторинг (проверка каждые: " f"{CHECK_INTERVAL//ONE_MINUTE} мин)\n"
        "/stop_monitor — остановить мониторинг\n"
        "/check <url> — разовая проверка\n"
        "\n"
        "Так же я автоматически ежедневно в " f"{REVIVE_TIME:%H:%M} по МСК перезапускаю проверку сайтов попавших в список сломанных"
    )


async def add_site(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """ /add http://example.com — добавить сайт в активные. """
    # context.args — список аргументов после команды.
    if len(context.args) != 1 or not context.args[0].startswith('http'):
        await update.message.reply_text("Используйте: /add http://example.com")
        return
    url = context.args[0]
    if store.add(url):
        await update.message.reply_text(f"Добавлено: {url}")
    else:
        await update.message.reply_text(f"Уже есть (или в сломанных): {url}")


async def remove_site(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """ /remove http://example.com — удалить сайт из любого списка. """
    if len(context.args) != 1:
        await update.message.reply_text("Используйте: /remove http://example.com")
        return
    url = context.args[0]
    if store.remove(url):
        await update.message.reply_text(f"Удалено: {url}")
    else:
        await update.message.reply_text(f"Не найдено: {url}")


async def restore_site(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """ /restore http://example.com — вернуть сайт из broken в активные. """
    if len(context.args) != 1:
        await update.message.reply_text("Используйте: /restore http://example.com")
        return
    url = context.args[0]
    if store.restore(url):
        await update.message.reply_text(f"Восстановлено: {url}")
    else:
        await update.message.reply_text(f"В сломанных не найдено: {url}")


async def list_sites(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """ /list — показать активные сайты. """
    sites = store.list_active()
    if not sites:
        await update.message.reply_text("Активных сайтов нет.")
        return
    await update.message.reply_text("Активные сайты:\n" + "\n".join(sites))


async def list_broken(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """ /broken — показать сломанные сайты. """
    broken = store.list_broken()
    if not broken:
        await update.message.reply_text("Сломанных сайтов нет.")
        return
    await update.message.reply_text("Сломанные сайты:\n" + "\n".join(broken))


async def set_timeout(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """ /timeout 15 — установить таймаут проверки в секундах (1..300). """
    if len(context.args) != 1 or not context.args[0].isdigit():
        await update.message.reply_text("Используйте: /timeout 15 (секунды, целое число)")
        return
    seconds = int(context.args[0])
    if seconds < 1 or seconds > 300:
        await update.message.reply_text("Таймаут должен быть от 1 до 300 секунд.")
        return
    store.set_timeout(seconds)
    await update.message.reply_text(f"Таймаут установлен: {seconds} с")


# ----------------------------------------------------------------------
# Проверка одного сайта (обёртка с обработкой ошибок)
# ----------------------------------------------------------------------
async def _check_one(url: str, timeout: int):
    """
    Проверяет один URL. Возвращает кортеж (url, is_available, message).
    Исключения внутри check_url не должны ронять весь gather —
    поэтому ловим их и считаем проверку неудачной.
    """
    try:
        is_available, message = await checker.check_url(url, timeout=timeout)
        return url, is_available, message
    except TypeError:
        # Старая версия SiteChecker без параметра timeout — fallback.
        try:
            is_available, message = await checker.check_url(url)
            return url, is_available, message
        except Exception as e:
            return url, False, f"{url}: ошибка проверки ({e})"
    except Exception as e:
        return url, False, f"{url}: ошибка проверки ({e})"


# ----------------------------------------------------------------------
# Job'ы планировщика
# ----------------------------------------------------------------------
async def monitor_job(context: ContextTypes.DEFAULT_TYPE):
    """
    Основной job: выполняется каждые 15 минут.
    Проверяет все активные сайты ПАРАЛЛЕЛЬНО (asyncio.gather),
    обновляет счётчики неудач и при 2 неудачах переносит сайт в broken.
    """
    global monitor_chat_id
    # chat_id берём из job'а; если вдруг нет — из глобальной переменной.
    chat_id = context.job.chat_id if context.job else monitor_chat_id
    if chat_id is None:
        return  # мониторинг ещё не запускали — нечего делать

    sites = store.list_active()
    if not sites:
        logger.info("Проверка сайтов: активных сайтов в списке нет.")
        return  # нет активных сайтов — тихо выходим

    timeout = store.get_timeout()
    logger.info(f"Начинаю проверку {len(sites)} активных сайтов...")

    # Параллельная проверка: один "висящий" сайт не тормозит остальные.
    results = await asyncio.gather(*(_check_one(u, timeout) for u in sites))

    for url, is_available, message in results:
        if is_available:
            # Успех — сбрасываем счётчик неудач (если он был > 0).
            store.record_success(url)
            logger.info(f"[OK] {url} — доступен ({message})")
        else:
            # Неудача — увеличиваем счётчик; при достижении MAX_FAILS
            # сайт автоматически переносится в broken внутри store.
            fails = store.record_failure(url)
            logger.warning(f"[FAIL {fails}/{MAX_FAILS}] {url} — ошибка: {message}")
            if fails >= MAX_FAILS:
                logger.error(
                    f"[BROKEN] {url} — достиг лимита ошибок ({MAX_FAILS}), переношу в сломанные."
                )
                await send_message_with_retry(
                    bot=context.bot,
                    chat_id=chat_id,
                    text=f"❌ {url} не отвечает {MAX_FAILS} раз подряд. "
                         f"Сайт перемещён в сломанные и исключён из проверки."
                )


async def revive_job(context: ContextTypes.DEFAULT_TYPE):
    """
    Ежедневный job в установленное время: возвращает все broken-сайты в активные
    со сбросом счётчика, чтобы они снова проверялись.
    """
    global monitor_chat_id
    chat_id = context.job.chat_id if context.job else monitor_chat_id

    revived = store.revive_broken()
    if not revived:
        logger.info(f"Ежедневное оживление в {REVIVE_TIME:%H:%M}:" " список broken-сайтов пуст.")
        return  # нечего оживлять — не шумим в чат

    logger.info(
        f"Ежедневное оживление в {REVIVE_TIME:%H:%M}: возвращены в проверку ({len(revived)} шт.): {', '.join(revived)}"
    )

    text = f"🔄 Ежедневное оживление в {REVIVE_TIME:%H:%M}:" " возвращены в проверку:\n" + "\n".join(revived)
    if chat_id is not None:
        await send_message_with_retry(
            bot=context.bot,
            chat_id=chat_id,
            text=text,
        )



# ----------------------------------------------------------------------
# Запуск / остановка мониторинга
# ----------------------------------------------------------------------
async def start_monitor(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """
    /start_monitor — запускает два job'а:
      1) monitor_job каждые 15 минут (run_repeating)
      2) revive_job каждый день в 03:00 (run_daily)
    Повторный вызов пересоздаёт job'ы (старые снимаются по имени).
    """
    global monitor_chat_id
    monitor_chat_id = update.effective_chat.id

    # Снимаем старый monitor-job, если был.
    for job in context.job_queue.get_jobs_by_name(JOB_NAME):
        job.schedule_removal()
    context.job_queue.run_repeating(
        monitor_job,
        interval=CHECK_INTERVAL,
        first=FIRST_CHECK_INTERVAL,      # первый запуск через 5 секунд
        name=JOB_NAME,
        chat_id=monitor_chat_id,   # job запомнит чат для уведомлений
    )

    # Снимаем старый revive-job, если был.
    for job in context.job_queue.get_jobs_by_name(REVIVE_JOB_NAME):
        job.schedule_removal()
    context.job_queue.run_daily(
        revive_job,
        time=REVIVE_TIME,
        name=REVIVE_JOB_NAME,
        chat_id=monitor_chat_id,
    )

    await update.message.reply_text(
        f"Мониторинг запущен: проверка каждые {CHECK_INTERVAL//ONE_MINUTE} минут.\n"
        f"Ежедневное оживление сломанных сайтов — в {REVIVE_TIME:%H:%M}."
    )


async def stop_monitor(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """ /stop_monitor — снимает оба job'а (monitor и revive). """
    removed = False
    for name in (JOB_NAME, REVIVE_JOB_NAME):
        for job in context.job_queue.get_jobs_by_name(name):
            job.schedule_removal()
            removed = True
    await update.message.reply_text(
        "Мониторинг остановлен." if removed else "Мониторинг не запущен."
    )


async def check_site(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """ /check http://example.com — разовая проверка вне мониторинга. """
    if len(context.args) != 1 or not context.args[0].startswith('http'):
        await update.message.reply_text("Используйте: /check http://example.com")
        return
    url = context.args[0]
    try:
        _, message = await checker.check_url(url, timeout=store.get_timeout())
    except Exception as e:
        message = f"Ошибка проверки: {e}"
    await update.message.reply_text(message)


# ----------------------------------------------------------------------
# Регистрация списка команд при запуске бота
# ----------------------------------------------------------------------
async def post_init(application):
    """Регистрация списка команд при запуске бота"""
    commands = [
        BotCommand("start", "Показать список команд"),
        BotCommand("add", "Добавить сайт"),
        BotCommand("remove", "Удалить сайт"),
        BotCommand("list", "Показать активные сайты"),
        BotCommand("broken", "Показать сломанные сайты"),
        BotCommand("restore", "Восстановить сайт из сломанных"),
        BotCommand("timeout", "Установить таймаут проверки"),
        BotCommand("start_monitor", "Запустить мониторинг"),
        BotCommand("stop_monitor", "Остановить мониторинг"),
        BotCommand("check", "Разовая проверка сайта"),
    ]
    await application.bot.set_my_commands(commands)


# ----------------------------------------------------------------------
# Точка входа
# ----------------------------------------------------------------------
def main():
    if not TOKEN:
        raise SystemExit("TOKEN_WA не задан. Проверьте .env / env_file.")

    application = ApplicationBuilder().token(TOKEN).post_init(post_init).build()

    # Регистрируем все команды.
    application.add_handler(CommandHandler("start", start))
    application.add_handler(CommandHandler("add", add_site))
    application.add_handler(CommandHandler("remove", remove_site))
    application.add_handler(CommandHandler("restore", restore_site))
    application.add_handler(CommandHandler("list", list_sites))
    application.add_handler(CommandHandler("broken", list_broken))
    application.add_handler(CommandHandler("timeout", set_timeout))
    application.add_handler(CommandHandler("start_monitor", start_monitor))
    application.add_handler(CommandHandler("stop_monitor", stop_monitor))
    application.add_handler(CommandHandler("check", check_site))

    # Long polling — не требует домена/HTTPS, достаточно исходящего интернета.
    application.run_polling()


if __name__ == '__main__':
    main()
