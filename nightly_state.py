"""The nightly vote's memory and the review portal's requests to it (UIC, 2026-12-09).

All four files sit on the discovery data volume, next to the deferred Slack report: ``/app/data``
in the web, scheduler and job containers. The portal reads the first three and appends to the
fourth; only the nightly job (``deploy/nightly_vote.sh``) writes the others.

``nightly_vote_state.json``: the job's memory, rewritten each night (never by the portal)::

    {
      "updated_at": "2026-12-11T08:02:11+00:00",
      "agreed": ["rec…", …],            # every version agreed on every answer: waits for
                                        # auto-release (95% bar), takes no wave room
      "failures": {"rec…": 2, …},       # nights in a row the vote failed; at 3 it's parked
      "reuse_skipped": ["rec…", …],     # an earlier vote was set aside (row edited): vote fresh
      "review_now": ["rec…", …],        # asked for by a reviewer, not yet placed in the wave
      "requests_done": {"<request id>": "2026-12-11", …}   # pruned after 60 days
    }

``nightly_vote_requests.jsonl``: append-only, one JSON object per line, written by the portal::

    {"id": "<uuid>", "at": "<ISO time>", "by": "<reviewer email>",
     "action": "review_now" | "try_again" | "cancel", "record_id": "rec…", "note": "…",
     "cancels": "<request id>"}          # cancel only

    review_now  pull a document off the holding list (or any waiting one) into the next wave,
                with all six answers up for a full review
    try_again   clear a parked document's failure count so the next night votes it again
    cancel      take back an earlier request (``cancels``, same record) before a night applies
                it; once a night has applied the target, a cancel does nothing

    The job applies each request once (by ``id``) at the start of the next night and never edits
    the file. Use ``append_request`` to write one.

``nightly_vote_results.json``: what the last night did, for the 7:30 digest and the portal's
"needs a person" view (shape in ``finish_night``).

``nightly_vote_items.jsonl``: append-only log of every answer the job put in front of
reviewers: one line per (record, question) with the proposed answer, each version's answer,
whether they all agreed, and whether it was a full review. ``agreement_bar.py`` joins it with
the portal's blind first answers to measure the 95% bar.
"""

from __future__ import annotations

import json
import os
import re
import uuid
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any

ACTIONS = ("review_now", "try_again", "cancel")
MAX_FAILURES = 3
REQUESTS_KEEP_DAYS = 60


def data_dir() -> Path:
    override = os.getenv("NIGHTLY_VOTE_DIR")
    if override:
        return Path(override)
    return Path(os.getenv("DISCOVERY_DB_PATH", "data/discovery.db")).parent


def state_path() -> Path:
    return data_dir() / "nightly_vote_state.json"


def requests_path() -> Path:
    return data_dir() / "nightly_vote_requests.jsonl"


def results_path() -> Path:
    return data_dir() / "nightly_vote_results.json"


def items_log_path() -> Path:
    return data_dir() / "nightly_vote_items.jsonl"


def started_path() -> Path:
    return data_dir() / "nightly_vote_started.json"


def held_texts_dir() -> Path:
    return data_dir() / "nightly_vote_texts"


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def load_state(path: Path | None = None) -> dict[str, Any]:
    path = path or state_path()
    try:
        state = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        state = {}
    state.setdefault("agreed", [])
    state.setdefault("failures", {})
    state.setdefault("reuse_skipped", [])
    state.setdefault("review_now", [])
    state.setdefault("requests_done", {})
    return state


def save_state(state: dict[str, Any], path: Path | None = None) -> None:
    path = path or state_path()
    state = dict(state, updated_at=_now())
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(state, indent=1, sort_keys=True), encoding="utf-8")
    tmp.replace(path)


# --- requests from the portal ------------------------------------------------------------

_REC = re.compile(r"^rec[A-Za-z0-9]+$")


def append_request(action: str, record_id: str, *, by: str, note: str = "", cancels: str = "", path: Path | None = None) -> dict[str, Any]:
    """Queue a request for the next nightly run. Returns what was written."""
    if action not in ACTIONS:
        raise ValueError(f"unknown action {action!r}")
    if not _REC.match(record_id or ""):
        raise ValueError(f"not a record id: {record_id!r}")
    if (action == "cancel") != bool(cancels):
        raise ValueError("a cancel names the request it cancels (cancels=), and only a cancel does")
    req = {"id": str(uuid.uuid4()), "at": _now(), "by": by, "action": action, "record_id": record_id, "note": note}
    if cancels:
        req["cancels"] = cancels
    path = path or requests_path()
    with open(path, "a", encoding="utf-8") as handle:
        handle.write(json.dumps(req) + "\n")
    return req


def read_requests(path: Path | None = None) -> list[dict[str, Any]]:
    path = path or requests_path()
    if not path.exists():
        return []
    out = []
    for line in path.read_text(encoding="utf-8").splitlines():
        try:
            r = json.loads(line)
        except json.JSONDecodeError:
            continue
        if r.get("action") in ACTIONS and _REC.match(str(r.get("record_id") or "")) and r.get("id"):
            if r["action"] == "cancel" and not r.get("cancels"):
                continue
            out.append(r)
    return out


def apply_requests(state: dict[str, Any], requests: list[dict[str, Any]], *, today: date | None = None) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """(new state, the requests applied, cancels included). Each request id is applied once.
    A cancel whose target hasn't been applied yet marks both done, so the target never runs;
    it must name the same record as its target."""
    state = json.loads(json.dumps(state))
    today = today or datetime.now(timezone.utc).date()
    done = state.setdefault("requests_done", {})
    by_id = {r["id"]: r for r in requests}
    cancelled: set[str] = set()
    for r in requests:
        if r["action"] != "cancel" or r["id"] in done:
            continue
        target = by_id.get(r.get("cancels") or "")
        if target is not None and target["action"] != "cancel" and target["record_id"] == r["record_id"] and target["id"] not in done:
            cancelled.add(target["id"])
    applied = []
    for r in requests:
        if r["id"] in done:
            continue
        if r["id"] in cancelled:
            done[r["id"]] = today.isoformat()
            continue
        if r["action"] == "cancel":
            # ``took_back`` travels with the applied list, so the job's final step (which
            # re-applies only that list) also marks the target done and it never runs later.
            took_back = r["cancels"] in cancelled or bool(r.get("took_back"))
            if took_back:
                done[r["cancels"]] = today.isoformat()
            done[r["id"]] = today.isoformat()
            applied.append({**r, "took_back": took_back})
            continue
        rid = r["record_id"]
        if r["action"] == "try_again":
            state["failures"].pop(rid, None)
            state["reuse_skipped"] = sorted(set(state["reuse_skipped"]) | {rid})  # vote it fresh
        elif r["action"] == "review_now":
            state["agreed"] = [x for x in state["agreed"] if x != rid]
            state["failures"].pop(rid, None)
            if rid not in state["review_now"]:
                state["review_now"].append(rid)
        done[r["id"]] = today.isoformat()
        applied.append(r)
    cutoff = (today - timedelta(days=REQUESTS_KEEP_DAYS)).isoformat()
    state["requests_done"] = {k: v for k, v in done.items() if v >= cutoff}
    return state, applied


# --- the night's bookkeeping ---------------------------------------------------------------

_LINE = re.compile(r"^•\s+(?P<label>.+?\?)\s+proposed\s+(?P<answer>\S+)\s+\((?P<versions>[^)]*)\)")


def item_log_lines(record: dict[str, Any], *, night: str) -> list[dict[str, Any]]:
    """One log line per answer the job put in front of reviewers on ``record`` (an apply result
    with ``needs_check_text``): each version's answer and whether they all agreed."""
    from eval_pipeline import EVAL_FIELDS

    by_label = {label: key for key, label in EVAL_FIELDS.items()}
    out = []
    for line in str(record.get("needs_check_text") or "").splitlines():
        m = _LINE.match(line.strip())
        if not m or m.group("label") not in by_label:
            continue
        versions: dict[str, str | None] = {}
        for part in (p.strip() for p in m.group("versions").split(";")):
            if part.endswith(" no answer"):
                versions[part[: -len(" no answer")]] = None
            elif " " in part:
                who, answer = part.rsplit(" ", 1)
                versions[who] = answer
        given = [v for v in versions.values() if v]
        field = by_label[m.group("label")]
        out.append({
            "night": night, "record_id": record["record_id"], "field": field,
            "item_id": f"{record['record_id']}:{field}", "doc_type": record.get("doc_type", ""),
            "proposed": m.group("answer"), "versions": versions,
            "unanimous": bool(given) and len(given) == len(versions) and len(set(given)) == 1,
            "full_review": bool(record.get("full_review")),
        })
    return out


def finish_night(
    *,
    plan: dict[str, Any],
    applied: list[dict[str, Any]],
    reused_files: set[str],
    closed: dict[str, Any],
    snapshot_pending: list[dict[str, Any]],
    state: dict[str, Any],
    night: str,
) -> tuple[dict[str, Any], dict[str, Any], list[dict[str, Any]]]:
    """(new state, results for the digest and portal, item log lines) for one night.

    ``applied``: (file name, apply results) pairs' records, each tagged ``_file``."""
    state = json.loads(json.dumps(state))
    fails, refused, agreed = state["failures"], set(state["reuse_skipped"]), set(state["agreed"])
    records, log = [], []
    for r in applied:
        reuse = r.pop("_file", "") in reused_files
        records.append(r)
        rid = r["record_id"]
        if r.get("written"):
            fails.pop(rid, None)
            log += item_log_lines(r, night=night)
        elif r.get("skipped") == "nothing flagged":
            agreed.add(rid)
            fails.pop(rid, None)
        elif reuse and r.get("skipped"):
            refused.add(rid)
        elif not reuse and r.get("skipped") not in ("", None):
            fails[rid] = fails.get(rid, 0) + 1
    voted = {r["record_id"] for r in records}
    for rid in list(plan.get("new") or []) + list(plan.get("fresh") or []):
        if rid not in voted:
            fails[rid] = fails.get(rid, 0) + 1
            records.append({"record_id": rid, "written": False, "skipped": "the vote didn't finish"})
    written = [r for r in records if r.get("written")]
    placed = {r["record_id"] for r in written}
    state["review_now"] = [x for x in state["review_now"] if x not in placed]
    state["reuse_skipped"] = sorted(refused - placed)
    state["agreed"] = sorted(agreed - placed)
    snap = {r["id"]: r.get("fields") or {} for r in snapshot_pending}
    title = lambda rid: snap.get(rid, {}).get("Name", "")  # noqa: E731
    wave = {
        "open_before": plan.get("open_before", 0),
        "added": len(written),
        "added_new": sum(1 for r in written if r["record_id"] in (plan.get("new") or [])),
        "full_review": sum(1 for r in written if r.get("full_review")),
        "waiting_after": max(0, plan.get("waiting", 0) - len(written) - sum(1 for r in records if r.get("skipped") == "nothing flagged")),
        "agreed_waiting": len(state["agreed"]),
        "parked": [{"record_id": rid, "title": title(rid), "state": snap.get(rid, {}).get("State", ""), "failures": fails.get(rid, 0)} for rid in plan.get("parked") or []],
        "not_written": [{"record_id": r["record_id"], "title": title(r["record_id"]), "why": r.get("skipped", "")} for r in records if not r.get("written") and r.get("skipped") != "nothing flagged"],
        "approved": [{k: a.get(k) for k in ("record_id", "state", "title", "url", "bill", "changed_answers", "removed_sentences")} for a in closed.get("approved") or []],
        "held": closed.get("held") or [],
        "requests_applied": plan.get("requests_applied") or [],
    }
    results = {"finished_at": _now(), "night": night, "records": [{k: v for k, v in r.items() if k != "needs_check_text"} for r in records], "wave": wave}
    return state, results, log


# A reviewer flagged the row as not belonging (review portal G1): it waits for a rule manager
# and is neither voted, counted in the wave, nor approved while the flag is in one of these.
SET_ASIDE_STATUSES = ("waiting", "deciding", "approved")


def set_aside_records(db_path: str) -> set[str]:
    """Record ids a reviewer set aside as "doesn't belong" (flags table, read-only). Empty when
    the DB or its flags table doesn't exist yet (older DBs, prod before G1 deploys)."""
    import sqlite3

    if not db_path or not Path(db_path).exists():
        return set()
    conn = review_db_connect(db_path)
    try:
        marks = ",".join("?" * len(SET_ASIDE_STATUSES))
        rows = conn.execute(f"SELECT record_id FROM flags WHERE status IN ({marks})", SET_ASIDE_STATUSES)
        return {r[0] for r in rows if r[0]}
    except sqlite3.OperationalError as exc:
        if "no such table" not in str(exc):
            raise
        return set()
    finally:
        conn.close()


SOURCE_LINK_FIELD = "Bill Overview (Link)"


def source_changed_records(db_path: str) -> set[str]:
    """Record ids whose source link a reviewer changed in the portal (G2, detail_edits,
    read-only). Their answers came from the old document, so the nightly close-out holds them
    for a fresh vote. Empty when the DB or table doesn't exist yet."""
    import sqlite3

    if not db_path or not Path(db_path).exists():
        return set()
    conn = review_db_connect(db_path)
    try:
        out = set()
        for rid, after in conn.execute("SELECT record_id, after FROM detail_edits"):
            try:
                if SOURCE_LINK_FIELD in (json.loads(after or "{}") or {}):
                    out.add(rid)
            except (json.JSONDecodeError, TypeError):
                continue
        return out
    except sqlite3.OperationalError as exc:
        if "no such table" not in str(exc):
            raise
        return set()
    finally:
        conn.close()


# --- for the portal while a night runs, and for its "needs a person" view ------------------


def mark_started(night: str, request_ids: list[str]) -> None:
    """Written by prepare-wave on a real run: the requests tonight read. A request listed here
    can no longer be taken back (its cancel would arrive too late), even before the night
    finishes and records it in requests_done."""
    path = started_path()
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps({"night": night, "started_at": _now(), "requests_seen": list(request_ids)}, indent=1), encoding="utf-8")
    tmp.replace(path)


def request_taken(request_id: str) -> bool:
    """True once a night has read this request: it can't be cancelled any more."""
    if request_id in (load_state().get("requests_done") or {}):
        return True
    try:
        started = json.loads(started_path().read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return False
    return request_id in (started.get("requests_seen") or [])


def save_held_texts(close_dir: Path, record_ids: list[str]) -> None:
    """Keep the document text the explanation pass checked against, for each row held for an
    explanation fix, so the portal re-checks edits against the same text. Rows no longer held
    lose theirs."""
    out = held_texts_dir()
    out.mkdir(parents=True, exist_ok=True)
    keep = set()
    for rid in record_ids:
        if not _REC.match(rid or ""):
            continue
        src = Path(close_dir) / "texts" / f"{rid}.json"
        if src.exists():
            tmp = out / f"{rid}.json.tmp"
            tmp.write_text(src.read_text(encoding="utf-8"), encoding="utf-8")
            tmp.replace(out / f"{rid}.json")
            keep.add(f"{rid}.json")
    for f in out.glob("rec*.json"):
        if f.name not in keep:
            f.unlink()


def held_source_text(record_id: str) -> str | None:
    """The text the explanation pass checked quotes against (primary plus related context,
    as ``explain`` joins them), or None when the job kept none for this row."""
    if not _REC.match(record_id or ""):
        return None
    try:
        texts = json.loads((held_texts_dir() / f"{record_id}.json").read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    return f"{texts.get('primary') or ''}\n{texts.get('related') or ''}"


def review_db_connect(db_path: str):
    """A read-only connection to the review portal's database (review.db).

    The nightly job sees it through a read-only mount, and the portal keeps it in WAL mode, so
    SQLite may refuse to open it in place (it needs to create its -shm file). Then the
    database (with its -wal, if any) is copied to a temporary folder and the copy is read:
    a snapshot as of that moment, which is all the nightly job needs."""
    import atexit
    import shutil
    import sqlite3
    import tempfile

    try:
        conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
        conn.execute("SELECT 1 FROM sqlite_master LIMIT 1").fetchall()
        return conn
    except sqlite3.OperationalError:
        pass
    tmp = Path(tempfile.mkdtemp(prefix="review-db-"))
    atexit.register(shutil.rmtree, tmp, True)
    src = Path(db_path)
    for suffix in ("", "-wal"):
        f = Path(str(src) + suffix)
        if f.exists():
            shutil.copyfile(f, tmp / (src.name + suffix))
    return sqlite3.connect(str(tmp / src.name))
