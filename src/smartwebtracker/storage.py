"""SQL в одном месте. Соединением владеет поток цикла событий."""

import json
import sqlite3
from pathlib import Path
from typing import Any

Row = dict[str, Any]

SCHEMA = """
PRAGMA foreign_keys = ON;
PRAGMA journal_mode = WAL;
CREATE TABLE IF NOT EXISTS pages (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    title TEXT NOT NULL, url TEXT UNIQUE NOT NULL,
    interval INTEGER NOT NULL CHECK(interval BETWEEN 1 AND 10080),
    interests TEXT NOT NULL, sensitivity REAL NOT NULL CHECK(sensitivity BETWEEN 0 AND 1),
    active INTEGER NOT NULL DEFAULT 1, stage INTEGER NOT NULL DEFAULT 0,
    checked_at TEXT, next_at TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'new', error TEXT NOT NULL DEFAULT '',
    checks INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS due ON pages(active, next_at);
CREATE TABLE IF NOT EXISTS snapshots (
    page_id INTEGER PRIMARY KEY REFERENCES pages(id) ON DELETE CASCADE,
    digest TEXT NOT NULL, body TEXT NOT NULL, captured_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    page_id INTEGER NOT NULL REFERENCES pages(id) ON DELETE CASCADE,
    title TEXT NOT NULL, created_at TEXT NOT NULL, summary TEXT NOT NULL,
    changes TEXT NOT NULL, pending INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS by_page ON events(page_id,id);
CREATE INDEX IF NOT EXISTS queued ON events(id) WHERE pending=1;
CREATE TABLE IF NOT EXISTS check_log (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    page_id INTEGER NOT NULL REFERENCES pages(id) ON DELETE CASCADE,
    checked_at TEXT NOT NULL,
    status TEXT NOT NULL CHECK(status IN ('baseline','unchanged','changed','filtered','error')),
    duration_ms REAL NOT NULL CHECK(duration_ms >= 0)
);
CREATE INDEX IF NOT EXISTS checks_by_page ON check_log(page_id);
CREATE TABLE IF NOT EXISTS settings (
    id INTEGER PRIMARY KEY CHECK(id=1),
    interval INTEGER NOT NULL CHECK(interval BETWEEN 1 AND 10080),
    sensitivity REAL NOT NULL CHECK(sensitivity BETWEEN 0 AND 1),
    interests TEXT NOT NULL,
    notifications INTEGER NOT NULL CHECK(notifications IN (0,1))
);
INSERT OR IGNORE INTO settings(id,interval,sensitivity,interests,notifications)
VALUES (1,60,0.5,'',1);
"""


class Store:
    """Хранит последний успешный текст и все значимые различия."""

    def __init__(self, path: Path):
        path.parent.mkdir(parents=True, exist_ok=True)
        self.conn = sqlite3.connect(path)
        self.conn.row_factory = sqlite3.Row
        self.conn.executescript(SCHEMA)

    def close(self) -> None:
        self.conn.close()

    def settings(self) -> Row:
        """Настройки владельца. Токен и ID чата никогда не записываются в БД."""
        row = self.conn.execute(
            "SELECT interval,sensitivity,interests,notifications FROM settings WHERE id=1"
        ).fetchone()
        return {**dict(row), "notifications": bool(row["notifications"])}

    def save_settings(self, values: Row) -> None:
        with self.conn:
            self.conn.execute(
                """UPDATE settings SET interval=:interval,sensitivity=:sensitivity,
                   interests=:interests,notifications=:notifications WHERE id=1""",
                values,
            )

    def create(self, url: str, values: Row, now: str) -> int:
        try:
            with self.conn:
                cursor = self.conn.execute(
                    """INSERT INTO pages(url,title,interval,interests,sensitivity,next_at)
                    VALUES(:url,:title,:interval,:interests,:sensitivity,:now)""",
                    {**values, "url": url, "now": now},
                )
                return int(cursor.lastrowid or 0)
        except sqlite3.IntegrityError as exc:
            raise ValueError("Этот адрес уже добавлен.") from exc

    def page(self, pid: int) -> Row:
        row = self.conn.execute("SELECT * FROM pages WHERE id=?", (pid,)).fetchone()
        if row is None:
            raise KeyError(pid)
        return {**dict(row), "active": bool(row["active"])}

    def pages(self) -> list[Row]:
        return [
            {**dict(row), "active": bool(row["active"])}
            for row in self.conn.execute("SELECT * FROM pages ORDER BY id DESC")
        ]

    def due(self, now: str) -> list[int]:
        return [
            r[0]
            for r in self.conn.execute(
                "SELECT id FROM pages WHERE active=1 AND next_at<=? ORDER BY next_at", (now,)
            )
        ]

    def update(self, pid: int, action: str, next_at: str, values: Row) -> None:
        queries = {
            "pause": "UPDATE pages SET active=0 WHERE id=:pid",
            "resume": "UPDATE pages SET active=1,next_at=:next WHERE id=:pid",
            "advance": "UPDATE pages SET stage=(stage+1)%4 WHERE id=:pid",
            "delete": "DELETE FROM pages WHERE id=:pid",
            "settings": """UPDATE pages SET title=:title,interval=:interval,interests=:interests,
                           sensitivity=:sensitivity,next_at=:next WHERE id=:pid""",
        }
        with self.conn:
            self.conn.execute(queries[action], {**values, "pid": pid, "next": next_at})

    def latest(self, pid: int) -> Row | None:
        row = self.conn.execute("SELECT * FROM snapshots WHERE page_id=?", (pid,)).fetchone()
        return dict(row) if row else None

    def record(
        self,
        page: Row,
        now: str,
        next_at: str,
        status: str,
        *,
        duration_ms: float,
        error: str = "",
        digest: str = "",
        body: str = "",
        summary: str = "",
        changes: list[Row] | None = None,
        pending: bool = False,
    ) -> None:
        """Замер, событие, снимок и срок следующей проверки фиксируются вместе."""
        pid = page["id"]
        with self.conn:
            self.conn.execute(
                """UPDATE pages SET checked_at=?,next_at=?,checks=checks+1,status=?,error=?
                   WHERE id=?""",
                (now, next_at, status, error, pid),
            )
            self.conn.execute(
                """INSERT INTO check_log(page_id,checked_at,status,duration_ms)
                   VALUES (?,?,?,?)""",
                (pid, now, status, duration_ms),
            )
            if body:
                self.conn.execute(
                    """INSERT INTO snapshots VALUES(?,?,?,?)
                       ON CONFLICT(page_id) DO UPDATE SET digest=excluded.digest,
                       body=excluded.body,captured_at=excluded.captured_at""",
                    (pid, digest, body, now),
                )
            if changes:
                self.conn.execute(
                    """INSERT INTO events(page_id,title,created_at,summary,changes,pending)
                       VALUES(?,?,?,?,?,?)""",
                    (
                        pid,
                        page["title"],
                        now,
                        summary,
                        json.dumps(changes, ensure_ascii=False),
                        pending,
                    ),
                )

    def history(
        self, pid: int | None = None, limit: int = 100, before: int | None = None
    ) -> list[Row]:
        rows = self.conn.execute(
            """SELECT e.id,e.page_id,e.title,p.url,e.created_at,e.summary,e.changes
               FROM events e JOIN pages p ON p.id=e.page_id
               WHERE (? IS NULL OR e.page_id=?) AND (? IS NULL OR e.id<?)
               ORDER BY e.id DESC LIMIT ?""",
            (pid, pid, before, before, limit),
        )
        return [{**dict(row), "changes": json.loads(row["changes"])} for row in rows]

    def analytics(self) -> Row:
        """Считать все завершённые проверки новой версии, не достраивая старые записи."""
        by_page = [
            dict(row)
            for row in self.conn.execute(
                """SELECT p.id AS page_id, count(c.id) AS checks,
                          count(*) FILTER (WHERE c.status='baseline') AS baseline,
                          count(*) FILTER (WHERE c.status='unchanged') AS unchanged,
                          count(*) FILTER (WHERE c.status='changed') AS changed,
                          count(*) FILTER (WHERE c.status='filtered') AS filtered,
                          count(*) FILTER (WHERE c.status='error') AS error,
                          avg(c.duration_ms) AS avg_ms
                   FROM pages p LEFT JOIN check_log c ON c.page_id=p.id
                   GROUP BY p.id ORDER BY p.id DESC"""
            )
        ]
        fields = ("checks", "baseline", "unchanged", "changed", "filtered", "error")
        totals: Row = {key: sum(row[key] for row in by_page) for key in fields}
        # У страниц разное число проверок. Среднее по всем измерениям требует весов.
        elapsed = sum(row["avg_ms"] * row["checks"] for row in by_page if row["checks"])
        totals["avg_ms"] = elapsed / totals["checks"] if totals["checks"] else None
        totals["by_page"] = by_page
        totals["recent"] = [
            dict(row)
            for row in self.conn.execute(
                """SELECT c.id,c.page_id,p.title,c.checked_at,c.status,c.duration_ms
                   FROM check_log c JOIN pages p ON p.id=c.page_id ORDER BY c.id DESC LIMIT 60"""
            )
        ]
        return totals

    def pending_count(self) -> int:
        """Размер всей очереди, даже если за раз бот выбирает лишь десять событий."""
        return int(self.conn.execute("SELECT count(*) FROM events WHERE pending=1").fetchone()[0])

    def pending(self) -> list[Row]:
        return [
            dict(row)
            for row in self.conn.execute(
                "SELECT id,summary FROM events WHERE pending=1 ORDER BY id LIMIT 10"
            )
        ]

    def sent(self, eid: int) -> None:
        with self.conn:
            self.conn.execute("UPDATE events SET pending=0 WHERE id=?", (eid,))
