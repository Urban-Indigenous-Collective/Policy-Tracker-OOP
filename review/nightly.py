"""Nightly → "Needs a person" (G3): rows the nightly job couldn't finish on its own.

Reads what the job wrote (``nightly_state``: results and state, on the discovery data volume)
and never writes those files. The portal's only writes are:

- an explanation fix: a reviewer edits the explanations that failed their checks; "Approve"
  re-runs the job's own checks (``explanation_pass.check``), then writes the row with the job's
  own closing step (``close_review_loop.closing_fields``): the locked answers, the
  explanations, at most a summary with contradicted sentences removed, Flags open 0 and
  Review Status Approved. The row is backed up first and must still say Pending Review.
- "Try again tonight" on a parked row: a ``try_again`` request through
  ``nightly_state.append_request`` (the agreed format). The job applies it once next night.

Test bills (fixture mode) use a built-in sample night on HR136 and never touch Airtable.
"""

from __future__ import annotations

import importlib.util
import json
import logging
import os
import re
from pathlib import Path
from typing import Any

from review import audit, config, waves
from review.auth import Person, short_name
from review.db import connect, iso, rows, transaction, utc_now
from review.service import ReviewError, lock_state

logger = logging.getLogger(__name__)

ROOT = Path(__file__).resolve().parents[1]
AIRTABLE_DOWN = "Couldn’t reach Airtable, so nothing changed. Try again in a moment."

# The six questions in the order the bill screen shows them, with the short names the mock uses.
QUESTIONS = [
    ("indigenous_representation", "Representation"),
    ("mechanisms", "Mechanisms"),
    ("centering_indigenous_voices", "Centering"),
    ("survivor_relative_input", "Survivor input"),
    ("prevention_efforts", "Prevention"),
    ("gender_inclusive", "Gender"),
]
HOUSE_STYLE = [
    "Start with the answer word.",
    "Quote the document exactly, in single quotes.",
    "End with “It is Yes because…”, “It is No because…” or “It is Somewhat rather than Yes because…”.",
    "Name the document’s own bodies, duties and numbers. No boilerplate.",
]
NOTE_KINDS = ("changed", "source_changed", "status", "set_aside")


def _fixture() -> bool:
    return config.wave_source() == "fixture"


def _ns():
    import nightly_state

    return nightly_state


def _closing_fields():
    """The nightly job's own closing step (scripts/close_review_loop.py), loaded by path."""
    spec = importlib.util.spec_from_file_location("close_review_loop", ROOT / "scripts" / "close_review_loop.py")
    mod = importlib.util.module_from_spec(spec)
    assert spec and spec.loader
    spec.loader.exec_module(mod)
    return mod.closing_fields


def _client():
    from airtable_client import AirtableClient

    return AirtableClient()


# --- reading the night ------------------------------------------------------------------


def _fixture_night() -> dict[str, Any]:
    """A sample night on the test bills, shaped like nightly_state.finish_night's results."""
    from review.fixtures import _BILLS

    hr = _BILLS["recFixtureHR136"]
    expl = {
        "indigenous_representation": ("Somewhat", "Somewhat. The task force includes 'One representative from Papa Ola Lokahi' as a nonvoting member, so a Native Hawaiian health body has a seat but no vote."),
        "mechanisms": ("Yes", "Yes. The task force must 'submit a report of its findings' to the legislature before the next session. It is Yes because the results are published."),
        "centering_indigenous_voices": ("Somewhat", "Somewhat. Papa Ola Lokahi sits on the task force as a nonvoting member, so Native Hawaiians are present without a say in its decisions. It is Somewhat rather than Yes because the role carries no vote."),
        "survivor_relative_input": ("No", "No. The task force has no seat for survivors or families, and nothing requires it to hear from them. It is No because survivors and families have no part in the study."),
        "prevention_efforts": ("Yes", "Yes. The task force is asked to 'conduct a study on missing and murdered Native Hawaiian women and girls' and its causes. It is Yes because a study aimed at causes counts."),
        "gender_inclusive": ("Yes", "Yes. It names 'Native Hawaiian women and girls' throughout, from its title to its resolved clauses. It is Yes because women and girls are named."),
    }
    text = hr["text"]
    from explanation_pass import check

    explanations = {}
    for q, (answer, e) in expl.items():
        problems = check(answer, e, text)
        explanations[q] = {"answer": answer, "explanation": e, "supported": True, "problems": problems, "flagged": bool(problems)}
    return {
        "finished_at": "2026-12-10T10:31:00+00:00",
        "night": "2026-12-10",
        "records": [{"record_id": "recFixtureS336", "written": False, "skipped": "the page blocks automated readers, so no text could be saved"}],
        "wave": {
            "held": [
                {"record_id": "recFixtureHR136", "state": "HI", "title": hr["title"], "kind": "explanation",
                 "why": "explanations for " + ", ".join(q for q, x in explanations.items() if x["flagged"]) + " need a look",
                 "explanations": explanations},
                {"record_id": "recFixtureHB251036", "state": "CO", "title": _BILLS["recFixtureHB251036"]["title"], "kind": "changed",
                 "why": "its flags changed since tonight's snapshot"},
            ],
            "parked": [{"record_id": "recFixtureS336", "title": _BILLS["recFixtureS336"]["title"], "state": "National", "failures": 3}],
            "not_written": [],
            "agreed_waiting": 0,
        },
    }


def _results() -> dict[str, Any]:
    if _fixture() and not os.getenv("NIGHTLY_VOTE_DIR"):
        return _fixture_night()
    try:
        return json.loads(_ns().results_path().read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}


def _handled() -> dict[str, dict[str, Any]]:
    """Record id → the portal's own action on it for the night shown (approved, try_again)."""
    with connect() as conn:
        out = {}
        for r in rows(conn, "SELECT * FROM nightly_actions ORDER BY id"):
            out[(r["night"], r["record_id"])] = r
        return out


def _bill_label(record_id: str) -> str:
    for it in waves.all_items(include_set_aside=True):
        if it["recordId"] == record_id:
            return it["billId"]
    return ""


def _state_name(state: Any) -> str:
    from slack_client import state_display_name

    return state_display_name(str(state or ""))


def humanize(problem: str) -> str:
    """explanation_pass.check's problem text, in the words the mock uses."""
    m = re.match(r"must start with '(.+)'$", problem)
    if m:
        return f"It has to start with the answer word: “{m.group(1)}”."
    m = re.match(r"needs a closing sentence beginning '(.+)'$", problem)
    if m:
        closing = re.sub(r"\b(yes|no|somewhat)\b", lambda w: w.group(1).capitalize(), m.group(1))
        return f"The closing sentence is missing. It needs “{closing}…”."
    m = re.match(r"length (\d+) outside 120-1400 characters$", problem)
    if m:
        return f"It’s {int(m.group(1)):,} characters; it needs 120 to 1,400."
    m = re.match(r"quote not found word for word in the document: '(.+)'$", problem)
    if m:
        return f"The quote isn’t in the document: ‘{m.group(1)}’. Use the document’s exact words."
    m = re.match(r"generic boilerplate: '(.+)'$", problem)
    if m:
        return f"Boilerplate: “{m.group(1)}”. Name the document’s own bodies, duties and numbers instead."
    return problem[:1].upper() + problem[1:]


def _explanation_view(h: dict[str, Any]) -> dict[str, Any]:
    ex = h.get("explanations") or {}
    qs = []
    for q, label in QUESTIONS:
        e = ex.get(q) or {}
        problems = list(e.get("problems") or [])
        if not e.get("supported", True):
            problems.append("The document doesn’t support this answer.")
        qs.append({"field": q, "label": label, "answer": e.get("answer") or "", "explanation": e.get("explanation") or "",
                   "problems": [humanize(p) for p in problems], "failing": bool(problems)})
    return {"questions": qs, "failingCount": sum(1 for x in qs if x["failing"])}


def needs_person(me: Person) -> dict[str, Any]:
    res = _results()
    wave = res.get("wave") or {}
    night = res.get("night") or ""
    handled = _handled()
    aside = waves.set_aside_records()
    skipped = {r.get("record_id"): r.get("skipped") or "" for r in res.get("records") or []}
    queued = {r["record_id"] for r in _queued_requests("try_again")}
    explanations, parked, notes = [], [], []
    for h in wave.get("held") or []:
        rid = h.get("record_id") or ""
        done = handled.get((night, rid))
        base = {"recordId": rid, "title": h.get("title") or "", "state": _state_name(h.get("state")), "billId": _bill_label(rid)}
        if h.get("kind") == "explanation" and h.get("explanations"):
            if rid in aside:
                notes.append({**base, "kind": "set_aside", "why": "a reviewer set it aside as not belonging"})
                continue
            explanations.append({**base, **_explanation_view(h), "why": h.get("why") or "", "link": link_for(rid),
                                 "approved": bool(done and done["action"] == "approved"),
                                 "approvedBy": done["person_name"] if done and done["action"] == "approved" else ""})
        else:
            notes.append({**base, "kind": h.get("kind") or "", "why": h.get("why") or ""})
    for p in wave.get("parked") or []:
        rid = p.get("record_id") or ""
        parked.append({"recordId": rid, "title": p.get("title") or "", "state": _state_name(p.get("state")), "billId": _bill_label(rid), "link": link_for(rid),
                       "flagged": rid in aside,
                       "failures": p.get("failures") or 0, "why": skipped.get(rid) or "", "queued": rid in queued,
                       "inWave": any(it["recordId"] == rid for it in waves.all_items(include_set_aside=True))})
    for n in wave.get("not_written") or []:
        rid = n.get("record_id") or ""
        if any(p["recordId"] == rid for p in parked):
            continue
        notes.append({"recordId": rid, "title": n.get("title") or "", "state": "", "billId": _bill_label(rid), "kind": "not_written", "why": n.get("why") or ""})
    open_expl = [e for e in explanations if not e["approved"]]
    open_parked = [p for p in parked if not p["queued"] and not p["flagged"]]
    return {
        "lastRun": res.get("finished_at"),
        "night": night,
        "explanations": explanations,
        "parked": parked,
        "notes": notes,
        "needsCount": len(open_expl) + len(open_parked),
        "agreedWaiting": int(wave.get("agreed_waiting") or 0),
        "houseStyle": HOUSE_STYLE,
        "syncProblems": _sync_problems(),
    }


def _sync_problems() -> int:
    from review import outbox

    return outbox.problems()


def _queued_requests(action: str) -> list[dict[str, Any]]:
    """Requests of this kind the job hasn't applied yet."""
    if _fixture() and not os.getenv("NIGHTLY_VOTE_DIR"):
        with connect() as conn:
            return [{"record_id": r["record_id"]} for r in rows(conn, "SELECT record_id FROM nightly_actions WHERE action = ?", (action,))]
    ns = _ns()
    done = ns.load_state().get("requests_done") or {}
    reqs = ns.read_requests()
    taken_back = {r.get("cancels") for r in reqs if r["action"] == "cancel"}
    return [r for r in reqs if r["action"] == action and r["id"] not in done and r["id"] not in taken_back]


def link_for(record_id: str) -> str:
    """The document's source link, for "Open the document"; empty when it can't be read."""
    if _fixture() and not os.getenv("NIGHTLY_VOTE_DIR"):
        from review.fixtures import _BILLS

        return (_BILLS.get(record_id) or {}).get("link") or ""
    try:
        f = _client().pending_table.get(record_id).get("fields") or {}
    except Exception:  # noqa: BLE001 - a missing link isn't worth failing the page
        return ""
    return str(f.get("Bill Overview (Link)") or f.get("Bill Text") or "")


def parked_item(record_id: str) -> dict[str, Any] | None:
    """A parked document shaped like a wave item (no waves), for flagging it or fixing its source."""
    for p in (_results().get("wave") or {}).get("parked") or []:
        if p.get("record_id") == record_id:
            return {"itemId": f"{record_id}:parked", "recordId": record_id, "wave": "", "billId": _bill_label(record_id),
                    "title": p.get("title") or "", "place": str(p.get("state") or "").upper(), "link": link_for(record_id), "docMeta": ""}
    return None


# --- explanations ---------------------------------------------------------------------


def _held(record_id: str) -> tuple[dict[str, Any], str]:
    res = _results()
    for h in (res.get("wave") or {}).get("held") or []:
        if h.get("record_id") == record_id and h.get("kind") == "explanation" and h.get("explanations"):
            return h, res.get("night") or ""
    raise ReviewError("not_found", "That document isn’t waiting for an explanation fix any more.", 404)


def _source_text(record_id: str, current: dict[str, Any]) -> tuple[str, bool]:
    """(the text to check quotes against, whether it's only the saved page). First choice is
    exactly what last night's explanation pass checked (primary plus related context, kept by
    the job for held rows); otherwise the saved page, in the job's link order."""
    if _fixture() and not os.getenv("NIGHTLY_VOTE_DIR"):
        from review.fixtures import _BILLS

        return (_BILLS.get(record_id) or {}).get("text") or "", False
    held = _ns().held_source_text(record_id)
    if held is not None:
        return held, False
    urls = [str(current.get(k) or "") for k in ("Bill Overview (Link)", "Bill Overview", "Bill Text")]
    return waves._saved_text(urls), True  # noqa: SLF001


def _texts(held: dict[str, Any], body: dict[str, Any]) -> dict[str, str]:
    """The six explanations: the edited ones from the request, the rest as the job wrote them."""
    edits = body.get("explanations") if isinstance(body.get("explanations"), dict) else {}
    out = {}
    for q, _label in QUESTIONS:
        base = ((held.get("explanations") or {}).get(q) or {}).get("explanation") or ""
        t = edits.get(q, base)
        out[q] = re.sub(r"\s+", " ", str(t or "")).strip()[:3000]
    return out


def _check_all(held: dict[str, Any], texts: dict[str, str], source: str) -> dict[str, list[str]]:
    from explanation_pass import check

    out = {}
    for q, _label in QUESTIONS:
        answer = str(((held.get("explanations") or {}).get(q) or {}).get("answer") or "")
        problems = check(answer, texts[q], source) if answer else []
        out[q] = [humanize(p) for p in problems]
    return out


def _current(record_id: str) -> dict[str, Any]:
    if _fixture() and not os.getenv("NIGHTLY_VOTE_DIR"):
        from eval_pipeline import EVAL_FIELDS

        night = _fixture_night()
        held = next((h for h in night["wave"]["held"] if h["record_id"] == record_id and h.get("explanations")), None)
        answers = {col: (held["explanations"][q]["answer"] if held else None) for q, col in EVAL_FIELDS.items()}
        return {"id": record_id, "fields": {"Review Status": "Pending Review", **answers}}
    try:
        return _client().pending_table.get(record_id)
    except Exception as exc:  # noqa: BLE001
        import requests

        if isinstance(exc, requests.HTTPError) and exc.response is not None and exc.response.status_code == 404:
            raise ReviewError("gone", "Its Pending row is gone (published or deleted by the approval sync).", 409) from exc
        logger.exception("review nightly: couldn't read %s", record_id)
        raise ReviewError("airtable", AIRTABLE_DOWN, 502) from exc


def recheck(me: Person, record_id: str, body: dict[str, Any]) -> dict[str, Any]:
    held, _night = _held(record_id)
    texts = _texts(held, body)
    source, saved_page = _source_text(record_id, (_current(record_id).get("fields") or {}))
    problems = _check_all(held, texts, source)
    return {"problems": problems, "pass": not any(problems.values()), "savedPage": saved_page}


def _answers_still_current(record_id: str, answers: dict[str, Any], current: dict[str, Any]) -> None:
    """The answers the night locked, rebuilt the way prepare-settled builds them: the latest
    recorded portal answer for each flagged question, the row's own value for the rest. A 409
    if any changed since (an answer undone or reopened, edited in Airtable, or a re-vote)."""
    from eval_pipeline import EVAL_FIELDS, normalize_answer
    from needs_check import flagged_fields

    changed = AnswersChanged()
    flagged = flagged_fields(str(current.get("Needs check") or ""))
    with connect() as conn:
        recorded = {
            r["item_id"]: r
            for r in rows(
                conn,
                "SELECT item_id, final_answer, first_answer FROM answers WHERE status = 'recorded' AND record_id = ? ORDER BY id",
                (record_id,),
            )
        }
    for q, col in EVAL_FIELDS.items():
        if q in flagged:
            a = recorded.get(f"{record_id}:{q}")
            if not a:
                raise changed
            now = normalize_answer(a["final_answer"] or a["first_answer"])
        else:
            now = normalize_answer(current.get(col))
        if now != normalize_answer(answers.get(q)):
            raise changed


class AnswersChanged(ReviewError):
    def __init__(self) -> None:
        super().__init__("answers_changed", "Its answers changed since last night; tonight’s run will prepare it again.", 409)


def _record_url(fields: dict[str, Any]) -> str:
    from eval_pipeline import record_url

    return record_url(fields)


def _lock_id(record_id: str) -> str:
    return f"{record_id}:explanations"


def approve(me: Person, record_id: str, body: dict[str, Any]) -> dict[str, Any]:
    held, night = _held(record_id)
    if record_id in waves.set_aside_records():
        raise ReviewError("set_aside", "It’s flagged as not belonging, so it waits for a rule manager.", 409)
    held_by = lock_state(_lock_id(record_id), me)["lockedBy"]
    if held_by:
        raise ReviewError("locked", f"{held_by['name']} is fixing these explanations.", 409)
    with connect() as conn:
        done = conn.execute("SELECT person_name FROM nightly_actions WHERE night = ? AND record_id = ? AND action = 'approved'", (night, record_id)).fetchone()
    if done:
        raise ReviewError("done", f"{done[0]} already approved it.", 409)
    record = _current(record_id)
    current = record.get("fields") or {}
    status = current.get("Review Status")
    if status != "Pending Review":
        raise ReviewError("not_pending", f"Its Pending row now says {status or 'nothing'}, so nothing was changed.", 409)
    answers = {q: ((held.get("explanations") or {}).get(q) or {}).get("answer") for q, _l in QUESTIONS}
    _answers_still_current(record_id, answers, current)
    texts = _texts(held, body)
    source, saved_page = _source_text(record_id, current)
    problems = _check_all(held, texts, source)
    if any(problems.values()):
        return {"approved": False, "problems": problems, "pass": False, "savedPage": saved_page}
    fields, notes = _closing_fields()({"final": answers, "reviewed": {}}, {q: {"explanation": t} for q, t in texts.items()}, current)
    fields.update({"Flags open": 0, "Review Status": "Approved"})
    backup = ""
    if not (_fixture() and not os.getenv("NIGHTLY_VOTE_DIR")):
        try:
            backup = _write_backup(record)
            client = _client()
            client.update_record(client.pending_table, record_id, fields)
        except Exception as exc:  # noqa: BLE001
            logger.exception("review nightly: couldn't approve %s", record_id)
            raise ReviewError("airtable", AIRTABLE_DOWN, 502) from exc
    edited = {q: t for q, t in texts.items() if t != (((held.get("explanations") or {}).get(q) or {}).get("explanation") or "")}
    with transaction() as conn:
        conn.execute(
            "INSERT INTO nightly_actions(night, record_id, action, person_id, person_name, detail, created_at) VALUES (?, ?, 'approved', ?, ?, ?, ?)",
            (night, record_id, me.id, short_name(me.name, me.email),
             json.dumps({"explanations": texts, "removed_sentences": notes.get("removed_sentences"), "url": _record_url(current)}), iso()),
        )
        audit.log("explanations_approved", record_id=record_id, person_id=me.id, person_name=short_name(me.name, me.email), person_email=me.email,
                  bill=_bill_label(record_id), title=held.get("title") or "",
                  why=(held.get("why") or "") + (f". Removed summary sentences: {notes.get('removed_sentences')}" if notes.get("removed_sentences") else ""),
                  before={q: ((held.get("explanations") or {}).get(q) or {}).get("explanation") for q in edited},
                  after={"answers": answers, "edited explanations": edited}, night=night, backup=backup, conn=conn)
    waves.clear_cache()
    return {"approved": True, "problems": problems, "pass": True, "savedPage": saved_page, "removedSentences": notes.get("removed_sentences") or []}


def _write_backup(record: dict[str, Any]) -> str:
    d = config.db_path().parent / "backups" / "review_nightly"
    d.mkdir(parents=True, exist_ok=True)
    path = d / f"{utc_now().strftime('%Y%m%d-%H%M%S-%f')}-{record.get('id', 'record')}.json"
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as fh:
        fh.write(json.dumps(record, ensure_ascii=False, default=str, indent=1))
    return path.name


# --- parked ---------------------------------------------------------------------------


def try_again(me: Person, record_id: str) -> dict[str, Any]:
    res = _results()
    parked = {p.get("record_id") for p in (res.get("wave") or {}).get("parked") or []}
    if record_id not in parked:
        raise ReviewError("not_found", "That document isn’t parked any more.", 404)
    if any(r["record_id"] == record_id for r in _queued_requests("try_again")):
        return {"queued": True}
    request_id = ""
    if not (_fixture() and not os.getenv("NIGHTLY_VOTE_DIR")):
        request_id = _ns().append_request("try_again", record_id, by=me.email, note="Try again tonight (review portal)")["id"]
    with transaction() as conn:
        conn.execute(
            "INSERT INTO nightly_actions(night, record_id, action, person_id, person_name, detail, created_at) VALUES (?, ?, 'try_again', ?, ?, ?, ?)",
            (res.get("night") or "", record_id, me.id, short_name(me.name, me.email), json.dumps({"request_id": request_id}), iso()),
        )
        audit.log("try_again", record_id=record_id, person_id=me.id, person_name=short_name(me.name, me.email), person_email=me.email,
                  bill=_bill_label(record_id), why="Parked after failed nights", ref=f"request {request_id}" if request_id else "",
                  night=res.get("night") or "", conn=conn)
    return {"queued": True}


def undo_try_again(me: Person, record_id: str) -> dict[str, Any]:
    return _undo(me, record_id, "try_again", "Tonight’s run already took it; its failure count resets.")


def _undo(me: Person, record_id: str, action: str, taken_message: str) -> dict[str, Any]:
    """Take a request back before a night reads it: a ``cancel`` request (eval session,
    893d837). ``request_taken`` (517e299) says when a night has already read it, whether that
    night finished or is still running."""
    with connect() as conn:
        act = conn.execute(
            "SELECT id, detail FROM nightly_actions WHERE record_id = ? AND action = ? ORDER BY id DESC", (record_id, action)
        ).fetchone()
    if not act:
        raise ReviewError("not_found", "Nothing to take back.", 404)
    request_id = (json.loads(act[1] or "{}") or {}).get("request_id") or ""
    if request_id:
        ns = _ns()
        if ns.request_taken(request_id):
            raise ReviewError("taken", taken_message, 409)
        cancel_id = ns.append_request("cancel", record_id, by=me.email, cancels=request_id, note="Undo (review portal)")["id"]
    else:
        cancel_id = ""
    with transaction() as conn:
        conn.execute("DELETE FROM nightly_actions WHERE id = ?", (act[0],))
        audit.log("request_cancelled", record_id=record_id, person_id=me.id, person_name=short_name(me.name, me.email), person_email=me.email,
                  bill=_bill_label(record_id), why=f"Took back {action.replace('_', ' ')}", ref=f"request {request_id}" if request_id else "",
                  after={"cancel request": cancel_id, "cancels": request_id} if request_id else None, conn=conn)
    return {"queued": False}


# --- the holding list (G4) --------------------------------------------------------------


def _fixture_holding() -> list[dict[str, Any]]:
    """Test bills standing in for documents every version agreed on."""
    from review.fixtures import _BILLS

    rows_ = []
    for rid, answers, found in (
        ("recFixtureAJR17", ["Yes", "No", "Yes", "No", "Somewhat", "Yes"], "2026-11-28"),
        ("recFixtureHB251036", ["Somewhat", "No", "No", "Yes", "Yes", "Yes"], "2026-12-01"),
    ):
        b = _BILLS[rid]
        from eval_pipeline import EVAL_FIELDS

        fields = {"Name": b["title"], "Bill Number": b["billId"], "State": b["place"].split(" · ")[0].title(), "Bill Overview (Link)": b["link"], "Discovered On": found}
        fields.update({col: a for (q, col), a in zip(EVAL_FIELDS.items(), answers)})
        rows_.append({"id": rid, "fields": fields})
    return rows_


def _agreed_rows(ids: list[str]) -> list[dict[str, Any]]:
    if _fixture() and not os.getenv("NIGHTLY_VOTE_DIR"):
        return _fixture_holding()
    if not ids:
        return []
    out: list[dict[str, Any]] = []
    client = _client()
    for i in range(0, len(ids), 40):
        chunk = ids[i:i + 40]
        formula = "OR(" + ",".join(f"RECORD_ID()='{rid}'" for rid in chunk if _REC.match(rid)) + ")"
        out.extend(client.pending_table.all(formula=formula))
    return out


_REC = re.compile(r"^rec[A-Za-z0-9]+$")


def holding(me: Person) -> dict[str, Any]:
    """Documents every version agreed on: they wait for the 95% bar and take no wave room."""
    from eval_pipeline import EVAL_FIELDS, guess_doc_type, normalize_answer

    if _fixture() and not os.getenv("NIGHTLY_VOTE_DIR"):
        ids = [r["id"] for r in _fixture_holding()]
        placed: list[str] = []
    else:
        state = _ns().load_state()
        placed = list(state.get("review_now") or [])
        # A Review now document whose vote failed one night leaves "agreed" but stays in
        # review_now until it's placed: keep it on the list, marked as going in tonight.
        ids = list(dict.fromkeys([*(state.get("agreed") or []), *placed]))
    try:
        records = _agreed_rows(ids)
    except Exception:  # noqa: BLE001
        logger.exception("review nightly: couldn't read the holding list")
        return {"rows": [], "total": len(ids), "error": "Couldn’t reach Airtable. Try again in a moment."}
    asked = {r["record_id"] for r in _queued_requests("review_now")}
    aside = waves.set_aside_records()
    today = utc_now().date()
    out = []
    for rec in records:
        f = rec.get("fields") or {}
        if f.get("Review Status") not in (None, "Pending Review"):
            continue
        found = str(f.get("Discovered On") or "")[:10]
        try:
            from datetime import date

            waited = (today - date.fromisoformat(found)).days
        except ValueError:
            waited = None
        out.append({
            "recordId": rec["id"],
            "billId": str(f.get("Bill Number") or "").strip(),
            "title": str(f.get("Name") or "").strip(),
            "state": _state_name(f.get("State")),
            "type": guess_doc_type(f),
            "answers": {q: normalize_answer(f.get(col)) or "" for q, col in EVAL_FIELDS.items()},
            "waitedDays": waited,
            "asked": rec["id"] in asked or rec["id"] in placed,
            # A night already read the request: it goes in the next wave, no Undo.
            "placed": rec["id"] in placed,
            "flagged": rec["id"] in aside,
            "link": str(f.get("Bill Overview (Link)") or f.get("Bill Text") or ""),
        })
    out.sort(key=lambda r: -(r["waitedDays"] or 0))
    return {"rows": out, "total": len(out), "questions": [{"field": q, "label": label} for q, label in QUESTIONS]}


def review_now(me: Person, record_id: str) -> dict[str, Any]:
    if _fixture() and not os.getenv("NIGHTLY_VOTE_DIR"):
        agreed = {r["id"] for r in _fixture_holding()}
    else:
        agreed = set(_ns().load_state().get("agreed") or [])
    if record_id not in agreed:
        raise ReviewError("not_found", "That document isn’t on the holding list any more.", 404)
    if record_id in waves.set_aside_records():
        raise ReviewError("set_aside", "It’s flagged as not belonging, so it waits for a rule manager.", 409)
    if any(r["record_id"] == record_id for r in _queued_requests("review_now")):
        return {"queued": True}
    request_id = ""
    if not (_fixture() and not os.getenv("NIGHTLY_VOTE_DIR")):
        request_id = _ns().append_request("review_now", record_id, by=me.email, note="Review now (review portal)")["id"]
    with transaction() as conn:
        conn.execute(
            "INSERT INTO nightly_actions(night, record_id, action, person_id, person_name, detail, created_at) VALUES ('', ?, 'review_now', ?, ?, ?, ?)",
            (record_id, me.id, short_name(me.name, me.email), json.dumps({"request_id": request_id}), iso()),
        )
        audit.log("review_now", record_id=record_id, person_id=me.id, person_name=short_name(me.name, me.email), person_email=me.email,
                  bill=_bill_label(record_id), why="Every version agreed; asked for a full review", ref=f"request {request_id}" if request_id else "", conn=conn)
    return {"queued": True}


def undo_review_now(me: Person, record_id: str) -> dict[str, Any]:
    return _undo(me, record_id, "review_now", "Tonight’s run already took it; it’s in the next wave.")


# --- the 95% bar (G9) ----------------------------------------------------------------------


def bar(me: Person) -> dict[str, Any]:
    """How often answers every version agreed on are right, against reviewers' blind first
    answers: the eval session's ``agreement_bar.progress`` over the job's answer log and this
    portal's database, overall and by document type. Misses are listed for admins only."""
    import agreement_bar

    log = agreement_bar.load_items_log(_ns().items_log_path())
    result = agreement_bar.progress(log, agreement_bar.first_answers(config.db_path()))
    misses = result.get("misses") or []
    out = {"bar": result["bar"], "overall": result["overall"], "byType": result["by_type"], "missCount": len(misses)}
    if me.is_admin or me.is_rule_manager:
        labels = {it["itemId"]: it["billId"] for it in waves.all_items(include_set_aside=True)}
        out["misses"] = [
            {"itemId": m["item_id"], "billId": labels.get(m["item_id"], ""), "question": _question_label(m["item_id"]),
             "docType": m.get("doc_type") or "other", "agreed": m.get("agreed"), "reviewer": m.get("reviewer")}
            for m in misses
        ]
    return out


def _question_label(item_id: str) -> str:
    field = item_id.split(":", 1)[1] if ":" in item_id else ""
    return dict(QUESTIONS).get(field, field)
