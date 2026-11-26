"""ЗС 9: метрики потока по реальным данным трекера (GitHub Issues): CFD, throughput, время цикла, узкое место.

Колонка задачи восстанавливается по событиям меток status:* (docs/flow/workflow.yaml), «Готово» — закрытие.
Ответы API сохраняются в docs/flow/flow-snapshot.json — пересчёт без сети: --offline.
Эпики и PR не считаются — только истории, задачи, спайки и дефекты.

Запуск: python scripts/flow_metrics.py [--offline] [--from 2026-11-27 --to 2026-12-10]
"""

from __future__ import annotations

import argparse
import json
import math
import os
import statistics
import urllib.request
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "docs" / "flow"
SNAPSHOT = OUT / "flow-snapshot.json"
REPO = os.environ.get("GITHUB_REPOSITORY", "Nurkeeeen/praktika-project")
WF = yaml.safe_load((OUT / "workflow.yaml").read_text(encoding="utf-8"))
COLS = [c["id"] for c in WF["columns"]]
LABEL2COL = {c["label"]: c["id"] for c in WF["columns"] if c["label"] and c["label"] != "closed"}


def get(path: str) -> list:
    headers = {"User-Agent": "praktika-flow", "Accept": "application/vnd.github+json"}
    if os.environ.get("GITHUB_TOKEN"):
        headers["Authorization"] = "Bearer " + os.environ["GITHUB_TOKEN"]
    items, page = [], 1
    while True:
        url = f"https://api.github.com/repos/{REPO}/{path}{'&' if '?' in path else '?'}per_page=100&page={page}"
        with urllib.request.urlopen(urllib.request.Request(url, headers=headers), timeout=30) as r:
            batch = json.load(r)
        items += batch
        if len(batch) < 100:
            return items
        page += 1


def fetch() -> dict:
    issues = [i for i in get("issues?state=all") if "pull_request" not in i]
    events = get("issues/events?")
    return {
        "repo": REPO, "fetched_at": datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "issues": [{"number": i["number"], "title": i["title"], "state": i["state"], "created_at": i["created_at"],
                    "closed_at": i["closed_at"], "labels": [lb["name"] for lb in i["labels"]]} for i in issues],
        "events": [{"issue": e["issue"]["number"], "event": e["event"], "at": e["created_at"],
                    "label": (e.get("label") or {}).get("name")} for e in events
                   if e["event"] in ("labeled", "unlabeled", "closed", "reopened")
                   and "pull_request" not in e["issue"]],
    }


def ts(s: str) -> datetime:
    return datetime.strptime(s, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=UTC)


def work_items(snap: dict) -> list[dict]:
    return [i for i in snap["issues"] if "type:epic" not in i["labels"]]


def timeline(issue: dict, events: list[dict]) -> list[tuple[datetime, str]]:
    """[(время, колонка)] — смены колонки задачи по событиям."""
    out = [(ts(issue["created_at"]), "backlog")]
    status: set[str] = set()
    for e in sorted((e for e in events if e["issue"] == issue["number"]), key=lambda e: e["at"]):
        if e["event"] == "labeled" and e["label"] in LABEL2COL:
            status.add(e["label"])
        elif e["event"] == "unlabeled" and e["label"] in LABEL2COL:
            status.discard(e["label"])
        if e["event"] == "closed":
            col = "done"
        else:
            col = max((LABEL2COL[s] for s in status), key=COLS.index, default="backlog")
        if out[-1][1] != col:
            out.append((ts(e["at"]), col))
    if issue["state"] == "closed" and out[-1][1] != "done" and issue["closed_at"]:
        out.append((ts(issue["closed_at"]), "done"))
    return out


def column_at(tl: list[tuple[datetime, str]], moment: datetime) -> str | None:
    col = None
    for t, c in tl:
        if t <= moment:
            col = c
    return col


def p85(xs: list[float]) -> float | None:
    if not xs:
        return None
    s = sorted(xs)
    return s[min(len(s) - 1, math.ceil(0.85 * len(s)) - 1)]


def compute(snap: dict, start: date | None = None, end: date | None = None) -> dict:
    items = work_items(snap)
    tls = {i["number"]: timeline(i, snap["events"]) for i in items}
    end = end or ts(snap["fetched_at"]).date()
    start = start or min(ts(i["created_at"]).date() for i in items)
    days = [start + timedelta(d) for d in range((end - start).days + 1)]
    cfd = {c: [] for c in COLS}
    for d in days:
        moment = datetime.combine(d, datetime.max.time(), UTC)
        cols = [column_at(tl, moment) for tl in tls.values()]
        for c in COLS:
            cfd[c].append(sum(x == c for x in cols))

    cycle, lead, done_dates = [], [], []
    for i in items:
        tl = tls[i["number"]]
        done = next((t for t, c in tl if c == "done"), None)
        if not done:
            continue
        done_dates.append(done.date())
        lead.append((done - tl[0][0]).total_seconds() / 86400)
        started = next((t for t, c in tl if c == "in_progress"), None)
        if started:
            cycle.append((done - started).total_seconds() / 86400)
    weeks: dict[str, int] = {}
    d = start - timedelta(start.weekday())
    while d <= end:
        weeks[d.isoformat()] = sum(d <= x < d + timedelta(7) and start <= x <= end for x in done_dates)
        d += timedelta(7)

    # время в колонке (дни) по всем задачам — где задачи «стоят» дольше всего
    dwell: dict[str, list[float]] = {c: [] for c in COLS if c != "done"}
    now = datetime.combine(end, datetime.max.time(), UTC)
    for tl in tls.values():
        for (t, c), nxt in zip(tl, tl[1:] + [(now, None)], strict=True):
            if c in dwell:
                dwell[c].append((nxt[0] - t).total_seconds() / 86400)
    wip_cols = [c for c in WF["columns"] if c["wip"]]
    over = {c["id"]: sum(v > c["wip"] for v in cfd[c["id"]]) for c in wip_cols}
    avg_dwell = {c: (statistics.mean(v) if v else 0) for c, v in dwell.items()}
    bottleneck = max(avg_dwell, key=avg_dwell.get) if avg_dwell else None
    return {
        "period": {"from": start.isoformat(), "to": end.isoformat()},
        "items": len(items), "done": len(done_dates),
        "throughput_per_week": weeks,
        "throughput_avg": statistics.mean(weeks.values()) if weeks else 0,
        "cycle_time_days": {"n": len(cycle), "mean": statistics.mean(cycle) if cycle else None, "p85": p85(cycle)},
        "lead_time_days": {"n": len(lead), "mean": statistics.mean(lead) if lead else None, "p85": p85(lead)},
        "wip_now": {c: cfd[c][-1] for c in COLS},
        "wip_limit_exceeded_days": over,
        "avg_days_in_column": {c: round(v, 1) for c, v in avg_dwell.items()},
        "bottleneck": bottleneck,
        "status_events": sum(e["label"] in LABEL2COL for e in snap["events"] if e["event"] in ("labeled", "unlabeled")),
        "cfd": {"days": [d.isoformat() for d in days], **cfd},
    }


def draw_cfd(m: dict, path: Path, title: str) -> None:
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.dates as mdates
    import matplotlib.pyplot as plt

    days = [datetime.fromisoformat(d) for d in m["cfd"]["days"]]
    names = {c["id"]: c["name"] for c in WF["columns"]}
    colors = {"done": "#0ca30c", "review": "#8a5cf5", "in_progress": "#2a78d6", "ready": "#f5a524",
              "backlog": "#c9c6bd"}
    order = ["done", "review", "in_progress", "ready", "backlog"]  # снизу вверх, как принято в CFD
    fig, ax = plt.subplots(figsize=(9, 3.6), dpi=150)
    ax.stackplot(days, *[m["cfd"][c] for c in order], labels=[names[c] for c in order],
                 colors=[colors[c] for c in order], alpha=0.9)
    ax.set_title(title, fontsize=10, loc="left")
    ax.set_ylabel("задач")
    ax.xaxis.set_major_formatter(mdates.DateFormatter("%d.%m"))
    ax.legend(loc="upper left", fontsize=8, frameon=False, ncol=5)
    ax.set_ylim(0, max(m["items"], 1) * 1.25)
    for s in ("top", "right"):
        ax.spines[s].set_visible(False)
    fig.tight_layout()
    fig.savefig(path)
    plt.close(fig)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--offline", action="store_true")
    ap.add_argument("--from", dest="start", type=date.fromisoformat)
    ap.add_argument("--to", dest="end", type=date.fromisoformat)
    ap.add_argument("--name", default="baseline", help="имя выгрузки: baseline, sprint1, sprint2")
    a = ap.parse_args()
    if a.offline:
        snap = json.loads(SNAPSHOT.read_text(encoding="utf-8"))
    else:
        snap = fetch()
        SNAPSHOT.write_text(json.dumps(snap, ensure_ascii=False, indent=1), encoding="utf-8", newline="\n")
    m = compute(snap, a.start, a.end)
    m["snapshot"] = snap["fetched_at"]
    (OUT / f"flow-{a.name}.json").write_text(json.dumps(m, ensure_ascii=False, indent=1), encoding="utf-8",
                                             newline="\n")
    draw_cfd(m, OUT / f"cfd-{a.name}.png", f"CFD по GitHub Issues: {m['period']['from']} — {m['period']['to']}")
    print(json.dumps({k: v for k, v in m.items() if k != "cfd"}, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
