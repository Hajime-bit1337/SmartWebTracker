"""Bounded asynchronous requests to public HTTP(S) pages and robots.txt."""

import asyncio
import math
import re
import socket
from asyncio import sleep
from dataclasses import dataclass, field
from email.utils import parsedate_to_datetime
from fnmatch import fnmatchcase
from ipaddress import ip_address
from time import monotonic, time
from urllib.parse import unquote, urljoin

import aiohttp
from bs4.dammit import EncodingDetector
from yarl import URL

_AGENT = "SmartWebTracker"
_REDIRECT = {301, 302, 303, 307, 308}
_TRANSIENT = {408, 429, 500, 502, 503, 504}
_MAX_BYTES = 1_048_576
_LABEL = re.compile(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?")


class FetchError(Exception):
    """A safe, user-facing explanation of a failed check."""


def _public(host: str) -> bool:
    ip = ip_address(host)
    if not ip.is_global or ip.is_multicast or ip.is_reserved:
        return False
    if ip.version == 6:
        return ip.ipv4_mapped is None and ip.sixtofour is None and ip.teredo is None
    return True


def _public_socket(info: tuple) -> socket.socket:
    """Check the actual dial target, including addresses returned by DNS."""
    family, kind, proto, _, address = info
    if not _public(address[0]):
        raise FetchError("Соединение с непубличным адресом запрещено.")
    return socket.socket(family, kind, proto)


def validate_url(url: str) -> str:
    """Canonicalize without I/O. Only standard ports and public hosts are accepted."""
    message = "Укажите публичный адрес HTTP или HTTPS без логина и нестандартного порта."
    if not isinstance(url, str) or len(url) > 2048 or re.search(r"[\\\x00-\x1f\x7f]", url):
        raise ValueError(message)
    try:
        target = URL(url.strip()).with_fragment(None)
        host = (target.raw_host or "").removesuffix(".")
        port = target.port
    except (ValueError, UnicodeError) as exc:
        raise ValueError(message) from exc
    if (
        (target.scheme, port) not in {("http", 80), ("https", 443)}
        or target.user is not None
        or target.password is not None
    ):
        raise ValueError(message)
    try:
        valid = _public(host)
    except ValueError:
        # A numeric final label can denote a shortened/octal IPv4 address to getaddrinfo.
        labels = host.split(".")
        valid = (
            1 < len(labels)
            and len(host) <= 253
            and all(_LABEL.fullmatch(label) for label in labels)
            and not re.fullmatch(r"(?:[0-9]+|0x[0-9a-f]+)", labels[-1])
            and labels[-1] not in {"localhost", "local", "lan", "internal", "onion", "home"}
        )
    if not valid or "%" in host:
        raise ValueError(message)
    target = target.with_host(host)
    if target.raw_path == "/" and not target.raw_query_string:
        target = target.with_path("/")
    normalized = str(target)
    if len(normalized) > 2048:
        raise ValueError(message)
    return normalized


def _decode(data: bytes, charset: str | None) -> str:
    """Prefer a declared HTTP encoding, then an HTML declaration and local fallbacks."""
    declared = EncodingDetector.find_declared_encoding(data, is_html=True)
    for name in (charset, declared, "utf-8-sig", "cp1251", "cp1252"):
        if not name or not re.fullmatch(
            r"utf-?(?:8|16|32)(?:-sig|[lb]e)?|(?:windows-|cp)125[0-8]|iso-8859-\d{1,2}|"
            r"latin-?1|koi8-[ru]|ascii|shift_jis|gb18030|gbk|big5",
            name,
            re.I,
        ):
            continue
        try:
            return data.decode(name).removeprefix("\ufeff")
        except (LookupError, UnicodeError):
            continue
    raise FetchError("Не удалось определить кодировку страницы.")


@dataclass
class _Policy:
    """Rules shared by all pages on the same origin for one hour."""

    expires: float = field(default_factory=lambda: monotonic() + 3600)
    delay: float = 1.0
    rules: list[tuple[int, str, bool]] = field(default_factory=list)

    def permits(self, url: str) -> bool:
        path = unquote(URL(url).raw_path_qs)
        matches = [(size, allow) for size, rule, allow in self.rules if fnmatchcase(path, rule)]
        return max(matches, default=(0, True))[1]


def _parse_robots(text: str) -> _Policy:
    """Merge matching groups, preferring explicit instructions to wildcard groups."""
    groups: dict[str, _Policy] = {"*": _Policy(), _AGENT.lower(): _Policy()}
    agents: set[str] = set()
    seen_rule = False
    exact_group = False
    for line in text.splitlines():
        key, _, value = line.partition("#")[0].partition(":")
        key, value = key.strip().lower(), value.strip()
        if key == "user-agent":
            if seen_rule:
                agents.clear()
                seen_rule = False
            agents.add(value.lower())
        elif key in {"allow", "disallow", "crawl-delay", "request-rate"}:
            seen_rule = True
            for name in agents & groups.keys():
                exact_group |= name != "*"
                policy = groups[name]
                if key in {"allow", "disallow"} and value:
                    if len(value) > 4096 or len(policy.rules) >= 10_000:
                        raise FetchError("Слишком сложные правила robots.txt.")
                    # Only * and a terminal $ have special meaning in robots.txt.
                    pattern = unquote(value).replace("[", "[[]").replace("?", "[?]")
                    rule = pattern[:-1] if pattern.endswith("$") else pattern + "*"
                    policy.rules.append((len(value.encode("utf-8")), rule, key == "allow"))
                elif key in {"crawl-delay", "request-rate"}:
                    try:
                        count, _, seconds = value.partition("/")
                        pause = (
                            float(value) if key == "crawl-delay" else float(seconds) / float(count)
                        )
                    except (ValueError, ZeroDivisionError, OverflowError):
                        continue
                    if math.isfinite(pause):
                        policy.delay = max(policy.delay, pause)
    return groups[_AGENT.lower()] if exact_group else groups["*"]


def _retry_after(header: str) -> float:
    """Parse Retry-After in seconds or HTTP date format."""
    try:
        if header.isdecimal():
            return float(header)
        return max(0.0, parsedate_to_datetime(header).timestamp() - time())
    except (ValueError, TypeError, OverflowError, OSError):
        return 0.0


@dataclass
class _Host:
    lock: asyncio.Lock = field(default_factory=asyncio.Lock)
    policy_lock: asyncio.Lock = field(default_factory=asyncio.Lock)
    next_start: float = 0


class WebFetcher:
    """Single-loop client with per-host pacing, retries and guarded redirects."""

    def __init__(self) -> None:
        self._session: aiohttp.ClientSession | None = None
        self._policies: dict[str, _Policy] = {}
        self._hosts: dict[str, _Host] = {}

    async def close(self) -> None:
        """Release pooled sockets. Safe before the first fetch and after close."""
        if self._session:
            await self._session.close()
            self._session = None

    async def fetch(self, url: str) -> str:
        """Retrieve an HTML page, never leaking the URL or exception text on failure."""
        if not self._session:
            self._session = aiohttp.ClientSession(
                connector=aiohttp.TCPConnector(socket_factory=_public_socket, limit=8),
                timeout=aiohttp.ClientTimeout(total=10, connect=5),
                headers={"User-Agent": f"{_AGENT}/1.1", "Accept-Encoding": "identity"},
                auto_decompress=False,
                trust_env=False,
                cookie_jar=aiohttp.DummyCookieJar(),
            )
        try:
            async with asyncio.timeout(45):
                return await self._follow(url, robots=False)
        except TimeoutError as exc:
            raise FetchError("Истекло время ожидания сайта.") from exc
        except (ValueError, UnicodeError, aiohttp.InvalidURL) as exc:
            raise FetchError("Некорректный адрес страницы или перенаправления.") from exc
        except (aiohttp.ClientError, OSError) as exc:
            raise FetchError("Ошибка соединения с сайтом.") from exc

    async def _follow(self, url: str, *, robots: bool) -> str:
        for _ in range(6):
            url = validate_url(url)
            target = URL(url)
            host = self._hosts.setdefault(str(target.raw_host), _Host())
            delay = 1.0
            if not robots:
                origin = str(target.origin())
                async with host.policy_lock:
                    policy = self._policies.get(origin)
                    if policy is None or policy.expires <= monotonic():
                        rules = await self._follow(origin + "/robots.txt", robots=True)
                        policy = self._policies[origin] = _parse_robots(rules)
                        host.next_start = max(host.next_start, monotonic() + policy.delay)
                if not policy.permits(url):
                    raise FetchError("Проверку этой страницы запрещает robots.txt.")
                delay = policy.delay
            status, body = await self._request(url, host, delay, robots)
            if status not in _REDIRECT:
                return body
            url = urljoin(url, body)
        raise FetchError("Слишком много перенаправлений.")

    async def _request(self, url: str, host: _Host, delay: float, robots: bool) -> tuple[int, str]:
        if self._session is None:
            raise FetchError("Сетевая сессия завершена.")
        async with host.lock:
            for attempt in range(3):
                await sleep(max(0, host.next_start - monotonic()))
                host.next_start = monotonic() + delay
                try:
                    async with self._session.get(url, allow_redirects=False) as response:
                        wait = _retry_after(response.headers.get("Retry-After", ""))
                        host.next_start = max(host.next_start, monotonic() + wait)
                        if response.status not in _TRANSIENT or attempt == 2:
                            return response.status, await self._read(response, robots)
                except aiohttp.ClientSSLError as exc:
                    raise FetchError("Сайт не прошёл проверку TLS.") from exc
                except (aiohttp.ClientConnectionError, aiohttp.ClientPayloadError, TimeoutError):
                    if attempt == 2:
                        raise FetchError("Сайт не ответил после трёх попыток.") from None
                    wait = 0.0
                host.next_start = max(host.next_start, monotonic() + max(wait, 2**attempt))
        raise FetchError("Сайт временно недоступен.")

    @staticmethod
    async def _read(response: aiohttp.ClientResponse, robots: bool) -> str:
        status = response.status
        if status in _REDIRECT:
            location = response.headers.get("Location")
            if not location:
                raise FetchError("Сайт не указал адрес перенаправления.")
            return location
        if robots and status in {404, 410}:
            return ""
        if status != 200:
            raise FetchError(f"Сайт вернул HTTP {status}.")
        if not robots and response.content_type not in {
            "text/html",
            "application/xhtml+xml",
            "text/plain",
        }:
            raise FetchError("Сайт вернул неподдерживаемый тип содержимого.")
        if response.headers.get("Content-Encoding", "identity").lower() != "identity":
            raise FetchError("Сервер проигнорировал запрос несжатого ответа.")
        body = bytearray()
        async for part in response.content.iter_chunked(16_384):
            body.extend(part)
            if len(body) > _MAX_BYTES:
                raise FetchError("Размер ответа превышает 1 МиБ.")
        if robots:
            return body.decode("utf-8-sig", errors="replace")
        return _decode(bytes(body), response.charset)
