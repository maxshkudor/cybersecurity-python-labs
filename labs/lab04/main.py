"""Консольна утиліта ЛР №4: перегляд запису CVE з NVD за правилом варіанта.

Запуск (з кореня репозиторію):
    локальний файл:  python -m labs.lab04.main --cve CVE-2099-10001
                     --input labs/lab04/data/nvd_sample.json
    запит до NVD:    python -m labs.lab04.main --cve CVE-2021-44228

Коди завершення: 0 — звіт сформовано; 1 — помилка отримання, читання чи
перевірки даних; 2 — неправильні аргументи або номер варіанта.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import Any

import requests
from dotenv import load_dotenv

from labs.lab04 import analysis, api_client
from shared.student import VARIANT_NUMBER

CVE_PATTERN = re.compile(r"CVE-[0-9]{4}-[0-9]{4,}")
# Файл із секретами в корені репозиторію; у Git не додається (.gitignore).
ENV_FILE = Path(__file__).resolve().parents[2] / ".env"

EXIT_OK = 0
EXIT_DATA_ERROR = 1
EXIT_USAGE_ERROR = 2


class DataSourceError(Exception):
    """Помилка отримання чи читання даних; повідомлення безпечне для виводу."""


def cve_id_type(value: str) -> str:
    """Тип для argparse: повний збіг із CVE-YYYY-NNNN…, з урахуванням регістру."""
    if CVE_PATTERN.fullmatch(value) is None:
        raise argparse.ArgumentTypeError(
            f"неправильний ідентифікатор {value!r}; очікується формат CVE-2021-44228"
        )
    return value


def build_parser() -> argparse.ArgumentParser:
    """Створює парсер аргументів командного рядка."""
    parser = argparse.ArgumentParser(
        prog="python -m labs.lab04.main",
        description="Перегляд запису CVE з NVD і застосування правила варіанта.",
    )
    parser.add_argument(
        "--cve", required=True, type=cve_id_type, help="ідентифікатор CVE"
    )
    parser.add_argument(
        "--input",
        type=Path,
        help="локальний JSON-файл відповіді NVD (без мережевих запитів)",
    )
    return parser


def is_valid_variant(value: Any) -> bool:
    """Перевіряє, що номер варіанта — ціле число 1–15, а не bool."""
    return isinstance(value, int) and not isinstance(value, bool) and 1 <= value <= 15


def load_response(path: Path) -> Any:
    """Читає UTF-8 JSON-файл з відповіддю NVD і повертає декодований об'єкт."""
    with Path(path).open(encoding="utf-8") as file:
        return json.load(file)


def _read_local(path: Path) -> Any:
    """Читає локальний файл, перетворюючи помилки на DataSourceError."""
    try:
        return load_response(path)
    except FileNotFoundError:
        raise DataSourceError(f"файл не знайдено: {path}") from None
    except UnicodeDecodeError:
        raise DataSourceError(f"файл не є текстом UTF-8: {path}") from None
    except json.JSONDecodeError as exc:
        raise DataSourceError(
            f"некоректний JSON у файлі {path} (рядок {exc.lineno}, позиція {exc.colno})"
        ) from None
    except OSError as exc:
        raise DataSourceError(
            f"не вдалося прочитати файл {path}: {exc.strerror}"
        ) from None


def _fetch_remote(cve_id: str) -> Any:
    """Отримує відповідь NVD, перетворюючи мережеві помилки на DataSourceError.

    Текст винятків Requests, заголовки й тіло відповіді не виводяться.
    """
    try:
        return api_client.fetch_response(cve_id)
    except requests.exceptions.Timeout:
        raise DataSourceError("NVD не відповів у межах таймауту") from None
    except requests.exceptions.ConnectionError:
        raise DataSourceError("не вдалося з'єднатися з NVD") from None
    except requests.exceptions.HTTPError as exc:
        status = exc.response.status_code if exc.response is not None else "?"
        raise DataSourceError(f"NVD повернув HTTP-помилку {status}") from None
    except api_client.UnexpectedStatusError as exc:
        raise DataSourceError(
            f"NVD повернув неочікуваний HTTP-статус {exc.status_code}"
        ) from None
    except requests.exceptions.JSONDecodeError:
        raise DataSourceError("відповідь NVD не є коректним JSON") from None
    except requests.exceptions.RequestException:
        raise DataSourceError("помилка HTTP-запиту до NVD") from None


def main(argv: Sequence[str] | None = None) -> int:
    """Точка входу CLI. Повертає код завершення (0, 1 або 2)."""
    if not is_valid_variant(VARIANT_NUMBER):
        print(
            "Помилка: VARIANT_NUMBER у shared/student.py має бути цілим "
            "числом від 1 до 15",
            file=sys.stderr,
        )
        return EXIT_USAGE_ERROR

    args = build_parser().parse_args(argv)
    # Змінні з .env (якщо файл є); уже задані в терміналі не перезаписуються.
    load_dotenv(ENV_FILE, override=False)

    try:
        if args.input is not None:
            payload = _read_local(args.input)
        else:
            payload = _fetch_remote(args.cve)
        record = analysis.extract_record(payload, args.cve)
        report = analysis.build_report(record, args.cve, VARIANT_NUMBER)
    except DataSourceError as exc:
        print(f"Помилка отримання даних: {exc}", file=sys.stderr)
        return EXIT_DATA_ERROR
    except ValueError as exc:
        print(f"Помилка даних NVD: {exc}", file=sys.stderr)
        return EXIT_DATA_ERROR

    print(json.dumps(report, ensure_ascii=False, indent=2))
    return EXIT_OK


if __name__ == "__main__":
    raise SystemExit(main())
