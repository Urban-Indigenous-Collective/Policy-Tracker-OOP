"""Published (G8 and G5): what went live last night, and sending a live record back for review.

G8: the documents last night's job approved (``wave.approved`` in its results) and the ones a
reviewer approved in the portal (G3), with their answers and explanations, for a skim. "Looks
right" is a local mark only.

G5: any record on the site (Main v3) can be sent back: Review Status becomes "Send Back to
Pending", after a backup. The approval sync then moves it to Pending, where the nightly job
votes it again and puts it in a wave. Undo works while the row still says Send Back.
Main v3 has no note field, so the note goes to the audit trail (G7). Once the sync has moved
it, the portal files a ``review_now`` for the new Pending row with the note (once), so the
nightly job puts it in a wave as a full review even if every version agrees, and the bill
screen shows the note as the reason.

A live record is found by its source link (Bill Overview (Link)), the same key the approval sync
uses; until the sync runs, an approved row is still in Pending under its record id.
Test bills (fixture mode) never touch Airtable.
"""

from __future__ import annotations

import json
import logging
import os
import re
from typing import Any

from review import audit, config, waves
from review.auth import Person, short_name
from review.db import connect, iso, row, rows, transaction, utc_now
from review.service import ReviewError

logger = logging.getLogger(__name__)

AIRTABLE_DOWN = "Couldn’t reach Airtable, so nothing changed. Try again in a moment."
SEND_BACK = "Send Back to Pending"
_REC = re.compile(r"^rec[A-Za-z0-9]+$")


def _fixture() -> bool:
    return config.wave_source() == "fixture" and not os.getenv("NIGHTLY_VOTE_DIR")


def _client():
    from airtable_client import AirtableClient

    return AirtableClient()


def _answers(fields: dict[str, Any]) -> tuple[dict[str, str], dict[str, str]]:
    from eval_pipeline import EVAL_FIELDS, normalize_answer

    answers = {q: normalize_answer(fields.get(col)) or "" for q, col in EVAL_FIELDS.items()}
    explanations = {q: str(fields.get(col[:-1]) or "").strip() for q, col in EVAL_FIELDS.items()}
    return answers, explanations


def _marks(key: str) -> dict[str, Any]:
    with connect() as conn:
        out = {}
        for r in rows(conn, "SELECT * FROM published_marks WHERE record_key = ? ORDER BY id", (key,)):
            out[r["action"]] = r
        return out


def _card(key: str, fields: dict[str, Any], *, live_id: str, status: str, published_at: str, approved_by: str) -> dict[str, Any]:
    from review.nightly import QUESTIONS, _state_name

    answers, explanations = _answers(fields)
    marks = _marks(key)
    return {
        "sitePath": _site_path(live_id, fields),
        "key": key,
        "liveId": live_id,
        "status": status,  # live | awaiting_sync | sent_back
        "billId": str(fields.get("Bill Number") or "").strip(),
        "title": str(fields.get("Name") or "").strip(),
        "state": _state_name(fields.get("State")),
        "session": str(fields.get("Session") or "").strip(),
        "link": str(fields.get("Bill Overview (Link)") or fields.get("Bill Text") or ""),
        "publishedAt": published_at,
        "approvedBy": approved_by,
        "questions": [{"field": q, "label": label, "answer": answers.get(q, ""), "explanation": explanations.get(q, "")} for q, label in QUESTIONS],
        "lookedRight": (marks.get("looked_right") or {}).get("person_name"),
        "sentBackBy": (marks.get("send_back") or {}).get("person_name"),
    }


def _site_path(live_id: str, fields: dict[str, Any]) -> str:
    """The record's page on the public site, built the way the site builds it; empty when it has none."""
    if not live_id or live_id.startswith("recFixture"):
        return ""
    try:
        from public_api.serialize import record_to_bill_dto
        from public_api.sitemap import is_public_panel_code

        dto = record_to_bill_dto({"id": live_id, "fields": fields})
    except Exception:  # noqa: BLE001 - a missing link isn't worth failing the page
        return ""
    state, slug = str(dto.get("state") or ""), str(dto.get("slug") or "")
    return f"/states/{state}/bills/{slug}" if state and slug and is_public_panel_code(state) else ""


# --- G8: published last night -----------------------------------------------------------


def _fixture_published() -> list[dict[str, Any]]:
    from eval_pipeline import EVAL_FIELDS
    from review.fixtures import _BILLS
    from review.nightly import _fixture_night

    held = _fixture_night()["wave"]["held"][0]
    b = _BILLS["recFixtureHR136"]
    fields: dict[str, Any] = {"Name": b["title"], "Bill Number": b["billId"], "State": "HI", "Session": "2020", "Bill Overview (Link)": b["link"], "Review Status": "Live"}
    for q, col in EVAL_FIELDS.items():
        e = held["explanations"][q]
        fields[col] = e["answer"]
        fields[col[:-1]] = e["explanation"]
    return [{"key": "recFixtureHR136", "live_id": "recFixtureLiveHR136", "fields": fields, "status": "live", "approved_by": "the nightly job"}]


def _find_live(client, url: str) -> dict[str, Any] | None:
    if not url:
        return None
    # The approval sync copies the row's fields verbatim and matches the exact link, so an exact
    # match finds it; the job's url may come from any of the three link fields.
    return (
        client.find_by_url(client.live_table, url)
        or client.find_by_url(client.live_table, url, field="Bill Overview")
        or client.find_by_url(client.live_table, url, field="Bill Text")
    )


def published(me: Person) -> dict[str, Any]:
    from review.nightly import _results

    try:
        follow_up_send_backs()
    except Exception:  # noqa: BLE001
        logger.exception("review published: send-back follow-up failed")

    res = _results()
    night = res.get("night") or ""
    if _fixture():
        entries = _fixture_published()
    else:
        approved = list((res.get("wave") or {}).get("approved") or [])
        with connect() as conn:
            for a in rows(conn, "SELECT record_id, person_name, detail FROM nightly_actions WHERE night = ? AND action = 'approved'", (night,)):
                approved.append({"record_id": a["record_id"], "url": (json.loads(a["detail"] or "{}") or {}).get("url", ""), "by": a["person_name"]})
        entries = []
        try:
            client = _client()
            for a in approved:
                rid = a.get("record_id") or ""
                fields, live_id, status = None, "", "live"
                live = _find_live(client, a.get("url") or "")
                if live:
                    fields, live_id = live.get("fields") or {}, live["id"]
                    status = "sent_back" if fields.get("Review Status") == SEND_BACK else "live"
                elif _REC.match(rid):
                    try:
                        pend = client.pending_table.get(rid)
                    except Exception:  # noqa: BLE001 - moved or gone: try its link next
                        pend = None
                    if pend:
                        fields, status = pend.get("fields") or {}, "awaiting_sync"
                        live = _find_live(client, str(fields.get("Bill Overview (Link)") or ""))
                        if live:
                            fields, live_id, status = live.get("fields") or {}, live["id"], "live"
                if fields is None:
                    continue
                entries.append({"key": rid or live_id, "live_id": live_id, "fields": fields, "status": status,
                                "approved_by": a.get("by") or "the nightly job"})
        except Exception:  # noqa: BLE001
            logger.exception("review published: couldn't read last night's records")
            return {"night": night, "publishedAt": res.get("finished_at"), "items": [], "error": "Couldn’t reach Airtable. Try again in a moment."}
    items = [_card(e["key"], e["fields"], live_id=e["live_id"], status=e["status"], published_at=res.get("finished_at") or "", approved_by=e["approved_by"]) for e in entries]
    return {"night": night, "publishedAt": res.get("finished_at"), "items": items}


def mark_looked_right(me: Person, key: str, on: bool) -> dict[str, Any]:
    with transaction() as conn:
        conn.execute("DELETE FROM published_marks WHERE record_key = ? AND action = 'looked_right'", (key,))
        if on:
            conn.execute(
                "INSERT INTO published_marks(record_key, live_id, action, person_id, person_name, created_at) VALUES (?, '', 'looked_right', ?, ?, ?)",
                (key, me.id, short_name(me.name, me.email), iso()),
            )
    return {"lookedRight": short_name(me.name, me.email) if on else None}


# --- G5: send a live record back ----------------------------------------------------------


def search(me: Person, q: str) -> dict[str, Any]:
    from airtable_client import _escape_formula_value

    q = " ".join((q or "").split())[:120]
    if len(q) < 2:
        return {"results": []}
    if _fixture():
        from review.fixtures import _BILLS

        hits = [(rid, b) for rid, b in _BILLS.items() if q.lower() in b["title"].lower() or q.lower() == b["billId"].lower()]
        return {"results": [{"liveId": rid.replace("recFixture", "recFixtureLive"), "billId": b["billId"], "title": b["title"], "state": b["place"].split(" · ")[0].title(), "status": "Live"} for rid, b in hits[:10]]}
    v = _escape_formula_value(q.lower())
    formula = f"OR(FIND('{v}', LOWER({{Name}})), LOWER({{Bill Number}}) = '{v}')"
    try:
        recs = _client().live_table.all(formula=formula, max_records=10)
    except Exception as exc:  # noqa: BLE001
        logger.exception("review published: search failed")
        raise ReviewError("airtable", "Couldn’t reach Airtable. Try again in a moment.", 502) from exc
    from review.nightly import _state_name

    return {"results": [{"liveId": r["id"], "billId": str((r.get("fields") or {}).get("Bill Number") or ""), "title": str((r.get("fields") or {}).get("Name") or ""),
                         "state": _state_name((r.get("fields") or {}).get("State")), "status": (r.get("fields") or {}).get("Review Status") or "Live"} for r in recs]}


def _live_record(live_id: str) -> dict[str, Any]:
    import requests

    if not _REC.match(live_id or ""):
        raise ReviewError("not_found", "That isn’t a record on the site.", 404)
    try:
        return _client().live_table.get(live_id)
    except requests.HTTPError as exc:
        if exc.response is not None and exc.response.status_code == 404:
            raise ReviewError("gone", "That record isn’t on the site any more (the approval sync may have moved it to Pending).", 409) from exc
        raise ReviewError("airtable", AIRTABLE_DOWN, 502) from exc
    except Exception as exc:  # noqa: BLE001
        raise ReviewError("airtable", AIRTABLE_DOWN, 502) from exc


def _write_backup(record: dict[str, Any]) -> str:
    d = config.db_path().parent / "backups" / "review_send_back"
    d.mkdir(parents=True, exist_ok=True)
    path = d / f"{utc_now().strftime('%Y%m%d-%H%M%S-%f')}-{record.get('id', 'record')}.json"
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as fh:
        fh.write(json.dumps(record, ensure_ascii=False, default=str, indent=1))
    return path.name


def send_back(me: Person, live_id: str, note: str, key: str = "") -> dict[str, Any]:
    note = " ".join((note or "").split())[:1000]
    if len(note) < 4:
        raise ReviewError("empty", "Say what’s wrong, so the next reviewer knows what to look at.")
    backup, before_status, fields, url = "", "Live", {}, ""
    if _fixture():
        fields = {"Name": "test bill", "Bill Number": live_id}
    else:
        record = _live_record(live_id)
        fields = record.get("fields") or {}
        from eval_pipeline import record_url

        url = record_url(fields)
        before_status = fields.get("Review Status") or ""
        if before_status == SEND_BACK:
            raise ReviewError("already", "It’s already on its way back to Pending.", 409)
        if before_status not in ("", "Live"):
            raise ReviewError("changed", f"Its Review Status says {before_status}, so nothing was changed.", 409)
        try:
            backup = _write_backup(record)
            client = _client()
            client.update_record(client.live_table, live_id, {"Review Status": SEND_BACK})
        except Exception as exc:  # noqa: BLE001
            logger.exception("review published: send back failed for %s", live_id)
            raise ReviewError("airtable", AIRTABLE_DOWN, 502) from exc
    who = short_name(me.name, me.email)
    with transaction() as conn:
        conn.execute(
            "INSERT INTO published_marks(record_key, live_id, action, person_id, person_name, before_status, note, url, created_at) "
            "VALUES (?, ?, 'send_back', ?, ?, ?, ?, ?, ?)",
            (key or live_id, live_id, me.id, who, before_status, note, url, iso()),
        )
        audit.log("send_back", record_id=live_id, person_id=me.id, person_name=who, person_email=me.email,
                  bill=str(fields.get("Bill Number") or ""), title=str(fields.get("Name") or ""), why=note,
                  before={"Review Status": before_status or None}, after={"Review Status": SEND_BACK}, backup=backup, conn=conn)
    return {"sentBack": True, "by": who}


def undo_send_back(me: Person, live_id: str, key: str = "") -> dict[str, Any]:
    with connect() as conn:
        mark = row(conn, "SELECT * FROM published_marks WHERE live_id = ? AND action = 'send_back' ORDER BY id DESC", (live_id,))
    if not mark:
        raise ReviewError("not_found", "Nothing to take back.", 404)
    if not _fixture():
        record = _live_record(live_id)
        status = (record.get("fields") or {}).get("Review Status")
        if status != SEND_BACK:
            raise ReviewError("changed", f"Its Review Status now says {status or 'nothing'}, so nothing was changed.", 409)
        try:
            client = _client()
            client.update_record(client.live_table, live_id, {"Review Status": mark["before_status"] or None})
        except Exception as exc:  # noqa: BLE001
            raise ReviewError("airtable", AIRTABLE_DOWN, 502) from exc
    with transaction() as conn:
        conn.execute("DELETE FROM published_marks WHERE id = ?", (mark["id"],))
        audit.log("send_back_undone", record_id=live_id, person_id=me.id, person_name=short_name(me.name, me.email), person_email=me.email,
                  why="Took back the send-back", before={"Review Status": SEND_BACK}, after={"Review Status": mark["before_status"] or None}, conn=conn)
    return {"sentBack": False}


# --- G5 follow-up: the reviewer's note reaches the nightly job ---------------------------


def follow_up_send_backs() -> int:
    """For each send-back the approval sync has moved to Pending, file one ``review_now`` for the
    new Pending row with the reviewer's note, so it gets a full review even if every version
    agrees. Returns how many were filed. Safe to call often; does nothing in fixture mode."""
    if _fixture():
        return 0
    with connect() as conn:
        open_ = rows(conn, "SELECT * FROM published_marks WHERE action = 'send_back' AND request_id = '' AND url != ''")
    if not open_:
        return 0
    from airtable_fields import REVIEW_STATUS_PENDING
    from review import nightly

    client = _client()
    filed = 0
    for m in open_:
        try:
            pend = client.find_by_url(client.pending_table, m["url"])
            if not pend or (pend.get("fields") or {}).get("Review Status") != REVIEW_STATUS_PENDING:
                continue  # not moved yet
            # Claim the mark first, so two callers at once (the Published page, the sync loop)
            # can't both file a request for it.
            claim = f"claiming {iso()}"
            with transaction() as conn:
                if not conn.execute("UPDATE published_marks SET request_id = ? WHERE id = ? AND request_id = ''", (claim, m["id"])).rowcount:
                    continue
                email = conn.execute("SELECT email FROM people WHERE id = ?", (m["person_id"],)).fetchone()
            try:
                req = nightly._ns().append_request("review_now", pend["id"], by=email[0] if email else "", note=f"Sent back: {m['note']}")
            except Exception:
                with transaction() as conn:
                    conn.execute("UPDATE published_marks SET request_id = '' WHERE id = ? AND request_id = ?", (m["id"], claim))
                raise
            with transaction() as conn:
                conn.execute("UPDATE published_marks SET pending_id = ?, request_id = ? WHERE id = ? AND request_id = ?", (pend["id"], req["id"], m["id"], claim))
                audit.log("review_now", record_id=pend["id"], person_id=m["person_id"], person_name=m["person_name"], person_email=email[0] if email else "",
                          bill=str((pend.get("fields") or {}).get("Bill Number") or ""), title=str((pend.get("fields") or {}).get("Name") or ""),
                          why=f"Sent back from the site: {m['note']}", ref=f"request {req['id']}", conn=conn)
            filed += 1
        except Exception:  # noqa: BLE001 - try again on the next call
            logger.exception("review published: send-back follow-up failed for mark %s", m["id"])
    return filed


def sent_back_note(record_id: str) -> dict[str, Any] | None:
    """The reason a Pending row is up for review, when it came back from the site."""
    with connect() as conn:
        m = row(conn, "SELECT person_name, note, created_at FROM published_marks WHERE action = 'send_back' AND pending_id = ? ORDER BY id DESC", (record_id,))
    return {"by": m["person_name"], "note": m["note"], "at": m["created_at"]} if m else None
