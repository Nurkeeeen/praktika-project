"""ЛЗ 11: UAT покрывает истории MVP, у postmortem 3 действия с владельцами и сроками, нагрузочный тест реальный."""

import json
from datetime import date
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
Q = ROOT / "docs" / "quality"
STORIES = {s["id"]: s for s in yaml.safe_load((ROOT / "docs" / "requirements" / "stories.yaml")
                                               .read_text(encoding="utf-8"))["stories"]}


def test_uat_has_at_least_8_scenarios_on_real_stories():
    uat = yaml.safe_load((Q / "uat.yaml").read_text(encoding="utf-8"))["scenarios"]
    assert len(uat) >= 8
    assert len({s["id"] for s in uat}) == len(uat)
    for s in uat:
        assert s["story"] in STORIES and s["given"] and s["steps"] and s["expected"]


def test_postmortem_has_three_owned_dated_actions():
    pm = yaml.safe_load((Q / "postmortem-actions.yaml").read_text(encoding="utf-8"))
    assert len(pm["actions"]) == 3
    for a in pm["actions"]:
        assert a["owner"] in {"PM", "BA"} and date.fromisoformat(a["due"]) and a["done"]
    text = (ROOT / pm["postmortem"]).read_text(encoding="utf-8")
    assert "5 почему" in text and "Хронология" in text
    assert "винов" not in text.split("## Кратко")[1], "blameless: без поиска виноватых"


def test_load_test_is_real_and_meets_nfr01():
    s = json.loads((Q / "load" / "summary.json").read_text(encoding="utf-8"))
    assert s["users"] >= 50 and s["requests"] > 1000
    assert s["p95_ms"] <= s["nfr01_limit_ms"] == 800 and s["failures"] == 0 and s["nfr01_passed"]
    assert (Q / "load" / "before_nfr01_stats.csv").exists(), "результат до исправления сохранён"


def test_runbook_covers_operations():
    rb = (Q / "runbook.md").read_text(encoding="utf-8")
    for part in ("Резервное копирование", "Типовые инциденты", "Эскалация", "RTO"):
        assert part in rb
