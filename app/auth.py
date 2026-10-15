"""Вход по одноразовой ссылке, сессия и проверка прав (ADR-004, задача T01 из ЛЗ 7).

Почему так: пароли не храним вообще (NFR-07). Токен 128 бит, живёт 15 минут, работает один раз,
в базе лежит только его SHA-256. Роль определяется по e-mail: студент, куратор, методист, администратор.
Пока почта вуза не подключена (зависимость D8), ссылка входа в демо-режиме показывается на экране.
"""

from __future__ import annotations

import hashlib
import hmac
import os
import secrets
import sqlite3
from datetime import UTC, datetime, timedelta

from fastapi import HTTPException, Request

TOKEN_TTL = timedelta(minutes=15)
EMPLOYER_LINK_TTL = timedelta(days=30)
LOGIN_REQUESTS_PER_HOUR = 5
DEMO_SHOW_LINK = os.environ.get("PRAKTIKA_DEMO", "1") == "1"

ROLE_LABELS = {"student": "Студент", "curator": "Куратор", "methodist": "Методист", "admin": "Администратор"}
STAFF = ("methodist", "admin")


def now() -> datetime:
    """Время в UTC, как у SQLite datetime('now'): всё хранится в UTC, на страницах показывается UTC+5."""
    return datetime.now(UTC).replace(tzinfo=None, microsecond=0)


def iso(dt: datetime) -> str:
    return dt.strftime("%Y-%m-%d %H:%M:%S")


def token_hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def log(conn: sqlite3.Connection, event: str, email: str | None = None, detail: str | None = None) -> None:
    conn.execute("INSERT INTO security_log (event, email, detail) VALUES (?,?,?)", (event, email, detail))
    conn.commit()


def find_account(conn: sqlite3.Connection, email: str) -> dict | None:
    email = email.strip().lower()
    row = conn.execute("SELECT id, full_name, consent_pd FROM students WHERE lower(email) = ?", (email,)).fetchone()
    if row:
        return {"email": email, "role": "student", "ref_id": row["id"], "name": row["full_name"],
                "consent": bool(row["consent_pd"])}
    row = conn.execute("SELECT id, full_name FROM curators WHERE lower(email) = ?", (email,)).fetchone()
    if row:
        return {"email": email, "role": "curator", "ref_id": row["id"], "name": row["full_name"], "consent": True}
    row = conn.execute("SELECT id, full_name, role FROM staff WHERE lower(email) = ?", (email,)).fetchone()
    if row:
        return {"email": email, "role": row["role"], "ref_id": row["id"], "name": row["full_name"], "consent": True}
    return None


def request_login(conn: sqlite3.Connection, email: str) -> str | None:
    """Создаёт одноразовый токен. Ответ для неизвестного адреса одинаковый — без подсказок, есть ли он в базе."""
    email = email.strip().lower()
    recent = conn.execute("SELECT COUNT(*) FROM login_tokens WHERE email = ? AND created_at >= ?",
                          (email, iso(now() - timedelta(hours=1)))).fetchone()[0]
    if recent >= LOGIN_REQUESTS_PER_HOUR:
        log(conn, "login_rate_limited", email)
        raise HTTPException(429, "Слишком много запросов ссылки. Попробуйте через час.")
    if not find_account(conn, email):
        log(conn, "login_unknown_email", email)
        return None
    token = secrets.token_urlsafe(16)
    conn.execute("INSERT INTO login_tokens (token_hash, email, expires_at) VALUES (?,?,?)",
                 (token_hash(token), email, iso(now() + TOKEN_TTL)))
    conn.execute("INSERT INTO notifications (recipient, subject, body) VALUES (?,?,?)",
                 (email, "Вход в «Практику»", "Ссылка для входа действует 15 минут и работает один раз."))
    conn.commit()
    return token


def consume_login(conn: sqlite3.Connection, token: str) -> dict | None:
    row = conn.execute("SELECT id, email, expires_at, used_at FROM login_tokens WHERE token_hash = ?",
                       (token_hash(token),)).fetchone()
    if not row or row["used_at"] or row["expires_at"] < iso(now()):
        log(conn, "login_bad_token", row["email"] if row else None)
        return None
    conn.execute("UPDATE login_tokens SET used_at = ? WHERE id = ?", (iso(now()), row["id"]))
    conn.commit()
    account = find_account(conn, row["email"])
    log(conn, "login", row["email"])
    return account


def current_user(request: Request) -> dict | None:
    return request.session.get("user")


def require(request: Request, *roles: str) -> dict:
    user = current_user(request)
    if not user:
        raise HTTPException(401, "Нужно войти в систему")
    if roles and user["role"] not in roles:
        log(request.app.state.conn, "access_denied", user["email"], f"{request.method} {request.url.path}")
        raise HTTPException(403, "Недостаточно прав для этого действия")
    return user


def csrf_token(request: Request) -> str:
    if "csrf" not in request.session:
        request.session["csrf"] = secrets.token_urlsafe(16)
    return request.session["csrf"]


def check_csrf(request: Request, token: str) -> None:
    if not hmac.compare_digest(request.session.get("csrf", ""), token or ""):
        raise HTTPException(400, "Форма устарела. Обновите страницу и повторите.")


def create_employer_link(conn: sqlite3.Connection, vacancy_id: int) -> str:
    token = secrets.token_urlsafe(16)
    conn.execute("INSERT INTO employer_links (token_hash, vacancy_id, expires_at) VALUES (?,?,?)",
                 (token_hash(token), vacancy_id, iso(now() + EMPLOYER_LINK_TTL)))
    conn.commit()
    return token


def resolve_employer_link(conn: sqlite3.Connection, token: str) -> int | None:
    row = conn.execute("SELECT vacancy_id, expires_at FROM employer_links WHERE token_hash = ?",
                       (token_hash(token),)).fetchone()
    if not row or row["expires_at"] < iso(now()):
        return None
    return row["vacancy_id"]
