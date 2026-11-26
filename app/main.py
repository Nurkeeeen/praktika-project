"""«Практика»: веб-интерфейс и JSON API приёма и маршрутизации заявок студентов на практику.

Запуск: python -m uvicorn app.main:app --reload  →  http://127.0.0.1:8000 (сайт), /docs (API)
"""

from __future__ import annotations

import os
import secrets
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from starlette.exceptions import HTTPException
from starlette.middleware.sessions import SessionMiddleware

from app import api, db, web

HERE = Path(__file__).parent


def wants_html(request: Request) -> bool:
    return "text/html" in request.headers.get("accept", "")


def create_app(db_path: str | Path | None = None) -> FastAPI:
    application = FastAPI(
        title="Практика API", version="0.2.0",
        description="Приём и маршрутизация заявок студентов на практику и вакансий партнёров. "
                    "Вход: POST /auth/request → ссылка /login/{token}; права проверяются на каждом запросе.")
    path = db_path or db.db_path()
    if str(path) != ":memory:" and not Path(path).exists():
        db.create_database(path).close()  # первый запуск — база с демо-данными
    conn = db.connect(path) if str(path) == ":memory:" else db.ThreadLocalConnection(path)
    db.init_schema(conn)  # догоняет схему на базе, созданной старой версией
    if not conn.execute("SELECT COUNT(*) FROM staff").fetchone()[0]:
        conn.executemany("INSERT INTO staff (full_name, email, role) VALUES (?,?,?)",
                         [("Методист Демо", "methodist@example.org", "methodist"),
                          ("Администратор Демо", "admin@example.org", "admin")])
        conn.commit()
    application.state.conn = conn

    # Секрет подписи сессий: в рабочем окружении задаётся переменной PRAKTIKA_SECRET (не хранится в репозитории)
    secret = os.environ.get("PRAKTIKA_SECRET") or secrets.token_hex(32)
    application.add_middleware(SessionMiddleware, secret_key=secret, session_cookie="praktika_session",
                               max_age=8 * 3600, same_site="lax",
                               https_only=os.environ.get("PRAKTIKA_HTTPS", "0") == "1")
    application.mount("/static", StaticFiles(directory=HERE / "static"), name="static")
    application.include_router(api.router)
    application.include_router(web.router)

    @application.exception_handler(HTTPException)
    async def http_error(request: Request, exc: HTTPException):
        if exc.status_code == 307 and exc.headers and "Location" in exc.headers:
            return RedirectResponse(exc.headers["Location"], status_code=303)
        if wants_html(request):
            if exc.status_code == 401:
                return RedirectResponse("/login", status_code=303)
            resp = web.render(request, "error.html", code=exc.status_code, message=exc.detail)
            resp.status_code = exc.status_code
            return resp
        return JSONResponse({"detail": exc.detail}, status_code=exc.status_code, headers=exc.headers)

    return application


app = create_app()
