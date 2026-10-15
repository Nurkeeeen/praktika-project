"""Критерии приёмки ЗС 7 как код."""

import json
import re
import sys
from datetime import date
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
RAID = yaml.safe_load((ROOT / "docs" / "risk" / "raid.yaml").read_text(encoding="utf-8"))
sys.path.insert(0, str(ROOT / "scripts"))
import build_threat_model as tm  # noqa: E402

OWNERS = {"PM", "BA"}


def test_at_least_20_risks_with_full_fields():
    risks = RAID["risks"]
    assert len(risks) >= 20
    assert len({r["id"] for r in risks}) == len(risks)
    for r in risks:
        assert 1 <= r["p"] <= 5 and 1 <= r["i"] <= 5, r["id"]
        assert r["strategy"] in {"Избежать", "Снизить", "Передать", "Принять"}, r["id"]
        assert r["response"] and r["cause"], r["id"]
        assert date.fromisoformat(r["review"]), r["id"]


def test_each_risk_has_personal_owner_and_observable_trigger():
    # критерий курса: персональный владелец и наблюдаемый триггер, а не абстрактное «мониторить»
    for r in RAID["risks"]:
        assert r["owner"] in OWNERS, r["id"]
        trig = r["trigger"].lower()
        assert "монитор" not in trig and "следить" not in trig, r["id"]
        assert re.search(r"\d", trig), f"{r['id']}: в триггере нет порога или даты"


def test_three_mitigations_with_deadlines_linked_to_risks():
    ids = {r["id"] for r in RAID["risks"]}
    ms = RAID["mitigations"]
    assert len(ms) == 3
    for m in ms:
        assert m["risk"] in ids and m["owner"] in OWNERS
        assert date.fromisoformat(m["due"])


def test_threat_model_covers_all_stride_and_is_threat_dragon_v2():
    kinds = {t[1] for t in tm.THREATS}
    assert kinds == {tm.S, tm.T, tm.R, tm.I, tm.D, tm.E}
    model = json.loads((ROOT / "docs" / "risk" / "threat-model.json").read_text(encoding="utf-8"))
    assert model["version"].startswith("2.")
    cells = model["detail"]["diagrams"][0]["cells"]
    threats = [t for c in cells for t in c.get("data", {}).get("threats", [])]
    assert len(threats) == len(tm.THREATS) == model["detail"]["threatTop"]
    ids = {c["id"] for c in cells}
    for c in cells:
        if c["shape"] == "flow":
            assert c["source"]["cell"] in ids and c["target"]["cell"] in ids


def test_scans_recorded():
    scans = ROOT / "docs" / "risk" / "scans"
    assert (scans / "gitleaks-report.json").exists()
    assert (scans / "osv-installed.json").exists()
