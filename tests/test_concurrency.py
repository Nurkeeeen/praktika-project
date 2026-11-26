"""Регрессия инцидента ЗС 11: параллельные входы не должны мешать друг другу (одно соединение SQLite на все
потоки перемешивало запросы — docs/quality/postmortem-2026-11-26.md)."""

import threading

from fastapi.testclient import TestClient


def test_parallel_logins_all_get_a_link(app_):
    errors = []

    def go(i: int) -> None:
        c = TestClient(app_)
        r = c.post("/auth/request", json={"email": f"student{i:03d}@example.org"})
        if r.status_code != 200 or "demo_link" not in r.json():
            errors.append((i, r.status_code, r.text[:80]))
            return
        me = c.get(r.json()["demo_link"], follow_redirects=True)
        if me.status_code >= 500:
            errors.append((i, me.status_code))

    threads = [threading.Thread(target=go, args=(i,)) for i in range(1, 41)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert errors == []
