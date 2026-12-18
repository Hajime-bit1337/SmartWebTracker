"""Общий сценарий проверки для расписания, HTTP и Telegram."""

import asyncio
import hashlib
import logging
from collections.abc import Callable
from dataclasses import asdict, dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from time import perf_counter_ns
from typing import Protocol

from .analysis import compare, summarize
from .extractor import extract
from .fetcher import FetchError, validate_url
from .storage import Row, Store

DEMO = "demo://schedule"
DEMOS = {
    DEMO: "schedule",
    "demo://catalog": "catalog",
    "demo://faculty": "faculty",
    "demo://docs": "docs",
}
FIXTURES = Path(__file__).with_name("fixtures")
LOG = logging.getLogger(__name__)


class Fetcher(Protocol):
    async def fetch(self, url: str) -> str: ...


def utc_now() -> datetime:
    return datetime.now(UTC)


def _validate_text(value: str, limit: int) -> None:
    if (
        not isinstance(value, str)
        or len(value) > limit
        or any(not c.isprintable() and c != "\u00a0" for c in value)
    ):
        raise ValueError(f"Недопустимый текст, максимум {limit} символов.")


def _validate_monitoring(interval: int, sensitivity: float, interests: str) -> None:
    _validate_text(interests, 250)
    if type(interval) is not int or not 1 <= interval <= 10080:
        raise ValueError("Интервал должен составлять от 1 до 10 080 целых минут.")
    if type(sensitivity) not in (int, float) or not 0 <= sensitivity <= 1:
        raise ValueError("Чувствительность должна быть от 0 до 1.")


@dataclass(frozen=True)
class Settings:
    title: str
    interval: int = 60
    interests: str = ""
    sensitivity: float = 0.5

    def __post_init__(self) -> None:
        _validate_text(self.title, 100)
        if not self.title.strip():
            raise ValueError("Укажите название страницы.")
        _validate_monitoring(self.interval, self.sensitivity, self.interests)


@dataclass(frozen=True)
class Preferences:
    """Полный набор настроек владельца, доступных через локальную панель."""

    interval: int
    sensitivity: float
    interests: str
    notifications: bool

    def __post_init__(self) -> None:
        _validate_monitoring(self.interval, self.sensitivity, self.interests)
        if type(self.notifications) is not bool:
            raise ValueError("Настройка уведомлений должна быть логической.")


class Monitor:
    """Все изменения страницы сериализуются в пределах одного цикла событий."""

    def __init__(
        self,
        db: Store,
        fetcher: Fetcher,
        *,
        clock: Callable[[], datetime] = utc_now,
        telegram: bool = False,
    ):
        self.db = db
        self.fetcher = fetcher
        self.clock = clock
        self.telegram = telegram
        self.busy: set[int] = set()
        self.slots = asyncio.Semaphore(4)

    def configure(self, preferences: Preferences) -> None:
        self.db.save_settings(asdict(preferences))

    def new_settings(self, fields: Row) -> Settings:
        """При добавлении через любой интерфейс явные поля имеют приоритет."""
        defaults = self.db.settings()
        del defaults["notifications"]
        return Settings(**(defaults | fields))

    def notifications_enabled(self) -> bool:
        return self.telegram and bool(self.db.settings()["notifications"])

    async def add(self, url: str, settings: Settings) -> Row:
        if not isinstance(url, str) or not 1 <= len(url) <= 2048:
            raise ValueError("Неверная длина адреса.")
        if url not in DEMOS:
            url = validate_url(url)
        pid = self.db.create(url, asdict(settings), self.clock().isoformat())
        return await self.check(pid)

    def _available(self, pid: int) -> Row:
        if pid in self.busy:
            raise ValueError("Страница уже проверяется. Дождитесь результата.")
        return self.db.page(pid)

    def action(self, pid: int, name: str, settings: Settings | None = None) -> None:
        page = self._available(pid)
        if name not in ("advance", "delete", "settings", "pause", "resume"):
            raise ValueError("Неизвестная операция.")
        if name == "advance" and page["url"] not in DEMOS:
            raise ValueError("Менять можно только демонстрационную страницу.")
        if name == "settings" and settings is None:
            raise ValueError("Не заданы настройки.")
        when = self.clock()
        if settings:
            when += timedelta(minutes=settings.interval)
        self.db.update(pid, name, when.isoformat(), asdict(settings) if settings else {})

    async def check(self, pid: int) -> Row:
        page = self._available(pid)
        self.busy.add(pid)
        try:
            async with self.slots:
                started = perf_counter_ns()
                try:
                    if page["url"] in DEMOS:
                        path = FIXTURES / f"{DEMOS[page['url']]}-{int(page['stage'])}.html"
                        html = path.read_text(encoding="utf-8")
                    else:
                        html = await self.fetcher.fetch(page["url"])
                    body = await asyncio.to_thread(extract, html)
                    if not body.strip():
                        raise ValueError("Страница не содержит доступного текста.")
                    await self._process(page, body, started)
                except (FetchError, ValueError, TimeoutError, OSError) as exc:
                    now = self.clock()
                    error = (
                        str(exc)
                        if isinstance(exc, (FetchError, ValueError))
                        else "Источник недоступен."
                    )
                    self.db.record(
                        page,
                        now.isoformat(),
                        (now + timedelta(minutes=page["interval"])).isoformat(),
                        "error",
                        duration_ms=(perf_counter_ns() - started) / 1_000_000,
                        error=error[:300],
                    )
                    LOG.warning("Ошибка источника id=%d (%s)", pid, type(exc).__name__)
                return self.db.page(pid)
        finally:
            self.busy.discard(pid)

    async def _process(self, page: Row, body: str, started: int) -> None:
        snapshot = self.db.latest(page["id"])
        digest = hashlib.sha256(body.encode()).hexdigest()
        status = "baseline"
        changes = []
        if snapshot and snapshot["digest"] == digest:
            status = "unchanged"
        elif snapshot:
            changes = await asyncio.to_thread(
                compare, snapshot["body"], body, page["interests"], page["sensitivity"]
            )
            status = "changed" if changes else "filtered"
        now = self.clock()
        stamp = now.isoformat()
        summary = summarize(page["title"], page["url"], stamp, changes) if changes else ""
        self.db.record(
            page,
            stamp,
            (now + timedelta(minutes=page["interval"])).isoformat(),
            status,
            duration_ms=(perf_counter_ns() - started) / 1_000_000,
            digest=digest,
            body=body,
            summary=summary,
            changes=[asdict(c) for c in changes],
            pending=bool(changes) and self.notifications_enabled(),
        )
        LOG.info("Проверка id=%d статус=%s", page["id"], status)

    async def tick(self) -> None:
        due = self.db.due(self.clock().isoformat())
        results = await asyncio.gather(
            *(self.check(i) for i in due if i not in self.busy), return_exceptions=True
        )
        for result in results:
            if isinstance(result, Exception):
                LOG.error("Не удалось выполнить задачу (%s)", type(result).__name__)

    async def run(self) -> None:
        """Срок отсчитывается от завершения. Пропущенные интервалы не дублируются."""
        while True:
            await self.tick()
            await asyncio.sleep(2)
