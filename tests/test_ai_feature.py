"""ЛЗ 12: eval-набор полный, замер реальный, у каждой цены есть ссылка на официальную страницу, решение оформлено."""

import json
import re
import sys
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "analytics" / "ai_extract"))
import cost  # noqa: E402
from extract import FIELDS, baseline_extract, norm, skills_f1, title_match  # noqa: E402

AI = ROOT / "docs" / "ai-feature"
EVAL = yaml.safe_load((AI / "eval-set.yaml").read_text(encoding="utf-8"))


def test_eval_set_has_30_plus_items_with_full_reference():
    items = EVAL["items"]
    assert len(items) >= 30 and len({i["id"] for i in items}) == len(items)
    for it in items:
        assert set(it["expected"]) == set(FIELDS) | {"skills"}, it["id"]
        assert it["expected"]["kind"] in ("internship", "job", None)
        assert it["expected"]["work_format"] in ("office", "remote", "hybrid", None)
        d = it["expected"]["deadline"]
        assert d is None or re.fullmatch(r"\d{4}-\d{2}-\d{2}", d)
    assert "reviewed_by" in EVAL["meta"], "поле для подписи команды под эталонами"


def test_real_measurements_on_open_models():
    files = sorted(AI.glob("eval-results-*.json"))
    assert files, "нет замера"
    for p in files:
        r = json.loads(p.read_text(encoding="utf-8"))
        assert r["n"] == len(EVAL["items"])
        assert r["tokens"]["prompt_mean"] > 100 and r["latency_s"]["p50"] > 0.1, "похоже на выдуманные числа"
        assert "CPU" in r["hardware"] and "Qwen" in r["model"]
        assert 0 <= r["llm"]["field_accuracy"] <= 1
        preds = (AI / f"eval-predictions-{p.stem.removeprefix('eval-results-')}.csv").read_text(encoding="utf-8")
        assert preds.count("\nE") == r["n"]


def test_every_price_links_to_an_official_page_with_date():
    for key, src in cost.SOURCES.items():
        assert "https://" in src, key
    assert "26.11.2026" in cost.SOURCES["A1"] and "26.11.2026" in cost.SOURCES["N1"]
    assert cost.api_cost_per_email("Claude Haiku 5.5") < cost.api_cost_per_email("Claude Sonnet 5.5")
    be = cost.break_even()
    assert be["Claude Haiku 5.5"] * cost.api_cost_per_email("Claude Haiku 5.5") == \
        __import__("pytest").approx(cost.self_hosted_month())


def test_baseline_and_scoring_helpers():
    out = baseline_extract("Ищем стажёра-аналитика, г. Астана, гибрид. Заявки до 15.12.2026. Стипендия 120 000 ₸.",
                           "2026-11-01")
    assert out["city"] == "Астана" and out["work_format"] == "hybrid" and out["deadline"] == "2026-12-15"
    assert out["salary_from"] == 120000 and out["kind"] == "internship"
    assert norm("city", "Almaty") == "Алматы" and norm("salary_from", "150000.0") == 150000
    assert title_match("Стажёр аналитик данных", "Стажёр-аналитик данных")
    assert skills_f1(["SQL", "Excel"], ["SQL", "Excel", "Power BI"]) == 0.8


def test_risk_card_and_adr():
    risk = yaml.safe_load((AI / "risk-card.yaml").read_text(encoding="utf-8"))
    assert len(risk["risks"]) >= 5 and all(r["control"] and r["evidence"] for r in risk["risks"])
    adr = next((ROOT / "docs" / "adr").glob("0005-*.md")).read_text(encoding="utf-8")
    for part in ("Статус", "Контекст", "Рассмотренные варианты", "Решение", "Последствия"):
        assert part in adr
