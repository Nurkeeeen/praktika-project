"""ЛЗ 8: бюджет арифметически сходится, SLO измеримы и привязаны к сценариям, у каждой цены есть источник."""

import json
import re
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "finance"))
sys.path.insert(0, str(ROOT / "scripts"))
import budget_model as bm  # noqa: E402


def test_budget_adds_up():
    b = bm.budget_12m()
    base = sum(v for _, v, _ in bm.monthly_items())
    assert b["monthly"] == pytest.approx(base * (1 + bm.P["reserve"]))
    assert b["total"] == pytest.approx(b["monthly"] * 12 + b["one_time"])
    assert sum(b["months"]) == pytest.approx(b["total"])
    assert b["one_time"] == pytest.approx(sum(v for _, v in bm.one_time()))


def test_unit_economics_break_even_is_consistent():
    u = bm.unit_economics()
    fixed = bm.monthly_total()
    # в точке схождения ценность равна постоянным + переменным затратам
    n = u["break_even_users"]
    assert n * u["value_per_user"] == pytest.approx(fixed + n * bm.P["var_per_user"])
    assert u["break_even_users"] < u["mau"], "при ожидаемой аудитории юнит-экономика должна сходиться"


def test_hosting_totals_and_sources():
    rows = bm.hosting_3y()
    assert len(rows) == 4
    for r in rows:
        assert r["total_3y"] == pytest.approx(r["one_time"] + r["monthly"] * 36)
        for key in re.findall(r"[A-Z]\d", r["source"]):
            assert key in bm.SOURCES, key
    assert min(rows, key=lambda r: r["total_3y"])["name"].endswith("(рекомендуется)")
    for src in bm.SOURCES.values():
        assert re.search(r"[a-z0-9-]+\.(kz|net|com)", src), src


def test_slo_are_measurable_and_measured():
    import build_lz8_docs as d

    measured = json.loads((ROOT / "docs" / "contract" / "slo-measured.json").read_text(encoding="utf-8"))
    assert len(d.SLOS) == 3
    for s in d.SLOS:
        assert 0.9 < s["avail"] < 1 and s["p95"] > 0
        assert s["scenario"].startswith("Студент")
        m = measured[s["measured"]]
        assert m["n"] >= 100
        assert m["p95_ms"] <= s["p95"], f"{s['id']}: базовый замер уже нарушает SLO"
        assert d.budget_minutes(s["avail"]) > 0
