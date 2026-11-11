"""Модульні тести перевірки даних і правила варіанта 10.

Правило варіанта 10: baseScore >= 6.0 і privilegesRequired == "LOW".
Очікувані значення задано явно, без повторення умов реалізації.
"""

import copy
import math

import pytest

from labs.lab04 import analysis
from labs.lab04.tests.factories import (
    _UNSET,
    CVE_ID,
    empty_payload,
    make_metric,
    make_payload,
    with_metrics,
)

VARIANT = 10
REPORT_KEYS = {
    "cve_id",
    "variant",
    "description",
    "vuln_status",
    "cvss_version",
    "score",
    "score_source",
    "vector",
    "rule",
    "observed",
    "decision",
}
RULE_V10 = {"threshold": 6.0, "field": "privilegesRequired", "expected": "LOW"}


def analyze(payload, cve_id=CVE_ID, variant=VARIANT):
    record = analysis.extract_record(payload, cve_id)
    return analysis.build_report(record, cve_id, variant)


# --- Межа порога та ознака варіанта ---------------------------------------


@pytest.mark.parametrize(
    ("score", "privileges", "expected"),
    [
        (5.9, "LOW", "other"),  # нижче порога
        (6.0, "LOW", "review"),  # рівно на порозі
        (6, "LOW", "review"),  # на порозі, ціле JSON-число
        (6.1, "LOW", "review"),  # вище порога
        (10.0, "LOW", "review"),  # максимальна оцінка
        (0.0, "LOW", "other"),  # мінімальна оцінка
        (9.8, "NONE", "other"),  # висока оцінка, невідповідна ознака
        (9.8, "HIGH", "other"),  # висока оцінка, невідповідна ознака
    ],
)
def test_decision_by_threshold_and_field(score, privileges, expected):
    payload = make_payload(
        metrics=with_metrics(make_metric(score=score, privileges=privileges))
    )
    report = analyze(payload)
    assert report["decision"] == expected
    assert report["score"] == score
    assert report["observed"] == privileges


def test_full_report_for_review():
    report = analyze(make_payload())
    assert report == {
        "cve_id": CVE_ID,
        "variant": 10,
        "description": "Synthetic test vulnerability.",
        "vuln_status": "Analyzed",
        "cvss_version": "3.1",
        "score": 8.8,
        "score_source": "nvd@nist.gov",
        "vector": "CVSS:3.1/AV:N/AC:L/PR:L/UI:N/S:U/C:H/I:H/A:H",
        "rule": RULE_V10,
        "observed": "LOW",
        "decision": "review",
    }


# --- Стани not_found, rejected, insufficient_data -------------------------


def test_not_found_keeps_only_id_variant_and_rule():
    assert analysis.extract_record(empty_payload(), CVE_ID) is None
    report = analysis.build_report(None, CVE_ID, VARIANT)
    assert set(report) == REPORT_KEYS
    assert report["decision"] == "not_found"
    assert report["cve_id"] == CVE_ID
    assert report["variant"] == 10
    assert report["rule"] == RULE_V10
    for key in REPORT_KEYS - {"cve_id", "variant", "rule", "decision"}:
        assert report[key] is None


def test_rejected_with_high_score_is_not_analyzed():
    payload = make_payload(
        status="Rejected",
        metrics=with_metrics(make_metric(score=9.9, privileges="LOW")),
    )
    report = analyze(payload)
    assert report["decision"] == "rejected"
    assert report["vuln_status"] == "Rejected"
    assert report["description"] == "Synthetic test vulnerability."
    for key in ("score", "score_source", "vector", "cvss_version", "observed"):
        assert report[key] is None


def test_rejected_ignores_broken_metrics():
    payload = make_payload(status="Rejected", metrics={"cvssMetricV31": None})
    assert analyze(payload)["decision"] == "rejected"


def test_missing_status_gives_insufficient_data_without_scores():
    report = analyze(make_payload(status=None))
    assert report["decision"] == "insufficient_data"
    assert report["vuln_status"] is None
    assert report["description"] == "Synthetic test vulnerability."
    assert report["score"] is None
    assert report["observed"] is None


@pytest.mark.parametrize(
    "metrics",
    [
        None,  # поле metrics відсутнє
        {},  # cvssMetricV31 відсутній
        {"cvssMetricV31": []},  # порожній список
        {"cvssMetricV2": [{"cvssData": {"baseScore": 10.0}}]},  # лише інша версія
    ],
    ids=["no-metrics", "no-v31", "empty-v31", "only-v2"],
)
def test_missing_score_gives_insufficient_data(metrics):
    report = analyze(make_payload(metrics=metrics))
    assert report["decision"] == "insufficient_data"
    assert report["vuln_status"] == "Analyzed"
    assert report["score"] is None
    assert report["observed"] is None


def test_missing_variant_field_gives_insufficient_data():
    payload = make_payload(metrics=with_metrics(make_metric(privileges=_UNSET)))
    report = analyze(payload)
    assert report["decision"] == "insufficient_data"
    assert report["score"] == 8.8
    assert report["observed"] is None


def test_other_variant_field_does_not_matter():
    metric = make_metric(score=9.0, privileges="LOW")
    del metric["cvssData"]["attackVector"]
    report = analyze(make_payload(metrics=with_metrics(metric)))
    assert report["decision"] == "review"


# --- Помилки потрібного поля та оцінки -------------------------------------


@pytest.mark.parametrize("value", [None, "low", "MEDIUM", "", 1, ["LOW"]])
def test_invalid_variant_field_raises(value):
    payload = make_payload(metrics=with_metrics(make_metric(privileges=value)))
    record = analysis.extract_record(payload, CVE_ID)
    with pytest.raises(ValueError):
        analysis.build_report(record, CVE_ID, VARIANT)


@pytest.mark.parametrize(
    "score",
    ["9.8", True, False, None, math.nan, math.inf, -math.inf, -0.1, 10.1],
)
def test_invalid_base_score_raises(score):
    payload = make_payload(metrics=with_metrics(make_metric(score=score)))
    with pytest.raises(ValueError):
        analysis.extract_record(payload, CVE_ID)


def test_missing_base_score_raises():
    payload = make_payload(metrics=with_metrics(make_metric(score=_UNSET)))
    with pytest.raises(ValueError):
        analysis.extract_record(payload, CVE_ID)


# --- Вибір оцінки -----------------------------------------------------------


def test_primary_has_priority_over_earlier_secondary():
    secondary = make_metric(
        score=9.0, privileges="LOW", metric_type="Secondary", source="vendor@x"
    )
    primary = make_metric(score=7.5, privileges="NONE", source="nvd@nist.gov")
    report = analyze(make_payload(metrics=with_metrics(secondary, primary)))
    assert report["score"] == 7.5
    assert report["score_source"] == "nvd@nist.gov"
    assert report["observed"] == "NONE"
    assert report["decision"] == "other"


def test_first_metric_is_used_without_primary():
    first = make_metric(
        score=6.5, privileges="LOW", metric_type="Secondary", source="first@x"
    )
    second = make_metric(
        score=9.0, privileges="NONE", metric_type="Secondary", source="second@x"
    )
    report = analyze(make_payload(metrics=with_metrics(first, second)))
    assert report["score_source"] == "first@x"
    assert report["score"] == 6.5
    assert report["decision"] == "review"


def test_first_of_several_primary_is_used():
    first = make_metric(score=5.0, privileges="LOW", source="a@x")
    second = make_metric(score=9.0, privileges="LOW", source="b@x")
    report = analyze(make_payload(metrics=with_metrics(first, second)))
    assert report["score_source"] == "a@x"
    assert report["decision"] == "other"


def test_optional_metric_fields_may_be_absent():
    metric = make_metric(source=_UNSET, version=_UNSET)
    del metric["cvssData"]["vectorString"]
    report = analyze(make_payload(metrics=with_metrics(metric)))
    assert report["score_source"] is None
    assert report["cvss_version"] is None
    assert report["vector"] is None
    assert report["decision"] == "review"


# --- Опис -------------------------------------------------------------------


def test_first_non_empty_english_description_is_selected():
    descriptions = [
        {"lang": "es", "value": "Descripción"},
        {"lang": "en", "value": "   "},
        {"lang": "en", "value": "Second English text."},
        {"lang": "en", "value": "Third English text."},
    ]
    report = analyze(make_payload(descriptions=descriptions))
    assert report["description"] == "Second English text."


def test_no_english_description_gives_null():
    payload = make_payload(descriptions=[{"lang": "uk", "value": "Опис"}])
    assert analyze(payload)["description"] is None


def test_missing_descriptions_gives_null():
    payload = make_payload()
    del payload["vulnerabilities"][0]["cve"]["descriptions"]
    assert analyze(payload)["description"] is None


# --- Порушення структури відповіді ----------------------------------------


def _set(path, value):
    """Повертає функцію, що змінює поле cve за шляхом ключів."""

    def mutate(payload):
        target = payload["vulnerabilities"][0]["cve"]
        for key in path[:-1]:
            target = target[key]
        target[path[-1]] = value

    return mutate


def _metric_set(key, value, in_cvss_data=True):
    def mutate(payload):
        metric = payload["vulnerabilities"][0]["cve"]["metrics"]["cvssMetricV31"][0]
        (metric["cvssData"] if in_cvss_data else metric)[key] = value

    return mutate


@pytest.mark.parametrize(
    "mutate",
    [
        _set(("id",), "CVE-2099-99999"),
        _set(("vulnStatus",), ""),
        _set(("vulnStatus",), None),
        _set(("vulnStatus",), 1),
        _set(("descriptions",), None),
        _set(("descriptions",), "text"),
        _set(("descriptions",), [{"lang": "en"}]),
        _set(("descriptions",), [{"lang": "en", "value": 5}]),
        _set(("descriptions",), ["text"]),
        _set(("metrics",), None),
        _set(("metrics",), []),
        _set(("metrics", "cvssMetricV31"), None),
        _set(("metrics", "cvssMetricV31"), {}),
        _set(("metrics", "cvssMetricV31"), ["metric"]),
        _metric_set("cvssData", None, in_cvss_data=False),
        _metric_set("cvssData", [], in_cvss_data=False),
        _metric_set("source", "", in_cvss_data=False),
        _metric_set("source", None, in_cvss_data=False),
        _metric_set("version", "3.0"),
        _metric_set("version", None),
        _metric_set("vectorString", ""),
        _metric_set("vectorString", 31),
    ],
)
def test_invalid_structure_raises(mutate):
    payload = make_payload()
    mutate(payload)
    with pytest.raises(ValueError):
        analysis.extract_record(payload, CVE_ID)


@pytest.mark.parametrize(
    "payload",
    [
        None,
        [],
        "text",
        {},
        {"vulnerabilities": None},
        {"vulnerabilities": {}},
        {"vulnerabilities": ["x"]},
        {"vulnerabilities": [{}]},
        {"vulnerabilities": [{"cve": None}]},
    ],
)
def test_invalid_wrapper_raises(payload):
    with pytest.raises(ValueError):
        analysis.extract_record(payload, CVE_ID)


def test_more_than_one_vulnerability_raises():
    payload = make_payload()
    payload["vulnerabilities"].append(copy.deepcopy(payload["vulnerabilities"][0]))
    with pytest.raises(ValueError):
        analysis.extract_record(payload, CVE_ID)


# --- Контракт функцій -------------------------------------------------------


def test_extract_record_does_not_modify_payload():
    payload = make_payload(
        metrics=with_metrics(
            make_metric(metric_type="Secondary"), make_metric(score=5.0)
        )
    )
    original = copy.deepcopy(payload)
    analyze(payload)
    assert payload == original


@pytest.mark.parametrize("variant", [0, 16, True, 10.0, "10", None])
def test_build_report_rejects_invalid_variant(variant):
    with pytest.raises(ValueError):
        analysis.build_report(None, CVE_ID, variant)


@pytest.mark.parametrize(
    ("variant", "expected"),
    [(1, "review"), (7, "review"), (8, "other"), (10, "other"), (15, "other")],
)
def test_shared_sample_decision_for_other_variants(variant, expected):
    """Перевірка таблиці розділу 4: review для 1–7, other для 8–15."""
    payload = make_payload(
        metrics=with_metrics(make_metric(score=9.8, privileges="NONE"))
    )
    payload["vulnerabilities"][0]["cve"]["metrics"]["cvssMetricV31"][0]["cvssData"][
        "vectorString"
    ] = "CVSS:3.1/AV:N/AC:L/PR:N/UI:N/S:U/C:H/I:H/A:H"
    assert analyze(payload, variant=variant)["decision"] == expected
