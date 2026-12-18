"""Локальный HTTP API. Внешним сайтам не предоставляется доступ к данным."""

import json
import re
from pathlib import Path

from aiohttp import web

from .service import Monitor, Preferences, Settings

STATIC = Path(__file__).with_name("static")
HOST = re.compile(r"(?:localhost|127\.0\.0\.1|\[::1\])(?::\d{1,5})?", re.I)


def failure(message: str, code: int = 400) -> web.Response:
    return web.json_response({"error": message}, status=code)


def _positive_id(raw: str) -> int:
    """Проверить диапазон целого SQLite до передачи значения в запрос."""
    if not re.fullmatch(r"[1-9][0-9]{0,18}", raw) or int(raw) >= 2**63:
        raise ValueError("Укажите положительный целочисленный идентификатор.")
    return int(raw)


@web.middleware
async def protect(request: web.Request, handler):
    host = request.headers.get("Host", "")
    if not HOST.fullmatch(host) or request.headers.get("Sec-Fetch-Site") == "cross-site":
        return failure("Доступ только с локального адреса.", 403)
    if request.method == "POST":
        if (
            request.headers.get("X-SWT") != "1"
            or request.content_type != "application/json"
            or request.headers.get("Origin", "http://" + host) != "http://" + host
        ):
            return failure("Запрос отклонён. Обновите страницу.", 403)
    response = await handler(request)
    response.headers.update(
        {
            "Content-Security-Policy": "default-src 'self'; frame-ancestors 'none'; base-uri 'none'; object-src 'none'; form-action 'self'",
            "X-Content-Type-Options": "nosniff",
            "Referrer-Policy": "no-referrer",
            "Cache-Control": "no-store",
            "X-Frame-Options": "DENY",
        }
    )
    return response


def create_app(monitor: Monitor) -> web.Application:
    app = web.Application(middlewares=[protect], client_max_size=16_384)

    async def index(request: web.Request) -> web.FileResponse:
        return web.FileResponse(STATIC / "index.html")

    async def state(request: web.Request) -> web.Response:
        return web.json_response(
            {
                "pages": monitor.db.pages(),
                "history": monitor.db.history(),
                "telegram": monitor.telegram,
                "settings": monitor.db.settings(),
                "pending": monitor.db.pending_count(),
                "analytics": monitor.db.analytics(),
            }
        )

    async def history(request: web.Request) -> web.Response:
        values = request.query.getall("before", [])
        if len(values) > 1:
            return failure("Допускается один параметр before.")
        try:
            before = _positive_id(values[0]) if values else None
        except ValueError as exc:
            return failure(str(exc))
        return web.json_response({"history": monitor.db.history(before=before)})

    async def change(request: web.Request) -> web.Response:
        try:
            if request.charset and request.charset.lower() not in ("utf-8", "utf8"):
                return failure("Используйте кодировку UTF-8.")
            data = await request.json()
            if not isinstance(data, dict):
                return failure("Ожидается объект JSON.")
            action = request.match_info.get("action")
            if request.path == "/api/settings":
                monitor.configure(Preferences(**data))
            elif action is None:
                url = data.pop("url")
                await monitor.add(url, monitor.new_settings(data))
            else:
                pid = _positive_id(request.match_info["pid"])
                if action == "check":
                    await monitor.check(pid)
                else:
                    monitor.action(pid, action, Settings(**data) if action == "settings" else None)
        except json.JSONDecodeError:
            return failure("Неверный формат JSON.")
        except web.HTTPRequestEntityTooLarge:
            return failure("Слишком большой запрос.", 413)
        except KeyError as exc:
            if exc.args == ("url",):
                return failure("Укажите URL.")
            return failure("Страница не найдена.", 404)
        except (TypeError, OverflowError, UnicodeError, RecursionError):
            return failure("Проверьте поля и их типы.")
        except ValueError as exc:
            return failure(str(exc))
        return web.json_response({"ok": True})

    app.router.add_get("/", index)
    app.router.add_static("/static/", STATIC, show_index=False)
    app.router.add_get("/api/state", state)
    app.router.add_get("/api/history", history)
    app.router.add_post("/api/settings", change)
    app.router.add_post("/api/pages", change)
    app.router.add_post(r"/api/pages/{pid:\d+}/{action}", change)
    return app
