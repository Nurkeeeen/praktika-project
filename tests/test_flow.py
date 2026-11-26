"""ЛЗ 9: процесс описан, метрики потока считаются из выгрузки трекера, у ретро ровно одно измеримое действие."""

import json
import sys
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import flow_metrics as fm  # noqa: E402

F = ROOT / "docs" / "flow"


def test_workflow_has_wip_limits_dor_dod():
    wf = fm.WF
    wip = {c["id"]: c["wip"] for c in wf["columns"]}
    assert wip["in_progress"] == 2 and wip["review"] == 2
    assert len(wf["dor"]) >= 4 and len(wf["dod"]) >= 5
    assert any("параллельной нагрузкой" in d for d in wf["dod"]), "действие P3 postmortem в DoD"


def ev(n, event, at, label=None):
    return {"issue": n, "event": event, "at": at, "label": label}


def test_flow_metrics_on_synthetic_tracker():
    snap = {"fetched_at": "2026-12-10T12:00:00Z", "issues": [
        {"number": 1, "title": "a", "state": "closed", "created_at": "2026-12-01T09:00:00Z",
         "closed_at": "2026-12-05T09:00:00Z", "labels": []},
        {"number": 2, "title": "b", "state": "open", "created_at": "2026-12-01T09:00:00Z", "closed_at": None,
         "labels": ["status:in-progress"]},
        {"number": 3, "title": "epic", "state": "open", "created_at": "2026-12-01T09:00:00Z", "closed_at": None,
         "labels": ["type:epic"]},
    ], "events": [
        ev(1, "labeled", "2026-12-02T09:00:00Z", "status:ready"),
        ev(1, "labeled", "2026-12-03T09:00:00Z", "status:in-progress"),
        ev(1, "unlabeled", "2026-12-04T09:00:00Z", "status:in-progress"),
        ev(1, "labeled", "2026-12-04T09:00:00Z", "status:review"),
        ev(1, "closed", "2026-12-05T09:00:00Z"),
        ev(2, "labeled", "2026-12-08T09:00:00Z", "status:in-progress"),
    ]}
    m = fm.compute(snap)
    assert m["items"] == 2 and m["done"] == 1               # эпик не считается
    assert m["cycle_time_days"]["mean"] == pytest.approx(2)  # в работе 03.12 → закрыта 05.12
    assert m["lead_time_days"]["mean"] == pytest.approx(4)
    assert m["wip_now"] == {"backlog": 0, "ready": 0, "in_progress": 1, "review": 0, "done": 1}
    i = m["cfd"]["days"].index("2026-12-03")
    assert m["cfd"]["in_progress"][i] == 1 and m["cfd"]["backlog"][i] == 1
    assert sum(m["throughput_per_week"].values()) == 1


def test_baseline_is_exported_from_tracker_not_typed():
    snap = json.loads((F / "flow-snapshot.json").read_text(encoding="utf-8"))
    saved = json.loads((F / "flow-baseline.json").read_text(encoding="utf-8"))
    fresh = fm.compute(snap)
    for k in ("items", "done", "throughput_per_week", "cycle_time_days", "wip_now", "bottleneck"):
        assert saved[k] == fresh[k], k
    assert saved["snapshot"] == snap["fetched_at"]


def test_sprints_have_goals_and_at_most_one_measurable_retro_action():
    sprints = yaml.safe_load((F / "sprints.yaml").read_text(encoding="utf-8"))["sprints"]
    assert len(sprints) == 2
    numbers = {i["number"] for i in json.loads((F / "flow-snapshot.json").read_text(encoding="utf-8"))["issues"]}
    for s in sprints:
        assert s["goal"] and s["goal_check"]
        assert all(it["issue"] is None or it["issue"] in numbers for it in s["items"])
        if s["retro"] is not None:  # заполняет команда после ретро
            a = s["retro"]["action"]
            assert isinstance(a, dict), "ровно одно действие, не список"
            assert a["metric"] and a["target"] and a["owner"] and a["due"]
            assert s["metrics"] and (ROOT / s["metrics"]).exists(), "метрики спринта — из выгрузки"
