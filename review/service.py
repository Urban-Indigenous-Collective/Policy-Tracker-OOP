"""Wave flow: which bill is next for a reviewer, bill locks, answers and the wave summary.

An item's *current answer* is its latest answer that wasn't undone or sent back by an
approved rule change. An item with no current answer is open. Status of a current answer:
open (talking it through with the model), pending (recorded while the model was offline),
ready (pushback came back for a pending answer), recorded (settled).
"""

from __future__ import annotations

import json
import sqlite3
from datetime import timedelta
from typing import Any

from review import config, model, waves
from review.auth import Person, initials, short_name
from review.db import connect, iso, parse_iso, row, rows, transaction, utc_now
from review.rules import RULES, choices, rule_view

CURRENT_STATUSES = ("open", "pending", "ready", "recorded")


class ReviewError(Exception):
    def __init__(self, code: str, message: str, status: int = 400):
        super().__init__(message)
        self.code = code
        self.message = message
        self.status = status


# --- answers --------------------------------------------------------------------------


def current_answers(conn: sqlite3.Connection, item_ids: list[str] | None = None) -> dict[str, dict[str, Any]]:
    sql = (
        "SELECT a.*, p.name AS person_name, p.email AS person_email FROM answers a "
        "JOIN people p ON p.id = a.person_id WHERE a.status IN ('open', 'pending', 'ready', 'recorded') "
    )
    args: tuple = ()
    if item_ids is not None:
        if not item_ids:
            return {}
        sql += f"AND a.item_id IN ({','.join('?' * len(item_ids))}) "
        args = tuple(item_ids)
    out: dict[str, dict[str, Any]] = {}
    for r in rows(conn, sql + "ORDER BY a.id", args):
        out[r["item_id"]] = r  # later rows win
    return out


def answer_view(a: dict[str, Any], me: Person | None = None) -> dict[str, Any]:
    exchange = json.loads(a.get("exchange") or "[]")
    job = model.latest_job(a["id"])
    job_view = None
    if job:
        ahead = model.queue_position(job["id"]) if job["status"] in ("queued", "running") else 0
        job_view = {"id": job["id"], "kind": job["kind"], "status": job["status"], "ahead": ahead, "running": job["status"] == "running"}
    return {
        "id": a["id"],
        "itemId": a["item_id"],
        "first": a["first_answer"],
        "final": a.get("final_answer"),
        "draft": a["draft_answer"],
        "why": a["why"],
        "exchange": exchange,
        "replied": bool(a["replied"]),
        "settled": a["settled"],
        "status": a["status"],
        "mine": bool(me and a["person_id"] == me.id),
        "by": short_name(a.get("person_name") or "", a.get("person_email") or ""),
        "job": job_view,
    }


def _settle(conn: sqlite3.Connection, answer_id: int, final: str, settled: str, status: str = "recorded") -> None:
    conn.execute(
        "UPDATE answers SET final_answer = ?, settled = ?, status = ?, updated_at = ?, airtable_status = "
        "CASE WHEN ? = 'recorded' THEN 'waiting' ELSE airtable_status END WHERE id = ?",
        (final, settled, status, iso(), status, answer_id),
    )


def _my_answer(conn: sqlite3.Connection, answer_id: int, me: Person) -> dict[str, Any]:
    a = row(conn, "SELECT * FROM answers WHERE id = ?", (answer_id,))
    if not a or a["person_id"] != me.id:
        raise ReviewError("not_found", "That answer isn't yours.", 404)
    return a


def _raise_set_aside(item_id: str, me: Person) -> None:
    """A document flagged as not belonging (G1) is out of every wave: say who set it aside."""
    from review import flags

    aside = flags.set_aside_view(item_id.split(":")[0], me)
    if aside:
        who = "You" if aside["mine"] else aside["by"]
        raise ReviewError("set_aside", f"{who} flagged this document as not belonging, so it’s out of every wave.", 410)


def record_answer(me: Person, item_id: str, answer: str, why: str) -> dict[str, Any]:
    item = waves.item_by_id(item_id)
    if not item:
        _raise_set_aside(item_id, me)
        raise ReviewError("not_found", "That bill isn't flagged any more.", 404)
    if answer not in choices(item["wave"]):
        raise ReviewError("bad_answer", "Pick one of the answers shown.")
    lock = lock_state(item_id, me)
    if lock["lockedBy"]:
        raise ReviewError("locked", f"{lock['lockedBy']['name']} has this bill open.", 409)
    draft = item["draft"]
    now = iso()
    online = None
    with transaction() as conn:
        existing = current_answers(conn, [item_id]).get(item_id)
        if existing and existing["person_id"] != me.id:
            raise ReviewError("answered", "Someone already answered this bill.", 409)
        if existing:  # re-answering your own bill replaces the old answer
            conn.execute("UPDATE answers SET status = 'undone', updated_at = ? WHERE id = ?", (now, existing["id"]))
        agreed = answer == draft
        cur = conn.execute(
            "INSERT INTO answers(item_id, wave, record_id, bill_label, bill_title, bill_place, person_id, "
            "first_answer, final_answer, draft_answer, why, exchange, settled, status, created_at, updated_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                item_id, item["wave"], item["recordId"], item["billId"], item["title"], item["place"], me.id,
                answer, answer if agreed else None, draft, (why or "").strip()[:1000],
                json.dumps([] if agreed else [{"who": "you", "text": (why or "").strip()[:1000] or "No reason given.", "at": now}]),
                "agreed" if agreed else "", "recorded" if agreed else "open", now, now,
            ),
        )
        answer_id = int(cur.lastrowid)
    if not agreed:
        online = model.status()
        if online["online"]:
            model.enqueue(answer_id, "pushback")
    with connect() as conn:
        a = row(conn, "SELECT a.*, p.name AS person_name, p.email AS person_email FROM answers a JOIN people p ON p.id = a.person_id WHERE a.id = ?", (answer_id,))
    view = answer_view(a, me)
    view["offline"] = bool(online and not online["online"])
    view["offlineReason"] = (online or {}).get("reason", "")
    view["offlinePlanned"] = bool((online or {}).get("planned"))
    return view


def get_answer(me: Person, answer_id: int) -> dict[str, Any]:
    with connect() as conn:
        a = row(conn, "SELECT a.*, p.name AS person_name, p.email AS person_email FROM answers a JOIN people p ON p.id = a.person_id WHERE a.id = ?", (answer_id,))
    if not a or a["person_id"] != me.id:
        raise ReviewError("not_found", "That answer isn't yours.", 404)
    view = answer_view(a, me)
    job = view.get("job")
    if a["status"] == "open" and (not job or job["status"] in ("offline", "failed")):
        status = model.status(force=bool(job and job["status"] == "offline"))
        view["offline"] = not status["online"] or bool(job and job["status"] == "offline")
        view["offlineReason"] = status["reason"]
        view["offlinePlanned"] = bool(status.get("planned"))
        view["failed"] = bool(job and job["status"] == "failed")
    return view


def reply(me: Person, answer_id: int, text: str) -> dict[str, Any]:
    with transaction() as conn:
        a = _my_answer(conn, answer_id, me)
        if a["status"] not in ("open", "ready"):
            raise ReviewError("closed", "This answer is already recorded.", 409)
        if a["replied"]:
            raise ReviewError("replied", "You can reply once.", 409)
        exchange = json.loads(a["exchange"] or "[]")
        if not any(m["who"] == "model" for m in exchange):
            raise ReviewError("waiting", "Wait for UIC's AI model first.", 409)
        exchange.append({"who": "you", "text": (text or "").strip()[:1000] or "Can you say more about why?", "at": iso()})
        conn.execute(
            "UPDATE answers SET exchange = ?, replied = 1, updated_at = ? WHERE id = ?",
            (json.dumps(exchange), iso(), answer_id),
        )
    if not model.status()["online"]:
        return get_answer(me, answer_id)
    model.enqueue(answer_id, "reply")
    return get_answer(me, answer_id)


def retry_pushback(me: Person, answer_id: int) -> dict[str, Any]:
    with connect() as conn:
        a = _my_answer(conn, answer_id, me)
    if a["status"] != "open":
        raise ReviewError("closed", "This answer is already recorded.", 409)
    job = model.latest_job(answer_id)
    if job and job["status"] in ("queued", "running"):
        return get_answer(me, answer_id)
    if model.status(force=True)["online"]:
        model.enqueue(answer_id, "reply" if a["replied"] else "pushback")
    return get_answer(me, answer_id)


def settle(me: Person, answer_id: int, choice: str) -> dict[str, Any]:
    """choice: 'keep' (your answer) or 'change' (to the draft's). The only two choices."""
    with transaction() as conn:
        a = _my_answer(conn, answer_id, me)
        if a["status"] not in ("open", "ready"):
            raise ReviewError("closed", "This answer is already recorded.", 409)
        if choice == "keep":
            _settle(conn, answer_id, a["first_answer"], "kept")
        elif choice == "change":
            _settle(conn, answer_id, a["draft_answer"], "changed")
        else:
            raise ReviewError("bad_choice", "Keep your answer or change to the draft's.")
    return get_answer(me, answer_id)


def record_pending(me: Person, answer_id: int) -> dict[str, Any]:
    """The model is offline: save the reviewer's answer for now, pushback pending."""
    with transaction() as conn:
        a = _my_answer(conn, answer_id, me)
        if a["status"] != "open":
            raise ReviewError("closed", "This answer is already recorded.", 409)
        conn.execute(
            "UPDATE answers SET final_answer = ?, settled = 'pending', status = 'pending', updated_at = ? WHERE id = ?",
            (a["first_answer"], iso(), answer_id),
        )
        conn.execute("UPDATE model_jobs SET status = 'failed', error = 'recorded as pending' WHERE answer_id = ? AND status = 'queued'", (answer_id,))
    return get_answer(me, answer_id)


def undo(me: Person, answer_id: int) -> dict[str, Any]:
    with transaction() as conn:
        a = _my_answer(conn, answer_id, me)
        if a["status"] in ("undone", "reopened"):
            raise ReviewError("closed", "Already undone.", 409)
        conn.execute("UPDATE answers SET status = 'undone', updated_at = ? WHERE id = ?", (iso(), answer_id))
        conn.execute("UPDATE model_jobs SET status = 'failed', error = 'undone' WHERE answer_id = ? AND status = 'queued'", (answer_id,))
    return {"ok": True, "itemId": a["item_id"]}


# --- locks ----------------------------------------------------------------------------


def _lock_fresh(lock: dict[str, Any]) -> bool:
    beat = parse_iso(lock.get("heartbeat_at"))
    return bool(beat and utc_now() - beat < timedelta(seconds=config.LOCK_IDLE_SECONDS))


def lock_state(item_id: str, me: Person) -> dict[str, Any]:
    with connect() as conn:
        lock = row(
            conn,
            "SELECT l.*, p.name, p.email FROM locks l JOIN people p ON p.id = l.person_id WHERE l.item_id = ?",
            (item_id,),
        )
    if lock and lock["person_id"] != me.id and _lock_fresh(lock):
        return {"lockedBy": {"name": short_name(lock["name"], lock["email"]), "initials": initials(lock["name"], lock["email"])}}
    return {"lockedBy": None}


def take_lock(item_id: str, me: Person) -> dict[str, Any]:
    """Take or refresh the lock; returns lock_state (lockedBy set when someone else has it)."""
    now = iso()
    with transaction() as conn:
        lock = row(conn, "SELECT * FROM locks WHERE item_id = ?", (item_id,))
        if lock and lock["person_id"] != me.id and _lock_fresh(lock):
            pass
        elif lock:
            conn.execute(
                "UPDATE locks SET person_id = ?, acquired_at = CASE WHEN person_id = ? THEN acquired_at ELSE ? END, "
                "heartbeat_at = ? WHERE item_id = ?",
                (me.id, me.id, now, now, item_id),
            )
        else:
            conn.execute(
                "INSERT INTO locks(item_id, person_id, acquired_at, heartbeat_at) VALUES (?, ?, ?, ?)",
                (item_id, me.id, now, now),
            )
        # One bill open at a time per reviewer.
        conn.execute("DELETE FROM locks WHERE person_id = ? AND item_id != ?", (me.id, item_id))
    return lock_state(item_id, me)


def release_lock(item_id: str, me: Person) -> None:
    with transaction() as conn:
        conn.execute("DELETE FROM locks WHERE item_id = ? AND person_id = ?", (item_id, me.id))


# --- waves ----------------------------------------------------------------------------


def _wave_items(wave: str) -> list[dict[str, Any]]:
    return [it for it in waves.all_items() if it["wave"] == wave]


def _item_card(it: dict[str, Any], current: dict[str, Any] | None, me: Person, index: int) -> dict[str, Any]:
    state = "open"
    if current:
        if current["person_id"] == me.id and current["status"] in ("ready", "open"):
            state = "back" if current["status"] == "ready" else "mine"
        else:
            state = "done"
    return {
        "itemId": it["itemId"],
        "n": index + 1,
        "billId": it["billId"],
        "title": it["title"],
        "place": it["place"],
        "state": state,
    }


def overview(me: Person) -> dict[str, Any]:
    items = waves.all_items()
    order = waves.waves_with_items(items)
    with connect() as conn:
        cur = current_answers(conn, [it["itemId"] for it in items])
        waiting = conn.execute("SELECT COUNT(*) FROM proposals WHERE status = 'proposed'").fetchone()[0] if me.is_rule_manager else 0
        flagged = conn.execute("SELECT COUNT(*) FROM flags WHERE status IN ('waiting', 'deciding')").fetchone()[0] if me.is_rule_manager else 0
    out = []
    current_wave = None
    for i, w in enumerate(order):
        wave_items = [it for it in items if it["wave"] == w]
        done = sum(1 for it in wave_items if it["itemId"] in cur and cur[it["itemId"]]["status"] in ("recorded", "pending"))
        mine_back = sum(1 for it in wave_items if it["itemId"] in cur and cur[it["itemId"]]["person_id"] == me.id and cur[it["itemId"]]["status"] in ("ready", "open"))
        open_n = sum(1 for it in wave_items if it["itemId"] not in cur)
        if current_wave is None and (open_n or mine_back):
            current_wave = w
        out.append(
            {"wave": w, "n": i + 1, "title": RULES[w]["title"], "question": RULES[w]["question"], "total": len(wave_items), "done": done, "open": open_n, "back": mine_back}
        )
    return {"waves": out, "current": current_wave, "totalWaves": len(order), "ruleChangesWaiting": int(waiting), "flagsWaiting": int(flagged)}


def wave_detail(me: Person, wave: str, *, skip: list[str] | None = None, again: bool = False) -> dict[str, Any]:
    if wave not in RULES:
        raise ReviewError("not_found", "No such wave.", 404)
    items = _wave_items(wave)
    order = waves.waves_with_items()
    skip = [s for s in (skip or []) if s]
    with connect() as conn:
        cur = current_answers(conn, [it["itemId"] for it in items])
        rule = rule_view(conn, wave)
    cards = [_item_card(it, cur.get(it["itemId"]), me, i) for i, it in enumerate(items)]
    if again:
        for c in cards:
            a = cur.get(c["itemId"])
            if a and a["person_id"] == me.id and c["state"] == "done":
                c["state"] = "again"
    # Next: a bill that came back to you first, then your unfinished one, then open bills in
    # order (skipping ones you skipped while locked), then the skipped ones once free.
    def lockless(c: dict[str, Any]) -> bool:
        return not lock_state(c["itemId"], me)["lockedBy"]

    candidates = [c for c in cards if c["state"] == "back"] + [c for c in cards if c["state"] == "mine"]
    candidates += [c for c in cards if c["state"] in ("open", "again") and c["itemId"] not in skip]
    candidates += [c for c in cards if c["state"] in ("open", "again") and c["itemId"] in skip and lockless(c)]
    nxt = candidates[0] if candidates else None
    if nxt is None:
        still_locked = [c for c in cards if c["state"] == "open"]
        nxt = still_locked[0] if still_locked else None
    complete = all(c["state"] == "done" for c in cards) and bool(cards)
    idx = order.index(wave) + 1 if wave in order else 0
    return {
        "wave": wave,
        "n": idx,
        "totalWaves": len(order),
        "rule": rule,
        "items": cards,
        "next": nxt["itemId"] if nxt else None,
        "complete": complete,
        "nextWave": next((w for w in order[idx:] if w != wave), None) if idx else None,
    }


def _sent_back(record_id: str) -> dict[str, Any] | None:
    from review import published

    return published.sent_back_note(record_id)


def item_detail(me: Person, item_id: str) -> dict[str, Any]:
    it = waves.item_by_id(item_id)
    if not it:
        _raise_set_aside(item_id, me)
        raise ReviewError("not_found", "That bill isn't flagged any more.", 404)
    lock = take_lock(item_id, me)
    items = _wave_items(it["wave"])
    index = next(i for i, x in enumerate(items) if x["itemId"] == item_id)
    with connect() as conn:
        cur = current_answers(conn, [x["itemId"] for x in items])
        rule = rule_view(conn, it["wave"])
    a = cur.get(item_id)
    mine = a if a and a["person_id"] == me.id else None
    from review.sweep import sweep

    lines = sweep(it.get("text") or "", it["wave"], [q["span"] for q in it["quotes"] if q.get("span")])
    detail = {
        "itemId": item_id,
        "wave": it["wave"],
        "n": index + 1,
        "total": len(items),
        "billId": it["billId"],
        "place": it["place"],
        "title": it["title"],
        "link": it["link"],
        "docMeta": it.get("docMeta") or "",
        "quotes": [{k: q.get(k) for k in ("pre", "mark", "post", "found")} for q in it["quotes"]],
        "blocks": waves.doc_blocks(it.get("text") or "", it["quotes"], sweeps=lines["lines"]),
        "sweep": {"words": lines["words"], "lines": [{k: x[k] for k in ("n", "pre", "mark", "post", "tag")} for x in lines["lines"]], "total": lines["total"]},
        "hasText": bool(it.get("text")),
        "related": it.get("related"),
        "sentBack": _sent_back(it["recordId"]),
        "rule": rule,
        "lockedBy": lock["lockedBy"],
        "segments": [_item_card(x, cur.get(x["itemId"]), me, i)["state"] for i, x in enumerate(items)],
        "answer": None,
        "answeredBy": None,
    }
    if lock["lockedBy"]:
        detail["blocks"] = []
        detail["quotes"] = []
        detail["sweep"] = {"words": lines["words"], "lines": [], "total": 0}
    elif mine:
        detail["answer"] = get_answer(me, mine["id"])
    elif a:
        detail["answeredBy"] = short_name(a.get("person_name") or "", a.get("person_email") or "")
    # The draft stays hidden until the reviewer records an answer.
    if mine:
        detail["draft"] = it["draft"]
    return detail


SETTLED_LABEL = {
    "agreed": "Agreed",
    "changed": "Changed after pushback",
    "kept": "Kept over the draft",
    "pending": "Pushback pending",
}


def wave_summary(me: Person, wave: str) -> dict[str, Any]:
    if wave not in RULES:
        raise ReviewError("not_found", "No such wave.", 404)
    from review import flags

    items = [it for it in waves.all_items(include_set_aside=True) if it["wave"] == wave]
    aside = waves.set_aside_records()
    order = waves.waves_with_items()
    with connect() as conn:
        cur = current_answers(conn, [it["itemId"] for it in items])
    rows_out = []
    tallies = {"agreed": 0, "changed": 0, "kept": 0, "pending": 0}
    for it in items:
        if it["recordId"] in aside:
            info = flags.set_aside_view(it["recordId"], me)
            if info:
                rows_out.append(
                    {
                        "itemId": it["itemId"], "billId": it["billId"], "title": it["title"],
                        "by": "You" if info["mine"] else info["by"], "mine": info["mine"], "first": None,
                        "draft": it["draft"], "final": None, "settled": "aside",
                        "how": ("Removed as " if info["status"] == "approved" else "Set aside as ") + flags.REASON_AS[info["reason"]],
                        "flagId": info["flagId"],
                    }
                )
                continue
        a = cur.get(it["itemId"])
        if not a:
            rows_out.append({"itemId": it["itemId"], "billId": it["billId"], "title": it["title"], "by": None, "mine": False, "first": None, "draft": it["draft"], "final": None, "settled": "open", "how": "Not answered yet"})
            continue
        settled = a["settled"] if a["status"] in ("recorded", "pending") else "pending"
        if a["status"] == "open":
            settled = "open"
        if settled in tallies:
            tallies[settled] += 1
        rows_out.append(
            {
                "itemId": it["itemId"],
                "billId": it["billId"],
                "title": it["title"],
                "by": "You" if a["person_id"] == me.id else short_name(a.get("person_name") or "", a.get("person_email") or ""),
                "mine": a["person_id"] == me.id,
                "first": a["first_answer"],
                "draft": a["draft_answer"],
                "final": a["final_answer"],
                "settled": settled,
                "how": SETTLED_LABEL.get(settled, "In progress"),
            }
        )
    idx = order.index(wave) + 1 if wave in order else 0
    everything = waves.all_items()
    with connect() as conn:
        answered = current_answers(conn, [it["itemId"] for it in everything])
    # A later wave still has work if any of its bills has no current answer, or one came
    # back to this reviewer.
    remaining = [
        w for w in order
        if w != wave and any(
            it["wave"] == w and (
                it["itemId"] not in answered
                or (answered[it["itemId"]]["person_id"] == me.id and answered[it["itemId"]]["status"] in ("open", "ready"))
            )
            for it in everything
        )
    ]
    return {
        "wave": wave,
        "n": idx,
        "totalWaves": len(order),
        "title": RULES[wave]["title"],
        "tallies": tallies,
        "rows": rows_out,
        "nextWave": remaining[0] if remaining else None,
        "nextWaveTitle": RULES[remaining[0]]["title"] if remaining else None,
        "nextWaveShort": RULES[remaining[0]]["short"] if remaining else None,
    }


def item_for_proposal(item_id: str) -> dict[str, Any] | None:
    return waves.item_by_id(item_id)
