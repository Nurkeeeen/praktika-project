"""Собирает ЛЗ 10 (CI/CD, правила ветки, DORA, план релиза и откат) в .docx и .md.

Метрики DORA — docs/delivery/dora.json (python scripts/dora.py — реальные данные GitHub API).
Запуск: python scripts/build_lz10_docs.py
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import dora  # noqa: E402
from docgen import Doc  # noqa: E402

DEL = ROOT / "docs" / "delivery"
DOCX_OUT = ROOT / "docs" / "labs" / "ЛЗ10_CI_CD_DORA_релиз.docx"
MD_OUT = ROOT / "docs" / "lz10-delivery.md"
snap = json.loads((DEL / "github-snapshot.json").read_text(encoding="utf-8"))
M = dora.compute(snap)
dora.draw(M, DEL / "dora.png")
audit = json.loads((DEL / "pip-audit.json").read_text(encoding="utf-8"))
ci = yaml.safe_load((ROOT / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8"))
L = M["levels"]


def md_table(path: Path, header: str) -> list[list[str]]:
    """Достаёт таблицу Markdown из раздела файла (чтобы отчёт и документ не расходились)."""
    text = path.read_text(encoding="utf-8").split(header, 1)[1]
    rows = []
    for line in text.splitlines()[1:]:
        if line.startswith("|"):
            cells = [c.strip().replace("`", "") for c in line.strip().strip("|").split("|")]
            if not set(cells[0]) <= set("-"):
                rows.append(cells)
        elif rows:
            break
    return rows[1:]


def checklist(path: Path, section: str) -> list[str]:
    text = re.split(r"\n(?:## |\*\*)", path.read_text(encoding="utf-8").split(section, 1)[1], maxsplit=1)[0]
    return [re.sub(r"^- \[ \] ", "", s).replace("`", "") for s in text.splitlines() if s.startswith("- [ ]")]


D = Doc()
D.title("ЛЗ 10. CI/CD, правила ветки, DORA и план релиза проекта «Практика»")
D.sub("Управление IT-проектами · Неделя 10 · 4 курс бакалавриата · осень 2026")
D.p("Артефакты ЗС 10: конвейер GitHub Actions (часть 1), правила ветки main и ревью (часть 2), дашборд DORA по "
    "реальным данным GitHub API (часть 3), оценка уровня и два улучшения (часть 4), план релиза, чек-лист и откат "
    "(часть 5).")

D.h1("Часть 1. Конвейер GitHub Actions")
jobs = ci["jobs"]
descr = {"lint": "Ruff: стиль и типовые ошибки Python", "test": "pytest: API, веб, права ролей, НФТ, модели лабораторных; "
         "отчёт JUnit — артефакт test-report", "audit": "Фиксация версий (pip freeze → requirements.lock) и проверка по "
         "базе OSV через pip-audit; находка любой уязвимости роняет проверку",
         "build": "Архив релиза praktika-<версия>-<sha>.zip + SHA256SUMS + MANIFEST.json; публикуется как артефакт "
         "на 90 дней"}
D.table(["Этап", "Что делает", "Зависит от"],
        [[k, descr[k], ", ".join(v.get("needs", [])) or "—"] for k, v in jobs.items()]
        + [["gitleaks (Security scan)", "Секреты во всей истории git, релиз проверяется по SHA-256", "—"],
           ["trivy (Security scan)", "Уязвимости, секреты, ошибки конфигурации; HIGH/CRITICAL роняют проверку", "—"],
           ["pages", "Сборка и публикация сайта-портфолио после слияния в main — автоматическое развёртывание", "—"],
           ["DORA-метрики", "Раз в неделю пересчитывает дашборд по API GitHub (часть 3)", "—"]])
D.p("Запуск: на каждый PR и push в main, на теги v* (релиз) и вручную. Параллельные запуски одной ветки отменяются "
    "(concurrency), права токена — только чтение. Сборка выполняется, только если lint, тесты и аудит прошли.")
D.h2("Проверка уязвимостей — закрыта проблема I6 из ЛЗ 7")
D.p(f"В ЛЗ 7 Trivy не нашёл файлов зависимостей с версиями: в requirements.txt указаны только нижние границы (≥). Теперь "
    f"этап audit сначала фиксирует реально установленные версии, затем сверяет их с базой OSV. Локальный прогон "
    f"26.11.2026: проверено {len(audit['dependencies'])} пакетов, уязвимостей — "
    f"{sum(bool(d.get('vulns')) for d in audit['dependencies'])} (docs/delivery/pip-audit.json). В ЛЗ 7 Pillow 12.1.1 "
    "давала 36 уязвимостей — после обновления до 12.3.0 их нет.")

D.h1("Часть 2. Правила ветки main и ревью")
D.table(["Правило", "Значение", "Зачем"], md_table(DEL / "branch-protection.md", "## Правила"))
D.p("Включает владелец репозитория: scripts/apply_branch_protection.sh (GitHub CLI) или Settings → Branches. До "
    "включения второй участник должен быть добавлен в Collaborators, иначе одобрять PR будет некому. Порядок ревью — "
    "docs/delivery/branch-protection.md, ревьюер назначается по .github/CODEOWNERS.")

D.h1("Часть 3. Дашборд DORA")
D.p(f"Данные: REST API GitHub, репозиторий {snap['repo']}, снимок {snap['fetched_at'][:10]} — {len(snap['pulls'])} PR, "
    f"{len(snap['runs'])} запусков Actions (docs/delivery/github-snapshot.json). Пересчёт: python scripts/dora.py; в "
    "репозитории то же делает workflow «DORA-метрики» каждый понедельник.")
D.image(DEL / "dora.png", "Рис. 1. Коммиты в main и запуски GitHub Actions")
D.table(["Метрика", "Как считаем", "Значение", "Уровень DORA"], [
    ["Частота развёртываний", "Коммиты main, на которых все проверки зелёные и опубликован сайт",
     f"{M['deployments']} за {M['period']['weeks']} нед.", L["deploy_per_week"]],
    ["Время внесения изменений", "Первый коммит PR → слияние в main (медиана)", dora.hours(M["lead_time_h"]) +
     f" (PR #{', #'.join(str(x['pr']) for x in M['lead_times'])})", L["lead_time_h"]],
    ["То же с учётом открытых PR", "Открытый PR «стареет» до даты снимка", dora.hours(M["lead_time_with_open_h"]),
     L["lead_time_with_open_h"]],
    ["Доля неудачных изменений", "Коммиты main, где упал хотя бы один workflow", f"{M['failed_changes']} из "
     f"{M['changes_main']}", L["cfr"]],
    ["Время восстановления", "Падение на main → следующий зелёный коммит main", dora.hours(M["mttr_h"]),
     L["mttr_h"]],
])
D.p("Пороги уровней — из отчёта DORA State of DevOps: развёртывания (Elite — по требованию, High — от раза в неделю, "
    "Medium — от раза в месяц), время изменений (меньше суток / недели / месяца), доля неудачных (≤ 5 / 10 / 15 %), "
    "восстановление (меньше часа / суток / недели).")

D.h1("Часть 4. Текущий уровень и два улучшения")
op = M["open_prs"][0] if M["open_prs"] else None
D.p("Уровень команды — Low. Хорошие значения времени изменений и доли неудачных изменений — следствие малой выборки: "
    f"в main слит один PR, на main всего {M['changes_main']} коммита. "
    + (f"Главная проблема видна по открытому PR #{op['pr']}: он висит {op['age_days']} дней, в нём работа недель 5–7, "
       "а следующие ветки (веб-интерфейс, ЛЗ 8–12) копятся поверх него. Поэтому workflow сайта ни разу не запускался "
       "на main — он есть только в этой ветке, и развёртываний 0." if op else ""))
D.table(["Улучшение", "Что делаем", "Метрика и цель", "Срок, владелец"], [
    ["1. Маленькие PR и слияние за 1–2 дня", "Слить PR #28 и следующие ветки по очереди; дальше одна история — одна "
     "ветка; ревьюер отвечает за 1 рабочий день; PR старше 3 дней — пункт синхронизации",
     "Время изменений с учётом открытых PR: 31 дн. → ≤ 7 дней (High) к 18.12.2026", "Зият Нұркен, с 27.11.2026"],
    ["2. Автоматическое развёртывание после слияния", "Включить Pages (Settings → Pages → GitHub Actions); после "
     "появления стенда (D1) добавить в CI шаг выкладки артефакта на стенд по SSH с дымовым тестом /health",
     "Частота развёртываний: 0 → ≥ 1 в неделю (High) с 01.12.2026", "Бекмағанбет Әлібек, 01.12.2026; стенд — "
     "после D1"],
])
D.p("Проверим через 3 недели тем же скриптом: если время изменений не станет меньше 7 дней — разбираем на ретро "
    "ЗС 9, что мешает сливать (обычно — нет ревьюера или PR слишком большой).")

D.h1("Часть 5. План релиза, чек-лист и откат")
D.table(["Версия", "Что входит", "Куда", "Дата", "Веха"], md_table(DEL / "release-plan.md", "## Релизы"))
rp = DEL / "release-plan.md"
D.h2("Чек-лист: за 2 рабочих дня")
D.bullets(checklist(rp, "**За 2 рабочих дня**"))
D.h2("Чек-лист: в день релиза")
D.bullets(checklist(rp, "**В день релиза**"))
D.h2("Чек-лист: после релиза")
D.bullets(checklist(rp, "**После релиза**"))
D.h2("Откат — не дольше 15 минут")
D.bullets([
    "Когда: дымовой тест не прошёл; 5xx больше 1 % за 15 минут или p95 больше 2 с; студент не может подать заявку "
    "или методист — обработать.",
    "Кто решает: дежурный — Зият Нұркен, при недоступности — Бекмағанбет Әлібек.",
    "Как: переключить ссылку /opt/praktika/current на предыдущий релиз и перезапустить сервис; если менялась схема БД — "
    "вернуть копию, снятую в день релиза; дымовой тест; git revert в main через PR; postmortem за 3 рабочих дня.",
    "Храним последние 3 релиза и копии БД за 30 дней (NFR-04).",
])

D.h1("Что сделать команде")
D.bullets([
    "Слить PR #28 и следующие ветки (улучшение 1) — после этого Pages впервые развернёт сайт.",
    "Включить защиту ветки скриптом или вручную и добавить второго участника в Collaborators.",
    "Через 3 недели пересчитать DORA (Actions → DORA-метрики → Run workflow) и сравнить с этим отчётом.",
])

D.h1("Раскрытие использования AI")
D.p("Конвейер, скрипты и текст подготовлены с помощью AI-ассистента Claude (Anthropic). Метрики DORA посчитаны "
    "скриптом по реальным данным GitHub API, аудит зависимостей — реальный прогон pip-audit. Команда проверила "
    "определения метрик и отвечает за содержание.")

if __name__ == "__main__":
    D.render_docx(DOCX_OUT)
    D.render_md(MD_OUT)
    print(f"saved {DOCX_OUT}\nsaved {MD_OUT}")
