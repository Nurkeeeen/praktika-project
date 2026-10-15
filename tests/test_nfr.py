"""НФТ, которые проверяются уже на прототипе (auto: true в docs/requirements/nfr.yaml)."""

import time

import pytest
from conftest import METHODIST, STUDENT, as_user, new_vacancy


def test_nfr01_read_latency_smoke(client):
    """NFR-01 (smoke): p95 чтения каталога ≤ 200 мс на 200 запросов к демо-базе."""
    timings = []
    for _ in range(200):
        t0 = time.perf_counter()
        assert client.get("/vacancies").status_code == 200
        timings.append(time.perf_counter() - t0)
    p95 = sorted(timings)[int(len(timings) * 0.95) - 1]
    assert p95 <= 0.2, f"p95 = {p95 * 1000:.0f} мс"


def test_nfr08_every_status_change_is_audited(app_):
    """NFR-08: каждое изменение статуса оставляет запись в журнале (кто, было, стало)."""
    m, s = as_user(app_, METHODIST), as_user(app_, STUDENT)
    app = s.post("/applications", json={"vacancy_id": new_vacancy(m)["id"]}).json()
    m.patch(f"/applications/{app['id']}/status", json={"status": "forwarded"})
    m.patch(f"/applications/{app['id']}/status", json={"status": "rejected"})
    hist = s.get(f"/applications/{app['id']}/history").json()
    assert [(h["from_status"], h["to_status"]) for h in hist] == [
        (None, "submitted"), ("submitted", "forwarded"), ("forwarded", "rejected")]
    assert all(h["changed_by"] for h in hist)
    assert m.get("/stats").json()["tracked_share"] == 1.0


def test_nfr10_no_profile_without_consent(app_):
    """NFR-10: профиль студента не создаётся без согласия на обработку ПДн."""
    r = as_user(app_, METHODIST).post("/students", json={
        "full_name": "Без Согласия", "email": "x@example.org", "group_name": "ИС-231", "program": "ИС",
        "course_year": 3, "consent_pd": False})
    assert r.status_code == 422


# NFR-06: матрица «роль × эндпоинт» — чужая роль получает отказ
STAFF_ONLY = [("get", "/students"), ("get", "/employers"), ("get", "/stats"), ("post", "/vacancies")]


@pytest.mark.parametrize("method,path", STAFF_ONLY)
def test_nfr06_anonymous_gets_401(client, method, path):
    assert getattr(client, method)(path, **({"json": {}} if method == "post" else {})).status_code == 401


@pytest.mark.parametrize("method,path", STAFF_ONLY)
def test_nfr06_student_gets_403(app_, method, path):
    s = as_user(app_, STUDENT)
    r = getattr(s, method)(path, **({"json": {}} if method == "post" else {}))
    assert r.status_code == 403


def test_nfr06_student_cannot_read_or_change_foreign_application(app_):
    m, s = as_user(app_, METHODIST), as_user(app_, STUDENT)
    foreign = next(a for a in range(1, 37) if m.get(f"/applications/{a}").json()["student_id"] != 1)
    assert s.get(f"/applications/{foreign}").status_code == 403
    assert s.patch(f"/applications/{foreign}/status", json={"status": "withdrawn"}).status_code == 403
    assert s.get("/students/2").status_code == 403


def test_nfr06_student_can_only_withdraw(app_):
    m, s = as_user(app_, METHODIST), as_user(app_, STUDENT)
    app = s.post("/applications", json={"vacancy_id": new_vacancy(m)["id"]}).json()
    assert s.patch(f"/applications/{app['id']}/status", json={"status": "forwarded"}).status_code == 403
    assert s.patch(f"/applications/{app['id']}/status", json={"status": "withdrawn"}).status_code == 200
