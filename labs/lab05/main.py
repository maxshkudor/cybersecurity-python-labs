"""Запуск ЛР5: HTML → clean.csv, rejected.csv, group_summary.csv, summary.json.

Приклад:
    python -m labs.lab05.main --input-dir labs/lab05/data/variant_10 \
        --output-dir labs/lab05/results/run_01
"""

from __future__ import annotations

import argparse
import json
import sys
from dataclasses import dataclass
from pathlib import Path

import pandas as pd

from labs.lab05.analysis import (
    AnalysisError,
    NoValidRowsError,
    analyze,
    build_summary,
    clean_records,
    conclusion_text,
)
from labs.lab05.parsing import InputFileError, PageStructureError, load_raw_table
from shared.student import VARIANT_NUMBER


@dataclass(frozen=True)
class VariantConfig:
    domain: str
    x_label: str
    y_label: str
    threshold: float


VARIANTS = {
    10: VariantConfig(
        domain="Енергоспоживання: добове спостереження будівлі",
        x_label="Кількість активних приладів",
        y_label="Споживання, кВт·год",
        threshold=20,
    ),
}

OUTPUT_FILES = ("clean.csv", "rejected.csv", "group_summary.csv", "summary.json")


class OutputDirError(Exception):
    """Каталог результатів непридатний (непорожній або не є каталогом)."""


def get_variant_config(variant: int = VARIANT_NUMBER) -> VariantConfig:
    try:
        return VARIANTS[variant]
    except KeyError:
        raise ValueError(f"Налаштування для варіанта {variant} не задані") from None


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="ЛР5: парсинг HTML-сторінок та аналіз даних варіанта."
    )
    parser.add_argument(
        "--input-dir", type=Path, required=True, help="каталог з page_1/page_2.html"
    )
    parser.add_argument(
        "--output-dir",
        type=Path,
        required=True,
        help="новий або порожній каталог для результатів",
    )
    return parser.parse_args(argv)


def check_output_dir(path: Path) -> None:
    """Захист від перезапису: дозволено лише новий або порожній каталог."""
    if path.exists():
        if not path.is_dir():
            raise OutputDirError(f"Шлях результатів не є каталогом: {path}")
        if any(path.iterdir()):
            raise OutputDirError(
                f"Каталог результатів непорожній, перезапис заборонено: {path}"
            )


def _date_frame(frame: pd.DataFrame) -> pd.DataFrame:
    result = frame.copy()
    result["observed_at"] = result["observed_at"].dt.strftime("%Y-%m-%d")
    return result


def write_outputs(
    output_dir: Path,
    clean: pd.DataFrame,
    rejected: pd.DataFrame,
    group_summary: pd.DataFrame,
    summary: dict[str, object],
) -> None:
    # Серіалізуємо JSON до створення файлів, щоб NaN не потрапив у результат.
    summary_text = json.dumps(summary, ensure_ascii=False, indent=2, allow_nan=False)
    output_dir.mkdir(parents=True, exist_ok=True)
    _date_frame(clean).to_csv(output_dir / "clean.csv", index=False, encoding="utf-8")
    rejected.to_csv(output_dir / "rejected.csv", index=False, encoding="utf-8")
    group_summary.to_csv(
        output_dir / "group_summary.csv", index=False, encoding="utf-8"
    )
    (output_dir / "summary.json").write_text(summary_text + "\n", encoding="utf-8")


def run(input_dir: Path, output_dir: Path, variant: int = VARIANT_NUMBER) -> dict:
    """Повний конвеєр. Спершу читання й аналіз, потім запис файлів."""
    config = get_variant_config(variant)
    check_output_dir(output_dir)

    raw = load_raw_table(input_dir)
    cleaning = clean_records(raw)
    if cleaning.clean.empty:
        raise NoValidRowsError("Після очищення не залишилося придатних рядків")

    results = analyze(cleaning.clean, config.threshold)
    summary = build_summary(
        variant,
        config.threshold,
        cleaning.quality,
        results["numpy_summary"],
        results["correlation"],
    )
    try:
        write_outputs(
            output_dir,
            cleaning.clean,
            cleaning.rejected,
            results["group_summary"],
            summary,
        )
    except (OSError, ValueError) as error:
        raise OSError(
            f"Не вдалося записати результати в {output_dir}: {error}. "
            "Результат неповний."
        ) from error

    return {
        "summary": summary,
        "conclusion": conclusion_text(
            results["group_summary"], results["correlation"], config.threshold
        ),
    }


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    try:
        outcome = run(args.input_dir, args.output_dir)
    except (
        InputFileError,
        PageStructureError,
        OutputDirError,
        NoValidRowsError,
        AnalysisError,
        ValueError,
        OSError,
    ) as error:
        print(f"Помилка: {error}", file=sys.stderr)
        return 1

    quality = outcome["summary"]["quality"]
    print(
        "Готово: записано "
        + ", ".join(OUTPUT_FILES)
        + f" у {args.output_dir}\n"
        + f"Карток: {quality['raw_count']}, відхилено: {quality['rejected_count']}, "
        + f"дублікатів: {quality['duplicate_count']}, "
        + f"чистих: {quality['clean_count']}, пропусків y: "
        + f"{quality['missing_y_count']}\n"
        + outcome["conclusion"]
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
