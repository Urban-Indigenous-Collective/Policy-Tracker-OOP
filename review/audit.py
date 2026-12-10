"""The audit trail for the portal's actions beyond answers (G7): flags and their decisions (G1),
detail edits (G2), explanation approvals and requests to the nightly job (G3, G4), send-backs
(G5). Answers themselves go to "Review Answers" (``airtable_answers``); actions go to "Review
Actions" (``REVIEW_AIRTABLE_ACTIONS_TABLE``), one row per action.

The local ``audit_log`` table is the outbox: every action is written there in the same request
that does it, and rows wait until Airtable accepts them, so an outage or a missing table loses
nothing. Off unless ``REVIEW_AIRTABLE_ANSWERS=on`` (one switch for both tables).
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
        title: str = "", why: str = "", before: Any = None, after: Any = None, conn=None) -> None:
    """Record one action. Pass ``conn`` to write inside the caller's transaction."""
    if kind not in KINDS:
        raise ValueError(f"unknown audit kind {kind!r}")
    args = (kind, record_id, person_id, person_name, person_email, bill[:200], title[:500], why[:5000], _text(before)[:50000], _text(after)[:50000], iso())
    sql = (
        "INSERT INTO audit_log(kind, record_id, person_id, person_name, person_email, bill, title, why, before, after, created_at) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)"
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
    }


def sync_once(limit: int = 50) -> dict[str, int]:
    """Push waiting actions. Returns counts. Safe to call often."""
    if not config.airtable_answers_enabled():
        return {"sent": 0, "failed": 0, "skipped": 1}
    with connect() as conn:
        waiting = rows(conn, "SELECT * FROM audit_log WHERE airtable_status IN ('waiting', 'failed') ORDER BY id LIMIT ?", (limit,))
    if not waiting:
        return {"sent": 0, "failed": 0, "skipped": 0}
    from airtable_client import AirtableClient

    table = AirtableClient().api.table(os.environ["AIRTABLE_BASE_ID"], table_name())
    sent = failed = 0
    for a in waiting:
        try:
            rec_id = table.create({k: v for k, v in fields_for(a).items() if v not in (None, "")}, typecast=True)["id"]
            with transaction() as conn:
                conn.execute("UPDATE audit_log SET airtable_status = 'synced', airtable_record_id = ?, airtable_error = NULL WHERE id = ?", (rec_id, a["id"]))
            sent += 1
        except Exception as exc:  # noqa: BLE001
            failed += 1
            with transaction() as conn:
                conn.execute(
                    "UPDATE audit_log SET airtable_status = 'failed', airtable_error = ? WHERE id = ?",
                    (f"{type(exc).__name__}: {str(exc)[:200]}", a["id"]),
                )
            logger.warning("review: Airtable action sync failed for audit row %s: %s", a["id"], type(exc).__name__)
    return {"sent": sent, "failed": failed, "skipped": 0}
