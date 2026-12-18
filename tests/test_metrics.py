"""Интеграционные проверки журнала, миграции, настроек и листания истории."""

import sqlite3
from collections.abc import AsyncIterator, Iterator
from datetime import UTC, datetime
from pathlib import Path
from unittest.mock import AsyncMock

import pytest
from aiohttp.test_utils import TestClient, TestServer

from smartwebtracker import service
from smartwebtracker.bot import Bot
from smartwebtracker.fetcher import FetchError
from smartwebtracker.service import Monitor, Settings
from smartwebtracker.storage import Store
from smartwebtracker.web import STATIC, create_app

HEAD = {"X-SWT": "1"}
DEFAULTS = {"interval": 60, "sensitivity": 0.5, "interests": "", "notifications": True}
CUSTOM = {"interval": 23, "sensitivity": 0.8, "interests": "Python", "notifications": False}
NOW = datetime(2026, 12, 17, tzinfo=UTC)


@pytest.fixture
def monitor(tmp_path: Path) -> Iterator[Monitor]:
    db = Store(tmp_path / "tracker.db")
    try:
        yield Monitor(db, AsyncMock(), telegram=True, clock=lambda: NOW)
    finally:
        db.close()


@pytest.fixture
async def client(monitor: Monitor) -> AsyncIterator[TestClient]:
    async with TestClient(TestServer(create_app(monitor))) as http:
        yield http


async def test_empty_state_and_local_settings_permissions(client: TestClient) -> None:
    data = await (await client.get("/api/state")).json()
    assert data["settings"] == DEFAULTS
    assert data["pending"] == 0
    assert data["analytics"] == {
        "checks": 0,
        "changed": 0,
        "error": 0,
        "filtered": 0,
        "baseline": 0,
        "unchanged": 0,
        "avg_ms": None,
        "recent": [],
        "by_page": [],
    }
    for headers in [
        {},
        {**HEAD, "Origin": "https://other.invalid"},
        {**HEAD, "Host": "other.invalid"},
        {**HEAD, "Sec-Fetch-Site": "cross-site"},
    ]:
        response = await client.post("/api/settings", json=CUSTOM, headers=headers)
        assert response.status == 403
    assert (await (await client.get("/api/state")).json())["settings"] == DEFAULTS


@pytest.mark.parametrize(
    "data",
    [
        {},
        [],
        {"notifications": True},
        {**CUSTOM, "interval": True},
        {**CUSTOM, "interval": 10081},
        {**CUSTOM, "sensitivity": -1},
        {**CUSTOM, "sensitivity": True},
        {**CUSTOM, "interests": "a\n"},
        {**CUSTOM, "interests": "a" * 251},
        {**CUSTOM, "notifications": 1},
        {**CUSTOM, "notifications": "true"},
        {**CUSTOM, "TELEGRAM_BOT_TOKEN": "should-not-be-stored"},
    ],
)
async def test_invalid_defaults_do_not_mutate_settings(client: TestClient, data: object) -> None:
    response = await client.post("/api/settings", json=data, headers=HEAD)
    assert response.status == 400
    assert (await response.json())["error"]
    assert (await (await client.get("/api/state")).json())["settings"] == DEFAULTS


async def test_persistent_defaults_for_bot_and_browser(
    client: TestClient, monitor: Monitor, tmp_path: Path
) -> None:
    first = await monitor.add("demo://schedule", Settings("Исходная"))
    assert (await client.post("/api/settings", json=CUSTOM, headers=HEAD)).status == 200
    assert monitor.db.page(first["id"])["interval"] == DEFAULTS["interval"]
    bot = Bot(monitor, "fake", 7)
    bot.call = AsyncMock()
    await bot._command("/add demo://catalog | Каталог")
    response = await client.post(
        "/api/pages",
        headers=HEAD,
        json={"url": "demo://faculty", "title": "Новости", "interval": 37},
    )
    assert response.status == 200
    state = await (await client.get("/api/state")).json()
    assert state["settings"] == CUSTOM
    faculty, catalog, _ = state["pages"]
    assert faculty["interval"] == 37 and catalog["interval"] == 23
    for page in [faculty, catalog]:
        assert (page["interests"], page["sensitivity"]) == ("Python", 0.8)
    reopened = Store(tmp_path / "tracker.db")
    try:
        assert reopened.settings() == CUSTOM
    finally:
        reopened.close()


async def test_all_outcomes_and_weighted_average(
    monitor: Monitor, client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Each start/end pair is deterministic, including the failed attempt.
    ticks = iter([0, 1000000, 0, 2000000, 0, 3000000, 0, 4000000, 0, 5000000, 0, 9000000])
    monkeypatch.setattr(service, "perf_counter_ns", lambda: next(ticks))
    monitor.fetcher.fetch.side_effect = [
        "<p>Курс Python 1</p>",
        "<p>Курс Python 1</p>",
        "<p>Курс Python 1</p><p>Другое</p>",
        "<p>Курс Python 2</p><p>Другое</p>",
        FetchError("HTTP 503"),
        "<p>Другая страница</p>",
    ]
    pid = (await monitor.add("https://example.org/a", Settings("Курс", interests="Python")))["id"]
    for _ in range(4):
        await monitor.check(pid)
    second = await monitor.add("https://example.org/b", Settings("Новости"))
    metrics = (await (await client.get("/api/state")).json())["analytics"]
    assert metrics["checks"] == 6 and metrics["avg_ms"] == pytest.approx(4.0)
    assert [metrics[k] for k in ("baseline", "changed", "error", "unchanged", "filtered")] == [
        2,
        1,
        1,
        1,
        1,
    ]
    by_page = {entry["page_id"]: entry for entry in metrics["by_page"]}
    assert by_page[pid]["avg_ms"] == 3 and by_page[second["id"]]["avg_ms"] == 9
    assert metrics["recent"][0] == {
        "id": 6,
        "page_id": second["id"],
        "title": "Новости",
        "status": "baseline",
        "duration_ms": 9,
        "checked_at": NOW.isoformat(),
    }
    assert [row["duration_ms"] for row in metrics["recent"]] == [9, 5, 4, 3, 2, 1]
    monitor.action(pid, "delete")
    after = monitor.db.analytics()
    assert after["checks"] == 1 and after["avg_ms"] == 9
    assert len(after["recent"]) == len(after["by_page"]) == 1
    assert monitor.db.pending_count() == 0


async def test_pause_resume_delivery_and_no_retroactive_messages(
    monitor: Monitor, client: TestClient
) -> None:
    await monitor.add("demo://schedule", Settings("Расписание"))
    for _ in range(2):
        monitor.action(1, "advance")
    await monitor.check(1)
    assert (await (await client.get("/api/state")).json())["pending"] == 1
    await client.post("/api/settings", json=CUSTOM, headers=HEAD)
    monitor.action(1, "advance")
    await monitor.check(1)
    assert len(monitor.db.history()) == 2 and monitor.db.pending_count() == 1
    bot = Bot(monitor, "fake", 42)
    bot.send = AsyncMock()
    await bot.deliver()
    bot.send.assert_not_awaited()
    await client.post("/api/settings", json=DEFAULTS, headers=HEAD)
    monitor.telegram = False
    await bot.deliver()
    bot.send.assert_not_awaited()
    assert monitor.db.pending_count() == 1
    monitor.telegram = True
    await bot.deliver()
    bot.send.assert_awaited_once_with(monitor.db.history()[-1]["summary"])
    assert monitor.db.pending_count() == 0


async def test_history_cursor_and_untruncated_metrics(monitor: Monitor, client: TestClient) -> None:
    page = await monitor.add("demo://schedule", Settings("История"))
    for i in range(103):
        monitor.db.record(
            page,
            NOW.isoformat(),
            NOW.isoformat(),
            "changed",
            duration_ms=i + 1,
            body=f"Версия {i}",
            summary=str(i),
            changes=[{"after": str(i)}],
            pending=True,
        )
    state = await (await client.get("/api/state")).json()
    assert len(state["history"]) == 100
    assert state["pending"] == state["analytics"]["changed"] == 103
    assert len(state["analytics"]["recent"]) == 60
    assert state["analytics"]["checks"] == 104
    cursor = state["history"][-1]["id"]
    assert (await (await client.get("/api/history")).json())["history"] == state["history"]
    older = await (await client.get(f"/api/history?before={cursor}")).json()
    assert [event["id"] for event in older["history"]] == [3, 2, 1]
    assert await (await client.get("/api/history?before=1")).json() == {"history": []}
    for invalid in ("", "0", "-1", "1.5", "1&before=2", str(2**63), "1%20OR%201"):
        assert (await client.get(f"/api/history?before={invalid}")).status == 400


async def test_previous_database_upgrade_does_not_invent_observations(tmp_path: Path) -> None:
    path = tmp_path / "old.db"
    db = sqlite3.connect(path)
    db.executescript("""
        CREATE TABLE pages (
            id INTEGER PRIMARY KEY AUTOINCREMENT, title TEXT NOT NULL, url TEXT UNIQUE NOT NULL,
            interval INTEGER NOT NULL, interests TEXT NOT NULL, sensitivity REAL NOT NULL,
            active INTEGER NOT NULL DEFAULT 1, stage INTEGER NOT NULL DEFAULT 0,
            checked_at TEXT, next_at TEXT NOT NULL, status TEXT NOT NULL DEFAULT 'new',
            error TEXT NOT NULL DEFAULT '', checks INTEGER NOT NULL DEFAULT 0);
        INSERT INTO pages (title,url,interval,interests,sensitivity,next_at,status,checks)
        VALUES ('Расписание','demo://schedule',60,'',0.5,'2026-01-01','unchanged',23);
        CREATE TABLE snapshots (page_id INTEGER PRIMARY KEY REFERENCES pages(id) ON DELETE CASCADE,
            digest TEXT NOT NULL, body TEXT NOT NULL, captured_at TEXT NOT NULL);
        INSERT INTO snapshots VALUES (1,'oldhash','Старая версия','2026-01-01');
        CREATE TABLE events (id INTEGER PRIMARY KEY AUTOINCREMENT,
            page_id INTEGER NOT NULL REFERENCES pages(id) ON DELETE CASCADE,
            title TEXT NOT NULL, created_at TEXT NOT NULL, summary TEXT NOT NULL,
            changes TEXT NOT NULL, pending INTEGER NOT NULL DEFAULT 0);
        INSERT INTO events VALUES (1,1,'Расписание','2026-01-01','Сохранённая правка','[]',1);
    """)
    db.close()
    store = Store(path)
    try:
        assert store.settings() == DEFAULTS
        assert store.analytics()["checks"] == 0
        assert store.analytics()["by_page"][0]["avg_ms"] is None
        assert store.latest(1)["body"] == "Старая версия"
        assert store.pending_count() == 1 and store.history()[0]["summary"] == "Сохранённая правка"
        await Monitor(store, AsyncMock()).check(1)
    finally:
        store.close()
    upgraded = Store(path)
    try:
        assert upgraded.page(1)["checks"] == 24
        assert upgraded.analytics()["checks"] == 1
        assert upgraded.analytics()["avg_ms"] > 0
        assert len(upgraded.history()) == 2
        assert list(upgraded.conn.execute("PRAGMA foreign_key_check")) == []
    finally:
        upgraded.close()


async def test_failed_write_rolls_back_everything(monitor: Monitor) -> None:
    page = await monitor.add("demo://schedule", Settings("Снимок"))
    previous = monitor.db.latest(page["id"])
    monitor.db.conn.execute(
        """CREATE TRIGGER reject_event BEFORE INSERT ON events
           BEGIN SELECT RAISE(FAIL, 'test rejection'); END;"""
    )
    for _ in range(2):
        monitor.action(page["id"], "advance")
    with pytest.raises(sqlite3.IntegrityError):
        await monitor.check(page["id"])
    assert monitor.db.latest(page["id"]) == previous
    assert monitor.db.analytics()["checks"] == monitor.db.page(page["id"])["checks"] == 1
    assert not monitor.db.history()


@pytest.mark.parametrize(
    ("name", "interests", "first_change"),
    [
        ("schedule", "", "unchanged"),
        ("catalog", "Цена", "filtered"),
        ("faculty", "", "changed"),
        ("docs", "", "unchanged"),
    ],
)
async def test_four_demo_versions_use_no_network(
    monitor: Monitor, name: str, interests: str, first_change: str
) -> None:
    current = await monitor.add("demo://" + name, Settings(name, interests=interests))
    for stage, status in enumerate(["baseline", first_change, "changed", "changed"]):
        assert current["stage"] == stage
        assert current["status"] == status
        monitor.action(current["id"], "advance")
        current = await monitor.check(current["id"])
    assert current["stage"] == 0
    monitor.fetcher.fetch.assert_not_awaited()
    assert monitor.db.analytics()["checks"] == 5


async def test_local_static_assets_are_served_with_browser_mime_types(client: TestClient) -> None:
    """Проверять в том числе новые файлы, не ослабляя ограничений CSP."""
    types = {
        ".css": {"text/css"},
        ".js": {"text/javascript", "application/javascript"},
        ".svg": {"image/svg+xml"},
    }
    checked = set()
    for asset in STATIC.rglob("*"):
        if asset.suffix not in types:
            continue
        response = await client.get("/static/" + asset.relative_to(STATIC).as_posix())
        assert response.status == 200 and response.content_type in types[asset.suffix]
        assert await response.read() == asset.read_bytes()
        assert response.headers["X-Content-Type-Options"] == "nosniff"
        assert "default-src 'self'" in response.headers["Content-Security-Policy"]
        checked.add(asset.suffix)
    assert checked == types.keys()
    assert (await client.get("/static/")).status == 403


async def test_toggling_notifications_stops_the_current_batch(
    monitor: Monitor, client: TestClient
) -> None:
    await monitor.add("demo://faculty", Settings("Новости"))
    for _ in range(2):
        monitor.action(1, "advance")
        await monitor.check(1)
    assert monitor.db.pending_count() == 2
    bot = Bot(monitor, "fake", 7)

    async def disable_after_first_message(_: str) -> None:
        response = await client.post("/api/settings", json=CUSTOM, headers=HEAD)
        assert response.status == 200

    bot.send = AsyncMock(side_effect=disable_after_first_message)
    await bot.deliver()
    bot.send.assert_awaited_once()
    assert monitor.db.pending_count() == 1


@pytest.mark.parametrize(
    "url",
    [
        "demo://catalog/../docs",
        "demo://docs?version=3",
        "demo://faculty/",
        "demo://schedule#0",
    ],
)
async def test_demo_whitelist_is_exact(monitor: Monitor, url: str) -> None:
    with pytest.raises(ValueError):
        await monitor.add(url, Settings("Лишний адрес"))
    assert monitor.db.pages() == []
    monitor.fetcher.fetch.assert_not_awaited()
