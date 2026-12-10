"""A document's details beyond the six answers (G2): State, Name, Categories, Summary and the
source link, edited on the bill screen and written straight to the Pending row.

The client sends what it loaded and what it wants. Only fields the person changed are written,
and only while the row still has the value they loaded (otherwise a 409, so a summary the
nightly close-out trimmed, or a name fixed in Airtable, is never written back). Every save
backs the row up first and keeps the before and after in ``detail_edits``. Only rows still
waiting for review (Pending Review) can be edited.

How the nightly close-out treats these edits (eval session, e0dee4c):
- Summary: it re-reads the row at apply time and drops contradicted sentences from the
  current summary, so a reviewer's rewrite is kept.
- Name, State, Categories: it never writes them.
- Source link: answers given against the old document no longer fit, so the close-out holds
  the row as "source_changed" when ``detail_edits`` has a link edit for it, or when the link
  moved since prepare-settled. The holding list (G4) shows it.

Test bills (fixture mode) never touch Airtable: their edits live in ``detail_edits`` only.
"""

from __future__ import annotations

import json
import logging
import os
import re
from typing import Any

from review import audit, config, waves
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


def parse_categories(raw: Any) -> list[str]:
    """The real categories in a row's Categories, in list order. Old writes stored whole lists
    as one choice ("['Taskforce', 'Data Collection']"); those count as the names inside."""
    found: set[str] = set()
    for entry in raw or []:
        if not isinstance(entry, str):
            continue
        if entry in CATEGORIES:
            found.add(entry)
            continue
        for name in CATEGORIES:
            if f"'{name}'" in entry or f'"{name}"' in entry or entry.strip("[]'\" ") == name:
                found.add(name)
    return [c for c in CATEGORIES if c in found]


def _known(item_id: str) -> bool:
    """In a wave, or parked by the nightly job (G3: "Fix the source" on a parked document)."""
    if waves.item_by_id(item_id, include_set_aside=True):
        return True
    from review import nightly

    return nightly.parked_item(_record_id(item_id)) is not None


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
    real = parse_categories(cats)
    return {
        "recordId": record_id,
        "state": state,
        "stateText": "National" if state in ("National", "US", "") else f"{state} · {states.get(state, state)}",
        "name": str(fields.get("Name") or fields.get("Title") or "").strip(),
        "categories": real,
        # Entries that aren't one of the six as written (stringified lists). Their names are
        # already in "categories"; changing the categories rewrites them as plain names.
        "otherCategories": [c for c in cats if c not in CATEGORIES],
        "summary": str(fields.get("Summary") or "").strip(),
        "link": str(fields.get("Bill Overview (Link)") or "").strip(),
        "states": [{"code": c, "name": n} for c, n in states.items()] + ([{"code": "US", "name": "National (US)"}] if state == "US" else []),
        "categoryChoices": list(CATEGORIES),
        "lastEdit": {"by": last["person_name"], "at": last["created_at"]} if last else None,
    }


def get(me: Person, item_id: str) -> dict[str, Any]:
    record_id = _record_id(item_id)
    if not _known(item_id):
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


_KEYS = {"state": "State", "name": "Name", "categories": "Categories", "summary": "Summary", "link": "Bill Overview (Link)"}
_LABEL = {"State": "State", "Name": "Name", "Categories": "Categories", "Summary": "Summary", "Bill Overview (Link)": "The source link"}


def _norm(field: str, value: Any) -> Any:
    """A field's value as the card shows it, for comparing loaded, wanted and current."""
    if field == "Categories":
        return parse_categories(value if isinstance(value, list) else [])
    if field == "Name":
        return " ".join(str(value or "").split())
    return str(value or "").strip()


def _check(field: str, value: Any, current: dict[str, Any]) -> Any:
    """The value to write for one field, checked. Raises with the problem."""
    if field == "State":
        allowed = set(_states()) | ({"US"} if current.get("State") == "US" else set())
        if value not in allowed:
            raise ReviewError("bad_state", "Pick a state, or National.")
        return value
    if field == "Name":
        if not value:
            raise ReviewError("bad_name", "The name can’t be empty.")
        if len(value) > 1000:
            raise ReviewError("bad_name", "The name is too long.")
        return value
    if field == "Categories":
        if not isinstance(value, list) or any(c not in CATEGORIES for c in value):
            raise ReviewError("bad_categories", "Pick categories from the list.")
        return [c for c in CATEGORIES if c in value]
    if field == "Summary":
        if len(value) > 20000:
            raise ReviewError("bad_summary", "The summary is too long.")
        return value
    link = value
    if not re.fullmatch(r"https?://[!-~]{4,2000}", link):
        raise ReviewError("bad_link", "The link has to start with http:// or https://.")
    return link


def validate(body: dict[str, Any], current: dict[str, Any]) -> dict[str, Any]:
    """The fields to write: only those the person changed from what they loaded, each checked,
    and each only while the row still has the loaded value (409 otherwise)."""
    loaded = body.get("loaded")
    value = body.get("value")
    if not isinstance(loaded, dict) or not isinstance(value, dict):
        raise ReviewError("bad_request", "Reload the page and try again.")
    if "categories" in value and not isinstance(value.get("categories"), list):
        raise ReviewError("bad_categories", "Pick categories from the list.")
    out: dict[str, Any] = {}
    for key, field in _KEYS.items():
        if key not in value:
            continue
        want = _norm(field, value[key]) if field != "Categories" else [c for c in CATEGORIES if c in value[key]]
        if field == "Categories" and any(c not in CATEGORIES for c in value[key]):
            raise ReviewError("bad_categories", "Pick categories from the list.")
        was = _norm(field, loaded.get(key)) if field != "Categories" else [c for c in CATEGORIES if c in (loaded.get(key) or [])]
        if want == was:
            continue
        if _norm(field, current.get(field)) != was:
            raise ReviewError("changed", f"{_LABEL[field]} changed since you opened it. Reload to see the new value.", 409)
        out[field] = _check(field, want, current)
    return out


def _write_backup(record: dict[str, Any]) -> str:
    d = config.db_path().parent / "backups" / "review_details"
    d.mkdir(parents=True, exist_ok=True)
    path = d / f"{utc_now().strftime('%Y%m%d-%H%M%S-%f')}-{record.get('id', 'record')}.json"
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as fh:
        fh.write(json.dumps(record, ensure_ascii=False, default=str, indent=1))
    return path.name


def save(me: Person, item_id: str, body: dict[str, Any]) -> dict[str, Any]:
    record_id = _record_id(item_id)
    items = [it for it in waves.all_items(include_set_aside=True) if it["recordId"] == record_id]
    if not items and not _known(item_id):
        raise ReviewError("not_found", "That document isn’t in a wave any more.", 404)
    if record_id in waves.set_aside_records():
        raise ReviewError("set_aside", "It’s flagged as not belonging, so it can’t be edited until a rule manager decides.", 409)
    for it in items:
        held = lock_state(it["itemId"], me)["lockedBy"]
        if held:
            raise ReviewError("locked", f"{held['name']} has this document open.", 409)
    backup = ""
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
        status = current.get("Review Status")
        if status != "Pending Review":
            raise ReviewError("not_pending", f"Its Pending row now says {status or 'nothing'}, so it can’t be edited here.", 409)
        changes = validate(body, current)
        if changes:
            try:
                backup = _write_backup(record)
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
            label = (items[0]["billId"] if items else "") or str(current.get("Bill Number") or "")
            audit.log("details_edited", record_id=record_id, person_id=me.id, person_name=short_name(me.name, me.email), person_email=me.email,
                      bill=label, title=str(current.get("Name") or ""), why="Changed: " + ", ".join(sorted(changes)),
                      before=before, after=changes, backup=backup, conn=conn)
        waves.clear_cache()  # the title and state on the bill screen come from the wave cache
    merged = {**current, **changes}
    out = _view(record_id, merged)
    out["changed"] = sorted(changes)
    return out
