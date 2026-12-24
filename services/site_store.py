#!/usr/bin/env python
import json
import os

# Путь к файлу с данными. В Docker задаётся через переменную окружения,
# чтобы файл лежал на volume и не терялся при пересборке образа.
SITES_FILE = os.getenv("SITES_FILE", "sites.json")

# Сколько неудач подряд считаем "сайт сломан".
MAX_FAILS = 3

# Таймаут проверки по умолчанию (секунды).
DEFAULT_TIMEOUT = 15

class SiteStore:
    """
    Хранилище состояния бота в JSON-файле.

    Структура файла:
    {
        "sites":   {"https://a.ru": {"fails": 0}, ...},   # активные сайты
        "broken":  {"https://b.ru": {"fails": 10}, ...},  # сломанные (не проверяются)
        "timeout": 10                                     # таймаут проверки, сек
    }

    Класс синхронный: все операции с диском быстрые и вызываются
    из async-кода без блокировки (файл маленький).
    """

    def __init__(self, path: str = SITES_FILE):
        self.path = path
        # Загружаем состояние при создании; если файла нет — пустая структура.
        self._data = self._load()

    # ------------------------------------------------------------------
    # Загрузка / сохранение
    # ------------------------------------------------------------------
    def _load(self) -> dict:
        """Читает JSON с диска. При отсутствии/битом файле возвращает пустую структуру."""
        if not os.path.exists(self.path):
            return {"sites": {}, "broken": {}, "timeout": DEFAULT_TIMEOUT}
        try:
            with open(self.path, "r", encoding="utf-8") as f:
                data = json.load(f)

            # Миграция со старого формата: раньше файл был просто списком URL.
            if isinstance(data, list):
                return {
                    "sites": {u: {"fails": 0} for u in data},
                    "broken": {},
                    "timeout": DEFAULT_TIMEOUT,
                }

            # На случай, если в файле не хватает ключей (например, после ручной правки).
            data.setdefault("sites", {})
            data.setdefault("broken", {})
            data.setdefault("timeout", DEFAULT_TIMEOUT)
            return data
        except (json.JSONDecodeError, OSError):
            # Битый JSON или нет прав на чтение — стартуем с чистого состояния.
            return {"sites": {}, "broken": {}, "timeout": DEFAULT_TIMEOUT}

    def _save(self) -> None:
        """Атомарно сохраняет состояние в файл."""
        with open(self.path, "w", encoding="utf-8") as f:
            json.dump(self._data, f, ensure_ascii=False, indent=2)

    # ------------------------------------------------------------------
    # Управление списком сайтов
    # ------------------------------------------------------------------
    def add(self, url: str) -> bool:
        """
        Добавляет сайт в активные.
        Возвращает False, если сайт уже есть в активных или в сломанных.
        """
        if url in self._data["sites"] or url in self._data["broken"]:
            return False
        self._data["sites"][url] = {"fails": 0}
        self._save()
        return True

    def remove(self, url: str) -> bool:
        """
        Удаляет сайт полностью — и из активных, и из сломанных.
        Возвращает False, если сайта нигде нет.
        """
        removed = False
        if url in self._data["sites"]:
            del self._data["sites"][url]
            removed = True
        if url in self._data["broken"]:
            del self._data["broken"][url]
            removed = True
        if removed:
            self._save()
        return removed

    def restore(self, url: str) -> bool:
        """
        Возвращает сайт из сломанных в активные со сбросом счётчика неудач.
        Возвращает False, если сайта в сломанных нет.
        """
        if url not in self._data["broken"]:
            return False
        del self._data["broken"][url]
        self._data["sites"][url] = {"fails": 0}
        self._save()
        return True

    def list_active(self) -> list[str]:
        """Список URL активных сайтов (тех, что реально проверяются)."""
        return list(self._data["sites"].keys())

    def list_broken(self) -> list[str]:
        """Список URL сломанных сайтов (исключены из проверки до оживления)."""
        return list(self._data["broken"].keys())

    # ------------------------------------------------------------------
    # Учёт неудач
    # ------------------------------------------------------------------
    def record_success(self, url: str) -> None:
        """
        Сайт ответил успешно — сбрасываем счётчик неудач.
        Файл пишем только если счётчик был ненулевым (экономия I/O).
        """
        if url in self._data["sites"] and self._data["sites"][url]["fails"] != 0:
            self._data["sites"][url]["fails"] = 0
            self._save()

    def record_failure(self, url: str) -> int:
        """
        Сайт не ответил — увеличиваем счётчик неудач.
        Возвращает новое значение счётчика.
        Если достигли MAX_FAILS — переносим сайт в broken.
        """
        if url not in self._data["sites"]:
            return 0
        self._data["sites"][url]["fails"] += 1
        fails = self._data["sites"][url]["fails"]
        if fails >= MAX_FAILS:
            # Переносим запись целиком (вместе с fails), чтобы было видно,
            # с каким счётчиком сайт попал в сломанные.
            self._data["broken"][url] = self._data["sites"].pop(url)
        self._save()
        return fails

    # ------------------------------------------------------------------
    # Ежедневное оживление
    # ------------------------------------------------------------------
    def revive_broken(self) -> list[str]:
        """
        Переносит ВСЕ сломанные сайты обратно в активные со сбросом счётчика.
        Возвращает список оживлённых URL (для уведомления в чат).
        Вызывается раз в сутки из revive_job.
        """
        revived = list(self._data["broken"].keys())
        for url in revived:
            self._data["sites"][url] = {"fails": 0}
        self._data["broken"] = {}
        if revived:
            self._save()
        return revived

    # ------------------------------------------------------------------
    # Настройка таймаута
    # ------------------------------------------------------------------
    def get_timeout(self) -> int:
        """Текущий таймаут проверки в секундах."""
        return int(self._data.get("timeout", DEFAULT_TIMEOUT))

    def set_timeout(self, seconds: int) -> None:
        """Устанавливает таймаут проверки (секунды)."""
        self._data["timeout"] = int(seconds)
        self._save()
