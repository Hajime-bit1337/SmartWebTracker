"""Заполненный обзор из реальных локальных проверок в отдельной временной базе."""

import argparse
import asyncio
from pathlib import Path
from tempfile import TemporaryDirectory

from aiohttp import web

from smartwebtracker.__main__ import Config, application
from smartwebtracker.fetcher import WebFetcher
from smartwebtracker.service import Monitor, Settings
from smartwebtracker.storage import Store

SOURCES = {
    "docs": Settings("Документация библиотеки", 180),
    "faculty": Settings("Новости факультета", 30),
    "catalog": Settings("Каталог учебников", 120, "цена"),
    "schedule": Settings("Расписание занятий", 60),
}


async def populate(path: Path) -> None:
    """Сначала сохранить базы сравнения, затем по очереди менять источники."""
    db = Store(path)
    fetcher = WebFetcher()
    monitor = Monitor(db, fetcher)
    try:
        ids = {}
        for slug, settings in SOURCES.items():
            row = await monitor.add("demo://" + slug, settings)
            ids[slug] = row["id"]
        transitions = {"docs": (1, 3), "faculty": (0, 3, 5), "catalog": (4,), "schedule": (2, 5)}
        for cycle in range(6):
            for slug, pid in ids.items():
                if cycle in transitions[slug]:
                    monitor.action(pid, "advance")
                await monitor.check(pid)
        monitor.action(ids["catalog"], "advance")
        await monitor.check(ids["catalog"])
    finally:
        db.close()
        await fetcher.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=8765)
    args = parser.parse_args()
    with TemporaryDirectory(prefix="swt-overview-") as directory:
        path = Path(directory) / "showcase.sqlite3"
        asyncio.run(populate(path))
        web.run_app(
            application(Config(path, "")), host="127.0.0.1", port=args.port, access_log=None
        )
