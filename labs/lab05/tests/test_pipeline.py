"""Перевірки ЛР5: парсинг, очищення, дублікати, зведення, кореляція, запуск."""

from __future__ import annotations

import json
from pathlib import Path

import pandas as pd
import pytest

from labs.lab05.analysis import (
    STATUS_CONSTANT,
    STATUS_INSUFFICIENT,
    STATUS_OK,
    analyze,
    build_summary,
    clean_records,
    pearson_result,
)
from labs.lab05.main import main
from labs.lab05.parsing import PageStructureError, parse_page

DATA_DIR = Path(__file__).resolve().parents[1] / "data" / "variant_10"


def card(
    record_id: str = "T-001",
    day: str = "2026-10-19",
    group: str = "group-1",
    x: str = "1",
    y: str | None = "10",
) -> str:
    y_html = "" if y is None else f'<span class="y"> {y} </span>'
    return (
        f'<article class="measurement" data-id="{record_id}">'
        f"<h2>Спостереження <span>1</span></h2>"
        f'<time datetime="{day}">Дата: {day}</time>'
        f'<span class="group"> {group} </span>'
        f'<span class="x"> {x} </span>{y_html}</article>'
    )


def page(*cards: str) -> str:
    return (
        '<html><body><aside><span class="y">999999</span></aside>'
        '<article class="measurement" data-id="OUT"><span class="x">5</span>'
        "</article>"
        f'<main id="measurements">{"".join(cards)}</main></body></html>'
    )


def raw_table(*cards: str, source: str = "page_1.html") -> pd.DataFrame:
    return pd.DataFrame(parse_page(page(*cards), source))


# ------------------------------------------------------------- розбір HTML


def test_parse_takes_cards_inside_container_only() -> None:
    records = parse_page(page(card("A-1", y="12,5")), "page_1.html")

    assert records == [
        {
            "source_file": "page_1.html",
            "card_index": 1,
            "record_id": "A-1",
            "observed_at": "2026-10-19",
            "group": "group-1",
            "x": "1",
            "y": "12,5",
        }
    ]


def test_parse_missing_field_gives_empty_string() -> None:
    records = parse_page(page(card(y=None)), "page_1.html")
    assert records[0]["y"] == ""


def test_parse_without_container_raises() -> None:
    with pytest.raises(PageStructureError):
        parse_page("<html><body><p>немає</p></body></html>", "page_1.html")


def test_parse_empty_container_raises() -> None:
    with pytest.raises(PageStructureError):
        parse_page('<main id="measurements"></main>', "page_1.html")


# ---------------------------------------------------------------- очищення


def test_decimal_comma_is_converted() -> None:
    result = clean_records(raw_table(card(y="12,5")))
    assert result.clean.loc[0, "y"] == pytest.approx(12.5)
    assert pd.api.types.is_float_dtype(result.clean["x"])


@pytest.mark.parametrize("missing", ["", "—", None])
def test_missing_y_is_kept(missing: str | None) -> None:
    result = clean_records(raw_table(card(y=missing)))
    assert result.quality["clean_count"] == 1
    assert result.quality["missing_y_count"] == 1
    assert pd.isna(result.clean.loc[0, "y"])


def test_wrong_y_text_is_rejected() -> None:
    result = clean_records(raw_table(card(y="abc")))
    assert result.quality["rejected_count"] == 1
    assert result.clean.empty
    assert result.rejected.loc[result.rejected.index[0], "reason"] != ""
    assert result.rejected.iloc[0]["y"] == "abc"


@pytest.mark.parametrize(
    ("kwargs", "word"),
    [
        ({"record_id": "  "}, "record_id"),
        ({"day": "2026-02-30"}, "дата"),
        ({"day": "20261019"}, "дата"),
        ({"group": "group-5"}, "група"),
        ({"x": "-1"}, "від'ємне"),
        ({"x": ""}, "x"),
        ({"x": "nan"}, "x"),
        ({"y": "inf"}, "y"),
    ],
)
def test_invalid_rows_are_rejected(kwargs: dict[str, str], word: str) -> None:
    result = clean_records(raw_table(card(**kwargs)))
    assert result.quality["rejected_count"] == 1
    assert word in result.rejected.iloc[0]["reason"]


def test_zero_is_known_value() -> None:
    result = clean_records(raw_table(card(x="0", y="0")))
    assert result.quality["missing_y_count"] == 0
    assert result.clean.loc[0, "y"] == 0


# ------------------------------------------------------------- дублікати


def test_duplicate_keeps_first_valid_occurrence() -> None:
    first = raw_table(card("D-1", y="10"), card("D-2", y="5"))
    second = raw_table(card("D-1", y="99"), source="page_2.html")
    raw = pd.concat([first, second], ignore_index=True)

    result = clean_records(raw)

    assert result.quality["duplicate_count"] == 1
    assert result.quality["clean_count"] == 2
    kept = result.clean.set_index("record_id").loc["D-1"]
    assert kept["y"] == 10
    assert kept["source_file"] == "page_1.html"


def test_invalid_first_occurrence_does_not_block_valid_duplicate() -> None:
    raw = raw_table(card("D-1", y="abc"), card("D-1", y="7"))
    result = clean_records(raw)
    assert result.quality["rejected_count"] == 1
    assert result.quality["duplicate_count"] == 0
    assert result.clean.loc[0, "y"] == 7


# ----------------------------------------- контрольний приклад (розділ 6.2)


def test_control_example_section_6_2() -> None:
    raw = raw_table(
        card("C-1", x="1", y="10"),
        card("C-2", x="2", y="—"),
        card("C-3", x="3", y="30"),
    )
    cleaning = clean_records(raw)
    results = analyze(cleaning.clean, threshold=30)
    row = results["group_summary"].iloc[0]

    assert row["group"] == "group-1"
    assert row["rows"] == 3
    assert row["known_y"] == 2
    assert row["missing_y"] == 1
    assert row["mean_y"] == pytest.approx(20.0)
    assert row["median_y"] == pytest.approx(20.0)
    assert row["above_count"] == 1
    assert results["numpy_summary"] == {
        "mean_y": pytest.approx(20.0),
        "std_y": pytest.approx(10.0),
    }

    summary = build_summary(
        1, 30, cleaning.quality, results["numpy_summary"], results["correlation"]
    )
    expected_corr = {"pairs": 2, "r": None, "status": STATUS_INSUFFICIENT}
    assert summary == {
        "variant": 1,
        "threshold": 30,
        "quality": {
            "raw_count": 3,
            "rejected_count": 0,
            "duplicate_count": 0,
            "clean_count": 3,
            "missing_y_count": 1,
        },
        "numpy_summary": {"mean_y": 20.0, "std_y": 10.0},
        "correlation": {
            "overall": expected_corr,
            "by_group": {"group-1": expected_corr},
        },
    }
    json.dumps(summary, allow_nan=False)


def test_group_without_known_y() -> None:
    cleaning = clean_records(raw_table(card(y=""), card("T-2", y="—")))
    results = analyze(cleaning.clean, threshold=1)
    row = results["group_summary"].iloc[0]
    assert pd.isna(row["mean_y"])
    assert pd.isna(row["median_y"])
    assert row["above_count"] == 0
    assert results["numpy_summary"] == {"mean_y": None, "std_y": None}
    assert results["correlation"]["overall"]["status"] == STATUS_INSUFFICIENT


# ---------------------------------------------------------------- кореляція


def test_perfect_negative_correlation() -> None:
    result = pearson_result(pd.Series([1.0, 2.0, 3.0]), pd.Series([3.0, 2.0, 1.0]))
    assert result["status"] == STATUS_OK
    assert result["pairs"] == 3
    assert result["r"] == pytest.approx(-1.0)


def test_constant_column_gives_constant_input() -> None:
    result = pearson_result(pd.Series([5.0, 5.0, 5.0]), pd.Series([1.0, 2.0, 3.0]))
    assert result == {"pairs": 3, "r": None, "status": STATUS_CONSTANT}


def test_pairs_are_taken_from_same_rows() -> None:
    x = pd.Series([1.0, 2.0, None, 4.0, 5.0])
    y = pd.Series([2.0, None, 6.0, 8.0, 10.0])
    result = pearson_result(x, y)
    assert result["pairs"] == 3
    assert result["r"] == pytest.approx(1.0)


# ------------------------------------------------------------ повний запуск


def test_full_run_on_variant_data(tmp_path: Path) -> None:
    out = tmp_path / "run"
    assert main(["--input-dir", str(DATA_DIR), "--output-dir", str(out)]) == 0

    summary = json.loads((out / "summary.json").read_text(encoding="utf-8"))
    assert summary["variant"] == 10
    assert summary["threshold"] == 20
    assert summary["quality"] == {
        "raw_count": 40,
        "rejected_count": 4,
        "duplicate_count": 2,
        "clean_count": 34,
        "missing_y_count": 2,
    }
    assert summary["correlation"]["overall"]["pairs"] == 32
    assert summary["correlation"]["by_group"]["group-4"]["status"] == STATUS_CONSTANT

    groups = pd.read_csv(out / "group_summary.csv")
    assert groups["rows"].tolist() == [9, 9, 8, 8]
    assert groups["known_y"].tolist() == [8, 8, 8, 8]

    rejected = pd.read_csv(out / "rejected.csv")
    assert len(rejected) == 4
    assert rejected["reason"].notna().all()


def test_non_empty_output_dir_is_refused(tmp_path: Path) -> None:
    (tmp_path / "old.txt").write_text("старий результат", encoding="utf-8")
    code = main(["--input-dir", str(DATA_DIR), "--output-dir", str(tmp_path)])
    assert code != 0
    assert (tmp_path / "old.txt").read_text(encoding="utf-8") == "старий результат"
    assert not (tmp_path / "summary.json").exists()


def test_missing_input_file(tmp_path: Path) -> None:
    out = tmp_path / "out"
    code = main(["--input-dir", str(tmp_path), "--output-dir", str(out)])
    assert code != 0
    assert not out.exists()


def test_bad_utf8(tmp_path: Path) -> None:
    (tmp_path / "page_1.html").write_bytes(b"\xff\xfe\x00bad")
    (tmp_path / "page_2.html").write_text(page(card()), encoding="utf-8")
    code = main(["--input-dir", str(tmp_path), "--output-dir", str(tmp_path / "o")])
    assert code != 0


def test_no_valid_rows(tmp_path: Path) -> None:
    for name in ("page_1.html", "page_2.html"):
        (tmp_path / name).write_text(page(card(x="abc")), encoding="utf-8")
    code = main(["--input-dir", str(tmp_path), "--output-dir", str(tmp_path / "o")])
    assert code != 0
    assert not (tmp_path / "o").exists()
