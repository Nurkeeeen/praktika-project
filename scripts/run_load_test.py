"""ЗС 11: поднимает сервер на временной демо-базе, гоняет Locust без интерфейса и проверяет NFR-01.

Результат: docs/quality/load/ (CSV Locust + summary.json). Сервер запускается в отдельном процессе uvicorn с
одним рабочим процессом — как на минимальном VPS из ЛЗ 8.
Запуск: python scripts/run_load_test.py [--users 50] [--time 120]
"""

from __future__ import annotations

import argparse
import csv
import json
import os
import subprocess
import sys
import tempfile
import time
import urllib.request
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "docs" / "quality" / "load"
P95_LIMIT_MS = 800  # NFR-01


def wait_up(url: str, timeout: float = 30) -> None:
    end = time.time() + timeout
    while time.time() < end:
        try:
            urllib.request.urlopen(url + "/health", timeout=2)
            return
        except OSError:
            time.sleep(0.3)
    raise RuntimeError("сервер не поднялся")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--users", type=int, default=50)
    ap.add_argument("--time", type=int, default=120)
    ap.add_argument("--port", type=int, default=8765)
    a = ap.parse_args()
    OUT.mkdir(parents=True, exist_ok=True)
    tmp = Path(tempfile.mkdtemp())
    url = f"http://127.0.0.1:{a.port}"
    sys.path.insert(0, str(ROOT))
    from app import db

    db.create_database(tmp / "load.db").close()
    env = {**os.environ, "PRAKTIKA_DB": str(tmp / "load.db"), "PRAKTIKA_DEMO": "1"}
    server = subprocess.Popen(
        [sys.executable, "-c", "import sys, uvicorn; sys.path.insert(0, sys.argv[1]); from app.main import create_app;"
         "uvicorn.run(create_app(sys.argv[2]), host='127.0.0.1', port=int(sys.argv[3]), log_level='warning')",
         str(ROOT), str(tmp / "load.db"), str(a.port)], env=env)
    try:
        wait_up(url)
        subprocess.run([sys.executable, "-m", "locust", "-f", str(ROOT / "load" / "locustfile.py"), "--headless",
                        "-u", str(a.users), "-r", "10", "-t", f"{a.time}s", "-H", url,
                        "--csv", str(OUT / "nfr01"), "--only-summary"], check=False,
                       env={**os.environ, "PYTHONUTF8": "1"})
    finally:
        server.terminate()
        server.wait(10)

    with open(OUT / "nfr01_stats.csv", encoding="utf-8") as f:
        rows = list(csv.DictReader(f))
    total = next(r for r in rows if r["Name"] == "Aggregated")
    per = {r["Name"]: {"requests": int(r["Request Count"]), "failures": int(r["Failure Count"]),
                       "p50_ms": float(r["50%"]), "p95_ms": float(r["95%"]), "max_ms": float(r["Max Response Time"])}
           for r in rows if r["Name"] != "Aggregated"}
    summary = {
        "date": date.today().isoformat(), "users": a.users, "duration_s": a.time,
        "environment": "локальный ПК, uvicorn 1 процесс, SQLite, демо-база (40 студентов, 24 вакансии)",
        "requests": int(total["Request Count"]), "failures": int(total["Failure Count"]),
        "rps": round(float(total["Requests/s"]), 1), "p50_ms": float(total["50%"]), "p95_ms": float(total["95%"]),
        "p99_ms": float(total["99%"]), "max_ms": float(total["Max Response Time"]),
        "nfr01_limit_ms": P95_LIMIT_MS, "by_request": per,
    }
    summary["nfr01_passed"] = summary["p95_ms"] <= P95_LIMIT_MS and summary["failures"] == 0
    (OUT / "summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8",
                                      newline="\n")
    print(json.dumps({k: v for k, v in summary.items() if k != "by_request"}, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
