"""Веб-интерфейс «Практики»: страницы для студента, методиста, куратора и работодателя.

Истории из бэклога ЛЗ 4: S01 каталог, S02 форма вакансии, S03 подбор, S04 подача, S05 статусы, S06 отзыв,
S07 очередь, S08 передача работодателю, S09 итог по ссылке, S10 уведомления, S11 кабинет куратора,
S14 импорт Excel, S15 согласие, S16 роли, S17 сводка, S18 выгрузка для приказа, S19 вход по ссылке.
"""

from __future__ import annotations

from datetime import datetime, timedelta
from pathlib import Path

from fastapi import APIRouter, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import HTMLResponse, RedirectResponse, Response
from fastapi.templating import Jinja2Templates

from app import services as svc
from app.auth import (
    DEMO_SHOW_LINK,
    ROLE_LABELS,
    STAFF,
    check_csrf,
    consume_login,
    csrf_token,
    current_user,
    log,
    request_login,
    require,
    resolve_employer_link,
)
from app.domain import STATUS_LABELS, TRANSITIONS

router = APIRouter(default_response_class=HTMLResponse, include_in_schema=False)
templates = Jinja2Templates(directory=str(Path(__file__).parent / "templates"))
FORMATS = {"office": "офис", "remote": "удалённо", "hybrid": "гибрид"}
KZ_OFFSET = timedelta(hours=5)  # единый часовой пояс Казахстана — UTC+5


def local_dt(value: str | None, fmt: str = "%d.%m %H:%M") -> str:
    """Отметка времени из базы (UTC) → местное время для страниц."""
    if not value:
        return ""
    try:
        return (datetime.strptime(value[:19], "%Y-%m-%d %H:%M:%S") + KZ_OFFSET).strftime(fmt)
    except ValueError:
        return value


templates.env.filters["dt"] = local_dt
XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
HOME = {"student": "/my", "curator": "/curator", "methodist": "/methodist", "admin": "/methodist"}


def render(request: Request, name: str, **ctx) -> HTMLResponse:
    user = current_user(request)
    flash = request.session.pop("flash", [])
    return templates.TemplateResponse(request, name, {
        "user": user, "role_label": ROLE_LABELS.get(user["role"]) if user else None, "flash": flash,
        "csrf": csrf_token(request), "FORMATS": FORMATS, "STATUS_LABELS": STATUS_LABELS, **ctx})


def flash(request: Request, text: str, kind: str = "ok") -> None:
    request.session.setdefault("flash", []).append({"text": text, "kind": kind})


def back(url: str) -> RedirectResponse:
    return RedirectResponse(url, status_code=303)


def conn(request: Request):
    return request.app.state.conn


def student(request: Request) -> dict:
    user = require(request, "student")
    if not user.get("consent"):
        raise HTTPException(307, headers={"Location": "/consent"})
    return user


# ---------------------------------------------------------------- публичное: каталог и вход
@router.get("/")
def home(request: Request, city: str = "", work_format: str = "", q: str = ""):
    c = conn(request)
    cities = [r["city"] for r in c.execute("SELECT DISTINCT city FROM vacancies ORDER BY city")]
    found = svc.open_vacancies(c, city or None, work_format or None, q or None)
    return render(request, "catalog.html", vacancies=found, cities=cities,
                  f={"city": city, "work_format": work_format, "q": q})


@router.get("/v/{vacancy_id}")
def vacancy_page(vacancy_id: int, request: Request):
    c = conn(request)
    v = svc.vacancy(c, vacancy_id)
    if not v:
        raise HTTPException(404, "Вакансия не найдена")
    user = current_user(request)
    applied = None
    if user and user["role"] == "student":
        applied = svc.one(c, "SELECT id, status FROM applications WHERE student_id = ? AND vacancy_id = ?",
                          user["ref_id"], vacancy_id)
    is_open = v["status"] == "open" and v["deadline"] >= svc.today()
    return render(request, "vacancy.html", v=v, applied=applied, is_open=is_open)


@router.get("/login")
def login_form(request: Request):
    return render(request, "login.html", demo_accounts=demo_accounts(request))


@router.post("/login")
def login_submit(request: Request, email: str = Form(...), csrf: str = Form("")):
    check_csrf(request, csrf)
    token = request_login(conn(request), email)
    return render(request, "login_sent.html", email=email,
                  demo_link=f"/login/{token}" if (DEMO_SHOW_LINK and token) else None)


@router.get("/login/{token}")
def login_link(token: str, request: Request):
    account = consume_login(conn(request), token)
    if not account:
        flash(request, "Ссылка недействительна: она работает один раз и 15 минут. Запросите новую.", "error")
        return back("/login")
    request.session.clear()
    request.session["user"] = account
    if account["role"] == "student" and not account["consent"]:
        return back("/consent")
    return back(HOME[account["role"]])


@router.post("/logout")
def logout(request: Request, csrf: str = Form("")):
    check_csrf(request, csrf)
    user = current_user(request)
    if user:
        log(conn(request), "logout", user["email"])
    request.session.clear()
    return back("/")


@router.get("/consent")
def consent_form(request: Request):
    require(request, "student")
    return render(request, "consent.html")


@router.post("/consent")
def consent_submit(request: Request, agree: str = Form(""), csrf: str = Form("")):
    check_csrf(request, csrf)
    user = require(request, "student")
    if agree != "yes":
        flash(request, "Без согласия на обработку данных подать заявку нельзя.", "error")
        return back("/consent")
    c = conn(request)
    c.execute("UPDATE students SET consent_pd = 1, consent_at = datetime('now') WHERE id = ?", (user["ref_id"],))
    c.commit()
    user["consent"] = True
    request.session["user"] = user
    flash(request, "Согласие сохранено. Теперь можно подавать заявки.")
    return back("/my")


# ---------------------------------------------------------------- студент
@router.get("/my")
def my_applications(request: Request):
    user = student(request)
    c = conn(request)
    me = svc.one(c, "SELECT full_name, group_name, program, skills, consent_at FROM students WHERE id = ?",
                 user["ref_id"])
    return render(request, "my.html", apps=svc.student_applications(c, user["ref_id"]), me=me,
                  matches=svc.matches(c, user["ref_id"])[:4])


@router.post("/v/{vacancy_id}/apply")
def apply(vacancy_id: int, request: Request, comment: str = Form(""), csrf: str = Form("")):
    check_csrf(request, csrf)
    user = student(request)
    try:
        svc.create_application(conn(request), user["ref_id"], vacancy_id, comment.strip() or None)
        flash(request, "Заявка подана. Статус и письма — на этой странице.")
        return back("/my")
    except svc.Rejected as e:
        flash(request, str(e), "error")
        return back(f"/v/{vacancy_id}")


@router.post("/applications/{app_id}/withdraw")
def withdraw(app_id: int, request: Request, csrf: str = Form("")):
    check_csrf(request, csrf)
    user = student(request)
    c = conn(request)
    a = svc.application(c, app_id)
    if not a or a["student_id"] != user["ref_id"]:
        log(c, "access_denied", user["email"], f"withdraw {app_id}")
        raise HTTPException(403, "Это не ваша заявка")
    try:
        svc.change_status(c, app_id, "withdrawn", f"student:{user['email']}")
        flash(request, "Заявка отозвана.")
    except svc.Rejected as e:
        flash(request, str(e), "error")
    return back("/my")


@router.get("/my/notifications")
def my_notifications(request: Request):
    user = student(request)
    items = svc.rows(conn(request), "SELECT * FROM notifications WHERE recipient = ? ORDER BY id DESC",
                     user["email"])
    return render(request, "notifications.html", items=items, title="Мои уведомления")


# ---------------------------------------------------------------- методист
@router.get("/methodist")
def methodist_home(request: Request):
    require(request, *STAFF)
    c = conn(request)
    q = svc.queue(c)
    by_vacancy: dict = {}
    for a in q:
        by_vacancy.setdefault(a["vacancy_id"], {"vacancy": a["vacancy"], "employer": a["employer"],
                                                "deadline": a["deadline"], "apps": []})["apps"].append(a)
    return render(request, "methodist.html", groups=by_vacancy, progress=svc.in_progress(c), stats=svc.stats(c),
                  transitions=TRANSITIONS)


@router.post("/methodist/applications/{app_id}/status")
def methodist_status(app_id: int, request: Request, status: str = Form(...), comment: str = Form(""),
                     csrf: str = Form("")):
    check_csrf(request, csrf)
    user = require(request, *STAFF)
    try:
        svc.change_status(conn(request), app_id, status, f"{user['role']}:{user['email']}", comment.strip() or None)
        flash(request, f"Статус заявки №{app_id}: «{STATUS_LABELS[status]}». Студент получил письмо.")
    except (svc.Rejected, KeyError) as e:
        flash(request, str(e), "error")
    return back("/methodist")


@router.post("/methodist/vacancies/{vacancy_id}/forward")
def methodist_forward(vacancy_id: int, request: Request, csrf: str = Form("")):
    check_csrf(request, csrf)
    user = require(request, *STAFF)
    try:
        n, link = svc.forward_to_employer(conn(request), vacancy_id, f"{user['role']}:{user['email']}",
                                          str(request.base_url))
        flash(request, f"Передано заявок: {n}. Работодателю отправлено письмо со ссылкой на отбор.")
        if DEMO_SHOW_LINK:
            request.session["last_hr_link"] = link
    except svc.Rejected as e:
        flash(request, str(e), "error")
    return back("/methodist")


@router.get("/methodist/vacancies/new")
def vacancy_form(request: Request):
    require(request, *STAFF)
    employers = svc.rows(conn(request), "SELECT id, name FROM employers ORDER BY name")
    return render(request, "vacancy_new.html", employers=employers)


@router.post("/methodist/vacancies/new")
async def vacancy_create(request: Request):
    form = await request.form()
    check_csrf(request, str(form.get("csrf", "")))
    require(request, *STAFF)
    data = {k: (str(v).strip() or None) for k, v in form.items() if k != "csrf"}
    try:
        data["employer_id"] = int(data.get("employer_id") or 0)
        vid = svc.create_vacancy(conn(request), data)
        flash(request, "Вакансия опубликована и видна студентам в каталоге.")
        return back(f"/v/{vid}")
    except (svc.Rejected, ValueError) as e:
        flash(request, str(e) if isinstance(e, svc.Rejected) else "Проверьте числовые поля", "error")
        return back("/methodist/vacancies/new")


@router.get("/methodist/import")
def import_form(request: Request):
    require(request, *STAFF)
    return render(request, "import.html", result=request.session.pop("import_result", None),
                  columns=svc.IMPORT_COLUMNS)


@router.get("/methodist/import/template.xlsx")
def import_template(request: Request):
    require(request, *STAFF)
    return Response(svc.import_template(), media_type=XLSX,
                    headers={"Content-Disposition": 'attachment; filename="praktika-import-template.xlsx"'})


@router.post("/methodist/import")
async def import_submit(request: Request, file: UploadFile = File(...), csrf: str = Form("")):
    check_csrf(request, csrf)
    user = require(request, *STAFF)
    content = await file.read()
    if len(content) > 5 * 1024 * 1024:
        flash(request, "Файл больше 5 МБ.", "error")
        return back("/methodist/import")
    try:
        imported, errors = svc.import_xlsx(conn(request), content, f"{user['role']}:{user['email']}")
        request.session["import_result"] = {"imported": imported, "errors": errors[:200], "total_errors": len(errors)}
    except svc.Rejected as e:
        flash(request, str(e), "error")
    return back("/methodist/import")


@router.get("/methodist/export.xlsx")
def export_accepted(request: Request):
    require(request, *STAFF)
    return Response(svc.export_accepted_xlsx(conn(request)), media_type=XLSX,
                    headers={"Content-Disposition": 'attachment; filename="praktika-dlya-prikaza.xlsx"'})


@router.get("/methodist/outbox")
def outbox(request: Request):
    require(request, *STAFF)
    items = svc.rows(conn(request), "SELECT * FROM notifications ORDER BY id DESC LIMIT 200")
    return render(request, "notifications.html", items=items, title="Исходящие письма",
                  note="Почта вуза ещё не подключена (зависимость D8), поэтому письма копятся здесь.")


@router.get("/methodist/stats")
def stats_page(request: Request):
    require(request, *STAFF)
    c = conn(request)
    return render(request, "stats.html", stats=svc.stats(c), overdue=svc.overdue_reports(c, svc.today()),
                  log=svc.rows(c, "SELECT * FROM security_log ORDER BY id DESC LIMIT 30"))


# ---------------------------------------------------------------- куратор
@router.get("/curator")
def curator_home(request: Request):
    user = require(request, "curator")
    return render(request, "curator.html", students=svc.curator_students(conn(request), user["ref_id"]))


# ---------------------------------------------------------------- работодатель по ссылке (S09)
@router.get("/hr/{token}")
def hr_page(token: str, request: Request):
    c = conn(request)
    vid = resolve_employer_link(c, token)
    if not vid:
        return render(request, "hr_expired.html")
    return render(request, "hr.html", v=svc.vacancy(c, vid), candidates=svc.employer_candidates(c, vid), token=token)


@router.post("/hr/{token}/{app_id}")
def hr_decide(token: str, app_id: int, request: Request, status: str = Form(...), csrf: str = Form("")):
    check_csrf(request, csrf)
    c = conn(request)
    vid = resolve_employer_link(c, token)
    a = svc.application(c, app_id)
    if not vid or not a or a["vacancy_id"] != vid or status not in ("interview", "accepted", "rejected"):
        raise HTTPException(403, "Ссылка не даёт доступа к этой заявке")
    try:
        svc.change_status(c, app_id, status, f"employer:{a['employer']}")
        flash(request, f"{a['student']}: «{STATUS_LABELS[status]}». Карьерный центр и студент уведомлены.")
    except svc.Rejected as e:
        flash(request, str(e), "error")
    return back(f"/hr/{token}")


def demo_accounts(request: Request) -> list[dict]:
    if not DEMO_SHOW_LINK:
        return []
    c = conn(request)
    st = svc.one(c, "SELECT email, full_name FROM students ORDER BY id LIMIT 1")
    cur = svc.one(c, "SELECT email, full_name FROM curators ORDER BY id LIMIT 1")
    out = [{"role": "Методист", "email": "methodist@example.org"}]
    if st:
        out.insert(0, {"role": "Студент", "email": st["email"]})
    if cur:
        out.append({"role": "Куратор", "email": cur["email"]})
    return out
