"""The audit trail for the portal's actions beyond answers (G7): flags and their decisions (G1),
detail edits (G2), explanation approvals and requests to the nightly job (G3, G4), send-backs
(G5). Answers themselves go to "Review Answers" (``airtable_answers``); actions go to "Review
Actions" (``REVIEW_AIRTABLE_ACTIONS_TABLE``), one row per action.

The local ``audit_log`` table is the outbox: every action is written there in the request that
does it (detail edits and nightly actions in the action's own transaction; flag events right
after theirs), and rows wait until Airtable accepts them, so an outage or a missing table loses
nothing (review/outbox.py retries, with backoff). Off unless ``REVIEW_AIRTABLE_ANSWERS=on`` (one switch for both tables).
``scripts/create_review_answers_table.py`` creates both tables.
"""

from __future__ import annotations

import json
import logging
import os
from typing import Any

from review import config
from review.db import connect, iso, rows, transaction

logger = logging.getLogger(__name__)

KINDS = {
    "flagged": "Flagged as not belonging",
    "removed": "Removed (rule manager's own flag)",
    "flag_approved": "Flag approved: removed",
    "flag_declined": "Flag declined: kept",
    "flag_undone": "Flag decision undone",
    "flag_withdrawn": "Flag withdrawn",
    "details_edited": "Details edited",
    "explanations_approved": "Explanations fixed and approved",
    "try_again": "Try again tonight",
    "review_now": "Review now",
    "request_cancelled": "Request taken back",
    "send_back": "Sent back from the site",
    "send_back_undone": "Send-back taken back",
}

# Column name -> Airtable field type, for the table-creation script.
COLUMNS: list[tuple[str, dict[str, Any]]] = [
    ("Action", {"type": "singleLineText"}),
    ("Kind", {"type": "singleLineText"}),
    ("Pending record", {"type": "singleLineText"}),
    ("Bill", {"type": "singleLineText"}),
    ("Document", {"type": "singleLineText"}),
    ("Person", {"type": "singleLineText"}),
    ("Person email", {"type": "email"}),
    ("Why", {"type": "multilineText"}),
    ("Before", {"type": "multilineText"}),
    ("After", {"type": "multilineText"}),
    ("At", {"type": "singleLineText"}),
    ("Audit id", {"type": "number", "options": {"precision": 0}}),
    ("Ref", {"type": "singleLineText"}),
    ("Night", {"type": "singleLineText"}),
    ("Backup", {"type": "singleLineText"}),
]


def table_name() -> str:
    return (os.getenv("REVIEW_AIRTABLE_ACTIONS_TABLE") or "Review Actions").strip()


def _text(v: Any) -> str:
    if v in (None, "", {}, []):
        return ""
    if isinstance(v, str):
        return v
    return json.dumps(v, ensure_ascii=False, indent=1, default=str)


def log(kind: str, *, record_id: str, person_id: int | None, person_name: str, person_email: str = "", bill: str = "",
        title: str = "", why: str = "", before: Any = None, after: Any = None, ref: str = "", night: str = "", backup: str = "",
        conn=None) -> None:
    """Record one action. Pass ``conn`` to write inside the caller's transaction.

    ``ref``: what groups one thing's history (``flag 12``, ``request <id>``). ``backup``: the
    backup file written before an Airtable change, so a restore can be traced. Actions on test
    bills (fixture mode) are kept local and never sync."""
    if kind not in KINDS:
        raise ValueError(f"unknown audit kind {kind!r}")
    local = 1 if config.wave_source() == "fixture" or record_id.startswith("recFixture") else 0
    args = (kind, record_id, person_id, person_name, person_email, bill[:200], title[:500], why[:5000], _text(before)[:50000],
            _text(after)[:50000], ref[:200], night[:40], backup[:300], local, iso())
    sql = (
        "INSERT INTO audit_log(kind, record_id, person_id, person_name, person_email, bill, title, why, before, after, ref, night, "
        "backup, local, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)"
    )
    if conn is not None:
        conn.execute(sql, args)
        return
    with transaction() as c:
        c.execute(sql, args)


def fields_for(a: dict[str, Any]) -> dict[str, Any]:
    label = KINDS.get(a["kind"], a["kind"])
    return {
        "Action": f"{a['bill'] or a['record_id']} · {label} · {a['person_name']}",
        "Kind": label,
        "Pending record": a["record_id"],
        "Bill": a["bill"],
        "Document": a["title"],
        "Person": a["person_name"],
        "Person email": a["person_email"] or None,
        "Why": a["why"],
        "Before": a["before"],
        "After": a["after"],
        "At": a["created_at"],
        "Audit id": a["id"],
        "Ref": a.get("ref") or "",
        "Night": a.get("night") or "",
        "Backup": a.get("backup") or "",
    }


def sync_once(limit: int = 50) -> dict[str, int]:
    """Push waiting actions (review/outbox.py: retries with backoff, no duplicates). Safe to call often."""
    from review import outbox

    def table():
        from airtable_client import AirtableClient

        return AirtableClient().api.table(os.environ["AIRTABLE_BASE_ID"], table_name())

    return outbox.sync(
        table_sql="audit_log",
        where_extra="",
        load_sql=(
            "SELECT * FROM audit_log WHERE local = 0 AND (airtable_status = 'waiting' "
            "OR (airtable_status = 'failed' AND (airtable_next_try IS NULL OR airtable_next_try <= ?))) "
            "ORDER BY (airtable_status = 'failed'), airtable_next_try, id LIMIT ?"
        ),
        id_column="Audit id",
        airtable_table=table,
        fields_for=fields_for,
        label="Review Actions",
        limit=limit,
    )
