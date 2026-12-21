import aiohttp
import logging
from typing import Tuple

logging.basicConfig(level=logging.INFO)

class SiteChecker:
    """
    Service class responsible for checking website availability asynchronously.
    """

    async def check_url(self, site_url: str) -> Tuple[bool, str]:
        """
        Performs an HTTP GET request to the given URL.

        Returns:
            Tuple[bool, str]: (is_available, message)
        """
        try:
            # Устанавливаем таймаут для асинхронного запроса
            timeout = aiohttp.ClientTimeout(total=5)
            async with aiohttp.ClientSession(timeout=timeout) as session:
                async with session.get(site_url) as response:
                    status_code = response.status
                    if status_code == 200:
                        message = f"Сайт {site_url} доступен."
                        logging.info(f"SUCCESS: {site_url} returned status 200.")
                        return True, message
                    else:
                        message = f"Проблема с доступностью сайта {site_url}. Статус-код: {status_code}"
                        logging.warning(f"FAIL: {site_url} returned status {status_code}.")
                        return False, message

        except aiohttp.ClientError as e:
            error_type = type(e).__name__
            message = f"Ошибка при проверке сайта {site_url} (HTTP Client Error): {error_type}: {str(e)}"
            logging.error(f"ERROR: {site_url} failed with {error_type}: {e}")
            return False, message
        except Exception as e:
            # Перехват других непредвиденных ошибок
            message = f"Неизвестная ошибка при проверке сайта {site_url}: {str(e)}"
            logging.error(f"CRITICAL ERROR: {site_url} failed with unknown error: {str(e)}")
            return False, message

# Пример использования (для локального тестирования)
# async def main():
#     checker = SiteChecker()
#     await checker.check_url("http://example.com")
#     await checker.check_url("http://nonexistentdomain12345.com")

# if __name__ == "__main__":
#     import asyncio
#     asyncio.run(main())