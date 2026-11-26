"""Собирает ЛЗ 11 (стратегия тестирования, нагрузочный тест, UAT, postmortem, runbook) в .docx и .md
и пустой протокол UAT для другой команды.

Цифры: docs/quality/load/summary.json (python scripts/run_load_test.py), docs/quality/bruno-report.json.
Запуск: python scripts/build_lz11_docs.py
"""

from __future__ import annotations

import csv
import json
import re
import sys
from pathlib import Path

import docx
import yaml
from docx.enum.section import WD_ORIENT
from docx.shared import Cm, Pt

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from docgen import Doc  # noqa: E402

Q = ROOT / "docs" / "quality"
DOCX_OUT = ROOT / "docs" / "labs" / "ЛЗ11_Качество_UAT_postmortem.docx"
MD_OUT = ROOT / "docs" / "lz11-quality.md"
PROTOCOL = Q / "UAT-протокол.docx"
UAT = yaml.safe_load((Q / "uat.yaml").read_text(encoding="utf-8"))
LOAD = json.loads((Q / "load" / "summary.json").read_text(encoding="utf-8"))
BRUNO = json.loads((Q / "bruno-report.json").read_text(encoding="utf-8"))[0]["summary"]
PM = yaml.safe_load((Q / "postmortem-actions.yaml").read_text(encoding="utf-8"))
OWNER = {"PM": "Бекмағанбет Әлібек", "BA": "Зият Нұркен"}


def before_load() -> dict:
    with open(Q / "load" / "before_nfr01_stats.csv", encoding="utf-8") as f:
        agg = next(r for r in csv.DictReader(f) if r["Name"] == "Aggregated")
    return {"requests": int(agg["Request Count"]), "failures": int(agg["Failure Count"]), "p95_ms": float(agg["95%"])}


def md_section(path: Path, title: str) -> str:
    text = path.read_text(encoding="utf-8")
    return text.split(f"## {title}", 1)[1].split("\n## ", 1)[0].strip()


def md_rows(block: str) -> list[list[str]]:
    rows = [[c.strip().replace("**", "").replace("`", "") for c in line.strip().strip("|").split("|")]
            for line in block.splitlines() if line.startswith("|")]
    return [r for r in rows[2:]]


def count_tests() -> int:
    return sum(len(re.findall(r"^def test_", p.read_text(encoding="utf-8"), re.M))
               for p in (ROOT / "tests").rglob("test_*.py"))


B = before_load()
D = Doc()
D.title("ЛЗ 11. Качество: стратегия тестирования, UAT, postmortem и runbook проекта «Практика»")
D.sub("Управление IT-проектами · Неделя 11 · 4 курс бакалавриата · осень 2026")
D.p("Артефакты ЗС 11: стратегия тестирования с открытыми инструментами и реальными прогонами (часть 1), сценарии и "
    "протокол UAT для другой команды (часть 2), postmortem без поиска виноватых по инциденту, найденному нагрузочным "
    "тестом (часть 3), runbook для ИТ-отдела (часть 4).")

D.h1("Часть 1. Стратегия тестирования")
D.p("Пирамида: больше всего быстрых тестов API и правил, меньше — сквозных в браузере; нагрузка и мониторинг "
    "проверяют НФТ, которые нельзя увидеть функциональными тестами. Всё — открытые инструменты, запускаются локально и в CI.")
D.table(["Уровень", "Инструмент", "Что проверяем", "Когда", "Результат 26.11.2026"], [
    ["Модульные и API", "pytest + TestClient", "Правила статусов, права ролей (NFR-06), импорт/экспорт, модели "
     "лабораторных, регрессия инцидента", "Каждый PR (CI test)", f"{count_tests()} тестов, все зелёные"],
    ["Сквозные (E2E)", "Playwright (Chromium/Edge)", "UAT-01/02/05: студент подаёт заявку с телефона → методист "
     "передаёт → работодатель видит → студент видит статус; аноним не попадает к методисту", "Каждый PR",
     "2 теста, зелёные"],
    ["Контракт API", "Bruno (коллекция api-tests/bruno)", "Коды ответов, 401 без входа, одинаковый ответ для "
     "неизвестной почты, время < 800 мс", "Перед релизом, вручную в Bruno или CLI",
     f"{BRUNO['passedRequests']}/{BRUNO['totalRequests']} запросов, "
     f"{BRUNO['passedAssertions']}/{BRUNO['totalAssertions']} проверок"],
    ["Нагрузка", "Locust (load/locustfile.py)", "NFR-01: 50 одновременных пользователей, p95 ≤ 800 мс, смесь "
     "сценариев SLO", "Перед релизом (действие P2)",
     f"{LOAD['requests']} запросов, ошибок {LOAD['failures']}, p95 {LOAD['p95_ms']:.0f} мс"],
    ["Безопасность", "gitleaks, Trivy, pip-audit", "Секреты, уязвимости, конфигурация (ЛЗ 7, 10)", "Каждый PR",
     "0 находок"],
    ["Мониторинг", "Uptime Kuma в Docker", "Доступность для SLA 99,0 %, время ответа SLO-1", "Постоянно, раз в 60 с",
     "Контейнер запущен, мониторы настраивает владелец"],
    ["Приёмка", "UAT по сценариям, протокол", "Ценность для пользователей: 10 сценариев по историям MVP",
     "Перед M2/M3, проводит другая команда", "Протокол готов, сессия не проведена"],
])
D.h2("Критерии входа и выхода")
D.bullets([
    "Вход в UAT: " + UAT["protocol"]["entry"] + ".",
    "Выход из UAT: " + UAT["protocol"]["exit"] + ".",
    "Серьёзность дефектов: " + UAT["protocol"]["severity"] + ".",
    "Не тестируем в этом релизе: SSO (заменён входом по ссылке, ADR-004), казахский интерфейс (S20, релиз 2), "
    "доступность по WCAG (NFR-13) — Lighthouse в релизе 2.",
])
D.h2("Нагрузочный тест NFR-01: до и после исправления")
D.table(["Прогон", "Запросов", "Ошибок", "p95", "Вывод"], [
    ["1-й, ~16:58", str(B["requests"]), f"{B['failures']} ({B['failures'] / B['requests'] * 100:.2f} %)",
     f"{B['p95_ms']:.0f} мс", "NFR-01 не выполнен: ошибки 500 на входе и в каталоге → инцидент, часть 3"],
    ["2-й, 17:01–17:03", str(LOAD["requests"]), str(LOAD["failures"]), f"{LOAD['p95_ms']:.0f} мс",
     "NFR-01 выполнен с запасом (порог 800 мс)"],
])
D.p(f"Условия: {LOAD['users']} пользователей (40 студентов, 10 гостей), {LOAD['duration_s']} с, {LOAD['environment']}. "
    "Сеть и HTTPS не учитываются — повторим на стенде ИТ-отдела, когда он появится (D1). NFR-02 (объём данных за "
    "3 года) — отдельный прогон на сгенерированной большой базе, запланирован вместе с P2.")

D.h1("Часть 2. Приёмочное тестирование (UAT)")
D.p("Проводит другая команда курса в роли студентов, методиста, куратора и работодателя — так проверка честнее, чем "
    "у авторов. Ниже — сценарии; результаты заполняются в протоколе docs/quality/UAT-протокол.docx на сессии.")
D.table(["ID", "История", "Роль", "Сценарий", "Дано", "Шаги", "Ожидаемый результат"],
        [[s["id"], s["story"], s["role"], s["title"], s["given"], "; ".join(s["steps"]), s["expected"]]
         for s in UAT["scenarios"]])
D.note("Сессия UAT ещё не проведена: результаты, дефекты и подпись появятся только после неё. Заполненный протокол "
       "положить рядом с шаблоном и отметить в чек-листе портфолио.")

D.h1("Часть 3. Postmortem без поиска виноватых")
pm = Q / "postmortem-2026-11-26.md"
D.h2("Что случилось")
D.p(md_section(pm, "Кратко").replace("**", ""))
D.table(["Что", "Значение"], md_rows(md_section(pm, "Влияние")))
D.h2("Хронология")
D.table(["Время", "Событие"], md_rows(md_section(pm, "Хронология (UTC+5)")))
D.h2("Причины — 5 почему")
D.numbered([re.sub(r"^\d+\.\s*", "", s).replace("**", "").replace("`", "") for s in md_section(pm, "Причины (5 почему)").splitlines()
            if re.match(r"^\d+\.", s)])
D.h2("Действия — в бэклоге")
D.table(["ID", "Действие", "Владелец", "Срок", "Готово, когда", "Статус"],
        [[a["id"], a["title"], OWNER[a["owner"]], ".".join(reversed(a["due"].split("-"))), a["done"],
          "сделано" if a["status"] == "done" else "открыто"] for a in PM["actions"]])
D.p("Действия заносятся в GitHub Issues командой python scripts/create_issues.py (метки postmortem, зс-11); "
    "выполненное P1 создаётся и сразу закрывается, чтобы след остался в трекере.")

D.h1("Часть 4. Runbook")
rb = Q / "runbook.md"
D.p("Полный текст — docs/quality/runbook.md (входит в архив релиза). Ключевые разделы:")
D.table(["Симптом", "Вероятная причина", "Что делать"], md_rows(md_section(rb, "5. Типовые инциденты")))
D.table(["Уровень", "Кто", "Когда"], md_rows(md_section(rb, "6. Эскалация")))

D.h1("Что сделать команде")
D.bullets([
    "Провести UAT с другой командой по протоколу, заполнить результаты и подписать.",
    "Uptime Kuma: открыть http://127.0.0.1:3001, создать администратора и мониторы по monitoring/README.md.",
    "Занести действия postmortem в Issues (scripts/create_issues.py) и выполнить P2 до 04.12, P3 до 11.12.",
])

D.h1("Раскрытие использования AI")
D.p("Тесты, скрипты, сценарии UAT, runbook и черновик postmortem подготовлены с помощью AI-ассистента Claude "
    "(Anthropic). Все прогоны реальные: pytest, Playwright, Locust, Bruno CLI, Uptime Kuma в Docker. Дефект найден "
    "нагрузочным тестом и исправлен в коде с регрессионным тестом. Результаты UAT не заполнялись заранее.")


def protocol() -> None:
    d = docx.Document()
    sec = d.sections[0]
    sec.orientation = WD_ORIENT.LANDSCAPE
    sec.page_width, sec.page_height = sec.page_height, sec.page_width
    for side in ("left_margin", "right_margin", "top_margin", "bottom_margin"):
        setattr(sec, side, Cm(1.5))
    st = d.styles["Normal"]
    st.font.name, st.font.size = "Calibri", Pt(10)
    d.add_heading("Протокол приёмочного тестирования (UAT) системы «Практика»", 1)
    P = UAT["protocol"]
    for k, v in [("Команда-разработчик", P["team_under_test"]), ("Команда-тестировщик", "_______________________"),
                 ("Дата и время", "____.____.20___  ____:____ – ____:____"), ("Окружение и версия", P["environment"]
                 + ", версия ________"), ("Критерий входа", P["entry"]), ("Критерий выхода", P["exit"]),
                 ("Серьёзность", P["severity"])]:
        para = d.add_paragraph()
        para.add_run(k + ": ").bold = True
        para.add_run(v)
    t = d.add_table(rows=1, cols=6)
    t.style = "Table Grid"
    for c, h in zip(t.rows[0].cells, ["ID", "Сценарий и ожидаемый результат", "Исполнитель (роль)",
                                       "Пройден / Не пройден", "Дефект и серьёзность", "Комментарий"], strict=True):
        c.text = h
        c.paragraphs[0].runs[0].bold = True
    for s in UAT["scenarios"]:
        row = t.add_row().cells
        row[0].text = s["id"]
        row[1].text = f"{s['title']} ({s['story']}). Ожидается: {s['expected']}"
        row[2].text = s["role"]
    for row in t.rows:
        for c, w in zip(row.cells, [1.6, 10, 3.2, 3, 4.5, 4.4], strict=True):
            c.width = Cm(w)
    d.add_paragraph()
    d.add_paragraph("Итог: ☐ принято   ☐ принято с замечаниями   ☐ не принято")
    d.add_paragraph("Найдено дефектов: блокирующих ___  высоких ___  низких ___")
    d.add_paragraph("Подписи: от команды-тестировщика ______________   от команды-разработчика ______________")
    d.save(PROTOCOL)


if __name__ == "__main__":
    D.render_docx(DOCX_OUT)
    D.render_md(MD_OUT)
    protocol()
    print(f"saved {DOCX_OUT}\nsaved {MD_OUT}\nsaved {PROTOCOL}")
