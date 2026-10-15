"""Веб-интерфейс: вход по ссылке, согласие, полный сценарий заявки, куратор, Excel."""

import io
import re

from conftest import CURATOR, METHODIST, STUDENT, as_user, new_vacancy
from fastapi.testclient import TestClient
from openpyxl import Workbook, load_workbook

from app import services as svc
from app.auth import token_hash

HTML = {"accept": "text/html"}


def csrf(client: TestClient, page: str = "/") -> str:
    return re.search(r'name="csrf" value="([^"]+)"', client.get(page, headers=HTML).text).group(1)


def test_login_link_is_single_use_and_hashed(app_):
    c = TestClient(app_)
    link = c.post("/auth/request", json={"email": STUDENT}).json()["demo_link"]
    token = link.rsplit("/", 1)[1]
    stored = app_.state.conn.execute("SELECT token_hash FROM login_tokens ORDER BY id DESC").fetchone()[0]
    assert stored == token_hash(token) and token not in stored  # в базе только хэш
    assert c.get(link, follow_redirects=False).headers["location"] == "/my"
    again = TestClient(app_).get(link, follow_redirects=False)
    assert again.headers["location"] == "/login"  # второй раз ссылка не работает


def test_unknown_email_gets_same_answer_without_link(client):
    r = client.post("/auth/request", json={"email": "nobody@example.org"}).json()
    assert "demo_link" not in r and "Если адрес есть" in r["message"]


def test_login_rate_limited(client):
    for _ in range(5):
        client.post("/auth/request", json={"email": STUDENT})
    assert client.post("/auth/request", json={"email": STUDENT}).status_code == 429


def test_pages_require_login_and_role(app_):
    anon = TestClient(app_)
    assert anon.get("/methodist", headers=HTML, follow_redirects=False).headers["location"] == "/login"
    s = as_user(app_, STUDENT)
    r = s.get("/methodist", headers=HTML)
    assert r.status_code == 403 and "Нет доступа" in r.text
    log = app_.state.conn.execute("SELECT event FROM security_log WHERE event = 'access_denied'").fetchall()
    assert log, "отказ в доступе записан в журнал безопасности"


def test_student_without_consent_is_sent_to_consent(app_):
    conn = app_.state.conn
    conn.execute("UPDATE students SET consent_pd = 0, consent_at = NULL WHERE email = ?", (STUDENT,))
    conn.commit()
    s = TestClient(app_)
    link = s.post("/auth/request", json={"email": STUDENT}).json()["demo_link"]
    assert s.get(link, follow_redirects=False).headers["location"] == "/consent"
    assert s.post("/applications", json={"vacancy_id": 1}).status_code == 403
    r = s.post("/consent", data={"agree": "yes", "csrf": csrf(s, "/consent")}, follow_redirects=False)
    assert r.headers["location"] == "/my"
    assert conn.execute("SELECT consent_pd, consent_at FROM students WHERE email = ?", (STUDENT,)).fetchone()[1]


def test_full_flow_student_methodist_employer_curator(app_):
    m, s = as_user(app_, METHODIST), as_user(app_, STUDENT)
    vac = new_vacancy(m, title="Стажёр QA")
    # студент подаёт заявку через форму (S04) и видит её в «Мои заявки» (S05)
    r = s.post(f"/v/{vac['id']}/apply", data={"comment": "могу с февраля", "csrf": csrf(s, f"/v/{vac['id']}")},
               follow_redirects=False)
    assert r.headers["location"] == "/my"
    assert "Стажёр QA" in s.get("/my", headers=HTML).text
    # методист видит её в очереди (S07) и передаёт работодателю одним действием (S08)
    assert "Стажёр QA" in m.get("/methodist", headers=HTML).text
    m.post(f"/methodist/vacancies/{vac['id']}/forward", data={"csrf": csrf(m, "/methodist")})
    hr_link = re.search(r'href="(http://testserver/hr/[^"]+)"', m.get("/methodist", headers=HTML).text).group(1)
    # работодатель без учётной записи отмечает итог по ссылке (S09)
    hr = TestClient(app_)
    page = hr.get(hr_link, headers=HTML).text
    app_id = re.search(r'action="/hr/[^/]+/(\d+)"', page).group(1)
    token = hr_link.rsplit("/", 1)[1]
    hr.post(f"/hr/{token}/{app_id}", data={"status": "interview", "csrf": csrf(hr, f"/hr/{token}")})
    hr.post(f"/hr/{token}/{app_id}", data={"status": "accepted", "csrf": csrf(hr, f"/hr/{token}")})
    # студент получил письма о каждом статусе (S10) и срок отчёта
    notes = s.get("/my/notifications", headers=HTML).text
    assert "Принят(а) на практику" in notes and "Передана работодателю" in notes
    assert "Отчёт о практике" in s.get("/my", headers=HTML).text
    # куратор видит место практики студента (S11)
    cur = as_user(app_, CURATOR)
    curator_of_student = app_.state.conn.execute("SELECT curator_id FROM students WHERE email = ?",
                                                 (STUDENT,)).fetchone()[0]
    if curator_of_student == 1:
        assert "Стажёр QA" in cur.get("/curator", headers=HTML).text


def test_hr_link_cannot_touch_other_vacancy(app_):
    m = as_user(app_, METHODIST)
    s = as_user(app_, STUDENT)
    v1, v2 = new_vacancy(m, title="Вакансия A"), new_vacancy(m, title="Вакансия B")
    s.post("/applications", json={"vacancy_id": v1["id"]})
    other = s.post("/applications", json={"vacancy_id": v2["id"]}).json()
    m.post(f"/methodist/vacancies/{v1['id']}/forward", data={"csrf": csrf(m, "/methodist")})
    token = re.search(r'/hr/([^"]+)"', m.get("/methodist", headers=HTML).text).group(1)
    hr = TestClient(app_)
    r = hr.post(f"/hr/{token}/{other['id']}", data={"status": "rejected", "csrf": csrf(hr, f"/hr/{token}")})
    assert r.status_code == 403
    assert TestClient(app_).get("/hr/not-a-real-token", headers=HTML).text.count("Ссылка устарела") >= 1


def test_csrf_required_for_forms(app_):
    s = as_user(app_, STUDENT)
    assert s.post("/v/1/apply", data={"csrf": "wrong"}).status_code == 400


def test_excel_import_with_error_report_and_export_escapes_formulas(app_):
    m = as_user(app_, METHODIST)
    wb = Workbook()
    ws = wb.active
    ws.append(svc.IMPORT_COLUMNS)
    ws.append(["new1@example.org", "Новый Студент", "ИС-231", "Информационные системы", 4, "да", 1])
    ws.append(["bad-email", "Плохой", "ИС-231", "ИС", 4, "да", 1])
    ws.append(["new2@example.org", "=HYPERLINK(\"x\")", "ИС-231", "ИС", 4, "нет", 1])
    buf = io.BytesIO()
    wb.save(buf)
    m.post("/methodist/import", data={"csrf": csrf(m, "/methodist/import")},
           files={"file": ("t.xlsx", buf.getvalue(), "application/octet-stream")}, follow_redirects=False)
    page = m.get("/methodist/import", headers=HTML).text
    assert "Загружено строк: 1" in page and "некорректный e-mail" in page and "нет согласия" in page
    # экспорт: значение-формула экранируется (угроза T «формулы в выгрузке»)
    conn = app_.state.conn
    conn.execute("UPDATE students SET full_name = '=CMD()' WHERE id = 1")
    conn.execute("UPDATE applications SET status = 'accepted' WHERE student_id = 1")
    conn.commit()
    xl = load_workbook(io.BytesIO(m.get("/methodist/export.xlsx").content)).active
    names = [r[0] for r in xl.iter_rows(min_row=2, values_only=True)]
    assert "'=CMD()" in names and "=CMD()" not in names
