"""Reproduce the demo through the real service without a network or bot."""

import asyncio
import json
from pathlib import Path
from tempfile import TemporaryDirectory

from smartwebtracker.fetcher import WebFetcher
from smartwebtracker.service import DEMO, Monitor, Settings
from smartwebtracker.storage import Store


async def replay() -> None:
    with TemporaryDirectory() as tmp:
        db = Store(Path(tmp) / "demo.sqlite3")
        fetcher = WebFetcher()
        monitor = Monitor(db, fetcher)
        try:
            page = await monitor.add(DEMO, Settings("Расписание занятий"))
            print(page["status"])
            for expected in ["unchanged", "changed", "changed"]:
                monitor.action(page["id"], "advance")
                current = await monitor.check(page["id"])
                if current["status"] != expected:
                    raise RuntimeError(f"Ожидался статус {expected}, получен {current['status']}")
                print(current["status"])
            print(json.dumps(db.history(), ensure_ascii=False, indent=2))
        finally:
            await fetcher.close()
            db.close()


if __name__ == "__main__":
    asyncio.run(replay())
