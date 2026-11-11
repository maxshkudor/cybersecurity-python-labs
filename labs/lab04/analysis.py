"""Перевірка відповіді NVD і застосування правила варіанта.

Функції модуля працюють лише з переданими аргументами: не читають файлів,
змінних середовища чи часу, не виконують HTTP-запитів, нічого не друкують і
не змінюють отриманий ``payload``. Порушення контракту даних — ``ValueError``.
"""

from __future__ import annotations

import math
from typing import Any

REJECTED_STATUS = "Rejected"

# Допустимі значення полів cvssData (CVSS v3.1), розділ 2.2.
ALLOWED_VALUES: dict[str, frozenset[str]] = {
    "attackVector": frozenset({"NETWORK", "ADJACENT_NETWORK", "LOCAL", "PHYSICAL"}),
    "attackComplexity": frozenset({"LOW", "HIGH"}),
    "privilegesRequired": frozenset({"NONE", "LOW", "HIGH"}),
    "userInteraction": frozenset({"NONE", "REQUIRED"}),
    "scope": frozenset({"UNCHANGED", "CHANGED"}),
    "confidentialityImpact": frozenset({"NONE", "LOW", "HIGH"}),
    "integrityImpact": frozenset({"NONE", "LOW", "HIGH"}),
    "availabilityImpact": frozenset({"NONE", "LOW", "HIGH"}),
}

# Правила варіантів: (поріг T, поле field, значення expected), розділ 4.
VARIANT_RULES: dict[int, tuple[float, str, str]] = {
    1: (7.0, "attackVector", "NETWORK"),
    2: (8.0, "attackComplexity", "LOW"),
    3: (7.0, "privilegesRequired", "NONE"),
    4: (8.0, "userInteraction", "NONE"),
    5: (7.0, "confidentialityImpact", "HIGH"),
    6: (7.0, "integrityImpact", "HIGH"),
    7: (7.0, "availabilityImpact", "HIGH"),
    8: (9.0, "scope", "CHANGED"),
    9: (5.0, "attackVector", "LOCAL"),
    10: (6.0, "privilegesRequired", "LOW"),
    11: (6.0, "userInteraction", "REQUIRED"),
    12: (6.0, "confidentialityImpact", "LOW"),
    13: (6.0, "integrityImpact", "LOW"),
    14: (6.0, "availabilityImpact", "LOW"),
    15: (8.0, "attackComplexity", "HIGH"),
}

_MISSING = object()


def _require(value: Any, expected: type | tuple[type, ...], message: str) -> Any:
    """Повертає value, якщо воно має очікуваний JSON-тип, інакше ValueError.

    Контракт роботи вимагає ValueError для будь-якого порушення даних.
    """
    if isinstance(value, expected) and not isinstance(value, bool):
        return value
    raise ValueError(message)


def _optional_str(container: dict[str, Any], key: str, where: str) -> str | None:
    """Повертає None для відсутнього поля або непорожній рядок; інакше ValueError."""
    value = container.get(key, _MISSING)
    if value is _MISSING:
        return None
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{where}.{key} має бути непорожнім рядком")
    return value


def _validate_score(value: Any) -> float:
    """Перевіряє baseScore: скінченне число 0–10, не bool і не рядок."""
    _require(value, (int, float), "cvssData.baseScore має бути числом")
    if not math.isfinite(value) or not 0 <= value <= 10:
        raise ValueError("cvssData.baseScore має бути скінченним числом від 0 до 10")
    return value


def _select_description(cve: dict[str, Any]) -> str | None:
    """Повертає перший непорожній англійський опис або None."""
    descriptions = cve.get("descriptions", _MISSING)
    if descriptions is _MISSING:
        return None
    _require(descriptions, list, "cve.descriptions має бути списком")
    selected = None
    for item in descriptions:
        _require(item, dict, "елементи cve.descriptions мають бути об'єктами")
        message = "поля lang і value в описі мають бути рядками"
        lang = _require(item.get("lang"), str, message)
        value = _require(item.get("value"), str, message)
        if selected is None and lang == "en" and value.strip():
            selected = value
    return selected


def _select_metric(cve: dict[str, Any]) -> dict[str, Any] | None:
    """Вибирає оцінку CVSS v3.1: перший Primary, інакше перший елемент списку."""
    metrics = cve.get("metrics", _MISSING)
    if metrics is _MISSING:
        return None
    _require(metrics, dict, "cve.metrics має бути об'єктом")
    metric_list = metrics.get("cvssMetricV31", _MISSING)
    if metric_list is _MISSING:
        return None
    _require(metric_list, list, "metrics.cvssMetricV31 має бути списком")
    if not metric_list:
        return None
    for item in metric_list:
        _require(item, dict, "елементи cvssMetricV31 мають бути об'єктами")
    for item in metric_list:
        if item.get("type") == "Primary":
            return item
    return metric_list[0]


def extract_record(payload: Any, cve_id: str) -> dict[str, Any] | None:
    """Перевіряє відповідь NVD і повертає внутрішній запис або None.

    None означає, що масив ``vulnerabilities`` порожній (запис не знайдено).
    Внутрішній запис — новий словник із ключами:

    * ``vuln_status`` — рядок статусу NVD або None, якщо поле відсутнє;
    * ``description`` — перший непорожній англійський опис або None;
    * ``score`` — ``baseScore`` вибраної оцінки v3.1 або None (оцінки немає);
    * ``score_source``, ``vector``, ``cvss_version`` — поля вибраної оцінки
      (``source``, ``cvssData.vectorString``, ``cvssData.version``) або None;
    * ``cvss_data`` — поверхнева копія ``cvssData`` вибраної оцінки або None;
      з неї ``build_report`` бере поле свого варіанта.

    Для статусу ``Rejected`` чи відсутнього статусу оцінки не аналізуються:
    усі поля оцінки дорівнюють None.
    """
    _require(payload, dict, "відповідь має бути JSON-об'єктом")
    vulnerabilities = _require(
        payload.get("vulnerabilities"), list, "vulnerabilities має бути списком"
    )
    if not vulnerabilities:
        return None
    if len(vulnerabilities) > 1:
        raise ValueError("для точного cveId очікується не більше одного запису")

    message = "елемент vulnerabilities має містити об'єкт cve"
    item = _require(vulnerabilities[0], dict, message)
    cve = _require(item.get("cve"), dict, message)
    if cve.get("id") != cve_id:
        raise ValueError("cve.id не збігається із запитаним ідентифікатором")

    record: dict[str, Any] = {
        "vuln_status": _optional_str(cve, "vulnStatus", "cve"),
        "description": _select_description(cve),
        "score": None,
        "score_source": None,
        "vector": None,
        "cvss_version": None,
        "cvss_data": None,
    }
    if record["vuln_status"] in (None, REJECTED_STATUS):
        return record

    metric = _select_metric(cve)
    if metric is None:
        return record

    cvss_data = _require(
        metric.get("cvssData"), dict, "cvssData вибраної оцінки має бути об'єктом"
    )
    version = _optional_str(cvss_data, "version", "cvssData")
    if version is not None and version != "3.1":
        raise ValueError('cvssData.version має дорівнювати "3.1"')

    record["score"] = _validate_score(cvss_data.get("baseScore"))
    record["score_source"] = _optional_str(metric, "source", "cvssMetricV31")
    record["vector"] = _optional_str(cvss_data, "vectorString", "cvssData")
    record["cvss_version"] = version
    record["cvss_data"] = dict(cvss_data)
    return record


def build_report(
    record: dict[str, Any] | None, cve_id: str, variant: int
) -> dict[str, Any]:
    """Застосовує правило варіанта до внутрішнього запису й повертає звіт.

    Правило: ``score >= threshold`` і ``cvssData[field] == expected`` у тій
    самій вибраній оцінці. Стани перевіряються в порядку: ``not_found``,
    ``rejected``, ``insufficient_data``, ``review``, ``other``. Відсутнє поле
    варіанта — брак даних; ``null`` або недопустиме значення — ``ValueError``.
    """
    if (
        isinstance(variant, bool)
        or not isinstance(variant, int)
        or variant not in VARIANT_RULES
    ):
        raise ValueError("номер варіанта має бути цілим числом від 1 до 15")
    threshold, field, expected = VARIANT_RULES[variant]

    report: dict[str, Any] = {
        "cve_id": cve_id,
        "variant": variant,
        "description": None,
        "vuln_status": None,
        "cvss_version": None,
        "score": None,
        "score_source": None,
        "vector": None,
        "rule": {"threshold": threshold, "field": field, "expected": expected},
        "observed": None,
        "decision": "not_found",
    }
    if record is None:
        return report

    report["description"] = record["description"]
    report["vuln_status"] = record["vuln_status"]
    if record["vuln_status"] == REJECTED_STATUS:
        report["decision"] = "rejected"
        return report
    if record["vuln_status"] is None or record["cvss_data"] is None:
        report["decision"] = "insufficient_data"
        return report

    for key in ("cvss_version", "score", "score_source", "vector"):
        report[key] = record[key]

    cvss_data = record["cvss_data"]
    if field not in cvss_data:
        report["decision"] = "insufficient_data"
        return report
    observed = cvss_data[field]
    if not isinstance(observed, str) or observed not in ALLOWED_VALUES[field]:
        raise ValueError(f"cvssData.{field} має недопустиме значення")
    report["observed"] = observed

    matches = record["score"] >= threshold and observed == expected
    report["decision"] = "review" if matches else "other"
    return report
