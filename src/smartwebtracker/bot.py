"""Личный Telegram-бот. Переписка разрешена только владельцу."""

import asyncio
import logging
from typing import Any

import aiohttp

from .service import Monitor, Settings
from .storage import Row

LOG = logging.getLogger(__name__)
HELP = """SmartWebTracker • личный мониторинг
/add URL | Название — добавить страницу
/add demo://schedule | Расписание — пример
/list — страницы и кнопки
/check ID — проверить сейчас
/history [ID] — последнее изменение
/settings ID — посмотреть настройки
/settings ID минуты чувствительность [интересы через запятую]
Пример: /settings 1 30 0.7 Python, лекция
Без интересов фильтр снимается. Чувствительность от 0 до 1.
/pause ID и /resume ID — пауза и возобновление
/remove ID — удалить страницу и историю
/help — справка"""
STATUS = {
    "new": "ожидает",
    "baseline": "первая версия сохранена",
    "unchanged": "без изменений",
    "filtered": "изменения отфильтрованы",
    "changed": "есть изменения",
    "error": "ошибка",
}


def _id(value: str) -> int:
    if not value.isascii() or not value.isdigit() or not 1 <= int(value) < 2**63:
        raise ValueError("Укажите номер из /list.")
    return int(value)


def _line(page: Row) -> str:
    status = page["error"] or STATUS[page["status"]]
    return f"№{page['id']} • {page['title']} — {status}" + ("" if page["active"] else " · пауза")


class Bot:
    def __init__(self, monitor: Monitor, token: str, owner: int):
        self.monitor = monitor
        self._url = f"https://api.telegram.org/bot{token}/"
        self.owner = owner
        self.session: aiohttp.ClientSession | None = None

    async def call(self, method: str, **params: Any) -> Any:
        if self.session is None:
            raise RuntimeError("Нет соединения с Telegram.")
        async with self.session.post(
            self._url + method, json=params, allow_redirects=False
        ) as response:
            payload = await response.json()
            if response.status != 200 or not payload.get("ok"):
                raise RuntimeError("Ошибка Telegram Bot API.")
            return payload["result"]

    async def send(self, text: str, buttons: list[list[Row]] | None = None) -> None:
        options = {"reply_markup": {"inline_keyboard": buttons}} if buttons else {}
        await self.call(
            "sendMessage",
            chat_id=self.owner,
            text=text,
            link_preview_options={"is_disabled": True},
            **options,
        )

    async def handle(self, update: Row) -> None:
        callback = update.get("callback_query")
        source = callback or update.get("message", {})
        msg = callback.get("message", {}) if callback else source
        chat = msg.get("chat", {})
        if (
            chat.get("type") != "private"
            or chat.get("id") != self.owner
            or source.get("from", {}).get("id") != self.owner
        ):
            return
        if callback:
            await self.call("answerCallbackQuery", callback_query_id=callback["id"])
        text = source.get("data" if callback else "text", "")
        try:
            await self._command(text.strip())
        except KeyError:
            await self.send("Страница не найдена. Посмотрите /list.")
        except (ValueError, OverflowError) as exc:
            message = (
                str(exc)
                if str(exc)[:1].isupper()
                else "Проверьте аргументы команды. Формат указан в /help."
            )
            await self.send(message)

    async def _command(self, text: str) -> None:
        cmd, _, args = text.partition(" ")
        cmd = cmd.split("@")[0].lower()
        args = args.strip()
        m = self.monitor
        if cmd in ("/help", "/start"):
            await self.send(HELP, [[{"text": "Мои страницы", "callback_data": "/list"}]])
        elif cmd == "/add":
            url, _, title = args.partition("|")
            if not url.strip():
                raise ValueError("Укажите /add URL | Название.")
            options = m.new_settings({"title": title.strip() or url.strip()[:100]})
            page = await m.add(url.strip(), options)
            await self.send(_line(page))
        elif cmd == "/list":
            pages = m.db.pages()
            if not pages:
                await self.send("Список пуст. Начните с /add URL | Название.")
            for page in pages:
                pid = page["id"]
                pause = ("Пауза", "pause") if page["active"] else ("Возобновить", "resume")
                await self.send(
                    _line(page),
                    [
                        [
                            {"text": name, "callback_data": f"/{action} {pid}"}
                            for name, action in [
                                ("Проверить", "check"),
                                pause,
                                ("История", "history"),
                            ]
                        ]
                    ],
                )
        elif cmd == "/history":
            selected = _id(args) if args else None
            if selected is not None:
                m.db.page(selected)
            events = m.db.history(selected, limit=1)
            await self.send(events[0]["summary"] if events else "Значимых изменений ещё нет.")
        elif cmd == "/settings":
            parts = args.split(maxsplit=3)
            if len(parts) not in (1, 3, 4):
                raise ValueError("Формат: /settings ID минуты чувствительность [интересы]")
            pid = _id(parts[0])
            p = m.db.page(pid)
            if len(parts) >= 3:
                settings = Settings(
                    p["title"],
                    int(parts[1]),
                    parts[3] if len(parts) == 4 else "",
                    float(parts[2].replace(",", ".")),
                )
                m.action(pid, "settings", settings)
                p = m.db.page(pid)
            await self.send(
                f"{p['title']} • {p['interval']} мин.\nЧувствительность "
                f"{p['sensitivity']}\nИнтересы: {p['interests'] or 'все темы'}"
            )
        elif cmd == "/check":
            await self.send(_line(await m.check(_id(args))))
        elif cmd in ("/pause", "/resume", "/remove"):
            m.action(_id(args), "delete" if cmd == "/remove" else cmd[1:])
            await self.send("Готово. Текущий список — /list.")
        else:
            await self.send("Такой команды нет. Нажмите /help.")

    async def deliver(self) -> None:
        """Подтвердить каждое событие только после успешной отправки."""
        for event in self.monitor.db.pending():
            if not self.monitor.notifications_enabled():
                break
            await self.send(event["summary"])
            self.monitor.db.sent(event["id"])
            await asyncio.sleep(1)

    async def _loop(self, polling: bool) -> None:
        offset = 0
        delay = 2
        while True:
            try:
                if polling:
                    updates = await self.call(
                        "getUpdates",
                        offset=offset,
                        timeout=20,
                        allowed_updates=["message", "callback_query"],
                    )
                    for update in updates:
                        offset = update["update_id"] + 1
                        await self.handle(update)
                else:
                    await self.deliver()
                    await asyncio.sleep(2)
                delay = 2
            except (aiohttp.ClientError, TimeoutError, RuntimeError, ValueError, KeyError) as exc:
                LOG.warning(
                    "Telegram недоступен (%s), повтор через %d с", type(exc).__name__, delay
                )
                await asyncio.sleep(delay)
                delay = min(delay * 2, 60)

    async def run(self) -> None:
        async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=35)) as session:
            self.session = session
            async with asyncio.TaskGroup() as group:
                group.create_task(self._loop(True))
                group.create_task(self._loop(False))
