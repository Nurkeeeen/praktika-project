from datetime import date, timedelta

import pytest
from fastapi.testclient import TestClient

from app import db
from app.main import create_app

FUTURE = (date.today() + timedelta(days=30)).isoformat()
METHODIST = "methodist@example.org"
STUDENT = "student001@example.org"
CURATOR = "curator1@example.org"


@pytest.fixture()
def app_(tmp_path):
    path = tmp_path / "test.db"
    db.create_database(path).close()
    return create_app(path)


@pytest.fixture()
def client(app_):
    return TestClient(app_)


def login(client: TestClient, email: str) -> None:
    """Вход как в жизни: запрос ссылки → переход по одноразовой ссылке."""
    r = client.post("/auth/request", json={"email": email})
    assert r.status_code == 200, r.text
    link = r.json()["demo_link"]
    assert client.get(link, follow_redirects=False).status_code == 303


def as_user(app_, email: str) -> TestClient:
    c = TestClient(app_)
    login(c, email)
    return c


def new_vacancy(staff: TestClient, **kw) -> dict:
    body = {"employer_id": 1, "title": "Стажёр Python", "kind": "internship", "city": "Алматы",
            "work_format": "hybrid", "skills_required": "Python;SQL;Git", "deadline": FUTURE, **kw}
    r = staff.post("/vacancies", json=body)
    assert r.status_code == 201, r.text
    return r.json()
