"""Network boundary tests. No requests to the public Internet are needed."""

import socket
from collections.abc import AsyncIterator
from unittest.mock import AsyncMock

import aiohttp
import pytest

from smartwebtracker import fetcher
from smartwebtracker.fetcher import FetchError, WebFetcher, validate_url

SITE = "https://example.org"
PAGE = SITE + "/news"
ROBOTS = SITE + "/robots.txt"


class Response:
    """Small async response with the same streaming interface as aiohttp."""

    def __init__(self, status: int, data: bytes = b"", **headers: str):
        self.status = status
        self.headers = headers
        self.data = data
        self.content = self
        self.content_type = headers.get("type", "text/html")
        self.charset = headers.get("charset")

    async def iter_chunked(self, size: int) -> AsyncIterator[bytes]:
        for offset in range(0, len(self.data), size):
            yield self.data[offset : offset + size]

    async def __aenter__(self) -> "Response":
        return self

    async def __aexit__(self, *args: object) -> None:
        return None


@pytest.fixture
async def web(monkeypatch: pytest.MonkeyPatch) -> AsyncIterator[tuple[WebFetcher, list, list]]:
    calls: list[str] = []
    replies: list[Response | BaseException] = []

    def get(_session: aiohttp.ClientSession, url: str, **kwargs: object) -> Response:
        assert kwargs["allow_redirects"] is False
        calls.append(str(url))
        reply = replies.pop(0)
        if isinstance(reply, BaseException):
            raise reply
        return reply

    monkeypatch.setattr(aiohttp.ClientSession, "get", get)
    monkeypatch.setattr(fetcher, "sleep", AsyncMock())
    client = WebFetcher()
    try:
        yield client, calls, replies
    finally:
        await client.close()


@pytest.mark.parametrize(
    "value",
    [
        "localhost",
        "http://localhost",
        "ftp://example.org/a",
        "file:///etc/hosts",
        "https://u:p@example.org",
        "https://local.lan",
        "https://host.local.",
        "http://127.0.0.1/",
        "http://[::1]/",
        "http://[::ffff:127.0.0.1]",
        "http://169.254.169.254",
        "http://10.0.0.1",
        "http://192.168.0.2",
        "http://100.64.0.2/",
        "http://224.0.0.1/",
        "http://[ff02::1]/",
        "http://2130706433/",
        "http://127.1/",
        "http://0177.0.0.1/",
        "http://0x7f000001/",
        "https://example.org:8080/",
        "http://example.org/\nnews",
        "http://[foo]",
        "https://example.org\\@evil.net",
        "https://user:pass@news.example",
        "https://example.org:0",
    ],
)
def test_bad_addresses(value: str) -> None:
    with pytest.raises(ValueError):
        validate_url(value)


def test_normalized_url() -> None:
    assert validate_url("  HTTPS://EXAMPLE.ORG:443/news?q=2#top  ") == PAGE + "?q=2"
    assert validate_url("https://пример.рф").startswith("https://xn--")


@pytest.mark.parametrize("ip", ["127.0.0.1", "192.168.1.1", "::1", "fe80::a", "fc00::1"])
def test_connection_guard_checks_resolved_address(ip: str) -> None:
    family = socket.AF_INET6 if ":" in ip else socket.AF_INET
    with pytest.raises(FetchError):
        fetcher._public_socket((family, socket.SOCK_STREAM, 6, "", (ip, 443)))


async def test_dns_lookup_is_checked_at_connection(monkeypatch: pytest.MonkeyPatch) -> None:
    async def local_answer(*args: object, **kwargs: object) -> list:
        return [
            dict(
                hostname="example.org",
                host="127.0.0.1",
                port=443,
                family=socket.AF_INET,
                proto=6,
                flags=0,
            )
        ]

    monkeypatch.setattr(aiohttp.resolver.DefaultResolver, "resolve", local_answer)
    client = WebFetcher()
    try:
        with pytest.raises(FetchError, match="адрес"):
            await client.fetch(PAGE)
    finally:
        await client.close()


async def test_robots_block_and_cache(web: tuple) -> None:
    client, calls, replies = web
    replies.extend([Response(200, b"User-agent: *\nDisallow: /news\n"), Response(200, b"ok")])
    with pytest.raises(FetchError, match="robots"):
        await client.fetch(PAGE)
    assert await client.fetch(SITE + "/other") == "ok"
    assert calls == [ROBOTS, SITE + "/other"]


async def test_transient_failure_and_charset(web: tuple) -> None:
    client, calls, replies = web
    replies.extend(
        [
            Response(404),
            TimeoutError(),
            Response(503),
            Response(200, "Пары".encode("cp1251"), charset="windows-1251"),
        ]
    )
    assert await client.fetch(PAGE) == "Пары"
    assert calls == [ROBOTS, PAGE, PAGE, PAGE]


async def test_network_failure_does_not_expose_url(web: tuple) -> None:
    client, calls, replies = web
    replies.extend([aiohttp.ClientConnectionError("private")] * 3)
    with pytest.raises(FetchError) as err:
        await client.fetch(PAGE + "?secret=xyz")
    assert calls == [ROBOTS] * 3
    assert "private" not in str(err.value)
    assert "secret" not in str(err.value)


async def test_robots_fail_closed(web: tuple) -> None:
    client, calls, replies = web
    replies.extend([Response(503)] * 3)
    with pytest.raises(FetchError, match="503"):
        await client.fetch(PAGE)
    assert calls == [ROBOTS] * 3


async def test_redirect_rechecks_new_site(web: tuple) -> None:
    client, calls, replies = web
    replies.extend(
        [
            Response(404),
            Response(302, Location="https://example.net/x"),
            Response(200, b"User-agent: *\nDisallow: /"),
        ]
    )
    with pytest.raises(FetchError, match="robots"):
        await client.fetch(PAGE)
    assert calls == [ROBOTS, PAGE, "https://example.net/robots.txt"]


async def test_private_redirect_is_never_followed(web: tuple) -> None:
    client, calls, replies = web
    replies.extend([Response(404), Response(302, Location="http://127.0.0.1/")])
    with pytest.raises(FetchError):
        await client.fetch(PAGE)
    assert calls == [ROBOTS, PAGE]


@pytest.mark.parametrize(
    "response",
    [
        Response(403),
        Response(200, type="image/gif"),
        Response(200, b"x" * 1_048_577),
        Response(200, **{"Content-Encoding": "gzip"}),
        Response(302),
    ],
)
async def test_unusable_response(web: tuple, response: Response) -> None:
    client, calls, replies = web
    replies.extend([Response(404), response])
    with pytest.raises(FetchError):
        await client.fetch(PAGE)
    assert calls == [ROBOTS, PAGE]


def test_password_without_username_is_forbidden() -> None:
    with pytest.raises(ValueError):
        validate_url("https://:password@example.org")


async def test_specific_rules_delay_and_precedence(
    web: tuple, monkeypatch: pytest.MonkeyPatch
) -> None:
    client, calls, replies = web
    pauses = AsyncMock()
    monkeypatch.setattr(fetcher, "sleep", pauses)
    replies.extend(
        [
            Response(
                200,
                b"""User-agent: *
Disallow: /
User-agent: SmartWebTracker
Crawl-delay: 2
Request-rate: 2/8
Disallow: /news
Allow: /news$
Disallow: /*.pdf$
""",
            ),
            Response(200, b"ok"),
        ]
    )
    assert await client.fetch(PAGE) == "ok"
    assert 3.5 < pauses.call_args.args[0] <= 4
    for suffix in ["/other", ".pdf"]:
        with pytest.raises(FetchError, match="robots"):
            await client.fetch(PAGE + suffix)
    assert calls == [ROBOTS, PAGE]


async def test_retry_after_is_observed(web: tuple, monkeypatch: pytest.MonkeyPatch) -> None:
    client, calls, replies = web
    pauses = AsyncMock()
    monkeypatch.setattr(fetcher, "sleep", pauses)
    replies.extend([Response(404), Response(429, **{"Retry-After": "9"}), Response(200, b"ok")])
    assert await client.fetch(PAGE) == "ok"
    assert calls == [ROBOTS, PAGE, PAGE]
    assert 8.5 < pauses.call_args.args[0] <= 9


async def test_redirected_policy_and_legacy_meta_encoding(web: tuple) -> None:
    client, calls, replies = web
    data = '<meta charset="windows-1251"><p>Среда</p>'
    replies.extend(
        [
            Response(301, Location="/r.txt"),
            Response(200, b"User-agent: *"),
            Response(200, data.encode("cp1251")),
        ]
    )
    assert await client.fetch(PAGE) == data
    assert calls == [ROBOTS, SITE + "/r.txt", PAGE]


async def test_redirect_chain_is_bounded(web: tuple) -> None:
    client, calls, replies = web
    replies.extend([Response(301, Location="/robots.txt")] * 6)
    with pytest.raises(FetchError, match="перенаправлений"):
        await client.fetch(PAGE)
    assert calls == [ROBOTS] * 6


async def test_timeout_once_for_entire_check(web: tuple, monkeypatch: pytest.MonkeyPatch) -> None:
    client, calls, replies = web
    monkeypatch.setattr(fetcher, "sleep", AsyncMock(side_effect=TimeoutError()))
    with pytest.raises(FetchError, match="время"):
        await client.fetch(PAGE)
    assert not calls


def test_root_path_in_database_is_unique() -> None:
    assert validate_url(SITE) == validate_url(SITE + "/")


async def test_concurrent_pages_share_policy(web: tuple, monkeypatch: pytest.MonkeyPatch) -> None:
    import asyncio

    monkeypatch.setattr(fetcher, "sleep", lambda wait: asyncio.sleep(0))
    client, calls, replies = web
    replies.extend([Response(404), Response(200, b"a"), Response(200, b"b")])
    result = await asyncio.gather(client.fetch(PAGE), client.fetch(SITE + "/extra"))
    assert set(result) == {"a", "b"}
    assert calls.count(ROBOTS) == 1
