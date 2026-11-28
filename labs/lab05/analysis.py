"""Очищення первинної таблиці, групові зведення, NumPy та кореляція."""

from __future__ import annotations

import math
import re
from dataclasses import dataclass
from datetime import date

import numpy as np
import pandas as pd
from scipy import stats

VALID_GROUPS = ("group-1", "group-2", "group-3", "group-4")
MISSING_Y_MARKERS = ("", "—")
MIN_PAIRS = 3
DATE_PATTERN = re.compile(r"\d{4}-\d{2}-\d{2}")

STATUS_OK = "ok"
STATUS_INSUFFICIENT = "insufficient_data"
STATUS_CONSTANT = "constant_input"

GROUP_SUMMARY_COLUMNS = [
    "group",
    "rows",
    "known_y",
    "missing_y",
    "mean_y",
    "median_y",
    "above_count",
]


class AnalysisError(Exception):
    """Обчислення дало невизначений або нескінченний результат."""


class NoValidRowsError(Exception):
    """Після очищення не залишилося жодного придатного рядка."""


@dataclass(frozen=True)
class CleaningResult:
    clean: pd.DataFrame
    rejected: pd.DataFrame
    quality: dict[str, int]


# ---------------------------------------------------------------- очищення


def _is_valid_date(text: str) -> bool:
    """Реальна календарна дата точно у форматі YYYY-MM-DD."""
    if not DATE_PATTERN.fullmatch(text):
        return False
    try:
        date.fromisoformat(text)
    except ValueError:
        return False
    return True


def _to_number(column: pd.Series) -> pd.Series:
    """Рядки → числа: обрізання пробілів, кома → крапка, текст → NaN."""
    normalized = column.fillna("").astype(str).str.strip().str.replace(",", ".")
    return pd.to_numeric(normalized, errors="coerce")


def _number_problem(raw: pd.Series, numbers: pd.Series) -> pd.Series:
    """Причина непридатності числа або порожній рядок, якщо число правильне."""
    text = raw.fillna("").astype(str).str.strip()
    finite = numbers.notna() & np.isfinite(numbers.astype(float))
    negative = finite & (numbers < 0)
    problem = pd.Series("", index=raw.index, dtype=object)
    problem[~finite] = ("неправильне число: '" + text + "'")[~finite]
    problem[negative] = ("від'ємне число: '" + text + "'")[negative]
    return problem


def clean_records(raw: pd.DataFrame) -> CleaningResult:
    """Застосовує правила розділу 3.3 у визначеному порядку."""
    table = raw.copy().reset_index(drop=True)
    for column in ("record_id", "observed_at", "group", "x", "y"):
        table[column] = table[column].fillna("").astype(str).str.strip()

    reason = pd.Series("", index=table.index, dtype=object)

    def add_reason(mask: pd.Series, text: pd.Series | str) -> None:
        target = mask & (reason == "")
        if isinstance(text, pd.Series):
            reason[target] = text[target]
        else:
            reason[target] = text

    # 1. Обов'язкові поля.
    add_reason(table["record_id"] == "", "порожній record_id")
    add_reason(
        ~table["observed_at"].map(_is_valid_date),
        "неправильна дата observed_at: '" + table["observed_at"] + "'",
    )
    add_reason(
        ~table["group"].isin(VALID_GROUPS),
        "невідома група: '" + table["group"] + "'",
    )

    # 2. Числа. x обов'язковий; для y дозволено пропуск ("" або "—").
    x_num = _to_number(table["x"])
    x_problem = _number_problem(table["x"], x_num)
    add_reason(table["x"] == "", "відсутнє значення x")
    add_reason(x_problem != "", "x: " + x_problem)

    y_missing = table["y"].isin(MISSING_Y_MARKERS)
    y_num = _to_number(table["y"])
    y_problem = _number_problem(table["y"], y_num)
    add_reason(~y_missing & (y_problem != ""), "y: " + y_problem)

    # 3. Відхилення непридатних рядків (первинні поля + reason).
    bad = reason != ""
    rejected = raw.loc[bad].copy()
    rejected["reason"] = reason[bad].to_numpy()

    valid = table.loc[~bad].copy()
    valid["x"] = x_num[~bad].astype(float)
    valid["y"] = y_num[~bad].where(~y_missing[~bad]).astype(float)
    valid["observed_at"] = pd.to_datetime(valid["observed_at"], format="%Y-%m-%d")

    # 4. Дублікати за record_id: перша поява (page_1, потім page_2).
    order = {"page_1.html": 1, "page_2.html": 2}
    valid = valid.sort_values(
        ["source_file", "card_index"],
        key=lambda s: s.map(order).fillna(99) if s.name == "source_file" else s,
        kind="stable",
    )
    clean = valid.drop_duplicates(subset="record_id", keep="first")
    duplicate_count = len(valid) - len(clean)
    clean = clean.reset_index(drop=True)

    quality = {
        "raw_count": len(raw),
        "rejected_count": int(bad.sum()),
        "duplicate_count": int(duplicate_count),
        "clean_count": len(clean),
        "missing_y_count": int(clean["y"].isna().sum()),
    }
    total = (
        quality["rejected_count"] + quality["duplicate_count"] + quality["clean_count"]
    )
    if quality["raw_count"] != total:
        raise AnalysisError(
            "Порушено баланс raw_count = rejected + duplicate + clean: "
            f"{quality['raw_count']} != {total}"
        )
    return CleaningResult(clean=clean, rejected=rejected, quality=quality)


# --------------------------------------------------------------- зведення


def build_group_summary(clean: pd.DataFrame, threshold: float) -> pd.DataFrame:
    """Групове зведення: кількості, середнє, медіана, кількість y >= T."""
    if clean.empty:
        return pd.DataFrame(columns=GROUP_SUMMARY_COLUMNS)
    summary = (
        clean.assign(above=clean["y"].ge(threshold))  # NaN >= T дає False
        .groupby("group", sort=True)
        .agg(
            rows=("y", "size"),
            known_y=("y", "count"),
            mean_y=("y", "mean"),
            median_y=("y", "median"),
            above_count=("above", "sum"),
        )
        .reset_index()
    )
    summary["missing_y"] = summary["rows"] - summary["known_y"]
    summary["above_count"] = summary["above_count"].astype(int)
    return summary[GROUP_SUMMARY_COLUMNS].sort_values("group").reset_index(drop=True)


def numpy_summary(clean: pd.DataFrame) -> dict[str, float | None]:
    """Середнє та стандартне відхилення (ddof=0) усіх відомих y."""
    values = clean["y"].dropna().to_numpy(dtype=float)
    if values.size == 0:
        return {"mean_y": None, "std_y": None}
    if not np.all(np.isfinite(values)):
        raise AnalysisError("Масив y містить нескінченні значення")
    mean = float(np.mean(values))
    std = float(np.std(values, ddof=0))
    if not (math.isfinite(mean) and math.isfinite(std)):
        raise AnalysisError("Середнє або стандартне відхилення не визначене")
    return {"mean_y": mean, "std_y": std}


def pearson_result(x: pd.Series, y: pd.Series) -> dict[str, object]:
    """Коефіцієнт Пірсона для повних пар (x, y) з тих самих рядків."""
    mask = x.notna() & y.notna()  # одна маска для обох стовпців
    xs = x[mask].to_numpy(dtype=float)
    ys = y[mask].to_numpy(dtype=float)
    pairs = int(mask.sum())
    if pairs < MIN_PAIRS:
        return {"pairs": pairs, "r": None, "status": STATUS_INSUFFICIENT}
    if np.all(xs == xs[0]) or np.all(ys == ys[0]):
        return {"pairs": pairs, "r": None, "status": STATUS_CONSTANT}
    r = float(stats.pearsonr(xs, ys).statistic)
    if not math.isfinite(r):
        raise AnalysisError(f"pearsonr повернув невизначене значення для {pairs} пар")
    return {"pairs": pairs, "r": r, "status": STATUS_OK}


def correlation_report(clean: pd.DataFrame) -> dict[str, object]:
    """Кореляція для всього набору та окремо для кожної групи."""
    by_group = {
        str(name): pearson_result(part["x"], part["y"])
        for name, part in clean.groupby("group", sort=True)
    }
    return {
        "overall": pearson_result(clean["x"], clean["y"]),
        "by_group": by_group,
    }


def analyze(clean: pd.DataFrame, threshold: float) -> dict[str, object]:
    """Усі обчислення над чистою таблицею."""
    return {
        "group_summary": build_group_summary(clean, threshold),
        "numpy_summary": numpy_summary(clean),
        "correlation": correlation_report(clean),
    }


def build_summary(
    variant: int,
    threshold: float,
    quality: dict[str, int],
    numbers: dict[str, float | None],
    correlation: dict[str, object],
) -> dict[str, object]:
    """Збирає структуру summary.json (числа Python, None замість NaN)."""

    def plain(value: object) -> object:
        if isinstance(value, dict):
            return {str(k): plain(v) for k, v in value.items()}
        if isinstance(value, np.integer):
            return int(value)
        if isinstance(value, (float, np.floating)):
            number = float(value)
            return number if math.isfinite(number) else None
        return value

    threshold_value: int | float = (
        int(threshold) if float(threshold).is_integer() else float(threshold)
    )
    return {
        "variant": int(variant),
        "threshold": threshold_value,
        "quality": plain(quality),
        "numpy_summary": plain(numbers),
        "correlation": plain(correlation),
    }


def conclusion_text(
    group_summary: pd.DataFrame,
    correlation: dict[str, object],
    threshold: float,
) -> str:
    """Короткий висновок для варіанта 10 (енергоспоживання будівель)."""
    lines: list[str] = []
    if group_summary.empty or group_summary["above_count"].max() == 0:
        lines.append(f"Жодне спостереження не досягло порога {threshold} кВт·год.")
    else:
        top = group_summary["above_count"].max()
        leaders = group_summary.loc[group_summary["above_count"] == top, "group"]
        lines.append(
            f"Найбільше діб зі споживанням >= {threshold} кВт·год: "
            f"{', '.join(leaders)} ({top})."
        )
    overall = correlation["overall"]
    if overall["status"] == STATUS_OK:
        lines.append(
            f"Загальний r = {overall['r']:.3f} за {overall['pairs']} парами "
            "(кількість приладів ↔ споживання)."
        )
    else:
        lines.append(f"Загальна кореляція: {overall['status']}.")
    for name, result in correlation["by_group"].items():
        shown = f"r = {result['r']:.3f}" if result["r"] is not None else "r = null"
        lines.append(f"  {name}: {shown}, {result['status']}, пар {result['pairs']}")
    return "\n".join(lines)
