"""Побудова синтетичних відповідей NVD для тестів.

Кожен виклик створює новий словник, тому тести не впливають один на одного.
"""

from __future__ import annotations

from typing import Any

CVE_ID = "CVE-2099-10001"
VECTOR_LOW = "CVSS:3.1/AV:N/AC:L/PR:L/UI:N/S:U/C:H/I:H/A:H"
_UNSET: Any = object()


def make_metric(
    *,
    score: Any = 8.8,
    privileges: Any = "LOW",
    metric_type: str = "Primary",
    source: Any = "nvd@nist.gov",
    version: Any = "3.1",
) -> dict[str, Any]:
    """Елемент cvssMetricV31; значення _UNSET видаляє відповідне поле."""
    cvss_data: dict[str, Any] = {
        "version": version,
        "vectorString": VECTOR_LOW,
        "attackVector": "NETWORK",
        "attackComplexity": "LOW",
        "privilegesRequired": privileges,
        "userInteraction": "NONE",
        "scope": "UNCHANGED",
        "confidentialityImpact": "HIGH",
        "integrityImpact": "HIGH",
        "availabilityImpact": "HIGH",
        "baseScore": score,
        "baseSeverity": "HIGH",
    }
    metric: dict[str, Any] = {
        "source": source,
        "type": metric_type,
        "cvssData": cvss_data,
    }
    for container, key, value in (
        (cvss_data, "privilegesRequired", privileges),
        (cvss_data, "baseScore", score),
        (cvss_data, "version", version),
        (metric, "source", source),
    ):
        if value is _UNSET:
            del container[key]
    return metric


def make_payload(
    *,
    metrics: Any = _UNSET,
    status: Any = "Analyzed",
    cve_id: str = CVE_ID,
    descriptions: Any = _UNSET,
) -> dict[str, Any]:
    """Відповідь NVD з одним записом; за замовчуванням одна оцінка Primary."""
    if metrics is _UNSET:
        metrics = {"cvssMetricV31": [make_metric()]}
    if descriptions is _UNSET:
        descriptions = [{"lang": "en", "value": "Synthetic test vulnerability."}]
    cve: dict[str, Any] = {
        "id": cve_id,
        "vulnStatus": status,
        "descriptions": descriptions,
        "metrics": metrics,
        "references": [],
    }
    if status is None:
        del cve["vulnStatus"]
    if metrics is None:
        del cve["metrics"]
    return {
        "resultsPerPage": 1,
        "startIndex": 0,
        "totalResults": 1,
        "format": "NVD_CVE",
        "version": "2.0",
        "vulnerabilities": [{"cve": cve}],
    }


def with_metrics(*items: dict[str, Any]) -> dict[str, Any]:
    """Об'єкт metrics із переданими оцінками v3.1."""
    return {"cvssMetricV31": list(items)}


def empty_payload() -> dict[str, Any]:
    """Відповідь пошуку без результатів."""
    return {
        "resultsPerPage": 0,
        "startIndex": 0,
        "totalResults": 0,
        "vulnerabilities": [],
    }
