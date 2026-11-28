"""Розбір HTML-сторінок у первинні записи (без числового аналізу)."""

from __future__ import annotations

from pathlib import Path

import pandas as pd
from bs4 import BeautifulSoup, Tag

PAGE_FILES = ("page_1.html", "page_2.html")
CONTAINER_SELECTOR = "main#measurements"
CARD_SELECTOR = "article.measurement"
RAW_COLUMNS = [
    "source_file",
    "card_index",
    "record_id",
    "observed_at",
    "group",
    "x",
    "y",
]


class PageStructureError(Exception):
    """Сторінка не містить очікуваного контейнера або карток."""


class InputFileError(Exception):
    """Вхідний файл відсутній, недоступний або не є коректним UTF-8."""


def _field_text(card: Tag, selector: str) -> str:
    """Повертає текст поля картки або порожній рядок, якщо поля немає."""
    element = card.select_one(selector)
    if element is None:
        return ""
    return element.get_text(" ", strip=True)


def _attribute(element: Tag | None, name: str) -> str:
    """Повертає значення атрибута без пробілів по краях або порожній рядок."""
    if element is None:
        return ""
    value = element.get(name)
    if value is None:
        return ""
    if isinstance(value, list):  # багатозначні атрибути Beautiful Soup
        value = " ".join(value)
    return str(value).strip()


def parse_page(html: str, source_file: str) -> list[dict[str, object]]:
    """Перетворює текст HTML на список первинних записів.

    Шукає лише картки ``article.measurement`` усередині ``main#measurements``.
    Значення ``x`` та ``y`` залишаються рядками (з десятковими комами та
    позначеннями пропусків), щоб очищення могло розрізнити пропуск і помилку.
    """
    soup = BeautifulSoup(html, "html.parser")
    container = soup.select_one(CONTAINER_SELECTOR)
    if container is None:
        raise PageStructureError(
            f"{source_file}: не знайдено контейнер {CONTAINER_SELECTOR}"
        )
    cards = container.select(CARD_SELECTOR)
    if not cards:
        raise PageStructureError(
            f"{source_file}: у контейнері немає карток {CARD_SELECTOR}"
        )

    records: list[dict[str, object]] = []
    for index, card in enumerate(cards, start=1):
        records.append(
            {
                "source_file": source_file,
                "card_index": index,
                "record_id": _attribute(card, "data-id"),
                "observed_at": _attribute(card.select_one("time"), "datetime"),
                "group": _field_text(card, ".group"),
                "x": _field_text(card, ".x"),
                "y": _field_text(card, ".y"),
            }
        )
    return records


def read_html(path: Path) -> str:
    """Читає HTML-файл як строгий UTF-8."""
    try:
        return path.read_text(encoding="utf-8")
    except FileNotFoundError as error:
        raise InputFileError(f"Файл не знайдено: {path}") from error
    except UnicodeDecodeError as error:
        raise InputFileError(f"Файл не є коректним UTF-8: {path}") from error
    except OSError as error:
        raise InputFileError(f"Не вдалося прочитати файл {path}: {error}") from error


def load_raw_table(input_dir: Path) -> pd.DataFrame:
    """Розбирає page_1.html і page_2.html (саме в цьому порядку) в одну таблицю."""
    records: list[dict[str, object]] = []
    for name in PAGE_FILES:
        html = read_html(input_dir / name)
        records.extend(parse_page(html, name))
    return pd.DataFrame(records, columns=RAW_COLUMNS)
