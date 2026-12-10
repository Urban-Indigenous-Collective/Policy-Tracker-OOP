""""Doesn't belong" flags (G1): a document that isn't MMIP policy, copies another record, or
isn't a policy document at all.

Any reviewer can flag a document. It is set aside from every wave at once, and every rule
manager gets an email and the tracker's Slack channel a message. A rule manager approves
(the Pending row's Review Status becomes Rejected, after a backup; the approval sync then
deletes the row and stops discovery adding the link again) or declines (it goes back to its
waves). A rule manager's own flag is approved at once. Decisions can be undone while the
Pending row still says Rejected.

"Wrong or dead source" is not a flag: the bill screen sends it to the Details card (G2).
"""

from __future__ import annotations

import json
import logging
import os
from datetime import timedelta
from pathlib import Path
from typing import Any

from review import audit, config, emails, waves
from review.auth import Person, short_name
from review.db import connect, iso, parse_iso, row, rows, transaction, utc_now
from review.rules import RULES
from review.service import ReviewError, lock_state

logger = logging.getLogger(__name__)

REASONS = {
    "notmmip": "Not about MMIP",
    "dup": "Duplicate or repost",
    "notpolicy": "Not a policy document",
}
# For the email subject and Slack: "Sutton R. flagged a document as a duplicate".
REASON_AS = {
    "notmmip": "not about MMIP",
    "dup": "a duplicate",
    "notpolicy": "not a policy document",
}
AIRTABLE_DOWN = "Couldn’t reach Airtable, so nothing changed. Try again in a moment."
# A claim older than this can be taken over. Well above the slowest Airtable write: the client
# retries 429/5xx six times with backoff (about 2 minutes of sleeps) at up to 70s an attempt.
_STALE_DECIDING = timedelta(minutes=30)


# --- Airtable (module functions so tests can replace them) -----------------------------


def _fixture() -> bool:
    return config.wave_source() == "fixture"


def _client():
    from airtable_client import AirtableClient

    return AirtableClient()


def _backup_dir() -> Path:
    return config.db_path().parent / "backups" / "review_flags"


def _write_backup(record: dict[str, Any]) -> Path:
    d = _backup_dir()
    d.mkdir(parents=True, exist_ok=True)
    stamp = utc_now().strftime("%Y%m%d-%H%M%S-%f")
    path = d / f"{stamp}-{record.get('id', 'record')}.json"
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as fh:
        fh.write(json.dumps(record, ensure_ascii=False, default=str, indent=1))
    return path


def _pending_row(client, record_id: str) -> dict[str, Any]:
    """The Pending row, or a 409 when the approval sync has already moved or deleted it."""
    import requests

    try:
        return client.pending_table.get(record_id)
    except requests.HTTPError as exc:
        if exc.response is not None and exc.response.status_code == 404:
            raise ReviewError("gone", "Its Pending row is gone (published or deleted by the approval sync), so nothing was changed.", 409) from exc
        raise


def pending_status(record_id: str) -> str | None:
    """The Pending row's Review Status now; None when the row is gone (or in fixture mode)."""
    if _fixture():
        return None
    try:
        return (_pending_row(_client(), record_id).get("fields") or {}).get("Review Status")
    except ReviewError:
        return None


def airtable_reject(record_id: str) -> dict[str, Any]:
    """Back up the Pending row, then set its Review Status to Rejected. Returns the backup."""
    from airtable_fields import REVIEW_STATUS_REJECTED

    if _fixture():
        logger.info("review flags: fixture mode, not writing Airtable for %s", record_id)
        return {"id": record_id, "fields": {"Review Status": "Pending Review"}, "fixture": True}
    from airtable_fields import REVIEW_STATUS_PENDING

    client = _client()
    record = _pending_row(client, record_id)
    status = (record.get("fields") or {}).get("Review Status")
    if status != REVIEW_STATUS_PENDING:
        # Approved rows wait for the approval sync to publish them; never turn them into deletions.
        raise ReviewError("changed", f"Its Pending row now says {status or 'nothing'}, so nothing was changed.", 409)
    backup = _write_backup(record)
    client.update_record(client.pending_table, record_id, {"Review Status": REVIEW_STATUS_REJECTED})
    return {**record, "_backup": backup.name}


def airtable_restore(record_id: str, before: dict[str, Any]) -> None:
    """Put the Pending row's Review Status back, only while it still says Rejected."""
    import requests

    from airtable_fields import REVIEW_STATUS_PENDING, REVIEW_STATUS_REJECTED

    if _fixture():
        return
    client = _client()
    try:
        record = client.pending_table.get(record_id)
    except requests.HTTPError as exc:
        if exc.response is not None and exc.response.status_code == 404:
            raise ReviewError("synced", "The approval sync already deleted its Pending row, so it can’t be undone here.", 409) from exc
        raise
    status = (record.get("fields") or {}).get("Review Status")
    if status != REVIEW_STATUS_REJECTED:
        raise ReviewError("changed", f"Its Pending row now says {status or 'nothing'}, so nothing was changed.", 409)
    prior = ((before or {}).get("fields") or {}).get("Review Status") or REVIEW_STATUS_PENDING
    if prior == REVIEW_STATUS_REJECTED:
        prior = REVIEW_STATUS_PENDING
    client.update_record(client.pending_table, record_id, {"Review Status": prior})


def notify_slack(text: str) -> None:
    from slack_client import SlackNotifier

    if _fixture():  # test bills aren't real: never post them to the tracker's channel
        logger.info("review flags: fixture mode, Slack not posted: %s", text)
        return
    try:
        SlackNotifier().notify_info(text)
    except Exception:  # noqa: BLE001 - the flag is saved; Slack is best effort
        logger.exception("review flags: Slack post failed")


# --- views ------------------------------------------------------------------------------


def _ago(raw: str | None) -> str:
    when = parse_iso(raw)
    if not when:
        return ""
    secs = (utc_now() - when).total_seconds()
    if secs < 90:
        return "just now"
    if secs < 3600:
        return f"{int(secs // 60)} minutes ago"
    if secs < 7200:
        return "an hour ago"
    if secs < 86400:
        return f"{int(secs // 3600)} hours ago"
    if secs < 172800:
        return "yesterday"
    return f"{int(secs // 86400)} days ago"


def _wave_titles(f: dict[str, Any]) -> list[str]:
    return [RULES.get(w, {}).get("title", w) for w in json.loads(f.get("waves") or "[]")]


def view(f: dict[str, Any], me: Person | None = None) -> dict[str, Any]:
    first = (f.get("flagged_by_name") or "").split(" ")[0]
    return {
        "id": f["id"],
        "recordId": f["record_id"],
        "reason": f["reason"],
        "reasonLabel": REASONS.get(f["reason"], f["reason"]),
        "billId": f["bill_label"],
        "title": f["bill_title"],
        "place": f["bill_place"],
        "docMeta": f["doc_meta"],
        "link": f["bill_link"],
        "keep": f["keep"],
        "note": f["note"],
        "by": f["flagged_by_name"],
        "first": first,
        "ago": _ago(f["created_at"]),
        "createdAt": f["created_at"],
        "waves": _wave_titles(f),
        "status": "waiting" if f["status"] == "deciding" else f["status"],
        "direct": bool(f["direct"]),
        "decidedBy": f.get("decided_by_name") or "",
        "decidedAt": f.get("decided_at"),
        "mine": bool(me and f.get("flagged_by") == me.id),
    }


def _get(conn, fid: int) -> dict[str, Any]:
    f = row(conn, "SELECT * FROM flags WHERE id = ?", (fid,))
    if not f:
        raise ReviewError("not_found", "No such flag.", 404)
    return f


def detail(fid: int, me: Person | None = None) -> dict[str, Any]:
    with connect() as conn:
        return view(_get(conn, fid), me)


def active_for_record(record_id: str) -> dict[str, Any] | None:
    with connect() as conn:
        f = row(
            conn,
            "SELECT * FROM flags WHERE record_id = ? AND status IN ('waiting', 'deciding', 'approved') ORDER BY id DESC",
            (record_id,),
        )
    return f


def set_aside_view(record_id: str, me: Person) -> dict[str, Any] | None:
    """What a reviewer who has the document open sees once someone flags it."""
    f = active_for_record(record_id)
    if not f:
        return None
    return {
        "flagId": f["id"],
        "billId": f["bill_label"],
        "title": f["bill_title"],
        "place": f["bill_place"],
        "by": f["flagged_by_name"],
        "mine": f["flagged_by"] == me.id,
        "reason": f["reason"],
        "reasonLabel": REASONS.get(f["reason"], f["reason"]),
        "keep": f["keep"],
        "status": "approved" if f["status"] == "approved" else "waiting",
        "direct": bool(f["direct"]),
    }


def queue(me: Person) -> dict[str, Any]:
    """Waiting flags, oldest first, then the last two days' decisions (so they can be undone)."""
    with connect() as conn:
        waiting = rows(conn, "SELECT * FROM flags WHERE status IN ('waiting', 'deciding') ORDER BY created_at")
        recent = rows(
            conn,
            "SELECT * FROM flags WHERE status IN ('approved', 'declined') AND decided_at >= ? ORDER BY decided_at DESC",
            (iso(utc_now() - timedelta(days=2)),),
        )
    return {"waiting": [view(f, me) for f in waiting], "recent": [view(f, me) for f in recent], "waitingCount": len(waiting)}


# --- actions ----------------------------------------------------------------------------


def flag(me: Person, item_id: str, *, reason: str, keep: str = "", note: str = "") -> dict[str, Any]:
    if reason not in REASONS:
        raise ReviewError("bad_reason", "Pick why it doesn’t belong.")
    item = waves.item_by_id(item_id, include_set_aside=True)
    if not item:
        # A document the nightly job parked (G3) isn't in any wave, but can still be flagged.
        from review import nightly

        item = nightly.parked_item(item_id.split(":")[0])
    if not item:
        raise ReviewError("not_found", "That document isn’t in a wave any more.", 404)
    record_id = item["recordId"]
    siblings = [it for it in waves.all_items(include_set_aside=True) if it["recordId"] == record_id]
    for it in siblings:
        held = lock_state(it["itemId"], me)["lockedBy"]
        if held:
            raise ReviewError("locked", f"{held['name']} has this document open.", 409)
    direct = bool(me.is_rule_manager)
    who = short_name(me.name, me.email)
    now = iso()
    keep = (keep or "").strip()[:500] if reason == "dup" else ""
    claim: Claim = (me.id, now)
    with transaction() as conn:
        existing = row(conn, "SELECT flagged_by_name FROM flags WHERE record_id = ? AND status IN ('waiting', 'deciding', 'approved')", (record_id,))
        if existing:
            raise ReviewError("flagged", f"{existing['flagged_by_name']} already flagged this document.", 409)
        cur = conn.execute(
            "INSERT INTO flags(record_id, bill_label, bill_title, bill_place, bill_link, doc_meta, waves, reason, keep, note, "
            "flagged_by, flagged_by_name, direct, created_at, status, decided_by, decided_by_name, decided_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                record_id, item["billId"], item["title"], item["place"], item.get("link") or "", item.get("docMeta") or "",
                json.dumps(sorted({it["wave"] for it in siblings}, key=lambda w: list(RULES).index(w) if w in RULES else 99)),
                reason, keep, (note or "").strip()[:1000], me.id, who, 1 if direct else 0, now,
                "deciding" if direct else "waiting", me.id if direct else None, who if direct else "", now if direct else None,
            ),
        )
        fid = int(cur.lastrowid)
        if siblings:
            conn.execute(
                f"DELETE FROM locks WHERE item_id IN ({','.join('?' * len(siblings))})",
                tuple(it["itemId"] for it in siblings),
            )
    if direct:
        _approve(fid, claim)
        f = detail(fid, me)
        _log("removed", f, me)
        notify_slack(f"{who} removed {_doc(f)} from the tracker: {f['reasonLabel'].lower()}.")
        return f
    f = detail(fid, me)
    _log("flagged", f, me)
    _tell_managers(f, exclude=me.id)
    where = ", ".join(f["waves"])
    notify_slack(
        f"{who} flagged {_doc(f)} as {REASON_AS[reason]}. It’s set aside from {where} until a rule manager decides: "
        f"{config.public_origin()}/review/rule-changes?flag={fid}"
    )
    return f


def _doc(f: dict[str, Any]) -> str:
    title = (f.get("title") or "").strip()
    if len(title) > 80:
        title = title[:77].rsplit(" ", 1)[0].rstrip(",;:") + "…"
    return f"{f['billId']} ({title})" if f.get("billId") and title else (f.get("billId") or title or "a document")


def _tell_managers(f: dict[str, Any], *, exclude: int | None) -> None:
    with connect() as conn:
        managers = rows(conn, "SELECT id, email FROM people WHERE status = 'active' AND rule_manager = 1")
    for m in managers:
        if m["id"] == exclude:
            continue
        try:
            emails.send_flag_raised(m["email"], f, local=_fixture())
        except Exception:  # noqa: BLE001 - the flag is saved; mail is best effort
            logger.exception("review: flag email failed for flag %s", f["id"])


Claim = tuple[int, str]  # (decided_by, decided_at) of the rule manager who holds the decision


def _claim(fid: int, me: Person) -> Claim:
    """Take a waiting flag for a decision, so two rule managers can't both decide it. A claim
    left 'deciding' for over 30 minutes (the process died mid-write) can be taken over; if
    the Pending row already says Rejected, that earlier approval is finished instead."""
    from airtable_fields import REVIEW_STATUS_REJECTED

    now = iso()
    stale = iso(utc_now() - _STALE_DECIDING)
    with transaction() as conn:
        prior = _get(conn, fid)
        cur = conn.execute(
            "UPDATE flags SET status = 'deciding', decided_by = ?, decided_by_name = ?, decided_at = ? "
            "WHERE id = ? AND (status = 'waiting' OR (status = 'deciding' AND decided_at < ?))",
            (me.id, short_name(me.name, me.email), now, fid, stale),
        )
        if not cur.rowcount:
            raise ReviewError("decided", "Someone already decided this one.", 409)
    claim: Claim = (me.id, now)
    if prior["status"] != "deciding":
        return claim
    try:
        status = pending_status(prior["record_id"])
    except Exception as exc:  # noqa: BLE001 - can't tell what the earlier write did: let go and say so
        logger.exception("review flags: couldn't read %s while taking over flag %s", prior["record_id"], fid)
        _release(fid, claim, to_queue=True)
        raise ReviewError("airtable", AIRTABLE_DOWN, 502) from exc
    if status == REVIEW_STATUS_REJECTED:
        with transaction() as conn:
            conn.execute(
                "UPDATE flags SET status = 'approved', decided_by = ?, decided_by_name = ?, decided_at = ?, airtable_at = ? "
                "WHERE id = ? AND status = 'deciding' AND decided_by = ? AND decided_at = ?",
                (prior["decided_by"], prior["decided_by_name"], prior["decided_at"], iso(), fid, *claim),
            )
            email = conn.execute("SELECT email FROM people WHERE id = ?", (prior["decided_by"],)).fetchone()
        _log("flag_approved", detail(fid), None, who=(prior["decided_by"], prior["decided_by_name"], email[0] if email else ""),
             why_extra=". Finished after an interrupted write")
        raise ReviewError("decided", "This one was already removed: its Pending row says Rejected.", 409)
    return claim


def _release(fid: int, claim: Claim, *, to_queue: bool = False) -> None:
    """Give a claim back after a failed write: a reviewer's flag waits again, a rule manager's
    own flag is withdrawn. ``to_queue``: when an earlier write may have landed (a takeover
    that couldn't read the row), every flag waits in the queue rather than going back to its
    waves. Only while the claim is still this one."""
    with transaction() as conn:
        f = _get(conn, fid)
        if f["direct"] and not to_queue:
            conn.execute(
                "UPDATE flags SET status = 'withdrawn' WHERE id = ? AND status = 'deciding' AND decided_by = ? AND decided_at = ?",
                (fid, *claim),
            )
        else:
            conn.execute(
                "UPDATE flags SET status = 'waiting', decided_by = NULL, decided_by_name = '', decided_at = NULL "
                "WHERE id = ? AND status = 'deciding' AND decided_by = ? AND decided_at = ?",
                (fid, *claim),
            )


def _approve(fid: int, claim: Claim) -> None:
    """Reject the Pending row (backed up first), then record the approval under the claim."""
    with connect() as conn:
        f = _get(conn, fid)
    try:
        before = airtable_reject(f["record_id"])
    except ReviewError:
        _release(fid, claim)
        raise
    except Exception as exc:  # noqa: BLE001
        logger.exception("review flags: Airtable reject failed for %s", f["record_id"])
        _release(fid, claim)
        raise ReviewError("airtable", AIRTABLE_DOWN, 502) from exc
    with transaction() as conn:
        cur = conn.execute(
            "UPDATE flags SET status = 'approved', decided_at = ?, airtable_before = ?, airtable_at = ? "
            "WHERE id = ? AND status = 'deciding' AND decided_by = ? AND decided_at = ?",
            (iso(), json.dumps(before, ensure_ascii=False, default=str), iso(), fid, *claim),
        )
    if not cur.rowcount:
        # Taken over after a slow write; the takeover sees Rejected and finishes it as approved.
        logger.warning("review flags: flag %s was taken over during its Airtable write", fid)


def decide(me: Person, fid: int, decision: str) -> dict[str, Any]:
    if not me.is_rule_manager:
        raise ReviewError("forbidden", "Only rule managers decide flagged documents.", 403)
    if decision not in ("approve", "decline"):
        raise ReviewError("bad_decision", "Approve or decline.")
    claim = _claim(fid, me)
    if decision == "approve":
        _approve(fid, claim)
    else:
        with transaction() as conn:
            conn.execute(
                "UPDATE flags SET status = 'declined', decided_at = ? WHERE id = ? AND status = 'deciding' AND decided_by = ? AND decided_at = ?",
                (iso(), fid, *claim),
            )
    f = detail(fid, me)
    _log("flag_approved" if decision == "approve" else "flag_declined", f, me)
    _tell_flagger(fid, me)
    return f


def _log(kind: str, f: dict[str, Any], me: Person | None, *, who: tuple[int | None, str, str] | None = None, why_extra: str = "") -> None:
    """The audit trail (G7): who did what to which document, and why. Written right after the
    action. For a removal, the Pending row's status before and the backup file are kept."""
    why = f["reasonLabel"] + (f" (kept instead: {f['keep']})" if f.get("keep") else "") + (f". Note: {f['note']}" if f.get("note") else "") + why_extra
    pid, name, email = who or (me.id, short_name(me.name, me.email), me.email)  # type: ignore[union-attr]
    before, backup = None, ""
    if kind in ("flag_approved", "removed"):
        with connect() as conn:
            raw = conn.execute("SELECT airtable_before FROM flags WHERE id = ?", (f["id"],)).fetchone()
        prior = json.loads((raw[0] if raw else "") or "{}")
        backup = prior.get("_backup") or ""
        before = {"Review Status": ((prior.get("fields") or {}).get("Review Status"))} if prior.get("fields") else None
    audit.log(kind, record_id=f["recordId"], person_id=pid, person_name=name, person_email=email,
              bill=f.get("billId") or "", title=f.get("title") or "", why=why, ref=f"flag {f['id']}", backup=backup, before=before,
              after={"status": f["status"], "flagged_by": f["by"], "waves": f["waves"]})


def _tell_flagger(fid: int, me: Person) -> None:
    with connect() as conn:
        f = _get(conn, fid)
        who = row(conn, "SELECT id, email, status FROM people WHERE id = ?", (f["flagged_by"],)) if f["flagged_by"] else None
    if not who or who["status"] != "active" or who["id"] == me.id:
        return
    try:
        emails.send_flag_decided(who["email"], view(f), decided_by=short_name(me.name, me.email), local=_fixture())
    except Exception:  # noqa: BLE001
        logger.exception("review: flag decision email failed for flag %s", fid)


def undo(me: Person, fid: int) -> dict[str, Any]:
    """Take back a flag or a decision.

    - The flagger, before anyone decides: the flag is withdrawn and the document goes back.
    - A rule manager, after approving: the Pending row goes back from Rejected (only while it
      still says Rejected), and the flag waits again (a rule manager's own flag is withdrawn).
    - A rule manager, after declining: the flag waits again and the document is set aside.
    """
    with connect() as conn:
        f = _get(conn, fid)
    if f["status"] == "waiting":
        if f["flagged_by"] != me.id:
            raise ReviewError("forbidden", "Only the person who flagged it can take the flag back.", 403)
        with transaction() as conn:
            cur = conn.execute("UPDATE flags SET status = 'withdrawn' WHERE id = ? AND status = 'waiting'", (fid,))
            if not cur.rowcount:
                raise ReviewError("decided", "A rule manager just decided this one.", 409)
        out = detail(fid, me)
        _log("flag_withdrawn", out, me)
        return out
    if not me.is_rule_manager:
        raise ReviewError("forbidden", "Only rule managers can undo a decision.", 403)
    if f["status"] == "declined":
        with transaction() as conn:
            existing = row(conn, "SELECT id FROM flags WHERE record_id = ? AND id != ? AND status IN ('waiting', 'deciding', 'approved')", (f["record_id"], fid))
            if existing:
                raise ReviewError("flagged", "Someone flagged this document again since.", 409)
            conn.execute(
                "UPDATE flags SET status = 'waiting', decided_by = NULL, decided_by_name = '', decided_at = NULL WHERE id = ? AND status = 'declined'",
                (fid,),
            )
        out = detail(fid, me)
        _log("flag_undone", out, me)
        return out
    if f["status"] != "approved":
        raise ReviewError("not_found", "Nothing to undo.", 404)
    try:
        airtable_restore(f["record_id"], json.loads(f["airtable_before"] or "{}"))
    except ReviewError:
        raise
    except Exception as exc:  # noqa: BLE001
        logger.exception("review flags: Airtable restore failed for %s", f["record_id"])
        raise ReviewError("airtable", AIRTABLE_DOWN, 502) from exc
    with transaction() as conn:
        if f["direct"]:
            conn.execute("UPDATE flags SET status = 'withdrawn' WHERE id = ?", (fid,))
        else:
            conn.execute(
                "UPDATE flags SET status = 'waiting', decided_by = NULL, decided_by_name = '', decided_at = NULL, airtable_at = NULL WHERE id = ?",
                (fid,),
            )
    out = detail(fid, me)
    _log("flag_undone", out, me)
    return out
