"""Тести командного інтерфейсу та інтеграційні тести з локальним файлом."""

import json
from pathlib import Path
from unittest.mock import Mock

import pytest
import requests

from labs.lab04 import main as cli
from labs.lab04.tests.factories import CVE_ID, empty_payload, make_payload

SAMPLE = Path(__file__).resolve().parents[1] / "data" / "nvd_sample.json"


@pytest.fixture
def no_network(monkeypatch):
    """Будь-яке звернення до клієнта NVD у тесті є помилкою."""
    fake = Mock(side_effect=AssertionError("мережевий запит не очікувався"))
    monkeypatch.setattr(cli.api_client, "fetch_response", fake)
    return fake


def write_json(tmp_path, data, name="response.json"):
    path = tmp_path / name
    path.write_text(json.dumps(data), encoding="utf-8")
    return path


# --- Локальний режим --------------------------------------------------------


def test_local_sample_report(no_network, capsys):
    code = cli.main(["--cve", CVE_ID, "--input", str(SAMPLE)])
    out, err = capsys.readouterr()

    assert code == 0
    assert err == ""
    assert json.loads(out) == {
        "cve_id": "CVE-2099-10001",
        "variant": 10,
        "description": "Synthetic vulnerability for offline API testing.",
        "vuln_status": "Analyzed",
        "cvss_version": "3.1",
        "score": 9.8,
        "score_source": "nvd@nist.gov",
        "vector": "CVSS:3.1/AV:N/AC:L/PR:N/UI:N/S:U/C:H/I:H/A:H",
        "rule": {
            "threshold": 6.0,
            "field": "privilegesRequired",
            "expected": "LOW",
        },
        "observed": "NONE",
        "decision": "other",
    }
    no_network.assert_not_called()


@pytest.mark.parametrize(("score", "expected"), [(5.9, "other"), (6.0, "review")])
def test_local_file_threshold(no_network, tmp_path, capsys, score, expected):
    data = json.loads(SAMPLE.read_text(encoding="utf-8"))
    cvss = data["vulnerabilities"][0]["cve"]["metrics"]["cvssMetricV31"][0]
    cvss["cvssData"]["privilegesRequired"] = "LOW"
    cvss["cvssData"]["baseScore"] = score
    path = write_json(tmp_path, data)

    assert cli.main(["--cve", CVE_ID, "--input", str(path)]) == 0
    assert json.loads(capsys.readouterr().out)["decision"] == expected


def test_local_not_found_exits_zero(no_network, tmp_path, capsys):
    path = write_json(tmp_path, empty_payload())
    assert cli.main(["--cve", CVE_ID, "--input", str(path)]) == 0
    assert json.loads(capsys.readouterr().out)["decision"] == "not_found"


def test_non_ascii_is_not_escaped(no_network, tmp_path, capsys):
    payload = make_payload(descriptions=[{"lang": "en", "value": "Опис — тест"}])
    path = write_json(tmp_path, payload)
    assert cli.main(["--cve", CVE_ID, "--input", str(path)]) == 0
    assert "Опис — тест" in capsys.readouterr().out


# --- Помилки локального файла ----------------------------------------------


def test_missing_file(no_network, tmp_path, capsys):
    code = cli.main(["--cve", CVE_ID, "--input", str(tmp_path / "missing.json")])
    out, err = capsys.readouterr()
    assert code == 1
    assert out == ""
    assert "файл не знайдено" in err
    assert "Traceback" not in err


def test_invalid_json_file(no_network, tmp_path, capsys):
    path = tmp_path / "broken.json"
    path.write_text('{"vulnerabilities": [', encoding="utf-8")
    code = cli.main(["--cve", CVE_ID, "--input", str(path)])
    out, err = capsys.readouterr()
    assert code == 1
    assert out == ""
    assert "некоректний JSON" in err


def test_non_utf8_file(no_network, tmp_path, capsys):
    path = tmp_path / "cp1251.json"
    path.write_bytes('{"a": "Опис"}'.encode("cp1251"))
    assert cli.main(["--cve", CVE_ID, "--input", str(path)]) == 1
    assert "UTF-8" in capsys.readouterr().err


def test_directory_instead_of_file(no_network, tmp_path, capsys):
    assert cli.main(["--cve", CVE_ID, "--input", str(tmp_path)]) == 1
    assert "файл" in capsys.readouterr().err


def test_structure_error_in_file(no_network, capsys):
    code = cli.main(["--cve", "CVE-2099-10002", "--input", str(SAMPLE)])
    out, err = capsys.readouterr()
    assert code == 1
    assert out == ""
    assert "Помилка даних NVD" in err


def test_invalid_variant_field_in_file(no_network, tmp_path, capsys):
    payload = make_payload()
    cvss = payload["vulnerabilities"][0]["cve"]["metrics"]["cvssMetricV31"][0]
    cvss["cvssData"]["privilegesRequired"] = None
    path = write_json(tmp_path, payload)
    assert cli.main(["--cve", CVE_ID, "--input", str(path)]) == 1
    assert "privilegesRequired" in capsys.readouterr().err


# --- Аргументи та варіант ---------------------------------------------------


@pytest.mark.parametrize(
    "cve",
    [
        "cve-2099-10001",
        "CVE-99-10001",
        "CVE-2099-123",
        "CVE-2099-10001x",
        " CVE-2099-10001",
        "CVE-2099-10001\n",
        "CVE-٢٠٩٩-10001",  # арабсько-індійські цифри не є [0-9]
    ],
)
def test_invalid_cve_argument(no_network, capsys, cve):
    with pytest.raises(SystemExit) as exc_info:
        cli.main(["--cve", cve])
    assert exc_info.value.code == 2
    assert "неправильний ідентифікатор" in capsys.readouterr().err


def test_missing_cve_argument(no_network):
    with pytest.raises(SystemExit) as exc_info:
        cli.main([])
    assert exc_info.value.code == 2


@pytest.mark.parametrize("variant", [0, 16, -1, True, "10", 10.0, None])
def test_invalid_variant_number(no_network, monkeypatch, capsys, variant):
    monkeypatch.setattr(cli, "VARIANT_NUMBER", variant)
    code = cli.main(["--cve", CVE_ID, "--input", str(SAMPLE)])
    out, err = capsys.readouterr()
    assert code == 2
    assert out == ""
    assert "VARIANT_NUMBER" in err


def test_other_variant_number_is_used(no_network, monkeypatch, capsys):
    monkeypatch.setattr(cli, "VARIANT_NUMBER", 1)
    assert cli.main(["--cve", CVE_ID, "--input", str(SAMPLE)]) == 0
    report = json.loads(capsys.readouterr().out)
    assert report["variant"] == 1
    assert report["decision"] == "review"


# --- Мережевий режим (підміна функції клієнта) ------------------------------


def test_network_mode_success(monkeypatch, capsys):
    fake = Mock(return_value=make_payload())
    monkeypatch.setattr(cli.api_client, "fetch_response", fake)

    assert cli.main(["--cve", CVE_ID]) == 0
    fake.assert_called_once_with(CVE_ID)
    assert json.loads(capsys.readouterr().out)["decision"] == "review"


def _http_error(status):
    response = Mock(spec=requests.Response)
    response.status_code = status
    return requests.exceptions.HTTPError(f"{status} body", response=response)


@pytest.mark.parametrize(
    ("error", "message"),
    [
        (requests.exceptions.ConnectTimeout("secret-key"), "таймауту"),
        (requests.exceptions.ReadTimeout("secret-key"), "таймауту"),
        (requests.exceptions.ConnectionError("secret-key"), "з'єднатися"),
        (_http_error(404), "HTTP-помилку 404"),
        (_http_error(503), "HTTP-помилку 503"),
        (cli.api_client.UnexpectedStatusError(301), "статус 301"),
        (
            requests.exceptions.JSONDecodeError("Invalid JSON", "{", 1),
            "не є коректним JSON",
        ),
        (requests.exceptions.TooManyRedirects("secret-key"), "HTTP-запиту"),
    ],
)
def test_network_errors(monkeypatch, capsys, error, message):
    monkeypatch.setenv("NVD_API_KEY", "secret-key")
    monkeypatch.setattr(cli.api_client, "fetch_response", Mock(side_effect=error))
    code = cli.main(["--cve", CVE_ID])
    out, err = capsys.readouterr()
    assert code == 1
    assert out == ""
    assert message in err
    assert "secret-key" not in err
    assert "body" not in err
    assert "Traceback" not in err


def test_network_not_found_is_not_http_error(monkeypatch, capsys):
    monkeypatch.setattr(
        cli.api_client, "fetch_response", Mock(return_value=empty_payload())
    )
    assert cli.main(["--cve", CVE_ID]) == 0
    assert json.loads(capsys.readouterr().out)["decision"] == "not_found"


def test_full_stack_with_patched_requests(monkeypatch, capsys):
    """Справжні fetch_response і main; підмінено лише requests.get."""
    response = Mock(spec=requests.Response)
    response.status_code = 200
    response.json.return_value = make_payload()
    fake_get = Mock(return_value=response)
    monkeypatch.setattr(cli.api_client.requests, "get", fake_get)

    assert cli.main(["--cve", CVE_ID]) == 0
    assert fake_get.call_args.kwargs["timeout"] == (3.05, 10)
    assert json.loads(capsys.readouterr().out)["decision"] == "review"


# --- Файл .env ----------------------------------------------------------------


def _use_env_file(monkeypatch, tmp_path, content):
    """Підставляє тимчасовий .env і справжній load_dotenv замість заглушки."""
    from dotenv import load_dotenv

    env_file = tmp_path / ".env"
    env_file.write_text(content, encoding="utf-8")
    monkeypatch.setattr(cli, "ENV_FILE", env_file)
    monkeypatch.setattr(cli, "load_dotenv", load_dotenv)
    # Змінну, яку встановить load_dotenv, monkeypatch прибере після тесту.
    monkeypatch.setenv("NVD_API_KEY", "placeholder")
    monkeypatch.delenv("NVD_API_KEY")


def test_key_from_env_file_is_sent_in_header(monkeypatch, tmp_path, capsys):
    _use_env_file(monkeypatch, tmp_path, "NVD_API_KEY=file-key-123\n")
    response = Mock(spec=requests.Response)
    response.status_code = 200
    response.json.return_value = make_payload()
    fake_get = Mock(return_value=response)
    monkeypatch.setattr(cli.api_client.requests, "get", fake_get)

    assert cli.main(["--cve", CVE_ID]) == 0
    assert fake_get.call_args.kwargs["headers"]["apiKey"] == "file-key-123"
    assert "file-key-123" not in capsys.readouterr().out


def test_terminal_key_has_priority_over_env_file(monkeypatch, tmp_path, capsys):
    _use_env_file(monkeypatch, tmp_path, "NVD_API_KEY=file-key-123\n")
    monkeypatch.setenv("NVD_API_KEY", "terminal-key")
    response = Mock(spec=requests.Response)
    response.status_code = 200
    response.json.return_value = make_payload()
    fake_get = Mock(return_value=response)
    monkeypatch.setattr(cli.api_client.requests, "get", fake_get)

    assert cli.main(["--cve", CVE_ID]) == 0
    assert fake_get.call_args.kwargs["headers"]["apiKey"] == "terminal-key"


def test_local_mode_works_without_env_file(no_network, monkeypatch, tmp_path, capsys):
    from dotenv import load_dotenv

    monkeypatch.setattr(cli, "ENV_FILE", tmp_path / "missing.env")
    monkeypatch.setattr(cli, "load_dotenv", load_dotenv)
    assert cli.main(["--cve", CVE_ID, "--input", str(SAMPLE)]) == 0
    assert json.loads(capsys.readouterr().out)["decision"] == "other"
