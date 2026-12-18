"""HTTP через реальный порт loopback, Telegram с подменённым транспортом."""

from unittest.mock import AsyncMock

import pytest
from aiohttp.test_utils import TestClient, TestServer

from smartwebtracker.bot import Bot
from smartwebtracker.service import Monitor, Settings
from smartwebtracker.storage import Store
from smartwebtracker.web import create_app


@pytest.fixture
def monitor(tmp_path):
    db = Store(tmp_path / "test.db")
    yield Monitor(db, AsyncMock(), telegram=True)
    db.close()


@pytest.fixture
async def client(monitor):
    async with TestClient(TestServer(create_app(monitor))) as http:
        yield http


HEAD = {"X-SWT": "1"}
DATA = {"url": "demo://schedule", "title": "Расписание", "interval": 1}


async def test_routes(client):
    assert (await client.get("/")).status == 200
    assert (await client.get("/static/app.js")).status == 200
    assert (await client.get("/static/../service.py")).status == 404
    assert (await client.get("/api/state", headers={"Host": "wrong.test"})).status == 403
    assert (await client.post("/api/pages", json=DATA)).status == 403
    assert (
        await client.post("/api/pages", json=DATA, headers={**HEAD, "Origin": "https://wrong.test"})
    ).status == 403

    async def post(path="", data=None):
        return await client.post("/api/pages" + path, headers=HEAD, json=data or {})

    assert (await post(data={"url": "x"})).status == 400
    assert (await post(data=DATA)).status == 200
    assert (await post(data=DATA)).status == 400
    assert (await post("/88/check")).status == 404
    assert (await post("/1/settings", {"title": "Занятия", "interval": 15})).status == 200
    for cmd in ["advance", "check", "advance", "check", "pause"]:
        assert (await post("/1/" + cmd)).status == 200
    state = await (await client.get("/api/state")).json()
    assert state["pages"][0]["active"] is False
    assert state["history"][0]["title"] == "Занятия"
    assert "12:30" in state["history"][0]["changes"][0]["after"]
    assert (await post("/1/resume")).status == 200
    assert (await post("/1/delete")).status == 200


async def test_bot_commands_and_permissions(monitor):
    bot = Bot(monitor, "fake", 987)
    bot.call = AsyncMock()

    async def msg(value, owner=987):
        await bot.handle(
            {
                "message": {
                    "chat": {"id": owner, "type": "private"},
                    "from": {"id": owner},
                    "text": value,
                }
            }
        )

    await msg("/add demo://schedule", 123)
    bot.call.assert_not_called()
    for command in [
        "/start",
        "/help",
        "/list",
        "/history",
        "/check 99",
        "/add demo://schedule | Занятия",
        "/settings 1 5 0.8 Python",
        "/pause 1",
    ]:
        await msg(command)
    assert not monitor.db.page(1)["active"]
    assert monitor.db.page(1)["interests"] == "Python"
    await bot.handle(
        {
            "callback_query": {
                "data": "/resume 1",
                "id": "a",
                "from": {"id": 987},
                "message": {"chat": {"id": 987, "type": "private"}},
            }
        }
    )
    assert monitor.db.page(1)["active"]
    monitor.action(1, "advance")
    monitor.action(1, "advance")
    await msg("/check 1")
    assert monitor.db.pending()
    await msg("/history 1")
    assert "12:30" in bot.call.call_args.kwargs["text"]
    bot.call.side_effect = TimeoutError()
    with pytest.raises(TimeoutError):
        await bot.deliver()
    assert monitor.db.pending()
    bot.call.side_effect = None
    await bot.deliver()
    assert not monitor.db.pending()
    await msg("/remove 1")
    assert not monitor.db.pages()


async def test_queue_disabled(monitor):
    monitor.telegram = False
    await monitor.add("demo://schedule", Settings("Расписание"))
    for _ in range(2):
        monitor.action(1, "advance")
    await monitor.check(1)
    assert monitor.db.history()
    assert not monitor.db.pending()


async def test_bad_charset_and_unknown_history(client, monitor):
    response = await client.post(
        "/api/pages",
        headers={**HEAD, "Content-Type": "application/json; charset=not-a-charset"},
        data=b"{}",
    )
    assert response.status == 400
    assert (await response.json())["error"]
    response = await client.post(
        "/api/pages", headers={**HEAD, "Content-Type": "application/json"}, data=b"{"
    )
    assert "JSON" in (await response.json())["error"]
    bot = Bot(monitor, "fake", 987)
    bot.call = AsyncMock()
    await bot.handle(
        {
            "message": {
                "chat": {"id": 987, "type": "private"},
                "from": {"id": 987},
                "text": "/history 999",
            }
        }
    )
    assert "не найдена" in bot.call.call_args.kwargs["text"]


async def test_lifecycle_and_config(monkeypatch, tmp_path):
    from smartwebtracker.__main__ import Config, application

    monkeypatch.delenv("TELEGRAM_CHAT_ID", raising=False)
    monkeypatch.delenv("TELEGRAM_BOT_TOKEN", raising=False)
    config = Config.load(tmp_path / "life.db")
    async with TestClient(TestServer(application(config))) as http:
        assert not (await (await http.get("/api/state")).json())["telegram"]
    monkeypatch.setenv("TELEGRAM_CHAT_ID", "123")
    with pytest.raises(ValueError):
        Config.load(config.db)
    value = "123:" + "A" * 25
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", value)
    assert value not in repr(Config.load(config.db))


async def test_bot_invalid_command_and_callbacks(monitor):
    bot = Bot(monitor, "fake", 987)
    bot.call = AsyncMock()
    for command in ["/add", "/settings", "/check abc", "/other", "/settings 1 x x"]:
        await bot.handle(
            {
                "message": {
                    "chat": {"id": 987, "type": "private"},
                    "from": {"id": 987},
                    "text": command,
                }
            }
        )
    assert bot.call.await_count == 5
    await monitor.add("demo://schedule", Settings("Пары"))
    await bot._command("/list")
    assert (
        bot.call.call_args.kwargs["reply_markup"]["inline_keyboard"][0][0]["callback_data"]
        == "/check 1"
    )
    await bot._command("/history")
    assert "ещё нет" in bot.call.call_args.kwargs["text"]


async def test_bot_polling_over_local_http(monitor):
    """Настоящие запросы aiohttp к отдельному тестовому серверу вместо Telegram."""
    import asyncio

    from aiohttp import web

    trace = []
    sent = asyncio.Event()
    release = asyncio.Event()

    async def api(request):
        method = request.match_info["method"]
        data = await request.json()
        trace.append((method, data))
        if method == "getUpdates" and data["offset"] == 0:
            return web.json_response(
                {
                    "ok": True,
                    "result": [
                        {
                            "update_id": 41,
                            "message": {
                                "from": {"id": 987},
                                "chat": {"type": "private", "id": 987},
                                "text": "/start",
                            },
                        }
                    ],
                }
            )
        if method == "sendMessage":
            return web.json_response({"ok": True, "result": {"message_id": 123}})
        if method == "getUpdates":
            sent.set()
            await release.wait()
            return web.json_response({"ok": True, "result": []})
        return web.json_response({"ok": False}, status=403)

    app = web.Application()
    app.router.add_post("/{method}", api)
    async with TestServer(app) as server:
        bot = Bot(monitor, "fake", 987)
        bot._url = str(server.make_url("/"))
        task = asyncio.create_task(bot.run())
        try:
            await asyncio.wait_for(sent.wait(), 4)
            assert trace[1][0] == "sendMessage" and trace[1][1]["chat_id"] == 987
            assert trace[2][1]["offset"] == 42
            with pytest.raises(RuntimeError):
                await bot.call("denied")
        finally:
            task.cancel()
            release.set()
            await asyncio.gather(task, return_exceptions=True)
        assert bot.session.closed
