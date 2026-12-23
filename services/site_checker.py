import aiohttp
import logging

logging.basicConfig(level=logging.INFO)

class SiteChecker:
    """
    Service class responsible for checking website availability asynchronously.
    """

    async def check_url(self, url: str, timeout: int = 10) -> tuple[bool, str]:
        """
        Performs an HTTP GET request to the given URL.

        Returns:
            Tuple[bool, str]: (is_available, message)
        """
        try:
            async with aiohttp.ClientSession() as session:
                async with session.get(url, timeout=aiohttp.ClientTimeout(total=timeout)) as resp:
                    if resp.status < 400:
                        return True, f"✅ {url} доступен ({resp.status})"
                    return False, f"⚠️ {url} ответил ({resp.status})"

        except aiohttp.ClientError as e:
            error_type = type(e).__name__
            message = f"Ошибка при проверке сайта {url} (HTTP Client Error): {error_type}: {str(e)}"
            logging.error(f"ERROR: {url} failed with {error_type}: {e}")
            return False, message
        except Exception as e:
            # Перехват других непредвиденных ошибок
            logging.error(f"CRITICAL ERROR: {url} failed with unknown error: {str(e)}")
            return False, f"❌ {url} недоступен: {e}"

# Пример использования (для локального тестирования)
# async def main():
#     checker = SiteChecker()
#     await checker.check_url("http://example.com")
#     await checker.check_url("http://nonexistentdomain12345.com")

# if __name__ == "__main__":
#     import asyncio
#     asyncio.run(main())