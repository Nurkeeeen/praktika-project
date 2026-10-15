"""JSON API «Практики» с проверкой прав (задача T01, NFR-06).

Кто что может:
- без входа: /health, каталог открытых вакансий;
- студент: свои заявки и профиль, подача и отзыв заявки (student_id берётся из сессии);
- куратор: студенты своей кафедры и их просроченные отчёты;
- методист и администратор: всё остальное. changed_by в журнале статусов всегда берётся из сессии.
"""

from __future__ import annotations

import sqlite3
from datetime import date
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, EmailStr, Field

from app import services as svc
from app.auth import DEMO_SHOW_LINK, STAFF, current_user, log, request_login, require

router = APIRouter()
Status = Literal["submitted", "forwarded", "interview", "accepted", "rejected", "withdrawn"]


def conn_dep(request: Request) -> sqlite3.Connection:
    return request.app.state.conn


def need(*roles: str):
    """Проверка входа и роли как зависимость: срабатывает до разбора тела запроса (401/403 раньше 422)."""
    def dep(request: Request) -> dict:
        return require(request, *roles)
    return Depends(dep)


def rejected(e: svc.Rejected) -> HTTPException:
    return HTTPException(409, str(e))


class LoginIn(BaseModel):
    email: EmailStr


class StudentIn(BaseModel):
    full_name: str = Field(min_length=3)
    email: EmailStr
    phone: str | None = None
    group_name: str
    program: str
    course_year: int = Field(ge=1, le=5)
    gpa: float | None = Field(default=None, ge=0, le=4)
    skills: str = ""
    languages: str = "kk;ru"
    curator_id: int | None = None
    consent_pd: bool = Field(description="Согласие на обработку персональных данных — обязательно")


class VacancyIn(BaseModel):
    employer_id: int
    title: str = Field(min_length=3)
    kind: Literal["internship", "job"]
    city: str
    work_format: Literal["office", "remote", "hybrid"]
    skills_required: str = ""
    slots: int = Field(default=1, gt=0)
    salary_from: int | None = None
    salary_to: int | None = None
    deadline: date
    source: str = "partner"
    source_url: str | None = None


class ApplicationIn(BaseModel):
    vacancy_id: int
    comment: str | None = None


class StatusChange(BaseModel):
    status: Status
    comment: str | None = None


PUBLIC_STUDENT_FIELDS = "id, full_name, email, group_name, program, course_year, gpa, skills, languages, curator_id"


def can_see_student(user: dict, student: dict) -> bool:
    return (user["role"] in STAFF or (user["role"] == "student" and user["ref_id"] == student["id"])
            or (user["role"] == "curator" and student.get("curator_id") == user["ref_id"]))


# ---------------------------------------------------------------- служебное и вход
@router.get("/health", tags=["служебное"])
def health():
    return {"status": "ok"}


@router.post("/auth/request", tags=["вход"])
def auth_request(body: LoginIn, conn=Depends(conn_dep)):
    """Запросить ссылку входа. В демо-режиме ссылка возвращается в ответе, в рабочем — уходит письмом."""
    token = request_login(conn, body.email)
    resp = {"message": "Если адрес есть в системе, ссылка для входа отправлена на почту."}
    if DEMO_SHOW_LINK and token:
        resp["demo_link"] = f"/login/{token}"
    return resp


@router.get("/auth/me", tags=["вход"])
def auth_me(request: Request):
    return current_user(request) or {}


# ---------------------------------------------------------------- студенты
@router.get("/students", tags=["студенты"])
def list_students(request: Request, program: str | None = None, q: str | None = None, conn=Depends(conn_dep)):
    user = require(request, "methodist", "admin", "curator")
    sql, args = f"SELECT {PUBLIC_STUDENT_FIELDS} FROM students WHERE 1=1", []
    if user["role"] == "curator":
        sql += " AND curator_id = ?"
        args.append(user["ref_id"])
    if program:
        sql += " AND program = ?"
        args.append(program)
    if q:
        sql += " AND (full_name LIKE ? OR skills LIKE ?)"
        args += [f"%{q}%", f"%{q}%"]
    return svc.rows(conn, sql + " ORDER BY id", *args)


@router.get("/students/{student_id}", tags=["студенты"])
def get_student(student_id: int, request: Request, conn=Depends(conn_dep)):
    user = require(request)
    st = svc.one(conn, "SELECT * FROM students WHERE id = ?", student_id)
    if not st:
        raise HTTPException(404, "Студент не найден")
    if not can_see_student(user, st):
        log(conn, "access_denied", user["email"], f"student {student_id}")
        raise HTTPException(403, "Недостаточно прав для этого действия")
    return st


@router.post("/students", status_code=201, tags=["студенты"])
def create_student(s: StudentIn, user=need(*STAFF), conn=Depends(conn_dep)):
    if not s.consent_pd:
        raise HTTPException(422, "Без согласия на обработку персональных данных запись не создаётся")
    try:
        cur = conn.execute(
            "INSERT INTO students (full_name, email, phone, group_name, program, course_year, gpa, skills,"
            " languages, curator_id, consent_pd, consent_at) VALUES (?,?,?,?,?,?,?,?,?,?,1,datetime('now'))",
            (s.full_name, s.email.lower(), s.phone, s.group_name, s.program, s.course_year, s.gpa, s.skills,
             s.languages, s.curator_id))
    except sqlite3.IntegrityError as e:
        raise HTTPException(409, f"Конфликт данных: {e}") from e
    conn.commit()
    return svc.one(conn, "SELECT * FROM students WHERE id = ?", cur.lastrowid)


@router.get("/students/{student_id}/matches", tags=["студенты"])
def student_matches(student_id: int, request: Request, min_score: float = Query(0.5, ge=0, le=1),
                    conn=Depends(conn_dep)):
    get_student(student_id, request, conn)
    return svc.matches(conn, student_id, min_score)


# ---------------------------------------------------------------- вакансии
@router.get("/employers", tags=["вакансии"])
def list_employers(request: Request, conn=Depends(conn_dep)):
    require(request, *STAFF)
    return svc.rows(conn, "SELECT * FROM employers ORDER BY name")


@router.get("/vacancies", tags=["вакансии"])
def list_vacancies(city: str | None = None, work_format: str | None = None, q: str | None = None,
                   conn=Depends(conn_dep)):
    """Каталог открытых вакансий — публичный (S01)."""
    return svc.open_vacancies(conn, city, work_format, q)


@router.get("/vacancies/{vacancy_id}", tags=["вакансии"])
def get_vacancy(vacancy_id: int, conn=Depends(conn_dep)):
    v = svc.vacancy(conn, vacancy_id)
    if not v:
        raise HTTPException(404, "Вакансия не найдена")
    v.pop("contact_email", None)
    return v


@router.post("/vacancies", status_code=201, tags=["вакансии"])
def create_vacancy(v: VacancyIn, user=need(*STAFF), conn=Depends(conn_dep)):
    try:
        return get_vacancy(svc.create_vacancy(conn, v.model_dump()), conn)
    except svc.Rejected as e:
        raise rejected(e) from e


# ---------------------------------------------------------------- заявки
def visible_application(conn, app_id: int, user: dict) -> dict:
    a = svc.application(conn, app_id)
    if not a:
        raise HTTPException(404, "Заявка не найдена")
    if not can_see_student(user, {"id": a["student_id"], "curator_id": a["curator_id"]}):
        log(conn, "access_denied", user["email"], f"application {app_id}")
        raise HTTPException(403, "Недостаточно прав для этого действия")
    return a


@router.post("/applications", status_code=201, tags=["заявки"])
def create_application(body: ApplicationIn, user=need("student"), conn=Depends(conn_dep)):
    if not user.get("consent"):
        raise HTTPException(403, "Сначала дайте согласие на обработку персональных данных")
    try:
        return svc.application(conn, svc.create_application(conn, user["ref_id"], body.vacancy_id, body.comment))
    except svc.Rejected as e:
        raise rejected(e) from e


@router.get("/applications/{app_id}", tags=["заявки"])
def get_application(app_id: int, request: Request, conn=Depends(conn_dep)):
    return visible_application(conn, app_id, require(request))


@router.patch("/applications/{app_id}/status", tags=["заявки"])
def change_status(app_id: int, body: StatusChange, user=need(), conn=Depends(conn_dep)):
    """Методист меняет любые допустимые статусы; студент может только отозвать свою заявку (S06)."""
    a = visible_application(conn, app_id, user)
    if user["role"] == "student" and body.status != "withdrawn":
        raise HTTPException(403, "Студент может только отозвать свою заявку")
    if user["role"] == "curator":
        raise HTTPException(403, "Куратор не меняет статусы заявок")
    try:
        return svc.change_status(conn, a["id"], body.status, f"{user['role']}:{user['email']}", body.comment)
    except svc.Rejected as e:
        raise rejected(e) from e


@router.get("/applications/{app_id}/history", tags=["заявки"])
def application_history(app_id: int, request: Request, conn=Depends(conn_dep)):
    visible_application(conn, app_id, require(request))
    return svc.history(conn, app_id)


# ---------------------------------------------------------------- отчёты
@router.get("/reports/overdue", tags=["отчёты"])
def overdue_reports(request: Request, today: date | None = None, conn=Depends(conn_dep)):
    user = require(request, "methodist", "admin", "curator")
    day = (today or date.today()).isoformat()
    return svc.overdue_reports(conn, day, user["ref_id"] if user["role"] == "curator" else None)


@router.get("/stats", tags=["отчёты"])
def stats(request: Request, conn=Depends(conn_dep)):
    require(request, *STAFF)
    return svc.stats(conn)
