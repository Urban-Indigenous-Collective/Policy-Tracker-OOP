"""Shared sync for the portal's Airtable outboxes (Review Answers, Review Actions; G7).

Rows wait locally until Airtable accepts them. Each try counts: a failed row waits longer before
the next try (2, 4, 8 … minutes, up to 6 hours), so waiting rows go first and a row Airtable
will never take (a 422, a renamed table) can't block the rest. After ``MAX_ATTEMPTS`` it's
marked ``error`` and counted on the Nightly page for someone to look at.

A try is counted before the create, so a row whose create landed but whose local update didn't
(a crash, or a POST timeout the client won't resend) is looked up by its id column on the next
try and taken over, not created twice.

Test bills (fixture mode) never sync: rows from them are kept local.
"""

from __future__ import annotations

import logging
from datetime import timedelta
from typing import Any, Callable

from review import config
from review.db import connect, iso, rows, transaction, utc_now

logger = logging.getLogger(__name__)

MAX_ATTEMPTS = 10


def _backoff(attempts: int) -> timedelta:
    return timedelta(minutes=min(2 ** max(attempts, 1), 360))


def sync(
    *,
    table_sql: str,
    where_extra: str,
    load_sql: str,
    id_column: str,
    airtable_table: Callable[[], Any],
    fields_for: Callable[[dict[str, Any]], dict[str, Any]],
    label: str,
    limit: int = 50,
    updates: bool = False,
) -> dict[str, int]:
    """One pass over one outbox table. ``load_sql`` selects the rows (it must leave a ``?`` for
    the time now and one for the limit); ``id_column`` is the Airtable column holding the local
    id, for the takeover lookup."""
    if not config.airtable_answers_enabled():
        return {"sent": 0, "failed": 0, "skipped": 1}
    if config.wave_source() == "fixture":
        return {"sent": 0, "failed": 0, "skipped": 1}  # test bills never touch Airtable
    now = iso()
    with connect() as conn:
        due = rows(conn, load_sql, (now, limit))
    if not due:
        return {"sent": 0, "failed": 0, "skipped": 0}
    table = airtable_table()
    sent = failed = 0
    for r in due:
        attempts = int(r.get("airtable_attempts") or 0) + 1
        with transaction() as conn:
            conn.execute(f"UPDATE {table_sql} SET airtable_attempts = ? WHERE id = ?", (attempts, r["id"]))
        try:
            fields = {k: v for k, v in fields_for(r).items() if v not in (None, "")}
            rec_id = r.get("airtable_record_id")
            if not rec_id and attempts > 1:
                found = table.all(formula=f"{{{id_column}}}={int(r['id'])}", max_records=1)
                rec_id = found[0]["id"] if found else None
            if rec_id and updates:
                table.update(rec_id, fields, typecast=True)
            elif not rec_id:
                rec_id = table.create(fields, typecast=True)["id"]
            with transaction() as conn:
                conn.execute(
                    f"UPDATE {table_sql} SET airtable_status = 'synced', airtable_record_id = ?, airtable_error = NULL, "
                    f"airtable_attempts = 0, airtable_next_try = NULL WHERE id = ?{where_extra}",
                    (rec_id, r["id"], *([r["updated_at"]] if where_extra else [])),
                )
            sent += 1
        except Exception as exc:  # noqa: BLE001
            failed += 1
            gave_up = attempts >= MAX_ATTEMPTS
            with transaction() as conn:
                conn.execute(
                    f"UPDATE {table_sql} SET airtable_status = ?, airtable_error = ?, airtable_next_try = ? WHERE id = ?",
                    ("error" if gave_up else "failed", f"{type(exc).__name__}: {str(exc)[:200]}", iso(utc_now() + _backoff(attempts)), r["id"]),
                )
            (logger.error if gave_up else logger.warning)(
                "review: %s sync %s for row %s after %s tries: %s", label, "gave up" if gave_up else "failed", r["id"], attempts, type(exc).__name__
            )
    return {"sent": sent, "failed": failed, "skipped": 0}


def problems() -> int:
    """Rows that gave up on Airtable after MAX_ATTEMPTS tries, in both outboxes."""
    with connect() as conn:
        n = conn.execute("SELECT COUNT(*) FROM answers WHERE airtable_status = 'error'").fetchone()[0]
        n += conn.execute("SELECT COUNT(*) FROM audit_log WHERE airtable_status = 'error'").fetchone()[0]
    return int(n)
