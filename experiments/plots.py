"""Два графика для отчёта. Matplotlib нужен только при генерации файлов."""

from pathlib import Path
from typing import Any

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
from matplotlib.axes import Axes  # noqa: E402
from matplotlib.figure import Figure  # noqa: E402

INK = "#122C43"
TEAL = "#00796E"
BLUE = "#456A9B"
RUST = "#B54825"
SUBDUED = "#495F72"


def _canvas(title: str, labels: list[str], subtitle: str) -> tuple[Figure, Axes]:
    fig, axis = plt.subplots(figsize=(12.8, 7.2), dpi=125)
    fig.subplots_adjust(left=0.30, right=0.93, top=0.78, bottom=0.11)
    fig.text(0.048, 0.885, title, size=24, weight="bold", color=INK)
    fig.text(0.048, 0.827, subtitle, size=14, color=SUBDUED)
    axis.set_yticks(range(len(labels)), labels, fontsize=15, color=INK)
    axis.set_ylim(len(labels) - 0.5, -0.5)
    axis.set_axisbelow(True)
    axis.grid(axis="x", color="#DEE7EF", linewidth=1)
    axis.tick_params(axis="both", length=0, pad=10)
    axis.tick_params(axis="x", labelsize=13, colors=SUBDUED)
    for spine in axis.spines.values():
        spine.set_visible(False)
    return fig, axis


def charts(folder: Path, labels: list[str], rows: list[dict[str, Any]]) -> None:
    """Сохранить F1 на полной шкале и две категории ошибок с прямыми подписями."""
    total = sum(rows[0][field] for field in ("tp", "tn", "fp", "fn"))
    fig, axis = _canvas(
        "Качество обнаружения изменений",
        labels,
        f"F1 на {total} парах HTML. Чем ближе значение к единице, тем лучше.",
    )
    axis.set_xlim(0, 1.055)
    axis.set_xticks([i / 5 for i in range(6)], ["0", "0,2", "0,4", "0,6", "0,8", "1"])
    for i, row in enumerate(rows):
        value = row["f1"]
        color = TEAL if row["method"] == "combined" else BLUE
        axis.barh(i, value, height=0.51, color=color)
        axis.text(
            value + 0.016,
            i,
            f"{value:.3f}".replace(".", ","),
            va="center",
            color=INK,
            fontsize=15,
            weight="bold",
        )
    fig.savefig(folder / "quality.png")
    plt.close(fig)

    fig, axis = _canvas(
        "Ложные уведомления и пропуски",
        labels,
        f"Число ошибок на {total} парах HTML. Для каждой пары ожидается одно решение.",
    )
    largest = max(max(row["fp"], row["fn"]) for row in rows)
    cap = max(5, 5 * (largest // 5 + 1))
    axis.set_xlim(0, cap + 1)
    axis.set_xticks(range(0, cap + 1, 5))
    for key, offset, color, label in [
        ("fp", -0.16, RUST, "Ложные уведомления"),
        ("fn", 0.16, BLUE, "Пропуски"),
    ]:
        positions = [i + offset for i in range(len(rows))]
        values = [row[key] for row in rows]
        axis.barh(positions, values, height=0.26, color=color, label=label)
        for y, value in zip(positions, values, strict=True):
            axis.text(
                value + 0.36, y, str(value), va="center", color=color, fontsize=13, weight="bold"
            )
    axis.legend(loc="lower right", frameon=False, labelcolor=INK, fontsize=14)
    fig.savefig(folder / "errors.png")
    plt.close(fig)
