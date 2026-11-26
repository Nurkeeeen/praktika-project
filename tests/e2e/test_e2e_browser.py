"""ЗС 11: сквозные (E2E) тесты в настоящем браузере через Playwright.

Сценарий UAT-01/02/05 целиком: студент входит по ссылке, подаёт заявку → методист передаёт заявки работодателю →
работодатель открывает ссылку и видит кандидата → студент видит новый статус.

Локально используется установленный Edge (PW_CHANNEL=msedge, по умолчанию), в CI — Chromium из
`playwright install chromium` (PW_CHANNEL=""). Без Playwright или браузера тесты пропускаются.
Запуск: pytest tests/e2e -v
"""

from __future__ import annotations

import os
import re
import socket
import threading
import time
from pathlib import Path

import pytest

pw = pytest.importorskip("playwright.sync_api")
uvicorn = pytest.importorskip("uvicorn")

from app import db  # noqa: E402
from app.main import create_app  # noqa: E402

pytestmark = pytest.mark.e2e


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@pytest.fixture(scope="module")
def base_url(tmp_path_factory):
    path = Path(tmp_path_factory.mktemp("e2e")) / "e2e.db"
    db.create_database(path).close()
    port = free_port()
    server = uvicorn.Server(uvicorn.Config(create_app(path), host="127.0.0.1", port=port, log_level="warning"))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    for _ in range(100):
        if server.started:
            break
        time.sleep(0.05)
    yield f"http://127.0.0.1:{port}"
    server.should_exit = True
    thread.join(timeout=5)


@pytest.fixture(scope="module")
def browser():
    channel = os.environ.get("PW_CHANNEL", "msedge") or None
    with pw.sync_playwright() as p:
        try:
            b = p.chromium.launch(channel=channel)
        except Exception as e:  # noqa: BLE001 — нет браузера на машине
            pytest.skip(f"браузер не запускается: {e}")
        yield b
        b.close()


def login(page, base_url: str, email: str) -> None:
    page.goto(base_url + "/login")
    page.fill("input[name=email]", email)
    page.click("button[type=submit]")
    page.get_by_text("Войти по ссылке из письма").click()
    page.wait_for_load_state()


def test_student_applies_methodist_forwards_employer_sees(browser, base_url):
    student = browser.new_context(viewport={"width": 390, "height": 844})   # телефон — NFR-14
    page = student.new_page()
    login(page, base_url, "student003@example.org")
    page.goto(base_url + "/")
    page.locator("a[href^='/v/']").first.click()
    vid = re.search(r"/v/(\d+)", page.url).group(1)
    title = page.locator("h1").first.inner_text().strip()
    page.get_by_role("button", name="Подать заявку").click()
    page.wait_for_url(re.compile(r"/my"))
    assert title in page.locator("body").inner_text()
    assert page.get_by_text("Подана").first.is_visible()
    assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth"), "горизонтальная прокрутка"

    staff = browser.new_context()
    m = staff.new_page()
    login(m, base_url, "methodist@example.org")
    m.goto(base_url + "/methodist")
    m.locator(f"form[action='/methodist/vacancies/{vid}/forward'] button").click()
    m.wait_for_load_state()
    hr_link = m.get_by_text("открыть как работодатель").get_attribute("href")
    assert hr_link and "/hr/" in hr_link

    employer = browser.new_context().new_page()   # работодатель без учётной записи
    employer.goto(hr_link if hr_link.startswith("http") else base_url + hr_link)
    assert f"Кандидаты на «{title}»" in employer.locator("h1").inner_text()
    assert employer.get_by_text("Передана работодателю").first.is_visible()

    page.goto(base_url + "/my")
    assert page.get_by_text("Передана работодателю").first.is_visible()
    student.close()
    staff.close()


def test_anonymous_cannot_open_methodist_queue(browser, base_url):
    page = browser.new_context().new_page()
    page.goto(base_url + "/methodist")
    assert "/login" in page.url
