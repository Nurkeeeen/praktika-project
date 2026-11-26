"""Собирает сайт-портфолио проекта в _site/ (публикуется на GitHub Pages workflow'ом pages.yml).

Источники — те же файлы, что и у лабораторных: отчёты docs/labs/*.docx, финмодель finance/tco_model.py,
бэклог и НФТ docs/requirements/*.yaml, ADR docs/adr/*.md, демо-базы db/seed/*.csv.
Шаблон страницы — site/ (index.html, style.css, app.js, model.js).

Запуск: python scripts/build_site.py  →  открыть _site/index.html или `python -m http.server -d _site`
"""

from __future__ import annotations

import csv
import html
import json
import os
import re
import shutil
import subprocess
import sys
from datetime import date
from pathlib import Path

import docx
import markdown
import yaml
from docx.table import Table
from docx.text.paragraph import Paragraph

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "finance"))
sys.path.insert(0, str(ROOT / "docs" / "planning"))
import planning as pl  # noqa: E402
import tco_model as m  # noqa: E402

SRC, OUT = ROOT / "site", ROOT / "_site"
LABS = [
    ("lz1", 1, "ЛЗ1_Реверс-инжиниринг_рынка_труда.docx"),
    ("lz2", 2, "ЛЗ2_Модель_поставки_и_рабочее_пространство.docx"),
    ("lz3", 3, "ЛЗ3_Бизнес-кейс_устав_финмодель.docx"),
    ("lz4", 4, "ЛЗ4_Требования_story_map_НФТ.docx"),
    ("lz5", 5, "ЛЗ5_WBS_релизы_зависимости.docx"),
    ("lz6", 6, "ЛЗ6_Прогноз_сроков_Монте-Карло.docx"),
    ("lz7", 7, "ЛЗ7_Риски_угрозы_соответствие.docx"),
    ("lz8", 8, "ЛЗ8_SoW_SLA_бюджет.docx"),
    ("lz9", 9, "ЛЗ9_Процесс_спринты_метрики_потока.docx"),
    ("lz10", 10, "ЛЗ10_CI_CD_DORA_релиз.docx"),
    ("lz11", 11, "ЛЗ11_Качество_UAT_postmortem.docx"),
    ("lz12", 12, "ЛЗ12_AI-функция_eval_стоимость.docx"),
]
BLIP = "{http://schemas.openxmlformats.org/drawingml/2006/main}blip"
EMBED = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}embed"


# ---------------------------------------------------------------- .docx → HTML
def _para_html(p: Paragraph, doc, assets: Path, prefix: str, counter: list[int]) -> tuple[str, str]:
    """Возвращает (вид, html): вид — h2/h3/h4/li/p/img/title."""
    for blip in p._p.iter(BLIP):
        part = doc.part.related_parts[blip.get(EMBED)]
        counter[0] += 1
        name = f"{prefix}-{counter[0]}{Path(part.partname).suffix}"
        (assets / name).write_bytes(part.blob)
        return "img", f'<figure><img src="assets/{name}" alt="" loading="lazy"></figure>'
    text = html.escape(p.text.strip())
    if not text:
        return "skip", ""
    style = p.style.name if p.style is not None else ""
    numbered = p._p.pPr is not None and p._p.pPr.numPr is not None
    bold = all(r.bold for r in p.runs if r.text.strip())
    if style == "Heading 1":
        return "h2", f"<h3>{text}</h3>"
    if style == "Heading 2":
        return "h3", f"<h4>{text}</h4>"
    if style.startswith("List") or numbered:
        return ("ol" if "Number" in style else "ul"), f"<li>{text}</li>"
    if bold and len(text) < 140:
        return "h4", f"<h5>{text}</h5>"
    if all(r.italic for r in p.runs if r.text.strip()):
        return "p", f'<p class="note">{text}</p>'
    return "p", f"<p>{text}</p>"


def _table_html(t: Table) -> str:
    rows = []
    for i, row in enumerate(t.rows):
        tag = "th" if i == 0 else "td"
        cells, seen = [], set()
        for c in row.cells:
            if id(c._tc) in seen:  # объединённые ячейки python-docx отдаёт повторно
                continue
            seen.add(id(c._tc))
            val = "<br>".join(html.escape(par.text) for par in c.paragraphs if par.text.strip())
            cells.append(f"<{tag}>{val}</{tag}>")
        rows.append("<tr>" + "".join(cells) + "</tr>")
    return '<div class="table-wrap"><table>' + "".join(rows) + "</table></div>"


def docx_to_html(path: Path, assets: Path, prefix: str) -> tuple[str, str]:
    """Возвращает (заголовок документа, html тела без заголовка)."""
    d = docx.Document(path)
    out, title, open_list, counter = [], "", None, [0]
    for el in d.element.body.iterchildren():
        tag = el.tag.rsplit("}", 1)[-1]
        if tag == "p":
            kind, frag = _para_html(Paragraph(el, d), d, assets, prefix, counter)
            if kind == "skip":
                continue
            if not title and kind in ("p", "h4", "h2"):
                title = Paragraph(el, d).text.strip()
                continue
        elif tag == "tbl":
            kind, frag = "table", _table_html(Table(el, d))
        else:
            continue
        if kind in ("ul", "ol"):
            if open_list != kind:
                if open_list:
                    out.append(f"</{open_list}>")
                out.append(f"<{kind}>")
                open_list = kind
        elif open_list:
            out.append(f"</{open_list}>")
            open_list = None
        out.append(frag)
    if open_list:
        out.append(f"</{open_list}>")
    return title, "\n".join(out)


# ---------------------------------------------------------------- данные
def read_csv(path: Path) -> list[dict]:
    with open(path, encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f))


def md_html(path: Path) -> str:
    return markdown.markdown(path.read_text(encoding="utf-8"), extensions=["tables"])


def checklist() -> list[dict]:
    rows = []
    for line in (ROOT / "docs" / "portfolio-checklist.md").read_text(encoding="utf-8").splitlines():
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        if len(cells) == 4 and re.match(r"^\d", cells[0]):
            status = "done" if cells[3].startswith("✅") else "progress" if "🟡" in cells[3] else "todo"
            note = re.sub(r"[✅🟡⬜]\s*", "", cells[3]).strip(" ;")
            rows.append({"week": cells[0], "artifact": cells[1], "status": status, "note": note})
    return rows


def finance() -> dict:
    opts = m.options()
    support = m.P["support_h_month"] * 12 * m.RATE_DEV
    out = []
    for i, o in enumerate(opts):
        own = i >= 2  # В2, В3, В3-С — своя разработка, поддержка 4 ч/мес по A10
        out.append({"name": o.name, "costs": o.costs, "benefits": o.benefits,
                    "support": [0, support, support, support] if own else [0, 0, 0, 0],
                    "tco": o.tco, "roi": o.roi, "npv": o.npv, "payback": o.payback_years})
    return {
        "options": out,
        "discount_rate": m.P["discount_rate"],
        "rate_edu": m.RATE_EDU, "rate_dev": m.RATE_DEV,
        "annual_benefit": m.annual_benefit(), "saved_hours": m.saved_hours(),
        "methodist_before": m.P["methodist_h_before"], "methodist_after": m.P["methodist_h_after"],
        "active_weeks": m.P["active_weeks"],
        "other_hours": m.saved_hours() - (m.P["methodist_h_before"] - m.P["methodist_h_after"]) * m.P["active_weeks"],
        "support_base": m.P["support_h_month"],
        "licenses": m.licenses_proprietary(),
        "sources": m.SOURCES, "assumptions": m.ASSUMPTIONS,
        "scenarios": [{"name": n, "ck": ck, "bk": bk} for n, ck, bk in m.SCENARIOS],
    }


def planning_data() -> dict:
    scen = []
    for hpw, cuts in pl.SCENARIOS:
        need = pl.wbs_total() - (sum(h for _, h, _ in pl.SCOPE_CUTS) if cuts else 0)
        scen.append({"name": f"{hpw} ч/нед" + (" + CR-001" if cuts else ""), "capacity": pl.capacity(hpw).total,
                     "need": need})
    return {"total": pl.wbs_total(), "capacity": pl.capacity().total, "required": pl.required_hours_per_week(),
            "branches": [{"id": i["id"], "name": i["name"], "hours": sum(c["hours"] for c in i["children"])}
                         for i in pl.WBS["items"]],
            "increments": pl.TEAM["increments"], "milestones": pl.TEAM["milestones"],
            "dependencies": pl.TEAM["dependencies"], "team": pl.TEAM["team"], "scenarios": scen,
            "cuts": [{"id": w, "hours": h, "why": y} for w, h, y in pl.SCOPE_CUTS]}


def forecast_data() -> dict:
    import build_lz6_docs as f  # разбирает выходы выполненного notebook

    return {"mvp": f.mvp, "cr": f.cr, "full": f.full, "n": int(f.n_mvp.group(1)), "sp": int(f.n_mvp.group(2)),
            "det_date": f.det.group(1), "det_prob": f.det.group(2), "weeks_zero": f.hist.group(3),
            "items": int(f.hist.group(1))}


def risk_data() -> dict:
    import build_threat_model as tm

    raid = yaml.safe_load((ROOT / "docs" / "risk" / "raid.yaml").read_text(encoding="utf-8"))
    risks = sorted(raid["risks"], key=lambda r: (-r["p"] * r["i"], -r["i"], r["id"]))
    scans = ROOT / "docs" / "risk" / "scans"
    trivy = scans / "trivy-report.json"
    tv = json.loads(trivy.read_text(encoding="utf-8")) if trivy.exists() else {}

    def count(key: str) -> int:
        return sum(len(r.get(key) or []) for r in tv.get("Results", []))

    osv = json.loads((scans / "osv-installed.json").read_text(encoding="utf-8"))
    return {"risks": risks, "issues": raid["issues"], "mitigations": raid["mitigations"],
            "threats": [{"el": t[0], "kind": tm.RU[t[1]], "sev": t[2], "status": t[3], "title": t[4]}
                        for t in tm.THREATS],
            "scans": {"gitleaks": len(json.loads((scans / "gitleaks-report.json").read_text(encoding="utf-8"))),
                      "trivy": {"vulns": count("Vulnerabilities"), "secrets": count("Secrets"),
                                "misconfig": count("Misconfigurations")} if tv else None,
                      "osv": {k: {"version": v["version"], "n": len(v["vulns"])} for k, v in osv["results"].items()
                              if v["vulns"]}}}


def summaries() -> dict:
    """Короткие сводки для разделов ЛЗ 8+: плитки, таблицы и картинки берутся из тех же моделей, что и отчёты."""
    out = {}
    import budget_model as bm

    measured = json.loads((ROOT / "docs" / "contract" / "slo-measured.json").read_text(encoding="utf-8"))
    b, u = bm.budget_12m(), bm.unit_economics()
    out["lz8"] = {
        "eyebrow": "Неделя 8", "title": "SoW, SLO/SLA и бюджет на 12 месяцев",
        "lead": "Техническое задание фиксирует результаты, границы, приёмку, изменения и права на код. Для трёх "
                "ключевых сценариев студента заданы SLO с бюджетом ошибок, базовые значения замерены на работающей "
                "системе. Бюджет эксплуатации и сравнение вариантов размещения считаются из официальных прайсов.",
        "tiles": [
            {"label": "Эксплуатация в месяц", "value": bm.fmt(b["monthly"]), "hint": "с резервом 10 %"},
            {"label": "Первые 12 месяцев", "value": bm.fmt(b["total"]),
             "hint": f"включая {bm.fmt(b['one_time'])} разовых"},
            {"label": "Точка схождения", "value": f"{u['break_even_users']:.0f} польз./мес",
             "hint": f"ожидается {u['mau']}"},
            {"label": "SLA доступности", "value": "99,0 %", "hint": "SLO 99,5 %, окно 08:00–20:00"},
        ],
        "tables": [
            {"title": "SLO трёх сценариев и замер", "cols": ["Сценарий", "Цель", "Замер p95", "Успешно"],
             "rows": [["Каталог мест", "p95 ≤ 800 мс, ≥ 99,5 %", f"{measured['S1_catalog']['p95_ms']} мс",
                       f"{measured['S1_catalog']['success'] * 100:.0f} %"],
                      ["Подача заявки", "p95 ≤ 1000 мс, ≥ 99,5 %", f"{measured['S2_apply']['p95_ms']} мс",
                       f"{measured['S2_apply']['success'] * 100:.0f} %"],
                      ["Мои заявки и статус", "p95 ≤ 800 мс, ≥ 99,0 %",
                       f"{measured['S3_my_applications']['p95_ms']} мс",
                       f"{measured['S3_my_applications']['success'] * 100:.0f} %"]]},
            {"title": "Размещение на 3 года", "cols": ["Вариант", "В месяц", "3 года"],
             "rows": [[r["name"], bm.fmt(r["monthly"]), bm.fmt(r["total_3y"])] for r in bm.hosting_3y()]},
        ],
        "images": ["hosting-3y.png"],
    }
    sys.path.insert(0, str(ROOT / "scripts"))
    import dora

    d = dora.compute(json.loads((ROOT / "docs" / "delivery" / "github-snapshot.json").read_text(encoding="utf-8")))
    lv = d["levels"]
    out["lz10"] = {
        "eyebrow": "Неделя 10", "title": "CI/CD, правила ветки, DORA и план релиза",
        "lead": "Конвейер GitHub Actions: lint → тесты → проверка уязвимостей по OSV → сборка архива релиза с "
                "контрольной суммой. Метрики DORA считает скрипт по реальным данным GitHub API — и они честно "
                "показывают главную проблему: работа копится в долгоживущей ветке и не попадает в main.",
        "tiles": [
            {"label": "Развёртываний", "value": str(d["deployments"]), 
             "hint": f"за {d['period']['weeks']} нед. · {lv['deploy_per_week']}"},
            {"label": "Время изменений", "value": dora.hours(d["lead_time_with_open_h"]),
             "hint": f"с учётом открытых PR · {lv['lead_time_with_open_h']}"},
            {"label": "Доля неудачных", "value": f"{d['failed_changes']} из {d['changes_main']}", "hint": lv["cfr"]},
            {"label": "Уязвимостей в зависимостях", "value": "0", "hint": "pip-audit по OSV, 26.11.2026"},
        ],
        "tables": [{"title": "Два улучшения", "cols": ["Что делаем", "Цель"], "rows": [
            ["Маленькие PR, слияние за 1–2 дня, ревью за 1 рабочий день", "время изменений ≤ 7 дней (High)"],
            ["Автоматическое развёртывание после слияния: Pages, затем стенд", "≥ 1 развёртывания в неделю (High)"],
        ]}],
        "images": ["dora.png"],
    }
    fl = ROOT / "docs" / "flow"
    base = json.loads((fl / "flow-baseline.json").read_text(encoding="utf-8"))
    wf = yaml.safe_load((fl / "workflow.yaml").read_text(encoding="utf-8"))
    spr = yaml.safe_load((fl / "sprints.yaml").read_text(encoding="utf-8"))["sprints"]
    out["lz9"] = {
        "eyebrow": "Неделя 9", "title": "Процесс, два спринта и метрики потока",
        "lead": "Колонки, WIP-лимиты, политики, DoR и DoD; метрики потока выгружаются из GitHub Issues скриптом. "
                "Исходная выгрузка честно показывает: задачи с сентября стоят в бэклоге, трекер не отражает работу, "
                "а сделанный код ждёт слияния — поэтому первый спринт про «довести до Готово».",
        "tiles": [
            {"label": "Задач в трекере", "value": str(base["items"]), "hint": f"закрыто: {base['done']}"},
            {"label": "Throughput", "value": f"{base['throughput_avg']:.0f} в неделю", "hint": "выгрузка 26.11.2026"},
            {"label": "WIP-лимит", "value": "2 + 2", "hint": "«В работе» и «Ревью»"},
            {"label": "Узкое место", "value": "Бэклог",
             "hint": f"{base['avg_days_in_column']['backlog']} дн. в среднем"},
        ],
        "tables": [
            {"title": "Колонки и политики", "cols": ["Колонка", "WIP", "Политика"],
             "rows": [[c["name"], str(c["wip"] or "—"), c["policy"]] for c in wf["columns"]]},
            {"title": "Спринты", "cols": ["Спринт", "Даты", "Цель"],
             "rows": [[str(x["id"]), f"{x['dates']['start']} — {x['dates']['end']}", x["goal"]] for x in spr]},
        ],
        "images": ["cfd-baseline.png"],
    }

    q = ROOT / "docs" / "quality"
    load = json.loads((q / "load" / "summary.json").read_text(encoding="utf-8"))
    uat = yaml.safe_load((q / "uat.yaml").read_text(encoding="utf-8"))["scenarios"]
    pm = yaml.safe_load((q / "postmortem-actions.yaml").read_text(encoding="utf-8"))
    who = {"PM": "Бекмағанбет Әлібек", "BA": "Зият Нұркен"}
    out["lz11"] = {
        "eyebrow": "Неделя 11", "title": "Стратегия тестирования, UAT, postmortem и runbook",
        "lead": "Открытые инструменты и реальные прогоны: pytest, Playwright в браузере, Bruno, Locust, Uptime Kuma в "
                "Docker. Нагрузочный тест NFR-01 нашёл настоящий дефект — одно соединение SQLite на все потоки "
                "сервера; он исправлен в тот же день и разобран в postmortem без поиска виноватых.",
        "tiles": [
            {"label": "Нагрузка NFR-01", "value": f"p95 {load['p95_ms']:.0f} мс",
             "hint": f"{load['users']} польз., {load['requests']} запросов, ошибок {load['failures']}"},
            {"label": "До исправления", "value": "3,06 % ошибок", "hint": "50 из 1 633 запросов"},
            {"label": "Сценариев UAT", "value": str(len(uat)), "hint": "проводит другая команда"},
            {"label": "Действий postmortem", "value": str(len(pm["actions"])),
             "hint": f"сделано: {sum(a['status'] == 'done' for a in pm['actions'])}"},
        ],
        "tables": [
            {"title": "Действия postmortem", "cols": ["ID", "Действие", "Владелец", "Срок"],
             "rows": [[a["id"], a["title"], who[a["owner"]], ".".join(reversed(a["due"].split("-")))]
                      for a in pm["actions"]]},
            {"title": "Сценарии UAT", "cols": ["ID", "Роль", "Сценарий", "Ожидаемый результат"],
             "rows": [[s["id"], s["role"], s["title"], s["expected"]] for s in uat]},
        ],
    }
    sys.path.insert(0, str(ROOT / "analytics" / "ai_extract"))
    import cost

    ai = ROOT / "docs" / "ai-feature"
    res = [json.loads(p.read_text(encoding="utf-8")) for p in sorted(ai.glob("eval-results-*.json"))]
    best = max(res, key=lambda r: r["llm"]["field_accuracy"])
    rules = best["baseline_rules"]
    out["lz12"] = {
        "eyebrow": "Неделя 12", "title": "AI-функция: eval, стоимость, риски и решение",
        "lead": "Кандидат — предзаполнение формы вакансии по письму работодателя. 32 письма с эталонами, реальный "
                "замер на открытых моделях через llama.cpp, стоимость по официальным ценам и решение ADR-005. "
                "Честный итог: маленькие локальные модели пока уступают правилам без AI.",
        "tiles": [
            {"label": "Писем в eval", "value": str(best["n"]), "hint": "рус., каз., англ.; эталоны проверяет команда"},
            {"label": "Правила без AI", "value": f"{rules['field_accuracy'] * 100:.0f} %", "hint": "точность полей"},
            {"label": "Лучшая открытая модель", "value": f"{best['llm']['field_accuracy'] * 100:.0f} %",
             "hint": best["model"].split(" (")[0]},
            {"label": "Haiku 5.5 через API", "value": f"{cost.api_cost_per_email('Claude Haiku 5.5'):.2f} ₸",
             "hint": "за письмо; но ПДн уходят за пределы РК"},
        ],
        "tables": [{"title": "Замер", "cols": ["Способ", "Точность полей", "F1 навыков", "Время ответа p95"],
                    "rows": [["Правила без AI", f"{rules['field_accuracy'] * 100:.0f} %",
                              f"{rules['skills_f1']:.2f}", "< 0,01 с"]]
                    + [[r["model"].split(" (")[0], f"{r['llm']['field_accuracy'] * 100:.0f} %",
                        f"{r['llm']['skills_f1']:.2f}", f"{r['latency_s']['p95']:.1f} с"] for r in res]}],
        "images": ["eval-fields.png"],
    }
    return out


def git_sha() -> str:
    sha = os.environ.get("GITHUB_SHA")
    if sha:
        return sha[:7]
    try:
        return subprocess.run(["git", "rev-parse", "--short", "HEAD"], cwd=ROOT, capture_output=True,
                              text=True, check=True).stdout.strip()
    except (OSError, subprocess.CalledProcessError):
        return ""


def main() -> None:
    if OUT.exists():
        shutil.rmtree(OUT)
    shutil.copytree(SRC, OUT)
    assets, files = OUT / "assets", OUT / "files"
    assets.mkdir()
    files.mkdir()

    labs = []
    for key, week, fname in LABS:
        src = ROOT / "docs" / "labs" / fname
        title, body = docx_to_html(src, assets, key)
        shutil.copy(src, files / fname)
        labs.append({"id": key, "week": week, "title": title, "html": body, "file": f"files/{fname}"})

    downloads = [{"name": lab["title"], "file": lab["file"], "kind": "Word"} for lab in labs]
    for src, kind, label in [
        (ROOT / "finance" / "tco_model.xlsx", "Excel", "Финансовая модель TCO/ROI (формулы)"),
        (ROOT / "docs" / "requirements" / "story-map.excalidraw", "Excalidraw", "Story map — редактируемая доска"),
        (ROOT / "docs" / "requirements" / "story-map.png", "PNG", "Story map — картинка"),
        (ROOT / "docs" / "requirements" / "stakeholder-matrix.png", "PNG", "Матрица стейкхолдеров"),
    ]:
        shutil.copy(src, files / src.name)
        downloads.append({"name": label, "file": f"files/{src.name}", "kind": kind})
    shutil.copy(ROOT / "docs" / "requirements" / "story-map.png", assets / "story-map.png")
    pictures = [ROOT / "docs" / "planning" / f for f in ("wbs.png", "releases.png", "dependencies.png", "capacity.png")]
    pictures += [ROOT / "analytics" / f for f in ("forecast-slide.png", "fig-forecast.png")]
    pictures += [ROOT / "docs" / "risk" / f for f in ("heatmap.png", "threat-model.png")]
    pictures += [ROOT / "docs" / "contract" / "hosting-3y.png", ROOT / "docs" / "delivery" / "dora.png",
                 ROOT / "docs" / "flow" / "cfd-baseline.png", ROOT / "docs" / "ai-feature" / "eval-fields.png"]
    for src in pictures:
        shutil.copy(src, assets / src.name)
    for src, kind, label in [(ROOT / "analytics" / "monte_carlo.ipynb", "Jupyter", "Notebook Монте-Карло (выполнен)"),
                             (ROOT / "analytics" / "forecast-slide.png", "PNG", "Слайд «Когда будет готово»"),
                             (ROOT / "docs" / "risk" / "threat-model.json", "Threat Dragon",
                              "Модель угроз STRIDE (открыть в OWASP Threat Dragon)")]:
        shutil.copy(src, files / src.name)
        downloads.append({"name": label, "file": f"files/{src.name}", "kind": kind})

    req = ROOT / "docs" / "requirements"
    backlog = yaml.safe_load((req / "stories.yaml").read_text(encoding="utf-8"))
    seed = ROOT / "db" / "seed"
    data = {
        "meta": {
            "repo": os.environ.get("GITHUB_REPOSITORY", "Nurkeeeen/praktika-project"),
            "built": date.today().isoformat(), "sha": git_sha(),
            "team": [{"name": "Бекмағанбет Әлібек", "role": "PM, коммуникация с заказчиком, разработка"},
                     {"name": "Зият Нұркен", "role": "Аналитика и требования, тестирование и CI"}],
        },
        "checklist": checklist(),
        "projectCard": md_html(ROOT / "docs" / "project-card.md"),
        "labs": labs,
        "downloads": downloads,
        "lz1": {"vacancies": read_csv(ROOT / "db" / "market" / "hh_pm_vacancies_2026-09-10.csv"),
                "requirements": read_csv(ROOT / "db" / "market" / "pm_requirements_frequency.csv")},
        "finance": finance(),
        "planning": planning_data(),
        "forecast": forecast_data(),
        "risk": risk_data(),
        "summary": summaries(),
        "backlog": backlog,
        "nfr": yaml.safe_load((req / "nfr.yaml").read_text(encoding="utf-8")),
        "adr": [{"id": p.stem[:4], "html": md_html(p)} for p in sorted((ROOT / "docs" / "adr").glob("0*.md"))
                if not p.stem.startswith("0000")],
        "db": {name: read_csv(seed / f"{name}.csv")
               for name in ("students", "employers", "vacancies", "applications", "curators", "practice_reports")},
    }
    (OUT / "data.js").write_text("window.SITE_DATA = " + json.dumps(data, ensure_ascii=False) + ";\n",
                                 encoding="utf-8")
    print(f"Сайт собран: {OUT / 'index.html'}  ({len(labs)} лабораторных, {len(downloads)} файлов)")


if __name__ == "__main__":
    main()
