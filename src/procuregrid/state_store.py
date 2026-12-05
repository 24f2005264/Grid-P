"""
SQLite-backed state store: jobs, sources, steps, findings, events.
Append-only audit trail. Thread-safe via connection per call.
"""
from __future__ import annotations

import json
import sqlite3
import threading
from datetime import datetime
from pathlib import Path
from typing import Any

DB_PATH = Path(__file__).parent.parent.parent / "data" / "procuregrid.db"
_lock = threading.Lock()


def _connect() -> sqlite3.Connection:
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(DB_PATH), check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA foreign_keys=ON")
    return conn


def init_db() -> None:
    with _lock, _connect() as conn:
        conn.executescript("""
        CREATE TABLE IF NOT EXISTS jobs (
            job_id      TEXT PRIMARY KEY,
            goal        TEXT NOT NULL,
            project     TEXT NOT NULL,   -- JSON
            status      TEXT NOT NULL DEFAULT 'pending',
            source_ids  TEXT NOT NULL,   -- JSON array
            created_at  TEXT NOT NULL,
            updated_at  TEXT NOT NULL,
            error       TEXT
        );

        CREATE TABLE IF NOT EXISTS sources (
            source_id        TEXT PRIMARY KEY,
            job_id           TEXT NOT NULL,
            filename         TEXT NOT NULL,
            file_hash        TEXT NOT NULL,
            source_type      TEXT NOT NULL,
            page_count       INTEGER,
            extraction_status TEXT NOT NULL DEFAULT 'pending',
            provenance       TEXT NOT NULL DEFAULT 'synthetic',
            registered_at    TEXT NOT NULL,
            content_text     TEXT,
            FOREIGN KEY (job_id) REFERENCES jobs(job_id)
        );

        CREATE TABLE IF NOT EXISTS steps (
            step_id      TEXT PRIMARY KEY,
            job_id       TEXT NOT NULL,
            specialist   TEXT NOT NULL,
            version      TEXT NOT NULL DEFAULT '1.0.0',
            status       TEXT NOT NULL DEFAULT 'pending',
            input_hash   TEXT,
            output_json  TEXT,
            retry_count  INTEGER NOT NULL DEFAULT 0,
            created_at   TEXT NOT NULL,
            completed_at TEXT,
            FOREIGN KEY (job_id) REFERENCES jobs(job_id)
        );

        CREATE TABLE IF NOT EXISTS findings (
            finding_id  TEXT PRIMARY KEY,
            job_id      TEXT NOT NULL,
            specialist  TEXT NOT NULL,
            claim       TEXT NOT NULL,
            severity    TEXT NOT NULL,
            confidence  REAL NOT NULL,
            citations   TEXT NOT NULL,  -- JSON
            review_flag INTEGER NOT NULL DEFAULT 0,
            created_at  TEXT NOT NULL,
            FOREIGN KEY (job_id) REFERENCES jobs(job_id)
        );

        CREATE TABLE IF NOT EXISTS events (
            id          INTEGER PRIMARY KEY AUTOINCREMENT,
            job_id      TEXT,
            event_type  TEXT NOT NULL,
            payload     TEXT,           -- JSON
            created_at  TEXT NOT NULL
        );
        """)


# ---------------------------------------------------------------------------
# Job helpers
# ---------------------------------------------------------------------------

def upsert_job(job_id: str, goal: str, project: dict, status: str,
               source_ids: list[str], error: str | None = None) -> None:
    now = datetime.utcnow().isoformat()
    with _lock, _connect() as conn:
        conn.execute("""
            INSERT INTO jobs (job_id, goal, project, status, source_ids, created_at, updated_at, error)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(job_id) DO UPDATE SET
                status = excluded.status,
                updated_at = excluded.updated_at,
                error = excluded.error
        """, (job_id, goal, json.dumps(project), status,
               json.dumps(source_ids), now, now, error))


def get_job(job_id: str) -> dict | None:
    with _connect() as conn:
        row = conn.execute("SELECT * FROM jobs WHERE job_id = ?", (job_id,)).fetchone()
        return dict(row) if row else None


# ---------------------------------------------------------------------------
# Source helpers
# ---------------------------------------------------------------------------

def register_source(job_id: str, source_id: str, filename: str, file_hash: str,
                    source_type: str, content_text: str = "",
                    page_count: int | None = None) -> None:
    now = datetime.utcnow().isoformat()
    with _lock, _connect() as conn:
        conn.execute("""
            INSERT OR REPLACE INTO sources
              (source_id, job_id, filename, file_hash, source_type, page_count,
               extraction_status, registered_at, content_text)
            VALUES (?, ?, ?, ?, ?, ?, 'extracted', ?, ?)
        """, (source_id, job_id, filename, file_hash, source_type,
               page_count, now, content_text))


def get_source(source_id: str) -> dict | None:
    with _connect() as conn:
        row = conn.execute("SELECT * FROM sources WHERE source_id = ?", (source_id,)).fetchone()
        return dict(row) if row else None


def list_sources_for_job(job_id: str) -> list[dict]:
    with _connect() as conn:
        rows = conn.execute("SELECT * FROM sources WHERE job_id = ?", (job_id,)).fetchall()
        return [dict(r) for r in rows]


# ---------------------------------------------------------------------------
# Step helpers
# ---------------------------------------------------------------------------

def upsert_step(step_id: str, job_id: str, specialist: str, status: str,
                input_hash: str | None = None, output_json: str | None = None,
                retry_count: int = 0) -> None:
    now = datetime.utcnow().isoformat()
    completed_at = now if status in ("completed", "failed") else None
    with _lock, _connect() as conn:
        conn.execute("""
            INSERT INTO steps
              (step_id, job_id, specialist, status, input_hash, output_json, retry_count, created_at, completed_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(step_id) DO UPDATE SET
                status = excluded.status,
                output_json = excluded.output_json,
                retry_count = excluded.retry_count,
                completed_at = excluded.completed_at
        """, (step_id, job_id, specialist, status, input_hash,
               output_json, retry_count, now, completed_at))


def get_step(step_id: str) -> dict | None:
    with _connect() as conn:
        row = conn.execute("SELECT * FROM steps WHERE step_id = ?", (step_id,)).fetchone()
        return dict(row) if row else None


# ---------------------------------------------------------------------------
# Finding helpers
# ---------------------------------------------------------------------------

def save_finding(job_id: str, finding_id: str, specialist: str, claim: str,
                 severity: str, confidence: float, citations: list[dict],
                 review_flag: bool = False) -> None:
    now = datetime.utcnow().isoformat()
    with _lock, _connect() as conn:
        conn.execute("""
            INSERT OR REPLACE INTO findings
              (finding_id, job_id, specialist, claim, severity, confidence, citations, review_flag, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
        """, (finding_id, job_id, specialist, claim, severity, confidence,
               json.dumps(citations), int(review_flag), now))


# ---------------------------------------------------------------------------
# Event log (append-only)
# ---------------------------------------------------------------------------

def log_event(job_id: str | None, event_type: str, payload: Any = None) -> None:
    now = datetime.utcnow().isoformat()
    with _lock, _connect() as conn:
        conn.execute("""
            INSERT INTO events (job_id, event_type, payload, created_at)
            VALUES (?, ?, ?, ?)
        """, (job_id, event_type, json.dumps(payload) if payload is not None else None, now))


def get_events(job_id: str) -> list[dict]:
    with _connect() as conn:
        rows = conn.execute(
            "SELECT * FROM events WHERE job_id = ? ORDER BY id", (job_id,)
        ).fetchall()
        return [dict(r) for r in rows]
