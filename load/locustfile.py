"""ЗС 11: нагрузочный тест NFR-01 — 50 одновременных пользователей в пиковую неделю.

Смесь действий по сценариям SLO (ЛЗ 8): 40 студентов (каталог, карточка, «Мои заявки», подача заявки) и
10 анонимных посетителей каталога. Порог NFR-01: p95 ≤ 800 мс.
Запуск вместе с сервером: python scripts/run_load_test.py
"""

from __future__ import annotations

import itertools
import random

from locust import HttpUser, between, task

HTML = {"accept": "text/html"}
_student_no = itertools.count(1)


class Student(HttpUser):
    weight = 4
    wait_time = between(1, 3)

    def on_start(self) -> None:
        n = next(_student_no)
        email = f"student{n:03d}@example.org"
        r = self.client.post("/auth/request", json={"email": email}, name="POST /auth/request")
        self.client.get(r.json()["demo_link"], name="GET /login/{token}", headers=HTML)
        self.vacancies = [v["id"] for v in self.client.get("/vacancies", name="GET /vacancies").json()]

    @task(6)
    def catalog(self) -> None:
        self.client.get("/", headers=HTML, name="S1 каталог /")

    @task(2)
    def card(self) -> None:
        self.client.get(f"/v/{random.choice(self.vacancies)}", headers=HTML, name="карточка /v/{id}")

    @task(3)
    def my(self) -> None:
        self.client.get("/my", headers=HTML, name="S3 мои заявки /my")

    @task(1)
    def apply(self) -> None:
        # повторная заявка или лимит 10 в сутки — ожидаемый понятный отказ (4xx), а не ошибка (SLO-2)
        with self.client.post("/applications", json={"vacancy_id": random.choice(self.vacancies)},
                              name="S2 подача POST /applications", catch_response=True) as r:
            if r.status_code < 500:
                r.success()


class Visitor(HttpUser):
    weight = 1
    wait_time = between(1, 3)

    @task
    def catalog(self) -> None:
        self.client.get("/", headers=HTML, name="S1 каталог /")
