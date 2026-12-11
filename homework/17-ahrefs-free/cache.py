# -*- coding: utf-8 -*-
"""Кэш DR и локальная копия топ-1М.

Две таблицы в одной базе, и они не дублируют друг друга:

    dr           что мы спрашивали поштучно, с датой ответа
    top_domains  выгруженный целиком топ-миллион по DR

Порядок поиска — сперва свежий поштучный ответ, потом топ-1М, и только
потом сеть. Именно в таком: поштучный ответ точнее, он про конкретный
домен и на конкретную дату, тогда как топ-1М — срез, снятый в день
выгрузки, и к следующему месяцу расходится с текущим DR.
"""
from __future__ import annotations

import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path

from paths import DR_TTL_DAYS, db_file
from client import DR_VERSION

SCHEMA = """
CREATE TABLE IF NOT EXISTS dr (
    domain     TEXT PRIMARY KEY,
    dr         REAL NOT NULL,
    checked_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS top_domains (
    domain TEXT PRIMARY KEY,
    dr     REAL NOT NULL,
    rank   INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_top_rank ON top_domains(rank);
CREATE TABLE IF NOT EXISTS meta (
    key   TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
"""


def now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def connect(path: Path | None = None) -> sqlite3.Connection:
    conn = sqlite3.connect(path or db_file())
    conn.row_factory = sqlite3.Row
    conn.executescript(SCHEMA)
    if 'version' not in {row[1] for row in conn.execute('PRAGMA table_info(dr)')}:
        conn.execute('ALTER TABLE dr ADD COLUMN version TEXT')
        conn.commit()
    return conn


def get_fresh(conn: sqlite3.Connection, domain: str,
              ttl_days: int = DR_TTL_DAYS) -> float | None:
    """Поштучный ответ, если он не протух."""
    row = conn.execute(
        "SELECT dr, checked_at FROM dr WHERE domain = ? AND version = ?", (domain,DR_VERSION)
    ).fetchone()
    if not row:
        return None
    try:
        checked = datetime.fromisoformat(row["checked_at"])
    except ValueError:
        return None
    if checked.tzinfo is None:
        checked = checked.replace(tzinfo=timezone.utc)
    if checked > datetime.now(timezone.utc) or datetime.now(timezone.utc) - checked > timedelta(days=ttl_days):
        return None
    return float(row["dr"])


def get_top(conn: sqlite3.Connection, domain: str) -> tuple[float, int] | None:
    row = conn.execute(
        "SELECT dr, rank FROM top_domains WHERE domain = ?", (domain,)
    ).fetchone()
    return (float(row["dr"]), int(row["rank"])) if row else None


def put(conn: sqlite3.Connection, domain: str, dr: float) -> None:
    conn.execute(
        "INSERT INTO dr(domain, dr, checked_at, version) VALUES(?,?,?,?) "
        "ON CONFLICT(domain) DO UPDATE SET dr=excluded.dr, "
        "checked_at=excluded.checked_at, version=excluded.version",
        (domain, dr, now_iso(),DR_VERSION),
    )
    conn.commit()


def put_top(conn: sqlite3.Connection, rows: list[dict]) -> int:
    conn.executemany(
        "INSERT INTO top_domains(domain, dr, rank) VALUES(?,?,?) "
        "ON CONFLICT(domain) DO UPDATE SET dr=excluded.dr, rank=excluded.rank",
        [(r["domain"], float(r["domain_rating"]), int(r["rank"])) for r in rows],
    )
    conn.commit()
    return len(rows)


def set_meta(conn: sqlite3.Connection, key: str, value: str) -> None:
    conn.execute(
        "INSERT INTO meta(key, value) VALUES(?,?) "
        "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
        (key, value),
    )
    conn.commit()


def get_meta(conn: sqlite3.Connection, key: str) -> str | None:
    row = conn.execute("SELECT value FROM meta WHERE key = ?", (key,)).fetchone()
    return row["value"] if row else None


def stats(conn: sqlite3.Connection) -> dict:
    cached = conn.execute("SELECT COUNT(*) c FROM dr").fetchone()["c"]
    top = conn.execute("SELECT COUNT(*) c FROM top_domains").fetchone()["c"]
    worst = conn.execute(
        "SELECT MIN(dr) m FROM top_domains"
    ).fetchone()["m"]
    return {
        "cached": cached,
        "top_rows": top,
        "top_min_dr": worst,
        "top_synced_at": get_meta(conn, "top_synced_at"),
    }
