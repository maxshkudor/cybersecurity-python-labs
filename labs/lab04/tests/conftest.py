"""Спільні фікстури: ізоляція від мережі та ключа NVD."""

import pytest


@pytest.fixture(autouse=True)
def isolated_environment(monkeypatch):
    monkeypatch.delenv("NVD_API_KEY", raising=False)
    monkeypatch.delattr("requests.sessions.Session.request")
    # Справжній .env з ключем у тестах не читається.
    monkeypatch.setattr("labs.lab04.main.load_dotenv", lambda *a, **k: False)
