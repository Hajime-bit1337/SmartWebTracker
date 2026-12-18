"""Изолированные серверы для браузерного теста. Рабочая БД и токены не нужны."""

import asyncio
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

from aiohttp import web
from showcase import populate

from smartwebtracker.__main__ import Config, application


async def serve(path: Path) -> tuple[web.AppRunner, str]:
    runner = web.AppRunner(application(Config(path, "")), access_log=None)
    await runner.setup()
    await web.TCPSite(runner, "127.0.0.1", 0).start()
    return runner, f"http://127.0.0.1:{runner.addresses[0][1]}"


async def run() -> int:
    with TemporaryDirectory() as directory:
        path = Path(directory)
        await populate(path / "populated.db")
        empty, demo = await serve(path / "empty.db")
        filled, showcase = await serve(path / "populated.db")
        try:
            process = await asyncio.create_subprocess_exec(
                "node", "scripts/browser.cjs", demo, showcase, *sys.argv[1:]
            )
            return await process.wait()
        finally:
            await empty.cleanup()
            await filled.cleanup()


if __name__ == "__main__":
    sys.exit(asyncio.run(run()))
