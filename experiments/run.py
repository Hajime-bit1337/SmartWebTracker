"""Сравнить пять детекторов на одних и тех же парах HTML."""

from __future__ import annotations

import csv
import hashlib
import json
import platform
from collections.abc import Sequence
from difflib import SequenceMatcher
from importlib.metadata import version
from pathlib import Path
from statistics import mean
from time import perf_counter_ns
from typing import Any, TypedDict

from smartwebtracker.analysis import compare, similarity
from smartwebtracker.extractor import extract

ROOT = Path(__file__).resolve().parent
REPEATS = 25
METHODS = {
    "html": "Исходный HTML",
    "text": "Очищенный текст",
    "diff": "Текстовый diff",
    "semantic": "TF-IDF и словарь",
    "combined": "Комбинированный",
}


class Case(TypedDict):
    """Метка доступна оценщику, но не функции принятия решения."""

    id: str
    group: str
    expected: int
    reason: str
    interests: str
    old: str
    new: str


def load_cases() -> list[Case]:
    """Прочитать пары и проверить, что метки однозначны."""
    cases: list[Case] = json.loads((ROOT / "cases.json").read_text(encoding="utf-8"))
    if not cases or len({c["id"] for c in cases}) != len(cases):
        raise ValueError("Набор пуст или идентификаторы повторяются")
    if any(c["expected"] not in (0, 1) for c in cases):
        raise ValueError("Метка должна быть 0 или 1")
    return cases


def detect(method: str, old_html: str, new_html: str, interests: str) -> bool:
    """Решение о выдаче хотя бы одного уведомления для пары снимков."""
    if method == "html":
        return old_html != new_html
    old, new = extract(old_html), extract(new_html)
    if method == "text":
        return old != new
    if method == "diff":
        ratio = SequenceMatcher(None, old.split(), new.split(), autojunk=False).ratio()
        return ratio < 0.90
    if method == "semantic":
        return 1 - similarity(old, new) > 0.175
    if method == "combined":
        if hashlib.sha256(old.encode()).digest() == hashlib.sha256(new.encode()).digest():
            return False
        return bool(compare(old, new, interests))
    raise ValueError(f"Неизвестный метод {method}")


def predict(method: str, cases: list[Case]) -> list[bool]:
    """Получить вектор решений. Метка и её обоснование не передаются детектору."""
    return [detect(method, c["old"], c["new"], c["interests"]) for c in cases]


def metrics(expected: list[int], actual: list[bool]) -> dict[str, float]:
    """Метрики положительного класса. При нулевом знаменателе возвращаем 0."""
    pairs = list(zip(expected, actual, strict=True))
    tp = pairs.count((1, True))
    tn = pairs.count((0, False))
    fp = pairs.count((0, True))
    fn = pairs.count((1, False))
    return {
        "tp": tp,
        "tn": tn,
        "fp": fp,
        "fn": fn,
        "accuracy": (tp + tn) / max(1, len(pairs)),
        "precision": tp / max(1, tp + fp),
        "recall": tp / max(1, tp + fn),
        "f1": 2 * tp / max(1, 2 * tp + fp + fn),
    }


def _write_csv(name: str, rows: Sequence[dict[str, Any]]) -> None:
    with (ROOT / name).open("w", encoding="utf-8", newline="") as output:
        writer = csv.DictWriter(output, fieldnames=rows[0].keys(), lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)


def benchmark(cases: list[Case]) -> tuple[dict[str, list[bool]], dict[str, float]]:
    """Один прогрев, затем 25 проходов с ротацией порядка методов."""
    names = list(METHODS)
    decisions = {key: predict(key, cases) for key in names}
    batches = []
    for trial in range(REPEATS):
        start = trial % len(names)
        times = {}
        for key in names[start:] + names[:start]:
            since = perf_counter_ns()
            values = predict(key, cases)
            times[key] = perf_counter_ns() - since
            if values != decisions[key]:
                raise RuntimeError(f"Неповторяемое решение {key}, проход {trial + 1}")
        batches.append({"round": trial + 1, **times})
    _write_csv("timings_ns.csv", batches)
    avg_us = {key: mean(b[key] for b in batches) / (1000 * len(cases)) for key in names}
    return decisions, avg_us


def _result_table(title: str, rows: list[dict[str, Any]], with_time: bool) -> str:
    table = [
        title,
        "",
        "| Метод | TP | TN | FP | FN | Accuracy | Precision | Recall | F1 |"
        + (" мкс/пара |" if with_time else ""),
        "|:---|" + "---:|" * (9 if with_time else 8),
    ]
    for row in rows:
        counts = " | ".join(str(row[m]) for m in ("tp", "tn", "fp", "fn"))
        scores = " | ".join(f"{row[m]:.3f}" for m in ("accuracy", "precision", "recall", "f1"))
        timing = f" {row['mean_us']:.2f} |" if with_time else ""
        table.append(f"| {METHODS[row['method']]} | {counts} | {scores} |{timing}")
    return "\n".join(table)


def generate() -> None:
    """Пересчитать результаты, графики и компактный протокол эксперимента."""
    from .plots import charts

    cases = load_cases()
    labels = [c["expected"] for c in cases]
    decisions, times = benchmark(cases)
    all_rows = [
        {"method": key, **metrics(labels, values), "mean_us": round(times[key], 4)}
        for key, values in decisions.items()
    ]
    # Контрольный срез исключает преимущество от знания пользовательской темы.
    subset = [i for i, c in enumerate(cases) if not c["interests"]]
    subset_rows = [
        {"method": key, **metrics([labels[i] for i in subset], [values[i] for i in subset])}
        for key, values in decisions.items()
    ]
    _write_csv("results.csv", all_rows)
    _write_csv("without_topics.csv", subset_rows)
    _write_csv(
        "predictions.csv",
        [
            {
                "id": c["id"],
                "group": c["group"],
                "expected": c["expected"],
                **{key: int(values[i]) for key, values in decisions.items()},
            }
            for i, c in enumerate(cases)
        ],
    )
    charts(ROOT, list(METHODS.values()), all_rows)
    digest = hashlib.sha256((ROOT / "cases.json").read_bytes()).hexdigest()
    lines = [
        "# Сравнение пяти методов",
        f"В наборе {len(cases)} пар HTML, из них {sum(labels)} требуют уведомления. "
        "Положительный исход означает хотя бы одну значимую правку в паре. "
        "Число ошибок FP равно числу ложных уведомлений, FN — числу пропусков.",
        _result_table("## Весь набор", all_rows, True),
        _result_table(f"## Пары без фильтра интересов ({len(subset)})", subset_rows, False),
        "## Ошибки комбинированного метода",
    ]
    for i, decision in enumerate(decisions["combined"]):
        if decision != labels[i]:
            c = cases[i]
            outcome = "Ложное уведомление" if decision else "Пропуск"
            lines.append(
                f"- **{c['id']}**. {outcome}. {c['reason']}. "
                f"«{extract(c['old'])}» → «{extract(c['new'])}»."
            )
    lines.extend(
        [
            "## Условия измерения",
            f"Python {platform.python_version()}, {platform.system()} {platform.machine()}, "
            f"Beautiful Soup {version('beautifulsoup4')}, Matplotlib {version('matplotlib')}. "
            f"SHA-256 файла cases.json — `{digest}`.",
            f"После одного прогрева каждый метод выполняет {REPEATS} проходов. "
            "Порядок методов меняется по кругу. Время прохода измеряется perf_counter_ns, "
            "затем среднее делится на число пар и 1000. Время включает обработку обеих HTML-строк "
            "из памяти, без сети, базы, уведомления, расчёта метрик и отрисовки. "
            "Повторы измеряют время и стабильность, размер выборки от этого не меняется.",
            "Методы, пороги и ограничения разобраны в [описании алгоритмов](../docs/ALGORITHMS.md). "
            "Измерения относятся к этому небольшому размеченному набору, без оценки переноса на новые сайты.",
            "![F1](quality.png)\n\n![Ошибки](errors.png)",
        ]
    )
    (ROOT / "RESULTS.md").write_text("\n\n".join(lines) + "\n", encoding="utf-8")
    print(_result_table("Весь набор", all_rows, True))


if __name__ == "__main__":
    generate()
