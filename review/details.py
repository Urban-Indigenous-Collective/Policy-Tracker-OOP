"""A document's details beyond the six answers (G2): State, Name, Categories, Summary and the
source link, edited on the bill screen and written straight to the Pending row.

Every save backs the row up first, writes only the fields that changed, and keeps the before
and after in ``detail_edits``. The nightly closing step re-reads the row and keeps these
edits; a field edited after the vote marks the row "changed since the snapshot", which the
nightly job treats as a reviewer edit (intended).

Test bills (fixture mode) never touch Airtable: their edits live in ``detail_edits`` only.
"""

from __future__ import annotations

import json
import logging
import os
from typing import Any

from review import config, waves
from review.auth import Person, short_name
from review.db import connect, iso, row, transaction, utc_now
from review.service import ReviewError, lock_state

logger = logging.getLogger(__name__)

FIELDS = ("State", "Name", "Categories", "Summary", "Bill Overview (Link)")
# The six real categories. The Pending table's choices also hold dozens of stringified lists
# left by old writes; only these are offered (the API can't create options anyway).
CATEGORIES = ("Taskforce", "Day of Recognition", "US Law Enforcement", "Tribal Law Enforcement", "Data Collection", "MMIP Relatives")
AIRTABLE_DOWN = "Couldn’t reach Airtable, so nothing changed. Try again in a moment."


def _states() -> dict[str, str]:
    from slack_client import STATE_NAMES

    return {"National": "National", **{code: name for code, name in sorted(STATE_NAMES.items(), key=lambda kv: kv[1])}}


def _fixture() -> bool:
    return config.wave_source() == "fixture"


def _client():
    from airtable_client import AirtableClient

    return AirtableClient()


def _record_id(item_id: str) -> str:
    return item_id.split(":")[0]


# --- reading ---------------------------------------------------------------------------


def _fixture_fields(record_id: str) -> dict[str, Any]:
    from review.fixtures import _BILLS

    bill = _BILLS.get(record_id)
    if not bill:
        raise ReviewError("not_found", "That document isn’t in a wave any more.", 404)
    state_name = bill["place"].split(" · ")[0].title()
    code = next((c for c, n in _states().items() if n.lower() == state_name.lower()), "National")
    fields: dict[str, Any] = {"State": code, "Name": bill["title"], "Categories": [], "Summary": "", "Bill Overview (Link)": bill["link"]}
    with connect() as conn:
        last = row(conn, "SELECT after FROM detail_edits WHERE record_id = ? ORDER BY id DESC", (record_id,))
    if last:
        fields.update(json.loads(last["after"]))
    return fields


def _airtable_fields(record_id: str) -> dict[str, Any]:
    import requests

    try:
        record = _client().pending_table.get(record_id)
    except requests.HTTPError as exc:
        if exc.response is not None and exc.response.status_code == 404:
            raise ReviewError("gone", "Its Pending row is gone (published or deleted by the approval sync).", 404) from exc
        raise
    return record


def _view(record_id: str, fields: dict[str, Any]) -> dict[str, Any]:
    states = _states()
    state = str(fields.get("State") or "").strip()
    with connect() as conn:
        last = row(conn, "SELECT person_name, created_at FROM detail_edits WHERE record_id = ? ORDER BY id DESC", (record_id,))
    cats = [c for c in (fields.get("Categories") or []) if isinstance(c, str)]
    return {
        "recordId": record_id,
        "state": state,
        "stateText": "National" if state in ("National", "US", "") else f"{state} · {states.get(state, state)}",
        "name": str(fields.get("Name") or fields.get("Title") or "").strip(),
        "categories": [c for c in cats if c in CATEGORIES],
        # Junk choices on the row (stringified lists) are shown so nobody wonders where they went;
        # saving the categories drops them.
        "otherCategories": [c for c in cats if c not in CATEGORIES],
        "summary": str(fields.get("Summary") or "").strip(),
        "link": str(fields.get("Bill Overview (Link)") or "").strip(),
        "states": [{"code": c, "name": n} for c, n in states.items()] + ([{"code": "US", "name": "National (US)"}] if state == "US" else []),
        "categoryChoices": list(CATEGORIES),
        "lastEdit": {"by": last["person_name"], "at": last["created_at"]} if last else None,
    }


def get(me: Person, item_id: str) -> dict[str, Any]:
    record_id = _record_id(item_id)
    if not waves.item_by_id(item_id, include_set_aside=True):
        raise ReviewError("not_found", "That document isn’t in a wave any more.", 404)
    if _fixture():
        return _view(record_id, _fixture_fields(record_id))
    try:
        record = _airtable_fields(record_id)
    except ReviewError:
        raise
    except Exception as exc:  # noqa: BLE001
        logger.exception("review details: couldn't read %s", record_id)
        raise ReviewError("airtable", "Couldn’t reach Airtable. Try again in a moment.", 502) from exc
    return _view(record_id, record.get("fields") or {})


# --- saving ----------------------------------------------------------------------------


def validate(body: dict[str, Any], current: dict[str, Any]) -> dict[str, Any]:
    """The fields to write: only those that changed, each checked. Raises with the first problem."""
    out: dict[str, Any] = {}
    if "state" in body:
        state = str(body.get("state") or "").strip()
        allowed = set(_states()) | ({"US"} if current.get("State") == "US" else set())
        if state not in allowed:
            raise ReviewError("bad_state", "Pick a state, or National.")
        if state != (current.get("State") or ""):
            out["State"] = state
    if "name" in body:
        name = " ".join(str(body.get("name") or "").split())
        if not name:
            raise ReviewError("bad_name", "The name can’t be empty.")
        if len(name) > 1000:
            raise ReviewError("bad_name", "The name is too long.")
        if name != str(current.get("Name") or "").strip():
            out["Name"] = name
    if "categories" in body:
        cats = body.get("categories")
        if not isinstance(cats, list) or any(c not in CATEGORIES for c in cats):
            raise ReviewError("bad_categories", "Pick categories from the list.")
        picked = [c for c in CATEGORIES if c in cats]
        if picked != list(current.get("Categories") or []):
            out["Categories"] = picked
    if "summary" in body:
        summary = str(body.get("summary") or "").strip()
        if len(summary) > 20000:
            raise ReviewError("bad_summary", "The summary is too long.")
        if summary != str(current.get("Summary") or "").strip():
            out["Summary"] = summary
    if "link" in body:
        link = str(body.get("link") or "").strip()
        if not (link.startswith("http://") or link.startswith("https://")) or " " in link or len(link) < 12:
            raise ReviewError("bad_link", "The link has to start with http:// or https://.")
        if link != str(current.get("Bill Overview (Link)") or "").strip():
            out["Bill Overview (Link)"] = link
    return out


def _write_backup(record: dict[str, Any]) -> None:
    d = config.db_path().parent / "backups" / "review_details"
    d.mkdir(parents=True, exist_ok=True)
    path = d / f"{utc_now().strftime('%Y%m%d-%H%M%S-%f')}-{record.get('id', 'record')}.json"
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as fh:
        fh.write(json.dumps(record, ensure_ascii=False, default=str, indent=1))


def save(me: Person, item_id: str, body: dict[str, Any]) -> dict[str, Any]:
    record_id = _record_id(item_id)
    items = [it for it in waves.all_items(include_set_aside=True) if it["recordId"] == record_id]
    if not items:
        raise ReviewError("not_found", "That document isn’t in a wave any more.", 404)
    for it in items:
        held = lock_state(it["itemId"], me)["lockedBy"]
        if held:
            raise ReviewError("locked", f"{held['name']} has this document open.", 409)
    if _fixture():
        current = _fixture_fields(record_id)
        changes = validate(body, current)
    else:
        try:
            record = _airtable_fields(record_id)
        except ReviewError:
            raise
        except Exception as exc:  # noqa: BLE001
            logger.exception("review details: couldn't read %s", record_id)
            raise ReviewError("airtable", AIRTABLE_DOWN, 502) from exc
        current = record.get("fields") or {}
        changes = validate(body, current)
        if changes:
            try:
                _write_backup(record)
                client = _client()
                client.update_record(client.pending_table, record_id, changes)
            except Exception as exc:  # noqa: BLE001
                logger.exception("review details: couldn't write %s", record_id)
                raise ReviewError("airtable", AIRTABLE_DOWN, 502) from exc
    if changes:
        before = {k: current.get(k) for k in changes}
        with transaction() as conn:
            conn.execute(
                "INSERT INTO detail_edits(record_id, person_id, person_name, before, after, created_at) VALUES (?, ?, ?, ?, ?, ?)",
                (record_id, me.id, short_name(me.name, me.email), json.dumps(before, default=str), json.dumps(changes, default=str), iso()),
            )
        waves.clear_cache()  # the title and state on the bill screen come from the wave cache
    merged = {**current, **changes}
    out = _view(record_id, merged)
    out["changed"] = sorted(changes)
    return out
