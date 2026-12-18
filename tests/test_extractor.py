"""Contract tests for the text consumed by the diff engine."""

import pytest

from smartwebtracker.extractor import extract, normalize


def test_noise_and_hidden_content_are_discarded() -> None:
    html = """
    <head><title>Страница</title></head><body>
      <nav>Новости</nav><div class="top-ad">Акция</div><script>alert()</script>
      <p class="cookie-banner">OK</p><div id="visitor-counter">159</div>
      <div class="clock">13:45</div><p style="display: none;">невидимо</p>
      <footer>Версия 4</footer><p aria-hidden="true">99</p>
      <p hidden>Текст</p><!-- шум --><p>Обновление 15.12.2026 в 13:15</p>
    </body>"""
    assert extract(html) == "Обновление 15.12.2026 в 13:15"


def test_normalization_is_idempotent() -> None:
    text = normalize("  Чаи\u0306\t\t  1 200 ₽  \r\n\n\u200bЭкзамен\ufeff  ")
    assert text == "Чай 1 200 ₽\nЭкзамен"
    assert normalize(text) == text


def test_formatting_inline_markup_and_line_breaks() -> None:
    a = "<p>Курс    <b>Py</b>thon</p><div>Пара\nв <time>09:30</time></div>"
    b = "<section>Курс Python<br>Пара в 09:30</section>"
    assert extract(a) == extract(b) == "Курс Python\nПара в 09:30"


def test_each_table_row_retains_cell_context() -> None:
    data = """<table><tr><th>Название</th><th>Цена</th></tr>
      <tr><td><p>Чай</p></td><td>12,50 ₽</td></tr></table>"""
    assert extract(data) == "Название | Цена\nЧай | 12,50 ₽"


def test_empty_and_large_pages() -> None:
    assert extract("<html><script>1</script></html>") == ""
    with pytest.raises(ValueError):
        extract("<p>текст</p>" * 1001)
    with pytest.raises(ValueError):
        extract("я" * 50_001)


def test_table_indentation_does_not_create_a_phantom_column() -> None:
    a = "<table><tr>\n   <td>А</td>\n<td>Б</td>\n</tr></table>"
    b = "<table><tr><td>А</td><td>Б</td></tr></table>"
    assert extract(a) == extract(b) == "А | Б"


def test_malformed_numeric_entity_is_reported_in_russian() -> None:
    with pytest.raises(ValueError, match="HTML"):
        extract("<p>&#" + "9" * 10_000 + ";</p>")
