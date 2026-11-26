"""ЗС 10: собирает архив релиза системы «Практика» — то, что ИТ-отдел разворачивает на сервере.

В архив входят только файлы, нужные для работы: app/, db/ (схемы и демо-данные), requirements, README, runbook.
Рядом кладётся SHA256SUMS — по нему ИТ-отдел проверяет, что архив не изменён (чек-лист релиза).

Запуск: python scripts/build_release.py [--lock requirements.lock] [--out dist]
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import subprocess
import tomllib
import zipfile
from datetime import UTC, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
INCLUDE = ["app", "db/schema.sql", "db/schema.postgres.sql", "db/seed", "requirements.txt", "README.md", "LICENSE",
           "docs/quality/runbook.md", "docs/delivery/release-plan.md"]
SKIP = {"__pycache__", ".pytest_cache"}


def version() -> str:
    return tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["project"]["version"]


def git_sha() -> str:
    sha = os.environ.get("GITHUB_SHA")
    if sha:
        return sha
    try:
        return subprocess.run(["git", "rev-parse", "HEAD"], cwd=ROOT, capture_output=True, text=True,
                              check=True).stdout.strip()
    except (OSError, subprocess.CalledProcessError):
        return "unknown"


def files() -> list[Path]:
    out = []
    for item in INCLUDE:
        p = ROOT / item
        if p.is_file():
            out.append(p)
        elif p.is_dir():
            out += [f for f in sorted(p.rglob("*")) if f.is_file() and not SKIP & set(f.parts)]
    return out


def build(out_dir: Path, lock: Path | None = None) -> Path:
    out_dir.mkdir(parents=True, exist_ok=True)
    sha = git_sha()
    name = f"praktika-{version()}-{sha[:7]}"
    archive = out_dir / f"{name}.zip"
    manifest = {"name": "praktika", "version": version(), "commit": sha,
                "built_at": datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"), "files": []}
    # фиксированная дата внутри zip — одинаковые исходники дают одинаковый архив
    stamp = (2026, 1, 1, 0, 0, 0)
    with zipfile.ZipFile(archive, "w", zipfile.ZIP_DEFLATED) as z:
        for f in files():
            rel = f.relative_to(ROOT).as_posix()
            data = f.read_bytes()
            z.writestr(zipfile.ZipInfo(f"{name}/{rel}", stamp), data)
            manifest["files"].append({"path": rel, "sha256": hashlib.sha256(data).hexdigest()})
        if lock and lock.exists():
            z.writestr(zipfile.ZipInfo(f"{name}/requirements.lock", stamp), lock.read_bytes())
        z.writestr(zipfile.ZipInfo(f"{name}/MANIFEST.json", stamp),
                   json.dumps(manifest, ensure_ascii=False, indent=2))
    digest = hashlib.sha256(archive.read_bytes()).hexdigest()
    (out_dir / "SHA256SUMS").write_text(f"{digest}  {archive.name}\n", encoding="utf-8", newline="\n")
    print(f"{archive} ({archive.stat().st_size // 1024} КБ, {len(manifest['files'])} файлов)\nsha256 {digest}")
    return archive


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--lock", type=Path)
    ap.add_argument("--out", type=Path, default=ROOT / "dist")
    a = ap.parse_args()
    build(a.out, a.lock)
