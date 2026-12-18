"""Запуск единственного экземпляра сервиса на локальном компьютере."""

import argparse
import asyncio
import logging
import os
import re
from collections.abc import AsyncIterator
from dataclasses import dataclass, field
from pathlib import Path

from aiohttp import web

from .bot import Bot
from .fetcher import WebFetcher
from .service import Monitor
from .storage import Store
from .web import create_app


@dataclass(frozen=True)
class Config:
    db: Path
    token: str = field(repr=False)
    owner: int = 0

    @classmethod
    def load(cls, db: Path) -> "Config":
        token = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
        chat = os.environ.get("TELEGRAM_CHAT_ID", "").strip()
        if (token or chat) and (
            not re.fullmatch(r"[0-9]+:[A-Za-z0-9_-]{20,}", token)
            or not re.fullmatch(r"[1-9][0-9]{0,18}", chat)
        ):
            raise ValueError("Для Telegram нужны корректный токен и ID владельца в личном чате.")
        return cls(db, token, int(chat or 0))


def report_exit(task: asyncio.Task[None]) -> None:
    if not task.cancelled() and (error := task.exception()) is not None:
        logging.error("Задача %s остановлена (%s)", task.get_name(), type(error).__name__)


def application(config: Config) -> web.Application:
    db, fetcher = Store(config.db), WebFetcher()
    monitor = Monitor(db, fetcher, telegram=bool(config.token))
    app = create_app(monitor)

    async def background(_: web.Application) -> AsyncIterator[None]:
        tasks = [asyncio.create_task(monitor.run(), name="scheduler")]
        if config.token:
            tasks.append(
                asyncio.create_task(Bot(monitor, config.token, config.owner).run(), name="telegram")
            )
        for task in tasks:
            task.add_done_callback(report_exit)
        try:
            yield
        finally:
            for task in tasks:
                task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)
            await fetcher.close()
            db.close()

    app.cleanup_ctx.append(background)
    return app


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", type=Path, default=Path("data/tracker.sqlite3"))
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--container", action="store_true", help="Только внутри контейнера")
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s %(message)s")
    try:
        config = Config.load(args.db)
    except ValueError as exc:
        parser.error(str(exc))
    web.run_app(
        application(config),
        host="0.0.0.0" if args.container else "127.0.0.1",  # nosec B104
        port=args.port,
        access_log=None,
    )


if __name__ == "__main__":
    main()
