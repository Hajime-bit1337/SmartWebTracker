"""Проверки правил значимости, независимые от экспериментальной разметки."""

import math

import pytest

from smartwebtracker.analysis import Change, compare, similarity, summarize


@pytest.mark.parametrize(
    ("before", "after"),
    [
        ("10:00", "12:30"),
        ("17.05.26", "17.06.26"),
        ("1 999 ₽", "1 998 ₽"),
        ("1,5 %", "1,8 %"),
        ("10−20", "20−10"),
        ("+18", "−18"),
        ("0.00", "0:00"),
        ("v2.11.3", "v2.12.3"),
        ("08:00, 13:15", "13:15, 08:00"),
    ],
)
def test_numbers_override_almost_identical_context(before: str, after: str) -> None:
    prefix = "Кафедра информатики сообщает о новой записи в расписании " * 60
    changes = compare(prefix + before, prefix + after, sensitivity=0)
    assert changes == [Change(prefix + before, prefix + after, "Изменились числа", 1.0)]


@pytest.mark.parametrize(
    ("old", "new"),
    [
        ("", ""),
        ("Зачёт 15 мая", "зачет 15 мая!"),
        ("Событие в пятницу", "В пятницу событие"),
        ("Цена услуги", "Стоимость услуги"),
        ("Семинар стартует в 13:45", "Семинар начнётся в 13:45"),
        ("Сессия\nПрактика", "Практика\nСессия"),
        ("Привет!", "Привет."),
    ],
)
def test_noise_and_supported_paraphrases(old: str, new: str) -> None:
    assert not compare(old, new, sensitivity=1)


def test_date_and_status_survive_multiple_edits() -> None:
    old = "Олимпиада\nАудитория 506\nТур пройдёт очно\nЗапись открыта"
    new = "Олимпиада\nАудитория 512\nТур пройдёт очно\nЗапись закрыта\nРезультаты завтра"
    changes = compare(old, new)
    assert [c.reason for c in changes] == ["Изменились числа", "Изменился статус", "Добавлен блок"]
    assert changes[0].before == "Аудитория 506"
    assert changes[0].after == "Аудитория 512"
    assert changes[2].before == ""


def test_relevance_is_case_insensitive_and_applies_to_both_versions() -> None:
    assert not compare("Математика 12", "Математика 18", interests="физика")
    deleted = compare("Опрос\nPython 12", "Опрос", interests="Физика,  PYTHON  ")
    assert deleted == [Change("Python 12", "", "Удалён блок", 1.0)]
    assert compare("Опрос", "Опрос\nНОВОСТЬ", "новость")
    assert compare("Опрос", "Опрос\nВстреча", ",  ,")


def test_sensitivity_and_negation() -> None:
    common = "пространство геометрия курс семинар теория графы факультет аудитория институт"
    assert not compare(common + " утром", common + " вечером", sensitivity=0)
    [edit] = compare(common + " утром", common + " вечером", sensitivity=1)
    assert 0 < edit.score < 1 and edit.reason == "Изменился текст"
    assert compare(common + " доступна", common + " не доступна", sensitivity=0)


def test_cosine_with_smoothing_matches_manual_example() -> None:
    # Vectors (1, k, 0) and (1, 0, k).
    k = 1 + math.log(3 / 2)
    assert similarity("чай кофе", "чай вода") == pytest.approx(1 / (1 + k**2))
    assert similarity("цена", "стоимость") == 1
    assert similarity("среда", "пятница") == 0
    assert similarity("", "") == 1
    assert similarity("пятница", "") == 0


@pytest.mark.parametrize("sensitivity", [-0.01, 1.01, float("nan")])
def test_bad_sensitivity(sensitivity: float) -> None:
    with pytest.raises(ValueError):
        compare("А", "Б", sensitivity=sensitivity)


def test_duplicate_blocks_count_and_moves() -> None:
    assert compare("Отчёт\nОтчёт", "Отчёт") == [Change("Отчёт", "", "Удалён блок", 1)]
    assert not compare("A\nB\nC\nD", "C\nD\nA\nB")
    assert len(compare("A\nB\nC", "C\nB\nA\nПремия")) == 1


def test_summary_has_evidence_and_respects_telegram_limit() -> None:
    title, url, when = "Курс", "https://example.org/python", "2026-03-16 12:45 UTC"
    before = "Программирование на Python · 10:00 · аудитория 301"
    after = before.replace("10:00", "12:30")
    msg = summarize(title, url, when, compare(before, after))
    for value in (before, after, url, title, when, "Было", "Стало"):
        assert value in msg
    long_text = "📚" * 2500
    edits = compare(long_text + "90", long_text + "20") * 55
    msg = summarize(title, url, when, edits)
    assert len(msg.encode("utf-16-le")) // 2 <= 4096
    assert "90" in msg and "20" in msg and url in msg and "ещё" in msg.lower()


def test_add_remove_summary() -> None:
    changes = compare("Старт\nФинал", "Финал\nНаграждение")
    msg = summarize("Спорт", "demo://news", "2026-07-14", changes)
    assert "Старт" in msg and "Награждение" in msg and "—" in msg


def test_metrics_counts_and_zero_division() -> None:
    from experiments.run import metrics

    result = metrics([1, 0, 0, 1, 1], [True, False, True, False, True])
    assert (result["tp"], result["tn"], result["fp"], result["fn"]) == (2, 1, 1, 1)
    assert result["accuracy"] == 0.6
    for name in ("precision", "recall", "f1"):
        assert result[name] == pytest.approx(2 / 3)
        assert metrics([0], [False])[name] == 0


def test_experiment_compares_same_pairs_and_exposes_errors() -> None:
    from experiments.run import METHODS, load_cases, predict

    cases = load_cases()
    assert len(cases) == len({row["id"] for row in cases}) == 60
    assert sum(row["expected"] for row in cases) == 30
    decisions = {key: predict(key, cases) for key in METHODS}
    assert len(decisions) == 5
    assert all(len(vector) == 60 for vector in decisions.values())
    assert decisions["html"][0] and not decisions["combined"][0]
    assert decisions["combined"][30]  # 450 → 490


def test_summary_preserves_long_ascii_url_and_never_invents_short_url() -> None:
    url = "https://example.org/" + "a" * 2000
    assert url in summarize("A", url, "UTC", compare("15", "16"))
    huge = "https://example.org/" + "📚" * 2000
    message = summarize("A", huge, "UTC", compare("15", "16"))
    assert "https://" not in message and "истории" in message
