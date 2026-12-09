"""Proposed rule changes and the rule managers' decisions.

A reviewer proposes new wording for one line of the wave's rule (or a new line), with the
bill, its focus quotes and any exchange with the model attached. Every rule manager gets an
email. A rule manager approves (optionally with edited wording) or rejects, with a note
emailed to the proposer. Approved wording shows to reviewers right away and reaches the
model's prompt only at the next release (``prompt_status``).
"""

from __future__ import annotations

import json
import logging
import sqlite3
from typing import Any

from review import emails, waves
from review.auth import Person, short_name
from review.db import connect, iso, row, rows, transaction
from review.rules import RULES, line_text
from review.service import ReviewError, current_answers

logger = logging.getLogger(__name__)

LINES = ("Yes", "Somewhat", "No", "New")

# The three real Dec 8 changes shown in the Decided table. They are already part of the
# rule text, so they carry no replacement wording (final_text stays empty).
HISTORY = [
    ("indigenous_representation", "Yes", "A well-known Indigenous organization named in the text counts, even when the text doesn’t describe it.", "HR136"),
    ("indigenous_representation", "Yes", "Working with a body whose own law seats Tribes counts as a seat.", "HB25-1036"),
    ("indigenous_representation", "No", "Seeking recommendations from Tribes is consultation from outside.", "AJR17"),
]


def seed_history(conn: sqlite3.Connection) -> None:
    if conn.execute("SELECT 1 FROM meta WHERE key = 'history_seeded'").fetchone():
        return
    conn.execute("INSERT OR IGNORE INTO meta(key, value) VALUES ('history_seeded', '1')")
    for wave, line, text, bill in HISTORY:
        conn.execute(
            "INSERT INTO proposals(wave, line, proposed_text, bill_label, proposed_by_name, created_at, status, "
            "decided_at, final_text, prompt_status) VALUES (?, ?, ?, ?, 'Austin S.', ?, 'approved', ?, '', 'next_release')",
            (wave, line, text, bill, "2026-12-08T17:00:00+00:00", "2026-12-08T17:00:00+00:00"),
        )


def _title(text: str) -> str:
    first = text.strip().split(". ")[0].rstrip(".")
    return first if len(first) <= 110 else first[:107].rsplit(" ", 1)[0] + "…"


def create(me: Person, *, item_id: str, line: str, text: str, why: str, answer_id: int | None) -> dict[str, Any]:
    item = waves.item_by_id(item_id)
    if not item:
        raise ReviewError("not_found", "That bill isn't flagged any more.", 404)
    if line not in LINES:
        raise ReviewError("bad_line", "Pick which line of the rule.")
    text = (text or "").strip()
    if len(text) < 8:
        raise ReviewError("empty", "Write the wording you'd propose.")
    exchange: list[dict[str, Any]] = []
    reviewer_answer = ""
    with transaction() as conn:
        seed_history(conn)
        if answer_id:
            a = row(conn, "SELECT * FROM answers WHERE id = ? AND person_id = ?", (answer_id, me.id))
            if a:
                exchange = json.loads(a["exchange"] or "[]")
                reviewer_answer = a["first_answer"]
        before = line_text(conn, item["wave"], line) if line != "New" else ""
        quotes = [{k: q.get(k) for k in ("pre", "mark", "post")} for q in item["quotes"]]
        cur = conn.execute(
            "INSERT INTO proposals(wave, line, line_before, proposed_text, why, item_id, record_id, bill_label, "
            "bill_title, bill_place, quotes, exchange, reviewer_answer, draft_answer, proposed_by, proposed_by_name, "
            "created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                item["wave"], line, before, text[:2000], (why or "").strip()[:1000], item_id, item["recordId"],
                item["billId"], item["title"], item["place"], json.dumps(quotes), json.dumps(exchange),
                reviewer_answer, item["draft"] if reviewer_answer else "", me.id, short_name(me.name, me.email), iso(),
            ),
        )
        pid = int(cur.lastrowid)
        managers = rows(
            conn,
            "SELECT email, name FROM people WHERE status = 'active' AND (rule_manager = 1 OR email = ?)",
            (_owner(),),
        )
    p = detail(pid)
    for m in managers:
        try:
            emails.send_rule_change_proposed(m["email"], p)
        except Exception:  # noqa: BLE001 - the proposal is saved; mail is best effort
            logger.exception("review: rule change email failed for proposal %s", pid)
    return {"id": pid}


def _owner() -> str:
    from review import config

    return config.owner_email()


def _conflict(conn: sqlite3.Connection, p: dict[str, Any]) -> str:
    """Warn when an earlier approved change touched the same line or came from the same bill."""
    earlier = rows(
        conn,
        "SELECT * FROM proposals WHERE status = 'approved' AND wave = ? AND id != ? AND (line = ? OR (bill_label != '' AND bill_label = ?)) "
        "ORDER BY decided_at DESC",
        (p["wave"], p["id"], p["line"], p["bill_label"]),
    )
    if not earlier:
        return ""
    e = earlier[0]
    when = _short_date(e.get("decided_at"))
    src = f" that came from {e['bill_label']}" if e.get("bill_label") else ""
    return f"This may reverse the {when} change{src} to the {e['line']} line: {e['proposed_text']}"


def _short_date(raw: str | None) -> str:
    if not raw:
        return ""
    from datetime import datetime

    try:
        d = datetime.fromisoformat(raw)
    except ValueError:
        return raw[:10]
    return f"{d.strftime('%b')} {d.day}"


def _affected(conn: sqlite3.Connection, p: dict[str, Any]) -> list[dict[str, Any]]:
    """Recorded answers the change could move: the source bill's answer, and other answers in
    the wave recorded the same way, which read the rule the same way."""
    if not p.get("item_id"):
        return []
    items = {it["itemId"]: it for it in waves.all_items() if it["wave"] == p["wave"]}
    cur = current_answers(conn, list(items))
    source = cur.get(p["item_id"])
    same = source["final_answer"] if source else p.get("reviewer_answer")
    out = []
    for item_id, a in cur.items():
        if a["status"] != "recorded":
            continue
        if item_id != p["item_id"] and (not same or a["final_answer"] != same):
            continue
        if p["line"] != "New" and a["final_answer"] == p["line"]:
            continue
        it = items.get(item_id) or {}
        state = (it.get("place") or "").split(" · ")[0].title()
        out.append(
            {
                "answerId": a["id"],
                "title": a["bill_title"] or it.get("title", ""),
                "place": " · ".join(x for x in (a["bill_label"], state, f"recorded {a['final_answer']}") if x),
                "answer": a["final_answer"],
            }
        )
    out.sort(key=lambda x: 0 if x["answerId"] == (source or {}).get("id") else 1)
    return out[:20]


def _story(p: dict[str, Any]) -> str:
    who = (p.get("proposed_by_name") or "The reviewer").split(" ")[0]
    answer, draft = p.get("reviewer_answer"), p.get("draft_answer")
    exchange = json.loads(p.get("exchange") or "[]")
    if not answer:
        return f"{who} proposed this while reading the bill, before recording an answer."
    if answer == draft:
        return f"{who} answered {answer}. The draft said {draft} too, so there was no pushback."
    rounds = sum(1 for m in exchange if m.get("who") == "model")
    talk = f" after {'one round' if rounds == 1 else f'{rounds} rounds'} with UIC’s AI model" if rounds else ""
    return f"{who} answered {answer}. The draft said {draft}.{(' They talked it through' + talk + ', then proposed this.') if talk else ' Then they proposed this.'}"


def view(conn: sqlite3.Connection, p: dict[str, Any], *, full: bool) -> dict[str, Any]:
    quotes = json.loads(p.get("quotes") or "[]")
    out = {
        "id": p["id"],
        "wave": p["wave"],
        "waveTitle": RULES.get(p["wave"], {}).get("title", p["wave"]),
        "line": p["line"],
        "title": _title(p["proposed_text"]),
        "by": p["proposed_by_name"],
        "first": (p["proposed_by_name"] or "").split(" ")[0],
        "createdAt": p["created_at"],
        "status": p["status"],
        "decidedAt": p.get("decided_at"),
        "decidedDate": _short_date(p.get("decided_at")),
        "billId": p["bill_label"],
        "change": p["final_text"] if p.get("final_text") and p["final_text"] != (p["line_before"] + " " + p["proposed_text"]).strip() and p["status"] == "approved" and p.get("line_before") else p["proposed_text"],
        "note": p.get("note") or "",
        "promptStatus": p.get("prompt_status"),
        "reopenedCount": len(json.loads(p.get("reopened") or "[]")),
    }
    if full:
        out.update(
            {
                "before": p["line_before"],
                "added": p["proposed_text"],
                "why": p["why"],
                "conflict": _conflict(conn, p),
                "source": {
                    "billId": p["bill_label"],
                    "place": p["bill_place"],
                    "title": p["bill_title"],
                    "quote": quotes[0] if quotes else None,
                    "story": _story(p),
                },
                "exchange": json.loads(p.get("exchange") or "[]"),
                "affected": _affected(conn, p) if p["status"] == "proposed" else [],
                "reopened": json.loads(p.get("reopened") or "[]"),
            }
        )
    return out


def detail(pid: int) -> dict[str, Any]:
    with connect() as conn:
        p = row(conn, "SELECT * FROM proposals WHERE id = ?", (pid,))
        if not p:
            raise ReviewError("not_found", "No such proposal.", 404)
        return view(conn, p, full=True)


def queue() -> dict[str, Any]:
    with connect() as conn:
        seed_history(conn)
        waiting = rows(conn, "SELECT * FROM proposals WHERE status = 'proposed' ORDER BY created_at")
        recent = rows(
            conn,
            "SELECT * FROM proposals WHERE status != 'proposed' AND item_id != '' AND decided_at >= datetime('now', '-2 days') ORDER BY decided_at DESC",
        )
        decided = rows(conn, "SELECT * FROM proposals WHERE status != 'proposed' ORDER BY decided_at DESC, id DESC")
        return {
            "waiting": [view(conn, p, full=True) for p in waiting] + [view(conn, p, full=True) for p in recent],
            "decided": [view(conn, p, full=False) for p in decided],
            "proposedCount": len(waiting),
            "decidedCount": len(decided),
        }


def decide(me: Person, pid: int, *, decision: str, final_text: str | None, note: str, reopen: list[int]) -> dict[str, Any]:
    if not me.is_rule_manager:
        raise ReviewError("forbidden", "Only rule managers decide rule changes.", 403)
    if decision not in ("approve", "reject"):
        raise ReviewError("bad_decision", "Approve or reject.")
    now = iso()
    with transaction() as conn:
        p = row(conn, "SELECT * FROM proposals WHERE id = ?", (pid,))
        if not p:
            raise ReviewError("not_found", "No such proposal.", 404)
        if p["status"] != "proposed":
            raise ReviewError("decided", "Someone already decided this one.", 409)
        reopened: list[int] = []
        if decision == "approve":
            text = (final_text or "").strip() or (
                f"{p['line_before']} {p['proposed_text']}".strip() if p["line"] != "New" else p["proposed_text"]
            )
            allowed = {a["answerId"] for a in _affected(conn, p)}
            for aid in reopen or []:
                if int(aid) in allowed:
                    conn.execute("UPDATE answers SET status = 'reopened', updated_at = ? WHERE id = ? AND status = 'recorded'", (now, int(aid)))
                    reopened.append(int(aid))
            conn.execute(
                "UPDATE proposals SET status = 'approved', decided_by = ?, decided_at = ?, final_text = ?, note = ?, reopened = ? WHERE id = ?",
                (me.id, now, text[:3000], (note or "").strip()[:1000], json.dumps(reopened), pid),
            )
        else:
            conn.execute(
                "UPDATE proposals SET status = 'rejected', decided_by = ?, decided_at = ?, note = ? WHERE id = ?",
                (me.id, now, (note or "").strip()[:1000], pid),
            )
        proposer = row(conn, "SELECT email, name, status FROM people WHERE id = ?", (p["proposed_by"],)) if p["proposed_by"] else None
    result = detail(pid)
    if proposer and proposer["status"] == "active":
        try:
            emails.send_rule_change_decided(proposer["email"], result, decided_by=short_name(me.name, me.email))
        except Exception:  # noqa: BLE001
            logger.exception("review: decision email failed for proposal %s", pid)
    return result


def undo(me: Person, pid: int) -> dict[str, Any]:
    """Take a decision back (the proposal waits again). Answers it sent back are restored if
    nobody has answered those bills since."""
    if not me.is_rule_manager:
        raise ReviewError("forbidden", "Only rule managers decide rule changes.", 403)
    with transaction() as conn:
        p = row(conn, "SELECT * FROM proposals WHERE id = ?", (pid,))
        if not p or p["status"] == "proposed" or not p.get("item_id"):
            raise ReviewError("not_found", "Nothing to undo.", 404)
        for aid in json.loads(p.get("reopened") or "[]"):
            a = row(conn, "SELECT * FROM answers WHERE id = ?", (aid,))
            if not a:
                continue
            newer = conn.execute(
                "SELECT COUNT(*) FROM answers WHERE item_id = ? AND id > ? AND status IN ('open', 'pending', 'ready', 'recorded')",
                (a["item_id"], aid),
            ).fetchone()[0]
            if not newer:
                conn.execute("UPDATE answers SET status = 'recorded' WHERE id = ? AND status = 'reopened'", (aid,))
        conn.execute(
            "UPDATE proposals SET status = 'proposed', decided_by = NULL, decided_at = NULL, final_text = NULL, note = '', reopened = '[]' WHERE id = ?",
            (pid,),
        )
    return detail(pid)


def mark_released(label: str) -> int:
    """After a release run against the answer key: approved changes are now in the prompt."""
    with transaction() as conn:
        cur = conn.execute(
            "UPDATE proposals SET prompt_status = 'released', released_label = ? WHERE status = 'approved' AND prompt_status = 'next_release'",
            (label,),
        )
        return cur.rowcount


def unreleased() -> list[dict[str, Any]]:
    with connect() as conn:
        return rows(
            conn,
            "SELECT id, wave, line, line_before, proposed_text, final_text, bill_label, proposed_by_name, decided_at "
            "FROM proposals WHERE status = 'approved' AND prompt_status = 'next_release' ORDER BY decided_at",
        )
