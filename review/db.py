"""SQLite store for the review panel (people, sessions, locks, proposals, pending pushback).

Flask runs as one gunicorn process with a few threads, so SQLite in WAL mode with a
connection per call is enough. Answers are also kept here as an outbox and a fast copy for
the wave screens; Airtable is their record (see ``review.airtable_answers``).
"""

from __future__ import annotations

import sqlite3
import threading
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterator

from review import config

SCHEMA_VERSION = 1

SCHEMA = """
CREATE TABLE IF NOT EXISTS meta (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS people (
    id INTEGER PRIMARY KEY,
    email TEXT NOT NULL UNIQUE,
    name TEXT NOT NULL DEFAULT '',
    role TEXT NOT NULL DEFAULT 'reviewer' CHECK (role IN ('reviewer', 'admin')),
    rule_manager INTEGER NOT NULL DEFAULT 0,
    is_owner INTEGER NOT NULL DEFAULT 0,
    is_uic INTEGER NOT NULL DEFAULT 0,
    status TEXT NOT NULL DEFAULT 'invited' CHECK (status IN ('invited', 'active', 'ended')),
    password_hash TEXT,
    google_sub TEXT UNIQUE,
    signs_in_with TEXT NOT NULL DEFAULT '',
    access_ends TEXT,
    water_on INTEGER,
    invited_by INTEGER REFERENCES people(id),
    invited_at TEXT,
    created_at TEXT NOT NULL,
    last_active_at TEXT,
    ended_at TEXT
);

CREATE TABLE IF NOT EXISTS tokens (
    id INTEGER PRIMARY KEY,
    person_id INTEGER NOT NULL REFERENCES people(id),
    kind TEXT NOT NULL CHECK (kind IN ('invite', 'reset')),
    token_hash TEXT NOT NULL UNIQUE,
    created_at TEXT NOT NULL,
    expires_at TEXT NOT NULL,
    used_at TEXT
);
CREATE INDEX IF NOT EXISTS idx_tokens_person ON tokens(person_id, kind);

CREATE TABLE IF NOT EXISTS sessions (
    id TEXT PRIMARY KEY,
    person_id INTEGER NOT NULL REFERENCES people(id),
    refresh_hash TEXT NOT NULL UNIQUE,
    via TEXT NOT NULL,
    created_at TEXT NOT NULL,
    last_seen_at TEXT NOT NULL,
    expires_at TEXT NOT NULL,
    absolute_expires_at TEXT NOT NULL,
    revoked_at TEXT
);
CREATE INDEX IF NOT EXISTS idx_sessions_person ON sessions(person_id);

CREATE TABLE IF NOT EXISTS rate_events (
    key TEXT NOT NULL,
    at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_rate_key ON rate_events(key, at);

CREATE TABLE IF NOT EXISTS locks (
    item_id TEXT PRIMARY KEY,
    person_id INTEGER NOT NULL REFERENCES people(id),
    acquired_at TEXT NOT NULL,
    heartbeat_at TEXT NOT NULL
);

-- One row per reviewer answer. status: open (draft disagrees, exchange running),
-- pending (recorded while the model was offline), ready (pushback arrived for a pending
-- answer), recorded, reopened (sent back by an approved rule change), undone.
CREATE TABLE IF NOT EXISTS answers (
    id INTEGER PRIMARY KEY,
    item_id TEXT NOT NULL,
    wave TEXT NOT NULL,
    record_id TEXT NOT NULL,
    bill_label TEXT NOT NULL DEFAULT '',
    bill_title TEXT NOT NULL DEFAULT '',
    bill_place TEXT NOT NULL DEFAULT '',
    person_id INTEGER NOT NULL REFERENCES people(id),
    first_answer TEXT NOT NULL,
    final_answer TEXT,
    draft_answer TEXT NOT NULL DEFAULT '',
    why TEXT NOT NULL DEFAULT '',
    exchange TEXT NOT NULL DEFAULT '[]',
    replied INTEGER NOT NULL DEFAULT 0,
    settled TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    airtable_status TEXT NOT NULL DEFAULT 'waiting',
    airtable_record_id TEXT,
    airtable_error TEXT
);
CREATE INDEX IF NOT EXISTS idx_answers_item ON answers(item_id, status);
CREATE INDEX IF NOT EXISTS idx_answers_person ON answers(person_id, status);

-- Calls to UIC's AI model, one at a time (llama-server -np 1).
CREATE TABLE IF NOT EXISTS model_jobs (
    id INTEGER PRIMARY KEY,
    answer_id INTEGER NOT NULL REFERENCES answers(id),
    kind TEXT NOT NULL CHECK (kind IN ('pushback', 'reply')),
    status TEXT NOT NULL CHECK (status IN ('queued', 'running', 'done', 'offline', 'failed')),
    error TEXT,
    created_at TEXT NOT NULL,
    started_at TEXT,
    finished_at TEXT
);
CREATE INDEX IF NOT EXISTS idx_jobs_status ON model_jobs(status, id);

CREATE TABLE IF NOT EXISTS proposals (
    id INTEGER PRIMARY KEY,
    wave TEXT NOT NULL,
    line TEXT NOT NULL CHECK (line IN ('Yes', 'Somewhat', 'No', 'New')),
    line_before TEXT NOT NULL DEFAULT '',
    proposed_text TEXT NOT NULL,
    why TEXT NOT NULL DEFAULT '',
    item_id TEXT NOT NULL DEFAULT '',
    record_id TEXT NOT NULL DEFAULT '',
    bill_label TEXT NOT NULL DEFAULT '',
    bill_title TEXT NOT NULL DEFAULT '',
    bill_place TEXT NOT NULL DEFAULT '',
    quotes TEXT NOT NULL DEFAULT '[]',
    exchange TEXT NOT NULL DEFAULT '[]',
    reviewer_answer TEXT NOT NULL DEFAULT '',
    draft_answer TEXT NOT NULL DEFAULT '',
    proposed_by INTEGER REFERENCES people(id),
    proposed_by_name TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'proposed' CHECK (status IN ('proposed', 'approved', 'rejected')),
    decided_by INTEGER REFERENCES people(id),
    decided_at TEXT,
    final_text TEXT,
    note TEXT NOT NULL DEFAULT '',
    reopened TEXT NOT NULL DEFAULT '[]',
    prompt_status TEXT NOT NULL DEFAULT 'next_release',
    released_label TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS idx_proposals_status ON proposals(status, wave);

-- "Doesn't belong" flags (G1). A reviewer's flag waits for a rule manager; a rule manager's
-- own flag is approved at once. status: waiting (set aside from every wave), deciding (a
-- rule manager's Airtable write is in flight), approved (Pending row set to Rejected),
-- declined (back in its wave), withdrawn (undone before anyone decided).
-- The nightly job skips records with a waiting, deciding or approved flag.
CREATE TABLE IF NOT EXISTS flags (
    id INTEGER PRIMARY KEY,
    record_id TEXT NOT NULL,
    bill_label TEXT NOT NULL DEFAULT '',
    bill_title TEXT NOT NULL DEFAULT '',
    bill_place TEXT NOT NULL DEFAULT '',
    bill_link TEXT NOT NULL DEFAULT '',
    doc_meta TEXT NOT NULL DEFAULT '',
    waves TEXT NOT NULL DEFAULT '[]',
    reason TEXT NOT NULL CHECK (reason IN ('notmmip', 'dup', 'notpolicy')),
    keep TEXT NOT NULL DEFAULT '',
    note TEXT NOT NULL DEFAULT '',
    flagged_by INTEGER REFERENCES people(id),
    flagged_by_name TEXT NOT NULL DEFAULT '',
    direct INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'waiting' CHECK (status IN ('waiting', 'deciding', 'approved', 'declined', 'withdrawn')),
    decided_by INTEGER REFERENCES people(id),
    decided_by_name TEXT NOT NULL DEFAULT '',
    decided_at TEXT,
    airtable_before TEXT NOT NULL DEFAULT '',
    airtable_at TEXT
);
CREATE INDEX IF NOT EXISTS idx_flags_record ON flags(record_id, status);
CREATE UNIQUE INDEX IF NOT EXISTS idx_flags_active ON flags(record_id) WHERE status IN ('waiting', 'deciding', 'approved');

-- Edits to a document's details (G2): State, Name, Categories, Summary, source link. Each
-- row keeps the Pending row's values before and after, so any edit can be traced or undone.
CREATE TABLE IF NOT EXISTS detail_edits (
    id INTEGER PRIMARY KEY,
    record_id TEXT NOT NULL,
    person_id INTEGER REFERENCES people(id),
    person_name TEXT NOT NULL DEFAULT '',
    before TEXT NOT NULL DEFAULT '{}',
    after TEXT NOT NULL DEFAULT '{}',
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_detail_edits_record ON detail_edits(record_id, id);

-- The portal's own actions on the nightly job's results (G3): an explanation fix approved,
-- a parked row sent to try again. The job's files stay its own; this is the portal's record.
CREATE TABLE IF NOT EXISTS nightly_actions (
    id INTEGER PRIMARY KEY,
    night TEXT NOT NULL DEFAULT '',
    record_id TEXT NOT NULL,
    action TEXT NOT NULL CHECK (action IN ('approved', 'try_again', 'review_now')),
    person_id INTEGER REFERENCES people(id),
    person_name TEXT NOT NULL DEFAULT '',
    detail TEXT NOT NULL DEFAULT '{}',
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_nightly_actions ON nightly_actions(night, record_id);

-- The audit trail beyond answers (G7): one row per portal action, the outbox for the
-- "Review Actions" table in Airtable (review/audit.py).
CREATE TABLE IF NOT EXISTS audit_log (
    id INTEGER PRIMARY KEY,
    kind TEXT NOT NULL,
    record_id TEXT NOT NULL DEFAULT '',
    person_id INTEGER REFERENCES people(id),
    person_name TEXT NOT NULL DEFAULT '',
    person_email TEXT NOT NULL DEFAULT '',
    bill TEXT NOT NULL DEFAULT '',
    title TEXT NOT NULL DEFAULT '',
    why TEXT NOT NULL DEFAULT '',
    before TEXT NOT NULL DEFAULT '',
    after TEXT NOT NULL DEFAULT '',
    ref TEXT NOT NULL DEFAULT '',
    night TEXT NOT NULL DEFAULT '',
    backup TEXT NOT NULL DEFAULT '',
    local INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL,
    airtable_status TEXT NOT NULL DEFAULT 'waiting',
    airtable_record_id TEXT,
    airtable_error TEXT,
    airtable_attempts INTEGER NOT NULL DEFAULT 0,
    airtable_next_try TEXT
);
CREATE INDEX IF NOT EXISTS idx_audit_status ON audit_log(airtable_status, id);

-- Published (G8, G5): "looks right" marks and send-backs of live records. record_key is the
-- Pending record id from the night (or the live id); live_id is the Main v3 record.
CREATE TABLE IF NOT EXISTS published_marks (
    id INTEGER PRIMARY KEY,
    record_key TEXT NOT NULL,
    live_id TEXT NOT NULL DEFAULT '',
    action TEXT NOT NULL CHECK (action IN ('looked_right', 'send_back')),
    person_id INTEGER REFERENCES people(id),
    person_name TEXT NOT NULL DEFAULT '',
    before_status TEXT NOT NULL DEFAULT '',
    note TEXT NOT NULL DEFAULT '',
    url TEXT NOT NULL DEFAULT '',
    pending_id TEXT NOT NULL DEFAULT '',
    request_id TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_published_marks ON published_marks(record_key, action);
"""

_init_lock = threading.Lock()
_initialized: set[str] = set()


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def iso(dt: datetime | None = None) -> str:
    return (dt or utc_now()).astimezone(timezone.utc).isoformat(timespec="seconds")


def parse_iso(raw: str | None) -> datetime | None:
    if not raw:
        return None
    try:
        dt = datetime.fromisoformat(raw)
    except ValueError:
        return None
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def _connect(path: Path) -> sqlite3.Connection:
    conn = sqlite3.connect(path, timeout=10, isolation_level=None)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA busy_timeout = 10000")
    return conn


def _migrate(conn: sqlite3.Connection) -> None:
    """Columns added after a database was first created."""
    # Outbox retries (G7, review/outbox.py) on answers and the audit trail's newer columns.
    ans_cols = {r[1] for r in conn.execute("PRAGMA table_info(answers)")}
    if "airtable_attempts" not in ans_cols:
        conn.execute("ALTER TABLE answers ADD COLUMN airtable_attempts INTEGER NOT NULL DEFAULT 0")
    if "airtable_next_try" not in ans_cols:
        conn.execute("ALTER TABLE answers ADD COLUMN airtable_next_try TEXT")
    pm_cols = {r[1] for r in conn.execute("PRAGMA table_info(published_marks)")}
    for col in ("url", "pending_id", "request_id"):  # G5 follow-up: the row it came back as, and its Review now
        if pm_cols and col not in pm_cols:
            conn.execute(f"ALTER TABLE published_marks ADD COLUMN {col} TEXT NOT NULL DEFAULT ''")
    audit_cols = {r[1] for r in conn.execute("PRAGMA table_info(audit_log)")}
    for col, ddl in (
        ("ref", "TEXT NOT NULL DEFAULT ''"), ("night", "TEXT NOT NULL DEFAULT ''"), ("backup", "TEXT NOT NULL DEFAULT ''"),
        ("local", "INTEGER NOT NULL DEFAULT 0"), ("airtable_attempts", "INTEGER NOT NULL DEFAULT 0"), ("airtable_next_try", "TEXT"),
    ):
        if audit_cols and col not in audit_cols:
            conn.execute(f"ALTER TABLE audit_log ADD COLUMN {col} {ddl}")
    cols = {r[1] for r in conn.execute("PRAGMA table_info(people)")}
    if "is_owner" not in cols:
        conn.execute("ALTER TABLE people ADD COLUMN is_owner INTEGER NOT NULL DEFAULT 0")
    # nightly_actions gained 'review_now' (G4): rebuild a table made with the older CHECK.
    na = conn.execute("SELECT sql FROM sqlite_master WHERE type = 'table' AND name = 'nightly_actions'").fetchone()
    if na and "review_now" not in (na[0] or ""):
        conn.executescript(
            """
            ALTER TABLE nightly_actions RENAME TO nightly_actions_old;
            CREATE TABLE nightly_actions (
                id INTEGER PRIMARY KEY,
                night TEXT NOT NULL DEFAULT '',
                record_id TEXT NOT NULL,
                action TEXT NOT NULL CHECK (action IN ('approved', 'try_again', 'review_now')),
                person_id INTEGER REFERENCES people(id),
                person_name TEXT NOT NULL DEFAULT '',
                detail TEXT NOT NULL DEFAULT '{}',
                created_at TEXT NOT NULL
            );
            INSERT INTO nightly_actions SELECT * FROM nightly_actions_old;
            DROP TABLE nightly_actions_old;
            CREATE INDEX IF NOT EXISTS idx_nightly_actions ON nightly_actions(night, record_id);
            """
        )
    job_cols = {r[1] for r in conn.execute("PRAGMA table_info(model_jobs)")}
    if "via" not in job_cols:  # 'claude' while the Mac runner has it
        conn.execute("ALTER TABLE model_jobs ADD COLUMN via TEXT")
    if "fallback" not in job_cols:  # 1: Claude didn't answer; Qwen takes it
        conn.execute("ALTER TABLE model_jobs ADD COLUMN fallback INTEGER NOT NULL DEFAULT 0")


def init(path: Path | None = None) -> Path:
    path = path or config.db_path()
    key = str(path.resolve()) if path.exists() else str(path)
    if key in _initialized and path.exists():
        return path
    with _init_lock:
        path.parent.mkdir(parents=True, exist_ok=True)
        conn = _connect(path)
        try:
            conn.execute("PRAGMA journal_mode = WAL")
            conn.executescript(SCHEMA)
            _migrate(conn)
            conn.execute(
                "INSERT OR IGNORE INTO meta(key, value) VALUES ('schema_version', ?)",
                (str(SCHEMA_VERSION),),
            )
        finally:
            conn.close()
        try:
            path.chmod(0o600)
        except OSError:
            pass
        _initialized.add(str(path.resolve()))
    return path


@contextmanager
def connect(path: Path | None = None) -> Iterator[sqlite3.Connection]:
    path = init(path)
    conn = _connect(path)
    try:
        yield conn
    finally:
        conn.close()


@contextmanager
def transaction(path: Path | None = None) -> Iterator[sqlite3.Connection]:
    """BEGIN IMMEDIATE so two threads can't both take the same lock or token."""
    with connect(path) as conn:
        conn.execute("BEGIN IMMEDIATE")
        try:
            yield conn
        except BaseException:
            conn.execute("ROLLBACK")
            raise
        conn.execute("COMMIT")


def row(conn: sqlite3.Connection, sql: str, args: tuple = ()) -> dict[str, Any] | None:
    found = conn.execute(sql, args).fetchone()
    return dict(found) if found else None


def rows(conn: sqlite3.Connection, sql: str, args: tuple = ()) -> list[dict[str, Any]]:
    return [dict(r) for r in conn.execute(sql, args).fetchall()]


def backup(dest_dir: Path, *, keep: int | None = None, path: Path | None = None) -> Path:
    """Online snapshot (safe while Flask is writing) to ``dest_dir/review-<stamp>.db``."""
    src_path = init(path)
    dest_dir.mkdir(parents=True, exist_ok=True)
    dest = dest_dir / f"review-{utc_now().strftime('%Y%m%d-%H%M%S')}.db"
    src = _connect(src_path)
    try:
        out = sqlite3.connect(dest)
        try:
            src.backup(out)
        finally:
            out.close()
    finally:
        src.close()
    try:
        dest.chmod(0o600)
    except OSError:
        pass
    snapshots = sorted(dest_dir.glob("review-*.db"))
    for old in snapshots[: max(0, len(snapshots) - (keep or config.backup_keep()))]:
        old.unlink(missing_ok=True)
    return dest
