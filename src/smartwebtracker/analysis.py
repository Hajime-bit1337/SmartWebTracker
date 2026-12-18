"""Локальное сравнение очищенных блоков и текст для уведомления."""

from __future__ import annotations

import math
import re
from collections import Counter
from collections.abc import Iterator
from dataclasses import dataclass
from difflib import SequenceMatcher
from itertools import zip_longest

# Сохраняем порядок и разделители. Время 8:30 и число 8.30 различаются.
_NUMBER = re.compile(r"[+−-]?\d+(?:[.,:/-]\d+)*")
_TOKEN = re.compile(r"\w+|[₽$€£¥%]")
_SYNONYMS = {
    "стоимость": "цена",
    "стартует": "начнется",
    "стартуют": "начнутся",
    "пройдет": "состоится",
    "проходит": "проводится",
    "руб": "₽",
    "рублей": "₽",
    "рубля": "₽",
    "рубль": "₽",
}
_STATUS = {
    "не",
    "нет",
    "без",
    "нельзя",
    "можно",
    "отменен",
    "отменена",
    "отменено",
    "перенесен",
    "перенесена",
    "закрыт",
    "закрыта",
    "закрыто",
    "открыт",
    "открыта",
    "открыто",
    "запрещен",
    "запрещено",
    "разрешен",
    "разрешено",
    "₽",
    "$",
    "€",
    "£",
    "¥",
    "%",
}


@dataclass(frozen=True, slots=True)
class Change:
    """Объяснимое изменение. Оценка от 0 до 1 не является вероятностью."""

    before: str
    after: str
    reason: str
    score: float


def _fold(text: str) -> str:
    return text.casefold().replace("ё", "е")


def _terms(text: str) -> list[str]:
    return [_SYNONYMS.get(word, word) for word in _TOKEN.findall(_fold(text))]


def _cosine(left: list[str], right: list[str]) -> float:
    a, b = Counter(left), Counter(right)
    if a == b:
        return 1.0
    if not a or not b:
        return 0.0
    # Для двух документов IDF общего термина равен 1, уникального — 1 + ln(3/2).
    rare = 1 + math.log(3 / 2)
    dot = sum(count * b[word] for word, count in a.items())

    def squared_norm(own: Counter[str], other: Counter[str]) -> float:
        return sum((n if word in other else n * rare) ** 2 for word, n in own.items())

    return min(1.0, dot / math.sqrt(squared_norm(a, b) * squared_norm(b, a)))


def similarity(left: str, right: str) -> float:
    """Косинус TF-IDF двух текстов после словарной нормализации."""
    return _cosine(_terms(left), _terms(right))


def _edits(old: str, new: str) -> Iterator[tuple[str, str]]:
    """Выравниваем строки, исключая точные переносы и сохраняя кратность."""
    a, b = old.splitlines(), new.splitlines()
    spans = [
        (a[i:j], b[k:m])
        for kind, i, j, k, m in SequenceMatcher(None, a, b, autojunk=False).get_opcodes()
        if kind != "equal"
    ]
    removed = Counter(line for left, _ in spans for line in left)
    added = Counter(line for _, right in spans for line in right)
    moved_left = removed & added
    moved_right = moved_left.copy()

    def remaining(blocks: list[str], moved: Counter[str]) -> Iterator[str]:
        for block in blocks:
            if moved[block]:
                moved[block] -= 1
            else:
                yield block

    for left, right in spans:
        yield from zip_longest(
            remaining(left, moved_left), remaining(right, moved_right), fillvalue=""
        )


def _classify(before: str, after: str) -> Change:
    if not before or not after:
        return Change(before, after, "Добавлен блок" if after else "Удалён блок", 1.0)
    if _NUMBER.findall(before) != _NUMBER.findall(after):
        return Change(before, after, "Изменились числа", 1.0)
    a, b = _terms(before), _terms(after)
    if [t for t in a if t in _STATUS] != [t for t in b if t in _STATUS]:
        return Change(before, after, "Изменился статус", 1.0)
    return Change(before, after, "Изменился текст", 1 - _cosine(a, b))


def compare(old: str, new: str, interests: str = "", sensitivity: float = 0.5) -> list[Change]:
    """Отобрать правки по любой из подстрок интересов и порогу значимости."""
    if not 0 <= sensitivity <= 1:
        raise ValueError("Чувствительность должна быть от 0 до 1")
    if old == new:
        return []
    topics = [_fold(s.strip()) for s in interests.split(",") if s.strip()]
    threshold = 0.35 * (1 - sensitivity)
    changes = []
    for before, after in _edits(old, new):
        if topics:
            context = _fold(before + "\n" + after)
            if not any(term in context for term in topics):
                continue
        change = _classify(before, after)
        if change.score > threshold:
            changes.append(change)
    return changes


def _excerpt(text: str, start: int, limit: int = 170) -> str:
    if not text:
        return "—"
    start = min(start, max(0, len(text) - limit))
    return (
        ("…" if start else "")
        + text[start : start + limit]
        + ("…" if len(text) > start + limit else "")
    )


def summarize(title: str, url: str, timestamp: str, changes: list[Change]) -> str:
    """Выжимка без HTML. Для длинных строк показываем место первой правки."""
    # Не превращаем длинный адрес в рабочую ссылку на другую страницу.
    source = url if len(url.encode("utf-16-le")) // 2 <= 2800 else "Адрес в истории страницы"
    message = f"Изменения • {title[:120]}\n{timestamp}\n{source}\n"
    for index, change in enumerate(changes):
        old, new = change.before, change.after
        first = next((i for i, (x, y) in enumerate(zip_longest(old, new)) if x != y), 0)
        start = max(0, first - 55)
        item = f"\n{change.reason}\nБыло: {_excerpt(old, start)}\nСтало: {_excerpt(new, start)}\n"
        # Резерв для строки с количеством остальных изменений.
        if index >= 5 or len((message + item).encode("utf-16-le")) // 2 > 4000:
            message += f"\nИ ещё {len(changes) - index}. Подробности в истории."
            break
        message += item
    return message.rstrip()
