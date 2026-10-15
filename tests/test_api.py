from datetime import date, timedelta

from conftest import CURATOR, METHODIST, STUDENT, as_user, new_vacancy


def test_seed_loaded(app_):
    stats = as_user(app_, METHODIST).get("/stats").json()
    assert stats["students"] == 40
    assert stats["applications"] == 36
    assert stats["tracked_share"] == 1.0


def test_catalog_is_public(client):
    assert client.get("/vacancies").status_code == 200
    assert client.get("/health").json() == {"status": "ok"}


def test_student_requires_pd_consent(app_):
    r = as_user(app_, METHODIST).post("/students", json={
        "full_name": "Без Согласия", "email": "no@example.org", "group_name": "ИС-231", "program": "ИС",
        "course_year": 3, "consent_pd": False})
    assert r.status_code == 422


def test_duplicate_student_email_conflicts(app_):
    m = as_user(app_, METHODIST)
    body = {"full_name": "Тест Студент", "email": "dup@example.org", "group_name": "ИС-231", "program": "ИС",
            "course_year": 4, "consent_pd": True}
    assert m.post("/students", json=body).status_code == 201
    assert m.post("/students", json=body).status_code == 409


def test_application_lifecycle_and_history(app_):
    m, s = as_user(app_, METHODIST), as_user(app_, STUDENT)
    vac = new_vacancy(m)
    app = s.post("/applications", json={"vacancy_id": vac["id"]}).json()
    assert app["status"] == "submitted" and app["student_email"] == STUDENT
    for status in ("forwarded", "interview", "accepted"):
        r = m.patch(f"/applications/{app['id']}/status", json={"status": status})
        assert r.status_code == 200, r.text
    history = s.get(f"/applications/{app['id']}/history").json()
    assert [h["to_status"] for h in history] == ["submitted", "forwarded", "interview", "accepted"]
    assert history[1]["changed_by"] == f"methodist:{METHODIST}"  # кто сменил — из сессии, не из запроса


def test_student_id_comes_from_session_not_body(app_):
    m, s = as_user(app_, METHODIST), as_user(app_, STUDENT)
    vac = new_vacancy(m)
    app = s.post("/applications", json={"vacancy_id": vac["id"], "student_id": 7}).json()
    assert app["student_id"] == 1  # student001 — это id 1; чужой student_id в запросе игнорируется


def test_invalid_transition_rejected(app_):
    m, s = as_user(app_, METHODIST), as_user(app_, STUDENT)
    app = s.post("/applications", json={"vacancy_id": new_vacancy(m)["id"]}).json()
    assert m.patch(f"/applications/{app['id']}/status", json={"status": "accepted"}).status_code == 409


def test_duplicate_and_closed_applications_rejected(app_):
    m, s = as_user(app_, METHODIST), as_user(app_, STUDENT)
    vac = new_vacancy(m)
    assert s.post("/applications", json={"vacancy_id": vac["id"]}).status_code == 201
    assert s.post("/applications", json={"vacancy_id": vac["id"]}).status_code == 409
    closed = new_vacancy(m, deadline=(date.today() - timedelta(days=1)).isoformat())
    assert s.post("/applications", json={"vacancy_id": closed["id"]}).status_code == 409


def test_matches_ranked_by_skills(app_):
    m = as_user(app_, METHODIST)
    st = m.post("/students", json={"full_name": "Навыки Совпали", "email": "match@example.org",
                                   "group_name": "ИС-231", "program": "ИС", "course_year": 4,
                                   "skills": "Python;SQL;Git", "consent_pd": True}).json()
    vac = new_vacancy(m)
    matches = m.get(f"/students/{st['id']}/matches").json()
    assert matches[0]["id"] == vac["id"] and matches[0]["match"] == 1.0


def test_overdue_reports_scoped_for_curator(app_):
    m, c = as_user(app_, METHODIST), as_user(app_, CURATOR)
    all_overdue = m.get("/reports/overdue", params={"today": "2027-12-31"}).json()
    mine = c.get("/reports/overdue", params={"today": "2027-12-31"}).json()
    assert all(r["submitted_at"] is None for r in all_overdue)
    assert len(mine) <= len(all_overdue)
    assert m.get("/reports/overdue", params={"today": "2000-01-01"}).json() == []
