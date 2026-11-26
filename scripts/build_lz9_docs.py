"""Собирает ЛЗ 9 (процесс, WIP, DoR/DoD, два спринта, метрики потока) в .docx и .md.

Метрики — только из выгрузки трекера: python scripts/flow_metrics.py (docs/flow/flow-*.json).
Запуск: python scripts/build_lz9_docs.py
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from docgen import Doc  # noqa: E402

F = ROOT / "docs" / "flow"
DOCX_OUT = ROOT / "docs" / "labs" / "ЛЗ9_Процесс_спринты_метрики_потока.docx"
MD_OUT = ROOT / "docs" / "lz9-flow.md"
WF = yaml.safe_load((F / "workflow.yaml").read_text(encoding="utf-8"))
SPR = yaml.safe_load((F / "sprints.yaml").read_text(encoding="utf-8"))["sprints"]
BASE = json.loads((F / "flow-baseline.json").read_text(encoding="utf-8"))
SNAP = json.loads((F / "flow-snapshot.json").read_text(encoding="utf-8"))
OWNER = {"PM": "Бекмағанбет Әлібек", "BA": "Зият Нұркен"}
NAMES = {c["id"]: c["name"] for c in WF["columns"]}


def dmy(iso: str) -> str:
    return ".".join(reversed(iso.split("-")))


D = Doc()
D.title("ЛЗ 9. Процесс, два спринта и метрики потока проекта «Практика»")
D.sub("Управление IT-проектами · Неделя 9 · 4 курс бакалавриата · осень 2026")
D.p("Артефакты ЗС 9: рабочий процесс с колонками, WIP-лимитами, политиками, DoR и DoD (часть 1), исходные метрики "
    "потока, выгруженные из трекера (часть 2), план двух спринтов (часть 3), шаблоны обзора и ретро с одним "
    "измеримым действием (часть 4). Инструмент — GitHub Issues: колонка = метка status:*, «Готово» = задача закрыта.")

D.h1("Часть 1. Рабочий процесс")
D.p(WF["cadence"] + ".")
D.table(["Колонка", "Метка в трекере", "WIP-лимит", "Политика"],
        [[c["name"], c["label"] or "—", str(c["wip"]) if c["wip"] else "—", c["policy"]] for c in WF["columns"]])
D.h2("Общие правила")
D.bullets(WF["policies"])
D.h2("Definition of Ready — задача готова к работе, когда")
D.bullets(WF["dor"])
D.h2("Definition of Done — задача готова, когда")
D.bullets(WF["dod"])
D.p("Почему WIP = 2 на «В работе» и «Ревью»: в команде два человека, каждый ведёт одну задачу. Ревью ограничено, "
    "чтобы PR не копились: именно долгоживущий PR #28 дал «Low» по DORA в ЛЗ 10.")

D.h1("Часть 2. Исходные метрики потока — выгрузка из трекера")
D.p(f"Источник: GitHub Issues репозитория {SNAP['repo']}, выгрузка {SNAP['fetched_at'][:10]} "
    f"(docs/flow/flow-snapshot.json, скрипт scripts/flow_metrics.py): {BASE['items']} рабочих задач без эпиков и PR, "
    f"{len(SNAP['events'])} событий. Числа ниже не вводились вручную — тест сверяет их с пересчётом по выгрузке.")
D.image(F / "cfd-baseline.png", "Рис. 1. Накопительная диаграмма потока (CFD) с момента создания бэклога")
ct = BASE["cycle_time_days"]
D.table(["Метрика", "Как считаем", "Значение"], [
    ["Throughput", "Закрытых задач в неделю", f"{BASE['throughput_avg']:.1f} (всего закрыто {BASE['done']})"],
    ["Время цикла, среднее", "«В работе» → «Готово», дни", "нет данных" if ct["mean"] is None else f"{ct['mean']:.1f}"],
    ["Время цикла, 85-й перцентиль", "85 % задач укладываются в", "нет данных" if ct["p85"] is None else f"{ct['p85']:.1f}"],
    ["WIP сейчас", "Задач по колонкам", ", ".join(f"{NAMES[k]}: {v}" for k, v in BASE["wip_now"].items())],
    ["Среднее время в колонке", "Дни", ", ".join(f"{NAMES[k]}: {v}" for k, v in BASE["avg_days_in_column"].items())],
    ["Узкое место", "Колонка, где задачи стоят дольше всего", NAMES[BASE["bottleneck"]]],
    ["Событий смены статуса", "Метки status:* за всё время", str(BASE["status_events"])],
])
D.h2("Что показывают данные")
D.p(f"CFD — одна плоская полоса: {BASE['items']} задач с {dmy(BASE['period']['from'])} стоят в «Бэклоге», throughput "
    f"равен 0, событий смены статуса — {BASE['status_events']}. При этом код для большинства историй MVP уже написан "
    "(система работает, 70+ тестов), но лежит в ветках, которые не слиты в main. Значит, узкое место не в разработке, а "
    "в двух местах: (1) трекер не обновляется — работа невидима, поэтому время цикла посчитать нельзя; (2) нет шага "
    "«Ревью → Готово»: PR не сливаются (тот же вывод даёт DORA в ЛЗ 10). Поэтому цель первого спринта — не новые "
    "функции, а довести сделанное до «Готово» по DoD и начать двигать метки в момент перехода.")

D.h1("Часть 3. План двух спринтов")
for s in SPR:
    D.h2(f"Спринт {s['id']}: {dmy(s['dates']['start'])} — {dmy(s['dates']['end'])}")
    D.p(f"Цель: {s['goal']}. Проверка цели: {s['goal_check']}. Ёмкость ≈ {s['capacity_h']} фокус-часа "
        f"(capacity ЛЗ 5), план — {sum(i['sp'] for i in s['items'])} SP.")
    D.table(["Задача", "Issue", "SP", "Ответственный"],
            [[i["title"], f"#{i['issue']}" if i["issue"] else "создать", str(i["sp"]), OWNER[i["owner"]]]
             for i in s["items"]])
D.p("Задачи «проверка DoD» — истории, код которых уже есть: в спринте проверяем критерии приёмки автотестами, "
    "показываем PO и закрываем Issue только после слияния в main.")

D.h1("Часть 4. Обзор, ретро и метрики спринта")
D.p("Заполняет команда в последний день спринта. Ассистент не заполняет обзор и ретро: это решения и наблюдения "
    "команды; метрики — только из выгрузки.")
D.numbered([
    "Выгрузить метрики спринта: python scripts/flow_metrics.py --name sprint1 --from 2026-11-27 --to 2026-12-03 — "
    "получится docs/flow/flow-sprint1.json и cfd-sprint1.png (throughput, среднее и p85 времени цикла, CFD, узкое место).",
    "Обзор: показать PO (методисту) закрытые истории; записать в sprints.yaml поле review: date, done, not_done, "
    "goal_met, feedback.",
    "Ретро (формат «что помогло / что мешало»): записать went_well и to_improve, затем выбрать РОВНО ОДНО действие "
    "с метрикой: что делаем, какая метрика, исходное значение из выгрузки, цель, владелец, срок. Тест не даст сохранить "
    "список действий вместо одного.",
    "Собрать отчёт заново: python scripts/build_lz9_docs.py — результаты спринтов попадут в документ автоматически.",
])
D.table(["Поле действия ретро", "Пример формата (не результат)"], [
    ["what", "Ревью PR — в течение 1 рабочего дня, напоминание на синхронизации"],
    ["metric", "Среднее время в колонке «Ревью и проверка», дни (из flow-sprint1.json)"],
    ["baseline / target", "значение спринта 1 → цель на спринт 2"],
    ["owner / due", "участник команды / дата конца спринта 2"],
])
for s in SPR:
    if s["review"] or s["retro"]:
        D.h2(f"Итоги спринта {s['id']}")
        if s["review"]:
            D.p(f"Обзор {s['review'].get('date', '')}: цель {'достигнута' if s['review'].get('goal_met') else 'не достигнута'}. "
                f"{s['review'].get('feedback', '')}")
        if s["retro"]:
            a = s["retro"]["action"]
            D.p(f"Действие ретро: {a['what']} — метрика «{a['metric']}», {a.get('baseline', '?')} → {a['target']}, "
                f"{a['owner']}, до {a['due']}.")
        if s["metrics"]:
            m = json.loads((ROOT / s["metrics"]).read_text(encoding="utf-8"))
            D.p(f"Метрики (выгрузка): закрыто {m['done']}, throughput {m['throughput_avg']:.1f}/нед, время цикла "
                f"среднее {m['cycle_time_days']['mean']}, p85 {m['cycle_time_days']['p85']}, узкое место — "
                f"{NAMES[m['bottleneck']]}.")

D.h1("Что сделать команде")
D.bullets([
    "Создать метки status:* в репозитории (scripts/create_issues.py создаёт их) или доску Projects с теми же колонками.",
    "С 27.11 двигать задачи сменой метки в момент перехода: gh issue edit 11 --add-label status:in-progress.",
    "Провести два спринта, обзор и ретро; после каждого — выгрузка метрик и заполнение sprints.yaml.",
])

D.h1("Раскрытие использования AI")
D.p("Процесс, скрипт метрик и план спринтов подготовлены с помощью AI-ассистента Claude (Anthropic). Исходные "
    "метрики выгружены из GitHub API. Результаты спринтов, обзор и ретро ассистент не заполнял — их вносит команда.")

if __name__ == "__main__":
    D.render_docx(DOCX_OUT)
    D.render_md(MD_OUT)
    print(f"saved {DOCX_OUT}\nsaved {MD_OUT}")
