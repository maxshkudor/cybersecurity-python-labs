# Лабораторна робота №4 — варіант 10

## Інтеграція з NVD CVE API 2.0 та автоматизоване тестування

Консольна утиліта шукає запис CVE у National Vulnerability Database (NVD),
перевіряє структуру відповіді, вибирає оцінку CVSS v3.1, застосовує правило
варіанта та друкує JSON-звіт. Тести перевіряють програму без звернень до NVD.

### Правило варіанта 10

| Параметр   | Значення                                        |
|------------|-------------------------------------------------|
| Напрям     | Низькі потрібні попередні привілеї              |
| Поріг `T`  | **6.0**                                         |
| Поле       | `cvssData.privilegesRequired`                   |
| Значення   | `LOW`                                           |
| Умова      | `baseScore >= 6.0` **і** `privilegesRequired == "LOW"` в одній вибраній оцінці |

`privilegesRequired` (PR) — метрика CVSS v3.1, що описує рівень привілеїв,
які атакувальник повинен мати **до** атаки: `NONE` — жодних, `LOW` — звичайний
користувач (базові права), `HIGH` — адміністративні права. `LOW` означає, що
для експлуатації достатньо звичайного облікового запису.

Номер варіанта береться з `shared/student.py` (`VARIANT_NUMBER = 10`).

## Структура

```text
labs/lab04/
├── __init__.py
├── main.py              # аргументи CLI, вибір джерела, обробка помилок, вивід
├── api_client.py        # build_headers() і один GET-запит fetch_response()
├── analysis.py          # extract_record() і build_report(): перевірка та правило
├── data/
│   └── nvd_sample.json  # синтетична відповідь NVD (CVE-2099-10001)
├── tests/
│   ├── __init__.py
│   ├── conftest.py      # автозаборона мережі Requests і видалення NVD_API_KEY
│   ├── factories.py     # побудова синтетичних відповідей для тестів
│   ├── test_analysis.py # поріг, стани, вибір оцінки, помилки структури
│   ├── test_api_client.py # заголовки, параметри запиту, HTTP- і мережеві помилки
│   └── test_main.py     # CLI: локальний файл, аргументи, коди завершення
└── README.md
```

## Встановлення

Усі команди виконуються з кореня репозиторію в активованому віртуальному
середовищі.

```powershell
python -m venv .venv
.venv\Scripts\Activate.ps1        # Linux/macOS: source .venv/bin/activate
pip install -r requirements.txt
```

## Запуск

Локальний режим (без мережі):

```powershell
python -m labs.lab04.main --cve CVE-2099-10001 --input labs/lab04/data/nvd_sample.json
```

Очікуваний результат для варіанта 10 — `decision: "other"`, бо в синтетичній
оцінці `privilegesRequired = "NONE"` (оцінка 9.8 вища за поріг, але ознака не
збігається):

```json
{
  "cve_id": "CVE-2099-10001",
  "variant": 10,
  "description": "Synthetic vulnerability for offline API testing.",
  "vuln_status": "Analyzed",
  "cvss_version": "3.1",
  "score": 9.8,
  "score_source": "nvd@nist.gov",
  "vector": "CVSS:3.1/AV:N/AC:L/PR:N/UI:N/S:U/C:H/I:H/A:H",
  "rule": {"threshold": 6.0, "field": "privilegesRequired", "expected": "LOW"},
  "observed": "NONE",
  "decision": "other"
}
```

Один ручний запит до NVD (лише поодинокий, без циклів):

```powershell
python -m labs.lab04.main --cve CVE-2021-44228
```

Ключ NVD необов'язковий. Якщо він є, задайте його змінною середовища — він
передається лише в заголовку `apiKey`, не в URL, і ніде не виводиться:

```powershell
$env:NVD_API_KEY = "ваш-ключ"     # Linux/macOS: export NVD_API_KEY=...
```

### Аргументи

| Аргумент  | Опис |
|-----------|------|
| `--cve`   | обов'язковий; повний збіг з `CVE-[0-9]{4}-[0-9]{4,}`, регістр має значення |
| `--input` | необов'язковий шлях до UTF-8 JSON-відповіді NVD; якщо задано, мережа не використовується |

### Коди завершення

| Код | Значення |
|-----|----------|
| `0` | звіт сформовано (зокрема `not_found` чи `insufficient_data`) |
| `1` | помилка отримання, читання або перевірки даних (повідомлення у stderr) |
| `2` | неправильні аргументи або `VARIANT_NUMBER` поза 1–15 |

## Формат звіту

| Ключ           | Значення |
|----------------|----------|
| `cve_id`       | запитаний ідентифікатор |
| `variant`      | номер варіанта |
| `description`  | перший непорожній англійський опис або `null` |
| `vuln_status`  | статус NVD або `null` |
| `cvss_version` | `"3.1"` або `null` |
| `score`        | `baseScore` вибраної оцінки або `null` |
| `score_source` | `source` вибраної оцінки або `null` |
| `vector`       | `vectorString` вибраної оцінки або `null` |
| `rule`         | `{"threshold": 6.0, "field": "privilegesRequired", "expected": "LOW"}` |
| `observed`     | значення `privilegesRequired` у вибраній оцінці або `null` |
| `decision`     | `not_found`, `rejected`, `insufficient_data`, `review` або `other` |

Вибір оцінки: перший елемент `metrics.cvssMetricV31` з `type="Primary"`,
інакше перший елемент списку. Інші версії CVSS не аналізуються.

`other` та `insufficient_data` не означають, що вразливість безпечна;
`review` — лише відповідність навчальному правилу, а не пріоритет усунення.

## Перевірка

```powershell
python -m pytest labs/lab04/tests -q
ruff check labs/lab04
ruff format --check labs/lab04
```

Тести не звертаються до мережі: `tests/conftest.py` автоматично видаляє
`requests.sessions.Session.request` і змінну `NVD_API_KEY` перед кожним тестом.
Клієнт перевіряється підміною `api_client.requests.get`, CLI — підміною
`api_client.fetch_response` або читанням тимчасових файлів (`tmp_path`).

Межа порога перевіряється значеннями `5.9 → other`, `6.0 → review`,
`6.1 → review` при `privilegesRequired = "LOW"`. Якщо в правилі замінити `>=`
на `>`, тести для `6.0` падають.
