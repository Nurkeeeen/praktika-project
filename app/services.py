"""Операции над данными, общие для веб-страниц и JSON API. Права проверяет вызывающий код."""

from __future__ import annotations

import io
import re
import sqlite3
from datetime import date, timedelta

from app.auth import create_employer_link, iso, now
from app.domain import STATUS_LABELS, can_transition, match_score

APPLICATIONS_PER_DAY = 10          # угроза D «поток заявок от одного пользователя»
REPORT_DUE_DAYS = 75               # срок отчёта о практике от даты «Принят»
IMPORT_MAX_ROWS = 5000             # угроза D «огромный Excel-файл»
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


class Rejected(ValueError):
    """Понятная пользователю причина, по которой действие не выполнено."""


def today() -> str:
    return date.today().isoformat()


def rows(conn: sqlite3.Connection, sql: str, *args) -> list[dict]:
    return [dict(r) for r in conn.execute(sql, args)]


def one(conn: sqlite3.Connection, sql: str, *args) -> dict | None:
    r = conn.execute(sql, args).fetchone()
    return dict(r) if r else None


# ---------------------------------------------------------------- вакансии
def open_vacancies(conn, city: str | None = None, work_format: str | None = None, q: str | None = None) -> list[dict]:
    sql = ("SELECT v.*, e.name AS employer FROM vacancies v JOIN employers e ON e.id = v.employer_id "
           "WHERE v.status = 'open' AND v.deadline >= ?")
    args: list = [today()]
    if city:
        sql += " AND v.city = ?"
        args.append(city)
    if work_format:
        sql += " AND v.work_format = ?"
        args.append(work_format)
    if q:
        sql += " AND (v.title LIKE ? OR v.skills_required LIKE ? OR e.name LIKE ?)"
        args += [f"%{q}%"] * 3
    return rows(conn, sql + " ORDER BY v.deadline", *args)


def vacancy(conn, vacancy_id: int) -> dict | None:
    return one(conn, "SELECT v.*, e.name AS employer, e.contact_email FROM vacancies v "
                     "JOIN employers e ON e.id = v.employer_id WHERE v.id = ?", vacancy_id)


def create_vacancy(conn, data: dict) -> int:
    if not data.get("title") or len(data["title"].strip()) < 3:
        raise Rejected("Укажите название вакансии")
    if not data.get("deadline"):
        raise Rejected("Укажите срок приёма заявок")
    if not one(conn, "SELECT id FROM employers WHERE id = ?", data["employer_id"]):
        raise Rejected("Работодатель не найден")
    cur = conn.execute(
        "INSERT INTO vacancies (employer_id, title, kind, city, work_format, skills_required, slots, salary_from,"
        " salary_to, deadline, source, source_url) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
        (data["employer_id"], data["title"].strip(), data.get("kind", "internship"), data["city"],
         data.get("work_format", "office"), data.get("skills_required", ""), int(data.get("slots") or 1),
         data.get("salary_from"), data.get("salary_to"), str(data["deadline"]), data.get("source", "partner"),
         data.get("source_url")))
    conn.commit()
    return cur.lastrowid


def matches(conn, student_id: int, min_score: float = 0.5) -> list[dict]:
    st = one(conn, "SELECT skills FROM students WHERE id = ?", student_id)
    out = []
    for v in open_vacancies(conn):
        score = match_score(st["skills"] if st else "", v["skills_required"])
        if score >= min_score:
            out.append({**v, "match": round(score, 2)})
    return sorted(out, key=lambda v: -v["match"])


# ---------------------------------------------------------------- заявки
def notify(conn, recipient: str | None, subject: str, body: str, application_id: int | None = None) -> None:
    if recipient:
        conn.execute("INSERT INTO notifications (recipient, subject, body, application_id) VALUES (?,?,?,?)",
                     (recipient, subject, body, application_id))


def create_application(conn, student_id: int, vacancy_id: int, comment: str | None = None) -> int:
    v = vacancy(conn, vacancy_id)
    if not v:
        raise Rejected("Вакансия не найдена")
    if v["status"] != "open" or v["deadline"] < today():
        raise Rejected("Приём заявок на эту вакансию закрыт")
    if one(conn, "SELECT id FROM applications WHERE student_id = ? AND vacancy_id = ?", student_id, vacancy_id):
        raise Rejected("Вы уже подали заявку на эту вакансию")
    n = conn.execute("SELECT COUNT(*) FROM applications WHERE student_id = ? AND submitted_at >= ?",
                     (student_id, iso(now() - timedelta(days=1)))).fetchone()[0]
    if n >= APPLICATIONS_PER_DAY:
        raise Rejected(f"Не больше {APPLICATIONS_PER_DAY} заявок в сутки")
    cur = conn.execute("INSERT INTO applications (student_id, vacancy_id, comment) VALUES (?,?,?)",
                       (student_id, vacancy_id, comment))
    st = one(conn, "SELECT email FROM students WHERE id = ?", student_id)
    conn.execute("INSERT INTO application_status_history (application_id, from_status, to_status, changed_by)"
                 " VALUES (?, NULL, 'submitted', ?)", (cur.lastrowid, f"student:{st['email']}"))
    notify(conn, st["email"], "Заявка подана", f"Заявка на «{v['title']}» ({v['employer']}) подана. "
           "Статус можно смотреть в разделе «Мои заявки».", cur.lastrowid)
    conn.commit()
    return cur.lastrowid


def application(conn, app_id: int) -> dict | None:
    a = one(conn, "SELECT a.*, v.title AS vacancy, v.employer_id, e.name AS employer, s.full_name AS student,"
                  " s.email AS student_email, s.curator_id FROM applications a"
                  " JOIN vacancies v ON v.id = a.vacancy_id JOIN employers e ON e.id = v.employer_id"
                  " JOIN students s ON s.id = a.student_id WHERE a.id = ?", app_id)
    if a:
        a["status_label"] = STATUS_LABELS[a["status"]]
    return a


def change_status(conn, app_id: int, new: str, actor: str, comment: str | None = None) -> dict:
    a = application(conn, app_id)
    if not a:
        raise Rejected("Заявка не найдена")
    if not can_transition(a["status"], new):
        raise Rejected(f"Переход «{STATUS_LABELS[a['status']]}» → «{STATUS_LABELS[new]}» не допускается")
    conn.execute("UPDATE applications SET status = ?, updated_at = datetime('now') WHERE id = ?", (new, app_id))
    conn.execute("INSERT INTO application_status_history (application_id, from_status, to_status, changed_by,"
                 " comment) VALUES (?,?,?,?,?)", (app_id, a["status"], new, actor, comment))
    if new == "accepted" and not one(conn, "SELECT id FROM practice_reports WHERE application_id = ?", app_id):
        conn.execute("INSERT INTO practice_reports (application_id, due_date) VALUES (?,?)",
                     (app_id, (date.today() + timedelta(days=REPORT_DUE_DAYS)).isoformat()))
    notify(conn, a["student_email"], f"Статус заявки: {STATUS_LABELS[new]}",
           f"Заявка на «{a['vacancy']}» ({a['employer']}): «{STATUS_LABELS[new]}»."
           + (f" Комментарий: {comment}" if comment else ""), app_id)
    conn.commit()
    return application(conn, app_id)


def history(conn, app_id: int) -> list[dict]:
    return rows(conn, "SELECT * FROM application_status_history WHERE application_id = ? ORDER BY changed_at, id",
                app_id)


def student_applications(conn, student_id: int) -> list[dict]:
    out = rows(conn, "SELECT a.*, v.title AS vacancy, e.name AS employer, v.city, r.due_date, r.submitted_at"
                     " AS report_submitted FROM applications a JOIN vacancies v ON v.id = a.vacancy_id"
                     " JOIN employers e ON e.id = v.employer_id"
                     " LEFT JOIN practice_reports r ON r.application_id = a.id"
                     " WHERE a.student_id = ? ORDER BY a.updated_at DESC", student_id)
    for a in out:
        a["status_label"] = STATUS_LABELS[a["status"]]
        a["history"] = history(conn, a["id"])
    return out


def queue(conn) -> list[dict]:
    """Новые заявки по сроку вакансии: ближайший срок сверху (S07)."""
    return rows(conn, "SELECT a.id, a.submitted_at, s.full_name AS student, s.group_name, s.skills,"
                      " v.id AS vacancy_id, v.title AS vacancy, v.deadline, e.name AS employer"
                      " FROM applications a JOIN students s ON s.id = a.student_id"
                      " JOIN vacancies v ON v.id = a.vacancy_id JOIN employers e ON e.id = v.employer_id"
                      " WHERE a.status = 'submitted' ORDER BY v.deadline, a.submitted_at")


def in_progress(conn) -> list[dict]:
    out = rows(conn, "SELECT a.id, a.status, a.updated_at, s.full_name AS student, v.title AS vacancy,"
                     " e.name AS employer FROM applications a JOIN students s ON s.id = a.student_id"
                     " JOIN vacancies v ON v.id = a.vacancy_id JOIN employers e ON e.id = v.employer_id"
                     " WHERE a.status IN ('forwarded', 'interview') ORDER BY a.updated_at DESC")
    for a in out:
        a["status_label"] = STATUS_LABELS[a["status"]]
    return out


def forward_to_employer(conn, vacancy_id: int, actor: str, base_url: str) -> tuple[int, str]:
    """S08: все новые заявки по вакансии уходят работодателю одним письмом со ссылкой на отбор (S09)."""
    v = vacancy(conn, vacancy_id)
    if not v:
        raise Rejected("Вакансия не найдена")
    if not v["contact_email"]:
        raise Rejected("У работодателя не указан e-mail — заполните контакт")
    ids = [r["id"] for r in rows(conn, "SELECT id FROM applications WHERE vacancy_id = ? AND status = 'submitted'",
                                 vacancy_id)]
    if not ids:
        raise Rejected("Новых заявок по этой вакансии нет")
    for app_id in ids:
        change_status(conn, app_id, "forwarded", actor)
    token = create_employer_link(conn, vacancy_id)
    link = f"{base_url.rstrip('/')}/hr/{token}"
    notify(conn, v["contact_email"], f"Кандидаты на «{v['title']}»",
           f"Карьерный центр передаёт {len(ids)} заявок. Отметьте итог отбора по ссылке (30 дней): {link}")
    conn.commit()
    return len(ids), link


def employer_candidates(conn, vacancy_id: int) -> list[dict]:
    out = rows(conn, "SELECT a.id, a.status, s.full_name AS student, s.group_name, s.program, s.skills,"
                     " s.languages FROM applications a JOIN students s ON s.id = a.student_id"
                     " WHERE a.vacancy_id = ? AND a.status IN ('forwarded', 'interview', 'accepted', 'rejected')"
                     " ORDER BY s.full_name", vacancy_id)
    for a in out:
        a["status_label"] = STATUS_LABELS[a["status"]]
    return out


# ---------------------------------------------------------------- куратор, отчёты, сводка
def curator_students(conn, curator_id: int) -> list[dict]:
    """S11: студенты куратора, место практики и срок отчёта; просрочка подсвечивается."""
    out = rows(conn, "SELECT s.id, s.full_name, s.group_name, s.email FROM students s WHERE s.curator_id = ?"
                     " ORDER BY s.full_name", curator_id)
    for s in out:
        acc = one(conn, "SELECT v.title AS vacancy, e.name AS employer, r.due_date, r.submitted_at"
                        " FROM applications a JOIN vacancies v ON v.id = a.vacancy_id"
                        " JOIN employers e ON e.id = v.employer_id"
                        " LEFT JOIN practice_reports r ON r.application_id = a.id"
                        " WHERE a.student_id = ? AND a.status = 'accepted' ORDER BY a.updated_at DESC", s["id"])
        s.update(acc or {})
        s["overdue"] = bool(acc and acc["due_date"] and not acc["submitted_at"] and acc["due_date"] < today())
        s["active"] = one(conn, "SELECT COUNT(*) AS n FROM applications WHERE student_id = ? AND status IN"
                                " ('submitted', 'forwarded', 'interview')", s["id"])["n"]
    return out


def overdue_reports(conn, day: str, curator_id: int | None = None) -> list[dict]:
    sql = ("SELECT r.*, s.full_name AS student, s.email, c.full_name AS curator, v.title AS vacancy"
           " FROM practice_reports r JOIN applications a ON a.id = r.application_id"
           " JOIN students s ON s.id = a.student_id JOIN vacancies v ON v.id = a.vacancy_id"
           " LEFT JOIN curators c ON c.id = s.curator_id WHERE r.submitted_at IS NULL AND r.due_date < ?")
    args: list = [day]
    if curator_id is not None:
        sql += " AND s.curator_id = ?"
        args.append(curator_id)
    return rows(conn, sql + " ORDER BY r.due_date", *args)


def stats(conn) -> dict:
    by_status = {r["status"]: r["n"] for r in conn.execute(
        "SELECT status, COUNT(*) AS n FROM applications GROUP BY status")}
    total = sum(by_status.values())
    tracked = conn.execute("SELECT COUNT(DISTINCT application_id) FROM application_status_history").fetchone()[0]
    return {
        "students": conn.execute("SELECT COUNT(*) FROM students").fetchone()[0],
        "open_vacancies": len(open_vacancies(conn)),
        "applications": total,
        "by_status": by_status,
        "tracked_share": round(tracked / total, 3) if total else None,
        "overdue_reports": len(overdue_reports(conn, today())),
    }


# ---------------------------------------------------------------- Excel: импорт (S14) и выгрузка (S18)
IMPORT_COLUMNS = ["email", "ФИО", "группа", "программа", "курс", "согласие на ПДн (да/нет)", "ID вакансии"]


def import_template() -> bytes:
    from openpyxl import Workbook

    wb = Workbook()
    ws = wb.active
    ws.title = "Заявки"
    ws.append(IMPORT_COLUMNS)
    ws.append(["new.student@example.org", "Студент Новый", "ИС-231", "Информационные системы", 4, "да", 1])
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def import_xlsx(conn, content: bytes, actor: str) -> tuple[int, list[tuple[int, str]]]:
    """Импорт текущей таблицы центра: корректные строки загружаются, по ошибочным — отчёт с номерами строк."""
    from openpyxl import load_workbook

    try:
        ws = load_workbook(io.BytesIO(content), read_only=True, data_only=True).active
    except Exception as e:  # noqa: BLE001 — любой битый файл должен давать понятное сообщение
        raise Rejected("Файл не читается как Excel (.xlsx)") from e
    data = list(ws.iter_rows(values_only=True))
    if not data or [str(c or "").strip() for c in data[0][:len(IMPORT_COLUMNS)]] != IMPORT_COLUMNS:
        raise Rejected("Неверные колонки. Скачайте шаблон и заполните его")
    if len(data) - 1 > IMPORT_MAX_ROWS:
        raise Rejected(f"Не больше {IMPORT_MAX_ROWS} строк за один импорт")
    imported, errors = 0, []
    for n, row in enumerate(data[1:], start=2):
        if not any(row):
            continue
        email, name, group, program, course, consent, vac_id = (list(row) + [None] * 7)[:7]
        email = str(email or "").strip().lower()
        try:
            if not EMAIL_RE.match(email):
                raise Rejected("некорректный e-mail")
            if str(consent or "").strip().lower() not in ("да", "yes", "1"):
                raise Rejected("нет согласия на обработку ПДн — строку не импортируем (NFR-10)")
            course = int(course)
            if not 1 <= course <= 5:
                raise Rejected("курс должен быть от 1 до 5")
            if not vacancy(conn, int(vac_id)):
                raise Rejected(f"вакансия {vac_id} не найдена")
            st = one(conn, "SELECT id FROM students WHERE lower(email) = ?", email)
            if st:
                sid = st["id"]
            else:
                if not name or not group or not program:
                    raise Rejected("для нового студента нужны ФИО, группа и программа")
                sid = conn.execute(
                    "INSERT INTO students (full_name, email, group_name, program, course_year, consent_pd,"
                    " consent_at) VALUES (?,?,?,?,?,1,?)",
                    (str(name).strip(), email, str(group).strip(), str(program).strip(), course, iso(now()))).lastrowid
            if one(conn, "SELECT id FROM applications WHERE student_id = ? AND vacancy_id = ?", sid, int(vac_id)):
                raise Rejected("такая заявка уже есть")
            app_id = conn.execute("INSERT INTO applications (student_id, vacancy_id, comment) VALUES (?,?,?)",
                                  (sid, int(vac_id), "импорт из Excel")).lastrowid
            conn.execute("INSERT INTO application_status_history (application_id, from_status, to_status,"
                         " changed_by, comment) VALUES (?, NULL, 'submitted', ?, 'импорт из Excel')", (app_id, actor))
            imported += 1
        except (Rejected, ValueError, TypeError) as e:
            errors.append((n, str(e) if isinstance(e, Rejected) else "неверный формат числа"))
    conn.commit()
    return imported, errors


def safe_cell(value):
    """Угроза T «формулы в выгрузке»: значение, начинающееся с = + - @, Excel не выполнит."""
    if isinstance(value, str) and value[:1] in ("=", "+", "-", "@", "\t", "\r"):
        return "'" + value
    return value


def export_accepted_xlsx(conn) -> bytes:
    from openpyxl import Workbook

    wb = Workbook()
    ws = wb.active
    ws.title = "Для приказа"
    ws.append(["ФИО", "Группа", "Программа", "Организация", "Позиция", "Срок отчёта", "Куратор"])
    for r in rows(conn, "SELECT s.full_name, s.group_name, s.program, e.name AS employer, v.title, rp.due_date,"
                        " c.full_name AS curator FROM applications a JOIN students s ON s.id = a.student_id"
                        " JOIN vacancies v ON v.id = a.vacancy_id JOIN employers e ON e.id = v.employer_id"
                        " LEFT JOIN practice_reports rp ON rp.application_id = a.id"
                        " LEFT JOIN curators c ON c.id = s.curator_id WHERE a.status = 'accepted'"
                        " ORDER BY s.group_name, s.full_name"):
        ws.append([safe_cell(v) for v in r.values()])
    for col, w in zip("ABCDEFG", (30, 10, 26, 32, 30, 12, 26), strict=True):
        ws.column_dimensions[col].width = w
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()
