"""Подключение к SQLite и загрузка схемы/демо-данных."""

from __future__ import annotations

import csv
import os
import sqlite3
import threading
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCHEMA = ROOT / "db" / "schema.sql"
SEED_DIR = ROOT / "db" / "seed"
DEFAULT_DB = ROOT / "data" / "praktika.db"

# Порядок важен из-за внешних ключей
SEED_TABLES = ["curators", "staff", "students", "employers", "vacancies", "applications",
               "application_status_history", "practice_reports"]


def db_path() -> Path:
    return Path(os.environ.get("PRAKTIKA_DB", DEFAULT_DB))


def connect(path: Path | str | None = None) -> sqlite3.Connection:
    conn = sqlite3.connect(path or db_path(), check_same_thread=False, timeout=5)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA busy_timeout = 5000")  # запись ждёт до 5 с, а не падает с «database is locked»
    return conn


class ThreadLocalConnection:
    """Своё соединение SQLite на каждый поток сервера.

    Инцидент ЗС 11 (docs/quality/postmortem-2026-11-26.md): одно соединение на все потоки пула FastAPI под
    нагрузкой перемешивало запросы — существующий студент «не находился», вход и каталог отвечали 500.
    Свойства sqlite3.Connection (execute, commit, row_factory…) прозрачно берутся у соединения текущего потока.
    """

    def __init__(self, path: Path | str) -> None:
        self._path = path
        self._local = threading.local()
        first = connect(path)
        first.execute("PRAGMA journal_mode = WAL")  # читатели не ждут писателя
        self._local.conn = first

    def _conn(self) -> sqlite3.Connection:
        conn = getattr(self._local, "conn", None)
        if conn is None:
            conn = self._local.conn = connect(self._path)
        return conn

    def __getattr__(self, name: str):
        return getattr(self._conn(), name)


def init_schema(conn: sqlite3.Connection) -> None:
    """Создаёт недостающие таблицы и колонки; безопасно вызывать на существующей базе."""
    cols = {r[1] for r in conn.execute("PRAGMA table_info(students)")}
    if cols and "consent_at" not in cols:  # база, созданная до ADR-004
        conn.execute("ALTER TABLE students ADD COLUMN consent_at TEXT")
    conn.executescript(SCHEMA.read_text(encoding="utf-8"))


def load_seed(conn: sqlite3.Connection, seed_dir: Path = SEED_DIR) -> dict[str, int]:
    counts = {}
    for table in SEED_TABLES:
        with open(seed_dir / f"{table}.csv", encoding="utf-8", newline="") as f:
            rows = list(csv.DictReader(f))
        if not rows:
            counts[table] = 0
            continue
        cols = list(rows[0])
        conn.executemany(
            f"INSERT INTO {table} ({', '.join(cols)}) VALUES ({', '.join('?' * len(cols))})",
            [[r[c] if r[c] != "" else None for c in cols] for r in rows],
        )
        counts[table] = len(rows)
    conn.commit()
    return counts


def create_database(path: Path | str, seed: bool = True) -> sqlite3.Connection:
    path = Path(path)
    if str(path) != ":memory:":
        path.parent.mkdir(parents=True, exist_ok=True)
        path.unlink(missing_ok=True)
    conn = connect(path)
    init_schema(conn)
    if seed:
        load_seed(conn)
    return conn
