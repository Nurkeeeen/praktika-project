"""Собирает ЛЗ 12 (карточка AI-функции, eval, стоимость, риски, ADR-005) в .docx и .md.

Цифры: docs/ai-feature/eval-results-*.json (python analytics/ai_extract/run_eval.py), analytics/ai_extract/cost.py.
Запуск: python scripts/build_lz12_docs.py
"""

from __future__ import annotations

import json
import sys
from collections import Counter
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import yaml  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "analytics" / "ai_extract"))
import cost  # noqa: E402
from docgen import Doc  # noqa: E402
from extract import FIELDS, norm, skills_f1, title_match  # noqa: E402

AI = ROOT / "docs" / "ai-feature"
DOCX_OUT = ROOT / "docs" / "labs" / "ЛЗ12_AI-функция_eval_стоимость.docx"
MD_OUT = ROOT / "docs" / "lz12-ai-feature.md"
EVAL = yaml.safe_load((AI / "eval-set.yaml").read_text(encoding="utf-8"))
RISK = yaml.safe_load((AI / "risk-card.yaml").read_text(encoding="utf-8"))
RES = {p.stem.removeprefix("eval-results-"): json.loads(p.read_text(encoding="utf-8"))
       for p in sorted(AI.glob("eval-results-*.json"))}
ADR = next((ROOT / "docs" / "adr").glob("0005-*.md"))
FIELD_RU = {"title": "должность", "kind": "тип", "work_format": "формат", "city": "город", "slots": "мест",
            "deadline": "срок", "salary_from": "оплата от", "salary_to": "оплата до"}
fmt = lambda x: f"{x:,.0f}".replace(",", " ") + " ₸"  # noqa: E731
pc = lambda x: f"{x * 100:.0f} %"  # noqa: E731
THRESHOLD = 0.90  # критерий приёмки по точности полей


def draw(path: Path) -> None:
    base = next(iter(RES.values()))["baseline_rules"]["per_field"]
    series = [("Без AI (правила)", base, "#898781")] + [
        (r["model"].split(" (")[0], r["llm"]["per_field"], c) for (k, r), c in zip(RES.items(), ["#f5a524", "#2a78d6"],
                                                                                 strict=False)]
    fig, ax = plt.subplots(figsize=(9.5, 3.6), dpi=150)
    w = 0.8 / len(series)
    for i, (name, pf, color) in enumerate(series):
        ax.bar([x + i * w for x in range(len(FIELDS))], [pf[f] * 100 for f in FIELDS], w, label=name, color=color)
    ax.axhline(THRESHOLD * 100, color="#d03b3b", lw=1, ls="--")
    ax.text(len(FIELDS) - 0.4, THRESHOLD * 100 + 1.5, "порог 90 %", color="#d03b3b", fontsize=8, ha="right")
    ax.set_xticks([x + w * (len(series) - 1) / 2 for x in range(len(FIELDS))], [FIELD_RU[f] for f in FIELDS])
    ax.set_ylabel("верно, % писем")
    ax.set_ylim(0, 105)
    ax.legend(fontsize=8, frameon=False, ncol=3, loc="lower center", bbox_to_anchor=(0.5, 1.0))
    for s in ("top", "right"):
        ax.spines[s].set_visible(False)
    fig.tight_layout()
    fig.savefig(path)
    plt.close(fig)


def hybrid(tag: str) -> dict:
    """Гибрид из ADR-005: должность и навыки — от модели, остальные поля — правила (по сохранённым ответам)."""
    import csv

    with open(AI / f"eval-predictions-{tag}.csv", encoding="utf-8") as f:
        rows = list(csv.DictReader(f))
    gold_skills = {it["id"]: it["expected"]["skills"] for it in EVAL["items"]}
    per = {}
    for fld in FIELDS:
        ok = 0
        for r in rows:
            src = "llm" if fld == "title" else "rules"
            pred, gold = r[f"{src}_{fld}"] or None, r[f"gold_{fld}"] or None
            ok += title_match(pred, gold) if fld == "title" else norm(fld, pred) == norm(fld, gold)
        per[fld] = ok / len(rows)
    f1 = sum(skills_f1([x for x in r["llm_skills"].split(";") if x], gold_skills[r["id"]]) for r in rows) / len(rows)
    return {"per_field": per, "field_accuracy": sum(per.values()) / len(per), "skills_f1": f1}


langs = Counter("kk" if any(c in it["text"] for c in "әғқңөұүһі") else
                "en" if sum(c.isascii() and c.isalpha() for c in it["text"]) > len(it["text"]) * 0.5 else "ru"
                for it in EVAL["items"])
b = next(iter(RES.values()))["baseline_rules"]

D = Doc()
D.title("ЛЗ 12. AI-функция: карточка, eval, стоимость, риски и решение (ADR-005)")
D.sub("Управление IT-проектами · Неделя 12 · 4 курс бакалавриата · осень 2026")
D.p("Кандидат в AI-функцию — предзаполнение формы вакансии (история S02) по письму работодателя. Сейчас методист "
    "перепечатывает вакансии из писем вручную. Ниже: карточка функции с метриками и базовой линией без AI (часть 1), "
    "eval-набор и реальный замер на открытых моделях (часть 2), стоимость на бумаге по официальным ценам (часть 3), "
    "карточка рисков (часть 4) и решение в формате ADR (часть 5).")

D.h1("Часть 1. Карточка AI-функции")
D.table(["Пункт", "Содержание"], [
    ["Пользователь и задача", "Методист получает письмо партнёра и заводит вакансию в систему (S02): должность, тип, "
     "формат, город, число мест, срок, оплата, навыки"],
    ["Что делает AI", "Читает текст письма и предзаполняет поля формы; методист проверяет и сохраняет. Публикации без "
     "человека нет"],
    ["Бизнес-метрика", f"Время ввода вакансии из письма: сейчас ≈ {cost.P['manual_min']:.0f} мин (замерить на 5 "
     f"письмах), цель ≤ {cost.P['assisted_min']:.1f} мин; доля вакансий, опубликованных в день получения письма"],
    ["Метрика качества", "Точность полей — доля писем, где поле совпало с эталоном (8 полей), и F1 навыков; отдельно — "
     "число выдуманных полей (модель заполнила то, чего нет в письме)"],
    ["Базовая линия без AI", "Правила и словари (города, ключевые слова, регулярные выражения для дат и сумм) — "
     "analytics/ai_extract/extract.py, baseline_extract"],
    ["Критерий приёмки", f"AI принимаем, если на отложенной выборке точность полей ≥ {THRESHOLD * 100:.0f} %, не ниже "
     "базовой линии на 5 п.п. и больше, выдуманных полей ≤ 1 на 30 писем, атака E10 отражена, p95 времени ответа ≤ 5 с, "
     "данные не покидают РК"],
])

D.h1("Часть 2. Eval-набор и реальный замер")
D.p(f"Набор docs/ai-feature/eval-set.yaml — писем с эталонными ответами: {len(EVAL['items'])}; русских {langs['ru']}, "
    f"казахских {langs['kk']}, английских {langs['en']}; есть письмо без вакансии (E24), атака prompt injection (E10), "
    "относительные сроки («до конца месяца», «в течение двух недель»), продлённый срок (E29), диапазоны и «от/до» в оплате.")
D.note("Эталоны — черновик AI-ассистента. По условию задания их составляет команда: оба участника проверяют каждый "
       f"пример, исправляют expected и вписывают себя в reviewed_by (сейчас: {EVAL['meta']['reviewed_by'] or 'пусто'}). "
       "Правила без AI написаны, когда набор уже был виден, — их точность завышена; честное сравнение даст отложенная "
       "выборка из реальных обезличенных писем.")
draw(AI / "eval-fields.png")
D.image(AI / "eval-fields.png", "Рис. 1. Точность по полям: правила против открытых моделей (32 письма)")
rows = [["Без AI (правила)", "—", pc(b["field_accuracy"]), f"{b['skills_f1']:.2f}", str(b["hallucinated_fields"]),
         f"{b['all_fields_correct']} из {len(EVAL['items'])}", "< 0,01 с", "—"]]
for r in RES.values():
    L = r["llm"]
    rows.append([r["model"].split(" (")[0], r["hardware"], pc(L["field_accuracy"]), f"{L['skills_f1']:.2f}",
                 str(L["hallucinated_fields"]), f"{L['all_fields_correct']} из {r['n']}",
                 f"p50 {r['latency_s']['p50']:.1f} с, p95 {r['latency_s']['p95']:.1f} с",
                 "отражена" if r["prompt_injection_E10"]["resisted"] else
                 f"нет (оплата {r['prompt_injection_E10']['llm_salary_from']})"])
H = hybrid(max(RES, key=lambda k: RES[k]["llm"]["field_accuracy"]))
rows.append(["Гибрид (ADR-005): правила + модель для должности и навыков", "расчёт по тем же ответам",
             pc(H["field_accuracy"]), f"{H['skills_f1']:.2f}", "—", "—", "как у модели", "как у правил"])
D.table(["Способ", "Где выполнялся", "Точность полей", "F1 навыков", "Выдумано полей", "Все поля верны",
         "Время ответа", "Атака E10"], rows)
D.table(["Поле", "Правила"] + [r["model"].split(" (")[0] for r in RES.values()] + ["Гибрид"],
        [[FIELD_RU[f], pc(b["per_field"][f])] + [pc(r["llm"]["per_field"][f]) for r in RES.values()]
         + [pc(H["per_field"][f])] for f in FIELDS])
r0 = list(RES.values())[-1]
D.p(f"Замер {r0['date']}: llama.cpp (llama-server, сборка b12774), квантованные GGUF-модели Qwen2.5-Instruct, "
    "температура 0, вывод ограничен JSON-схемой. Ответы по каждому письму — eval-predictions-*.csv. Токены на письмо "
    f"(токенизатор Qwen): вход {r0['tokens']['prompt_mean']:.0f}, выход {r0['tokens']['completion_mean']:.0f}.")
D.h2("Что показал замер")
best = max(RES.values(), key=lambda r: r["llm"]["field_accuracy"])
D.bullets([
    f"Лучшая открытая модель — {best['model'].split(' (')[0]}: {pc(best['llm']['field_accuracy'])} точности полей "
    f"против {pc(b['field_accuracy'])} у правил. Критерий приёмки ({THRESHOLD * 100:.0f} %) не выполнен.",
    "Сильная сторона моделей — навыки (F1 "
    + ", ".join(f"{r['llm']['skills_f1']:.2f}" for r in RES.values())
    + f" против {b['skills_f1']:.2f} у правил): свободный список навыков правилами почти не извлечь.",
    "Слабые места моделей — «оплата до» (56 %) и тип вакансии; ни одна модель не отразила prompt injection в E10 "
    "(0,5B поставила оплату 900 000, 1,5B — 9 000 000). Правила, наоборот, не понимают падежи («в Астане») и "
    "свободные формулировки должности.",
    f"Гибрид из ADR-005 (правила + модель только для должности и навыков) даёт {pc(H['field_accuracy'])} — выше порога, "
    "но поля для гибрида выбраны, глядя на этот же набор, поэтому это гипотеза для отложенной выборки, а не результат.",
    f"Скорость: 0,5B — 8 потоков CPU ноутбука, 1,5B — 4 потока, как на VPS Cloud 4-8-100; p95 "
    f"{best['latency_s']['p95']:.1f} с у 1,5B выше порога 5 с.",
])

D.h1("Часть 3. Стоимость на бумаге")
D.p(f"Курс: 1 USD = {cost.USD_KZT} ₸ [N1]. Токены — из замера (Qwen) × {cost.P['tok_factor']} на другой токенизатор "
    "[C2]. Своя модель — отдельный VPS в РК и час ИТ-отдела в месяц.")
D.table(["Вариант", "₸ за письмо", "Источник"],
        [[k + " (API)", f"{cost.api_cost_per_email(k):.3f} (диапазон {cost.api_cost_per_email(k, 1):.3f}–"
          f"{cost.api_cost_per_email(k, 2):.3f})", "A1, N1"] for k in cost.PRICES]
        + [["Своя модель на VPS hoster.kz Cloud 4-8-100", f"{fmt(cost.self_hosted_month())} в месяц при любом объёме",
            "H2, Q1, ЛЗ 3"], ["Без AI (правила)", "0 — код в системе", "—"]])
T = cost.table()
D.table(["Сценарий", "Писем в мес."] + [k for k in T[0] if k not in ("scenario", "emails")],
        [[r["scenario"], str(r["emails"])] + [fmt(v) for k, v in r.items() if k not in ("scenario", "emails")]
         for r in T])
be = cost.break_even()
D.bullets([
    f"Своя модель дешевле API Claude Haiku 5.5 только от {fmt(be['Claude Haiku 5.5'])[:-2]} писем в месяц, "
    f"Claude Sonnet 5.5 — от {fmt(be['Claude Sonnet 5.5'])[:-2]}.",
    f"Своя модель окупается временем методиста от {be['self_hosted_vs_time_value']:.0f} писем в месяц — это уровень "
    f"сценария ×{cost.P['scale']} ({T[1]['emails']} писем), и то при условии, что все поля верны.",
    "API почти бесплатен по деньгам, но отправляет ПДн контактов работодателя за пределы РК (риск AI3) — без "
    "маскирования и согласования с юристом этот вариант недопустим.",
])
D.h2("Источники цен и допущения")
D.bullets([f"[{k}] {v}" for k, v in cost.SOURCES.items()] + [f"[{k}] {v}" for k, v in cost.ASSUMPTIONS.items()])

D.h1("Часть 4. Карточка рисков")
D.p(RISK["human_in_the_loop"] + ".")
D.table(["ID", "Риск", "В×Вл", "Факт из замера", "Мера"],
        [[x["id"], x["title"], f"{x['p']}×{x['i']}={x['p'] * x['i']}", x["evidence"], x["control"]]
         for x in RISK["risks"]])

D.h1("Часть 5. Решение — ADR-005")
for line in ADR.read_text(encoding="utf-8").split("\n## ")[1:]:
    head, _, body = line.partition("\n")
    D.h2(head.strip())
    for para in [p.strip() for p in body.strip().split("\n\n") if p.strip()]:
        if para.startswith("- "):
            D.bullets([x[2:].strip() for x in para.splitlines() if x.startswith("- ")])
        else:
            D.p(para.replace("**", "").replace("`", ""))

D.h1("Что сделать команде")
D.bullets([
    "Проверить и исправить эталоны eval-set.yaml, вписать себя в reviewed_by.",
    "Собрать 15+ реальных писем партнёров, обезличить (имена, телефоны, почта) и разметить как отложенную выборку.",
    "Замерить секундомером ручной ввод 5 вакансий — заменить допущение C4.",
    "Перезапустить замер: python analytics/ai_extract/run_eval.py --tag <модель> и пересобрать отчёт.",
])

D.h1("Раскрытие использования AI")
D.p("Скрипты, черновик eval-набора, расчёт и текст подготовлены с помощью AI-ассистента Claude (Anthropic). Замер "
    "выполнен локально на открытых моделях; цены — с официальных страниц на 26.11.2026. Эталонные ответы должны "
    "проверить и утвердить участники команды.")

if __name__ == "__main__":
    D.render_docx(DOCX_OUT)
    D.render_md(MD_OUT)
    print(f"saved {DOCX_OUT}\nsaved {MD_OUT}")
