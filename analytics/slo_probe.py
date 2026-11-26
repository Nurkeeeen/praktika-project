"""ЛЗ 8: базовый замер SLI трёх пользовательских сценариев на демо-базе (внутри процесса, без сети).

Сценарии: S1 — студент открывает каталог мест; S2 — студент подаёт заявку; S3 — студент смотрит «Мои заявки».
Результат: docs/contract/slo-measured.json. Сетевые задержки сюда не входят — их добавит замер k6/Locust на
стенде (ЗС 11), поэтому пороги SLO заложены с запасом.

Запуск: python analytics/slo_probe.py
"""

from __future__ import annotations

import json
import sys
import tempfile
import time
from datetime import date, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from fastapi.testclient import TestClient  # noqa: E402

from app import db  # noqa: E402
from app import services as svc  # noqa: E402
from app.main import create_app  # noqa: E402

N = 200
OUT = ROOT / "docs" / "contract" / "slo-measured.json"
HTML = {"accept": "text/html"}


def login(c: TestClient, email: str) -> None:
    c.get(c.post("/auth/request", json={"email": email}).json()["demo_link"])


def measure(fn, n: int) -> dict:
    times, ok = [], 0
    for i in range(n):
        t0 = time.perf_counter()
        status = fn(i)
        times.append((time.perf_counter() - t0) * 1000)
        ok += status < 500
    times.sort()
    return {"n": n, "success": ok / n, "p50_ms": round(times[n // 2 - 1], 1),
            "p95_ms": round(times[int(n * 0.95) - 1], 1), "max_ms": round(times[-1], 1)}


def main() -> None:
    path = Path(tempfile.mkdtemp()) / "probe.db"
    db.create_database(path).close()
    app = create_app(path)
    staff, student = TestClient(app), TestClient(app)
    login(staff, "methodist@example.org")
    login(student, "student002@example.org")
    deadline = (date.today() + timedelta(days=30)).isoformat()
    vacancies = [staff.post("/vacancies", json={
        "employer_id": 1 + i % 10, "title": f"Замер SLO {i}", "kind": "internship", "city": "Алматы",
        "work_format": "office", "deadline": deadline}).json()["id"] for i in range(N)]
    svc.APPLICATIONS_PER_DAY = 10 ** 6  # лимит 10 заявок/сутки (угроза D из ЛЗ 7) снимаем только на время замера

    result = {
        "date": date.today().isoformat(),
        "environment": "in-process TestClient, SQLite, демо-база + 200 вакансий; сеть не учитывается",
        "S1_catalog": measure(lambda i: student.get("/", headers=HTML).status_code, N),
        "S2_apply": measure(lambda i: student.post("/applications", json={"vacancy_id": vacancies[i]}).status_code, N),
        "S3_my_applications": measure(lambda i: student.get("/my", headers=HTML).status_code, N),
    }
    OUT.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
