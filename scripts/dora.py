"""ЗС 10: четыре метрики DORA по реальным данным GitHub API репозитория проекта.

Источник: REST API GitHub (pull requests, коммиты PR, запуски GitHub Actions). Ответы сохраняются в
docs/delivery/github-snapshot.json — пересчёт без сети: python scripts/dora.py --offline.

Определения (docs/delivery/dora.md):
- развёртывание — коммит в main, после которого все запуски Actions на этом коммите успешны и опубликован сайт
  (pages.yml); пока система не развёрнута на сервере вуза, единственный автоматический выпуск — сайт проекта;
- время внесения изменений — от первого коммита PR до слияния в main;
- доля неудачных изменений — коммиты main, на которых упал хотя бы один workflow;
- время восстановления — от падения на main до следующего коммита main, где всё зелёное.

Запуск: python scripts/dora.py  (в Actions — с GITHUB_TOKEN, локально — без токена, лимит 60 запросов/ч)
"""

from __future__ import annotations

import argparse
import json
import os
import statistics
import sys
import urllib.request
from datetime import UTC, datetime, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "docs" / "delivery"
SNAPSHOT = OUT / "github-snapshot.json"
REPO = os.environ.get("GITHUB_REPOSITORY", "Nurkeeeen/praktika-project")
API = "https://api.github.com/repos/" + REPO


def get(path: str) -> list | dict:
    headers = {"User-Agent": "praktika-dora", "Accept": "application/vnd.github+json",
               "X-GitHub-Api-Version": "2022-11-28"}
    if os.environ.get("GITHUB_TOKEN"):
        headers["Authorization"] = "Bearer " + os.environ["GITHUB_TOKEN"]
    with urllib.request.urlopen(urllib.request.Request(API + path, headers=headers), timeout=30) as r:
        return json.load(r)


def fetch() -> dict:
    pulls = get("/pulls?state=all&per_page=100")
    runs = get("/actions/runs?per_page=100")["workflow_runs"]
    snap = {"repo": REPO, "fetched_at": datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"), "pulls": [], "runs": []}
    for p in pulls:
        commits = get(f"/pulls/{p['number']}/commits?per_page=100")
        snap["pulls"].append({
            "number": p["number"], "title": p["title"], "state": p["state"], "base": p["base"]["ref"],
            "head": p["head"]["ref"], "created_at": p["created_at"], "merged_at": p["merged_at"],
            "closed_at": p["closed_at"], "merge_commit_sha": p["merge_commit_sha"],
            "commits": [{"sha": c["sha"], "date": c["commit"]["author"]["date"]} for c in commits]})
    for r in runs:
        snap["runs"].append({"id": r["id"], "name": r["name"], "path": r.get("path", ""), "event": r["event"],
                             "branch": r["head_branch"], "sha": r["head_sha"], "status": r["status"],
                             "conclusion": r["conclusion"], "created_at": r["created_at"],
                             "updated_at": r["updated_at"]})
    return snap


def ts(s: str) -> datetime:
    return datetime.strptime(s, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=UTC)


def level(metric: str, value: float | None) -> str:
    """Пороги — из отчёта DORA State of DevOps (Elite / High / Medium / Low)."""
    if value is None:
        return "нет данных"
    if metric == "deploy_per_week":
        return "Elite" if value >= 7 else "High" if value >= 1 else "Medium" if value >= 0.25 else "Low"
    if metric == "lead_time_h":
        return "Elite" if value < 24 else "High" if value < 24 * 7 else "Medium" if value < 24 * 30 else "Low"
    if metric == "cfr":
        return "Elite" if value <= 0.05 else "High" if value <= 0.10 else "Medium" if value <= 0.15 else "Low"
    if metric == "mttr_h":
        return "Elite" if value < 1 else "High" if value < 24 else "Medium" if value < 24 * 7 else "Low"
    raise KeyError(metric)


def compute(snap: dict, now: datetime | None = None) -> dict:
    now = now or ts(snap["fetched_at"])
    runs = [r for r in snap["runs"] if r["status"] == "completed"]
    main_runs = [r for r in runs if r["branch"] == "main" and r["event"] in ("push", "workflow_dispatch")]
    by_sha: dict[str, list] = {}
    for r in main_runs:
        by_sha.setdefault(r["sha"], []).append(r)
    changes = []
    for sha, rs in by_sha.items():
        ok = all(r["conclusion"] in ("success", "skipped") for r in rs)
        pages = any("pages" in r["path"] and r["conclusion"] == "success" for r in rs)
        changes.append({"sha": sha, "at": max(ts(r["updated_at"]) for r in rs), "ok": ok, "deployed": ok and pages,
                        "failed": [r["name"] for r in rs if r["conclusion"] == "failure"]})
    changes.sort(key=lambda c: c["at"])

    merged = [p for p in snap["pulls"] if p["merged_at"] and p["base"] == "main"]
    lead = []
    for p in merged:
        first = min((ts(c["date"]) for c in p["commits"]), default=ts(p["created_at"]))
        lead.append({"pr": p["number"], "hours": (ts(p["merged_at"]) - first).total_seconds() / 3600})

    # незавершённая работа: открытый PR в main «стареет» до сегодняшнего дня — иначе метрика льстит
    inflight = []
    for p in snap["pulls"]:
        if p["state"] == "open" and p["base"] == "main":
            first = min((ts(c["date"]) for c in p["commits"]), default=ts(p["created_at"]))
            inflight.append({"pr": p["number"], "hours": (now - first).total_seconds() / 3600, "open": True})

    restore = []
    for i, c in enumerate(changes):
        if not c["ok"] and (i == 0 or changes[i - 1]["ok"]):
            nxt = next((d for d in changes[i + 1:] if d["ok"]), None)
            if nxt:
                restore.append((nxt["at"] - c["at"]).total_seconds() / 3600)

    first_day = min([ts(p["created_at"]) for p in snap["pulls"]] + [c["at"] for c in changes], default=now)
    weeks = max((now - first_day).days / 7, 1)
    deployments = [c for c in changes if c["deployed"]]
    open_prs = [{"pr": p["number"], "title": p["title"], "age_days": (now - ts(p["created_at"])).days}
                for p in snap["pulls"] if p["state"] == "open"]
    m = {
        "period": {"from": first_day.date().isoformat(), "to": now.date().isoformat(), "weeks": round(weeks, 1)},
        "deployments": len(deployments),
        "deploy_per_week": len(deployments) / weeks,
        "lead_time_h": statistics.median([x["hours"] for x in lead]) if lead else None,
        "lead_times": lead,
        "lead_time_with_open_h": statistics.median([x["hours"] for x in lead + inflight]) if lead + inflight else None,
        "inflight": inflight,
        "pr_spans": [{"pr": p["number"],
                      "first": min((ts(c["date"]) for c in p["commits"]), default=ts(p["created_at"])).isoformat(),
                      "last": (ts(p["merged_at"]) if p["merged_at"] else now).isoformat()}
                     for p in snap["pulls"] if p["base"] == "main" and (p["merged_at"] or p["state"] == "open")],
        "changes_main": len(changes),
        "failed_changes": sum(not c["ok"] for c in changes),
        "cfr": (sum(not c["ok"] for c in changes) / len(changes)) if changes else None,
        "mttr_h": statistics.median(restore) if restore else None,
        "open_prs": open_prs,
        "runs_total": len(runs),
        "runs_failed": sum(r["conclusion"] == "failure" for r in runs),
        "runs_by_workflow": {},
        "timeline": [{"sha": c["sha"][:7], "at": c["at"].isoformat(), "ok": c["ok"], "deployed": c["deployed"],
                      "failed": c["failed"]} for c in changes],
    }
    for r in runs:
        w = m["runs_by_workflow"].setdefault(r["name"], {"success": 0, "failure": 0, "other": 0})
        w[r["conclusion"] if r["conclusion"] in ("success", "failure") else "other"] += 1
    m["levels"] = {k: level(k, m[k]) for k in ("deploy_per_week", "lead_time_h", "cfr", "mttr_h")}
    m["levels"]["lead_time_with_open_h"] = level("lead_time_h", m["lead_time_with_open_h"])
    return m


def hours(h: float | None) -> str:
    if h is None:
        return "—"
    return f"{h:.1f} ч" if h < 48 else f"{h / 24:.0f} дн."


def summary_md(m: dict) -> str:
    L = m["levels"]
    rows = [
        ("Частота развёртываний", f"{m['deployments']} за {m['period']['weeks']} нед. "
         f"({m['deploy_per_week']:.2f}/нед.)", L["deploy_per_week"]),
        ("Время внесения изменений (слитые PR)", hours(m["lead_time_h"]), L["lead_time_h"]),
        ("То же с учётом открытых PR", hours(m["lead_time_with_open_h"]), L["lead_time_with_open_h"]),
        ("Доля неудачных изменений", f"{m['failed_changes']} из {m['changes_main']}"
         + (f" ({m['cfr'] * 100:.0f} %)" if m["cfr"] is not None else ""), L["cfr"]),
        ("Время восстановления", hours(m["mttr_h"]), L["mttr_h"]),
    ]
    out = [f"### DORA: {m['period']['from']} — {m['period']['to']}", "", "| Метрика | Значение | Уровень |",
           "|---|---|---|"]
    out += [f"| {a} | {b} | {c} |" for a, b, c in rows]
    return "\n".join(out)


def draw(m: dict, path: Path) -> None:
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.dates  # noqa: F401
    import matplotlib.pyplot as plt

    fig, axes = plt.subplots(1, 2, figsize=(11, 3.4), dpi=150, gridspec_kw={"width_ratios": [1.6, 1]})
    ax = axes[0]
    start = datetime.fromisoformat(m["period"]["from"])
    end = datetime.fromisoformat(m["period"]["to"])
    rows = [(f"PR #{x['pr']}", x["hours"], x.get("open", False)) for x in m["lead_times"] + m["inflight"]]
    pr_start = {p["pr"]: p for p in m.get("pr_spans", [])}
    for i, (label, _h, is_open) in enumerate(rows):
        span = pr_start[int(label[4:])]
        a, b = datetime.fromisoformat(span["first"]), datetime.fromisoformat(span["last"])
        ax.barh(i, max((b - a).total_seconds() / 86400, 0.6), left=a, height=0.45,
                color="#d03b3b" if is_open else "#2a78d6")
        ax.text(b, i, f"  {'открыт ' if is_open else ''}{hours(_h)}", va="center", fontsize=8)
    y = len(rows)
    for c in m["timeline"]:
        at = datetime.fromisoformat(c["at"])
        ax.scatter(at, y, s=60, color="#0ca30c" if c["ok"] else "#d03b3b", zorder=3)
    ax.set_yticks(range(y + 1), [r[0] for r in rows] + ["коммиты main"])
    ax.set_xlim(start, end + timedelta(days=8))
    ax.set_title("PR: от первого коммита до слияния (красный — ещё открыт); точки — коммиты main",
                 fontsize=9, loc="left")
    ax.xaxis.set_major_formatter(matplotlib.dates.DateFormatter("%d.%m"))
    for s in ("top", "right"):
        ax.spines[s].set_visible(False)
    ax = axes[1]
    names = list(m["runs_by_workflow"])
    succ = [m["runs_by_workflow"][n]["success"] for n in names]
    fail = [m["runs_by_workflow"][n]["failure"] for n in names]
    ax.barh(names, succ, color="#0ca30c", label="успешно")
    ax.barh(names, fail, left=succ, color="#d03b3b", label="упало")
    ax.set_title("Запуски GitHub Actions", fontsize=9, loc="left")
    ax.legend(fontsize=8, frameon=False)
    for s in ("top", "right"):
        ax.spines[s].set_visible(False)
    fig.tight_layout()
    fig.savefig(path)
    plt.close(fig)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--offline", action="store_true", help="пересчитать по сохранённому снимку")
    ap.add_argument("--summary", action="store_true", help="напечатать таблицу Markdown для сводки Actions")
    a = ap.parse_args()
    OUT.mkdir(parents=True, exist_ok=True)
    if a.offline:
        snap = json.loads(SNAPSHOT.read_text(encoding="utf-8"))
    else:
        snap = fetch()
        SNAPSHOT.write_text(json.dumps(snap, ensure_ascii=False, indent=1), encoding="utf-8", newline="\n")
    m = compute(snap)
    if a.summary:
        print(summary_md(m))
        return
    (OUT / "dora.json").write_text(json.dumps(m, ensure_ascii=False, indent=1, default=str), encoding="utf-8",
                                   newline="\n")
    draw(m, OUT / "dora.png")
    print(json.dumps({k: m[k] for k in ("period", "deployments", "deploy_per_week", "lead_time_h",
                                        "lead_time_with_open_h", "cfr", "mttr_h",
                                        "levels", "open_prs")}, ensure_ascii=False, indent=1, default=str))


if __name__ == "__main__":
    sys.exit(main())
