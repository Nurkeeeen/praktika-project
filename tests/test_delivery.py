"""ЛЗ 10: определения DORA считаются правильно, сборка релиза воспроизводима, конвейер собран в нужном порядке."""

import hashlib
import sys
import zipfile
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import build_release  # noqa: E402
import dora  # noqa: E402


def run(sha, name, concl, at, path=".github/workflows/ci.yml"):
    return {"id": hash((sha, name)), "name": name, "path": path, "event": "push", "branch": "main", "sha": sha,
            "status": "completed", "conclusion": concl, "created_at": at, "updated_at": at}


def test_dora_definitions_on_synthetic_history():
    snap = {"fetched_at": "2026-11-30T00:00:00Z", "pulls": [
        {"number": 1, "title": "a", "state": "closed", "base": "main", "head": "x",
         "created_at": "2026-11-01T10:00:00Z",
         "merged_at": "2026-11-02T10:00:00Z", "closed_at": None, "merge_commit_sha": "a",
         "commits": [{"sha": "c1", "date": "2026-11-01T00:00:00Z"}]},
        {"number": 2, "title": "b", "state": "open", "base": "main", "head": "y",
         "created_at": "2026-11-20T00:00:00Z",
         "merged_at": None, "closed_at": None, "merge_commit_sha": None,
         "commits": [{"sha": "c2", "date": "2026-11-20T00:00:00Z"}]},
    ], "runs": [
        run("a", "CI", "success", "2026-11-02T10:10:00Z"),
        run("a", "pages", "success", "2026-11-02T10:12:00Z", ".github/workflows/pages.yml"),
        run("b", "CI", "failure", "2026-11-03T10:00:00Z"),
        run("c", "CI", "success", "2026-11-03T13:00:00Z"),
    ]}
    m = dora.compute(snap)
    assert m["deployments"] == 1                       # только «a»: всё зелёное и сайт опубликован
    assert m["lead_time_h"] == pytest.approx(34)       # 01.11 00:00 → 02.11 10:00
    assert m["lead_time_with_open_h"] == pytest.approx((34 + 240) / 2)  # открытый PR #2 — 10 дней
    assert m["cfr"] == pytest.approx(1 / 3)
    assert m["mttr_h"] == pytest.approx(3)             # падение b → зелёный c через 3 часа
    assert m["levels"]["mttr_h"] == "High" and m["levels"]["cfr"] == "Low"


def test_dora_snapshot_is_real_and_reproducible():
    import json

    snap = json.loads((ROOT / "docs" / "delivery" / "github-snapshot.json").read_text(encoding="utf-8"))
    assert snap["repo"].endswith("/praktika-project") and snap["pulls"] and snap["runs"]
    assert all(r["id"] > 1000 for r in snap["runs"]), "id запусков — из API GitHub"
    assert dora.compute(snap)["changes_main"] >= 1


def test_release_archive_has_app_and_valid_checksum(tmp_path):
    archive = build_release.build(tmp_path)
    digest = (tmp_path / "SHA256SUMS").read_text(encoding="utf-8").split()[0]
    assert hashlib.sha256(archive.read_bytes()).hexdigest() == digest
    names = zipfile.ZipFile(archive).namelist()
    assert any(n.endswith("/app/main.py") for n in names)
    assert any(n.endswith("/MANIFEST.json") for n in names)
    assert not any("__pycache__" in n or n.endswith(".db") for n in names)
    again = build_release.build(tmp_path / "2")
    assert zipfile.ZipFile(again).namelist() == names


def test_ci_pipeline_order():
    ci = yaml.safe_load((ROOT / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8"))
    jobs = ci["jobs"]
    assert {"lint", "test", "audit", "build"} <= set(jobs)
    assert set(jobs["build"]["needs"]) == {"lint", "test", "audit"}
    steps = " ".join(str(s) for s in jobs["build"]["steps"])
    assert "upload-artifact" in steps and "build_release.py" in steps
    assert "pip-audit" in " ".join(str(s) for s in jobs["audit"]["steps"])
