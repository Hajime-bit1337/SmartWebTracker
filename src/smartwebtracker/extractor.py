"""Extract normalized text blocks without losing dates, times or prices."""

import re
import unicodedata

from bs4 import BeautifulSoup, NavigableString, Tag
from bs4.element import PageElement
from bs4.exceptions import ParserRejectedMarkup

_SKIP = frozenset("head script style noscript nav footer iframe svg template canvas dialog".split())
_BLOCKS = frozenset(
    "address article aside blockquote br caption dd div dl dt fieldset figcaption figure "
    "h1 h2 h3 h4 h5 h6 header hr li main ol p pre section table tr ul".split()
)
_NOISE = re.compile(
    r"(?:^|[\W_])(?:ads?|advert(?:ising|isement)?|sponsored|cookie\w*|banner|"
    r"promo|breadcrumbs?|menu|nav(?:igation)?|popup|clock|counter|sidebar|реклама)(?:$|[\W_])",
    re.IGNORECASE,
)
_HIDDEN = re.compile(r"(?:^|;)\s*(?:display\s*:\s*none|visibility\s*:\s*hidden)\b", re.I)
_INVISIBLE = str.maketrans("", "", "\u200b\ufeff\u00ad")


def normalize(text: str) -> str:
    """Canonicalize Unicode and whitespace while preserving non-empty block boundaries."""
    text = unicodedata.normalize("NFC", text.translate(_INVISIBLE))
    return "\n".join(line for part in text.splitlines() if (line := " ".join(part.split())))


def _ignore(tag: Tag) -> bool:
    identifiers = f"{tag.get('id', '')} {tag.get('class', '')} {tag.get('role', '')}"
    return (
        tag.name in _SKIP
        or tag.has_attr("hidden")
        or str(tag.get("aria-hidden")).lower() == "true"
        or bool(_HIDDEN.search(str(tag.get("style", ""))))
        or bool(_NOISE.search(identifiers))
    )


def extract(html: str) -> str:
    """Return one line per block or table row, rejecting overly large snapshots."""
    try:
        soup = BeautifulSoup(html, "html.parser")
    except (ValueError, ParserRejectedMarkup) as exc:
        raise ValueError("Не удалось разобрать HTML страницы.") from exc
    result: list[str] = []
    # Iterate explicitly, so a deeply nested page cannot exhaust Python's call stack.
    stack: list[tuple[PageElement | None, bool]] = [(soup.body or soup, False)]
    first_cell = True
    while stack:
        node, in_row = stack.pop()
        if node is None:
            result.append("\n")
        elif type(node) is NavigableString:  # Skip comments and processing instructions.
            result.append(re.sub(r"\s+", " ", str(node)))
        elif isinstance(node, Tag) and not _ignore(node):
            if node.name in _BLOCKS:
                if in_row:
                    result.append(" ")
                else:
                    result.append("\n")
                    stack.append((None, False))
            if node.name == "tr":
                first_cell = True
            elif node.name in {"th", "td"} and in_row:
                if not first_cell:
                    result.append(" | ")
                first_cell = False
            stack.extend((child, in_row or node.name == "tr") for child in reversed(node.contents))
    text = normalize("".join(result))
    if len(text) > 50_000 or text.count("\n") >= 1_000:
        raise ValueError("Слишком большой объём текста для сравнения.")
    return text
