"""Write settled review answers to Airtable, the record for answers.

Each answer becomes one row in the "Review Answers" table (``REVIEW_AIRTABLE_ANSWERS_TABLE``)
with the reviewer's name, first and final answer, the draft, the exchange with UIC's AI
model and how it was settled. The local ``answers`` table is the outbox: rows wait there
until Airtable accepts them, so an Airtable outage or a missing table loses nothing.
Off unless ``REVIEW_AIRTABLE_ANSWERS=on``. Nothing here touches the Pending rows themselves.
``scripts/create_review_answers_table.py`` creates the table.
"""

from __future__ import annotations

import json
import logging
import threading
import time
from typing import Any

from eval_pipeline import EVAL_FIELDS
from review import config
from review.auth import short_name
from review.db import connect, iso, rows, transaction

logger = logging.getLogger(__name__)

SETTLED = {"agreed": "Agreed", "changed": "Changed after pushback", "kept": "Kept over the draft", "pending": "Pushback pending"}

# Column name -> Airtable field type, for the table-creation script.
COLUMNS: list[tuple[str, dict[str, Any]]] = [
    ("Answer", {"type": "singleLineText"}),
    ("Pending record", {"type": "singleLineText"}),
    ("Bill", {"type": "singleLineText"}),
    ("Question", {"type": "singleLineText"}),
    ("Reviewer", {"type": "singleLineText"}),
    ("Reviewer email", {"type": "email"}),
    ("First answer", {"type": "singleLineText"}),
    ("Draft answer", {"type": "singleLineText"}),
    ("Final answer", {"type": "singleLineText"}),
    ("Settled by", {"type": "singleLineText"}),
    ("Reason", {"type": "multilineText"}),
    ("Exchange with UIC's AI model", {"type": "multilineText"}),
    ("Recorded at", {"type": "singleLineText"}),
    ("Review answer id", {"type": "number", "options": {"precision": 0}}),
]

_lock = threading.Lock()
_thread: threading.Thread | None = None


def fields_for(a: dict[str, Any]) -> dict[str, Any]:
    exchange = json.loads(a.get("exchange") or "[]")
    convo = "\n\n".join(
        f"{'Reviewer' if m.get('who') == 'you' else ('UIC’s AI model (' + m['by'] + ')' if m.get('by') else 'UIC’s AI model')}: {m.get('text', '')}"
        for m in exchange
    )
    who = short_name(a.get("person_name") or "", a.get("person_email") or "")
    return {
        "Answer": f"{a['bill_label']} · {EVAL_FIELDS.get(a['wave'], a['wave'])} · {who}",
        "Pending record": a["record_id"],
        "Bill": a["bill_label"],
        "Question": EVAL_FIELDS.get(a["wave"], a["wave"]),
        "Reviewer": a.get("person_name") or who,
        "Reviewer email": a.get("person_email") or "",
        "First answer": a["first_answer"],
        "Draft answer": a["draft_answer"],
        "Final answer": a.get("final_answer") or "",
        "Settled by": SETTLED.get(a["settled"], a["settled"]),
        "Reason": a.get("why") or "",
        "Exchange with UIC's AI model": convo,
        "Recorded at": a["updated_at"],
        "Review answer id": a["id"],
    }


def sync_once(limit: int = 50) -> dict[str, int]:
    """Push waiting answers. Returns counts. Safe to call often."""
    if not config.airtable_answers_enabled():
        return {"sent": 0, "failed": 0, "skipped": 1}
    with connect() as conn:
        waiting = rows(
            conn,
            "SELECT a.*, p.name AS person_name, p.email AS person_email FROM answers a JOIN people p ON p.id = a.person_id "
            "WHERE a.status IN ('recorded', 'pending') AND a.airtable_status IN ('waiting', 'failed') ORDER BY a.id LIMIT ?",
            (limit,),
        )
    if not waiting:
        return {"sent": 0, "failed": 0, "skipped": 0}
    from airtable_client import AirtableClient

    client = AirtableClient()
    import os

    table = client.api.table(os.environ["AIRTABLE_BASE_ID"], config.airtable_answers_table())
    sent = failed = 0
    for a in waiting:
        try:
            if a.get("airtable_record_id"):
                table.update(a["airtable_record_id"], fields_for(a), typecast=True)
                rec_id = a["airtable_record_id"]
            else:
                rec_id = table.create(fields_for(a), typecast=True)["id"]
            with transaction() as conn:
                conn.execute(
                    "UPDATE answers SET airtable_status = 'synced', airtable_record_id = ?, airtable_error = NULL WHERE id = ? AND updated_at = ?",
                    (rec_id, a["id"], a["updated_at"]),
                )
            sent += 1
        except Exception as exc:  # noqa: BLE001
            failed += 1
            with transaction() as conn:
                conn.execute(
                    "UPDATE answers SET airtable_status = 'failed', airtable_error = ? WHERE id = ?",
                    (f"{type(exc).__name__}: {str(exc)[:200]}", a["id"]),
                )
            logger.warning("review: Airtable answer sync failed for answer %s: %s", a["id"], type(exc).__name__)
    return {"sent": sent, "failed": failed, "skipped": 0}


def mark_changed(answer_id: int) -> None:
    """A settled answer changed (undone, reopened): queue its Airtable row for an update."""
    with transaction() as conn:
        conn.execute(
            "UPDATE answers SET airtable_status = 'waiting', updated_at = ? WHERE id = ? AND airtable_record_id IS NOT NULL",
            (iso(), answer_id),
        )


def _loop() -> None:
    from review import audit

    while True:
        try:
            sync_once()
        except Exception:  # noqa: BLE001
            logger.exception("review: Airtable answer sync loop error")
        try:
            audit.sync_once()  # the "Review Actions" trail (G7), same switch
        except Exception:  # noqa: BLE001
            logger.exception("review: Airtable action sync loop error")
        time.sleep(60)


def start_background() -> None:
    global _thread
    if not config.airtable_answers_enabled() or config.model_sync():
        return
    with _lock:
        if _thread is None or not _thread.is_alive():
            _thread = threading.Thread(target=_loop, name="review-airtable", daemon=True)
            _thread.start()
