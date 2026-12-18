"""Проверки на настоящей временной БД без запросов к внешним ресурсам."""

import asyncio
from datetime import UTC, datetime, timedelta
from unittest.mock import AsyncMock

import pytest

from smartwebtracker.fetcher import FetchError
from smartwebtracker.service import Monitor, Settings
from smartwebtracker.storage import Store


@pytest.fixture
def monitor(tmp_path):
    db = Store(tmp_path / "test.db")
    now = datetime(2026, 9, 1, tzinfo=UTC)
    m = Monitor(db, AsyncMock(), clock=lambda: now)
    yield m
    db.close()


async def test_demo_cycle_and_restart(monitor, tmp_path):
    m = monitor
    page = await m.add("demo://schedule", Settings("Расписание"))
    pid = page["id"]
    assert page["status"] == "baseline"
    assert not m.db.history()
    for expected in ["unchanged", "changed", "changed"]:
        m.action(pid, "advance")
        result = await m.check(pid)
        assert result["status"] == expected
    assert len(m.db.history()[0]["changes"]) == 2
    assert "12:30" in m.db.history()[1]["summary"]
    assert "10:00" in m.db.history()[1]["summary"]
    m.fetcher.fetch.assert_not_awaited()
    other = Store(tmp_path / "test.db")
    try:
        assert len(other.history()) == 2
        assert other.page(pid)["checks"] == 4
        m.action(pid, "delete")
        assert other.history() == []
        with pytest.raises(KeyError):
            other.page(pid)
    finally:
        other.close()


async def test_due_pause_settings_and_manual(monitor):
    m = monitor
    page = await m.add("demo://schedule", Settings("Пары", 1))
    pid = page["id"]
    await m.tick()
    assert m.db.page(pid)["checks"] == 1
    m.action(pid, "pause")
    later = m.clock() + timedelta(minutes=2)
    m.clock = lambda: later
    await m.tick()
    assert m.db.page(pid)["checks"] == 1
    assert not (await m.check(pid))["active"]
    m.action(pid, "settings", Settings("Новая", 3, "спорт", 0.3))
    assert m.db.page(pid)["interval"] == 3
    m.action(pid, "resume")
    await m.tick()
    assert m.db.page(pid)["checks"] == 3
    m.action(pid, "advance")
    m.action(pid, "advance")
    assert (await m.check(pid))["status"] == "filtered"
    assert not m.db.history()
    assert (await m.check(pid))["status"] == "unchanged"


async def test_outage_and_recovery(monitor):
    m = monitor
    m.fetcher.fetch.side_effect = [
        "<p>Цена 100 ₽</p>",
        FetchError("HTTP 503"),
        "",
        "<p>Цена 105 ₽</p>",
    ]
    pid = (await m.add("https://example.org", Settings("Цена")))["id"]
    assert "503" in (await m.check(pid))["error"]
    assert (await m.check(pid))["status"] == "error"
    assert (await m.check(pid))["status"] == "changed"
    assert "100" in m.db.history()[0]["summary"]
    with pytest.raises(ValueError):
        await m.add("https://example.org", Settings("Повтор"))
    with pytest.raises(ValueError):
        m.action(pid, "advance")


async def test_inflight_guard(monitor):
    m = monitor
    wait = asyncio.Event()
    entered = asyncio.Event()

    async def download(url):
        entered.set()
        await wait.wait()
        return "<p>Событие</p>"

    m.fetcher.fetch.side_effect = download
    task = asyncio.create_task(m.add("https://example.org", Settings("Афиша")))
    await entered.wait()
    with pytest.raises(ValueError):
        await m.check(1)
    with pytest.raises(ValueError):
        m.action(1, "delete")
    await m.tick()
    wait.set()
    assert (await task)["checks"] == 1


@pytest.mark.parametrize(
    "data",
    [
        {"title": ""},
        {"interval": True},
        {"sensitivity": float("nan")},
        {"interval": 0},
        {"interval": 10081},
        {"interests": ["a"]},
        {"title": "a" * 101},
    ],
)
def test_invalid_settings(data):
    with pytest.raises(ValueError):
        Settings(**{"title": "Страница", **data})


@pytest.mark.parametrize(
    "url",
    [
        "demo://other",
        "demo://schedule/../etc",
        "file:///tmp/x",
        "http://localhost",
        "https://127.0.0.1/",
    ],
)
async def test_invalid_source(monitor, url):
    with pytest.raises(ValueError):
        await monitor.add(url, Settings("Страница"))
    assert not monitor.db.pages()
