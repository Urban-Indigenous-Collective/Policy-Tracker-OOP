#!/usr/bin/env python3
"""Overnight eval job (docs/ANALYSIS_EVAL_PLAN.md Phases 1-5). Never writes to Airtable.

Stages, each resumable and run by deploy/overnight_eval.sh:
  snapshot    read Pending + Live once into <run>/snapshot.json
  prepare-wave nightly: top the review portal up to 20 open documents (new arrivals first)
  reanalyze   Qwen draft for every in-scope record -> <run>/staging.jsonl (+ texts/)
  score       independent re-derivation + claim check -> <run>/score-<tag>.jsonl
  report      gold scoring, thresholds, gates -> release-<date>.md/.csv/.json + Slack
"""

from __future__ import annotations

import argparse
import json
import logging
import os
import sys
import time
from collections import Counter
from datetime import date, datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import eval_pipeline as ep  # noqa: E402

logger = logging.getLogger("overnight_eval")


def block_airtable_writes() -> None:
    """Belt and braces for 'do not write to Airtable': any write raises."""
    from pyairtable import Table

    def _refuse(*_a, **_k):
        raise RuntimeError("overnight_eval must not write to Airtable")

    for name in ("create", "update", "delete", "batch_create", "batch_update", "batch_delete", "batch_upsert"):
        if hasattr(Table, name):
            setattr(Table, name, _refuse)


def run_dir(args) -> Path:
    path = Path(args.out) / f"run-{args.run_date}"
    path.mkdir(parents=True, exist_ok=True)
    return path


def git_sha() -> str:
    from provenance import git_commit_sha

    return git_commit_sha() or os.getenv("GIT_COMMIT_SHA", "unknown")


# --- snapshot -----------------------------------------------------------------


WAVE_SIZE = 20  # documents open in the review portal at once (UIC, 2026-12-09)
FULL_REVIEW_SHARE = 0.2  # of the backlog added each night: all six answers up for review
MAX_FAILURES = 3  # nights a document can fail before it's parked for a person


def _work_item(rec: dict) -> dict:
    f = rec.get("fields") or {}
    return {
        "record_id": rec["id"],
        "table": "Pending",
        "role": "backlog",
        "gold_no": "",
        "split": "",
        "doc_type": ep.guess_doc_type(f),
        "url": ep.record_url(f),
        "state": f.get("State") or "",
        "title": f.get("Name") or "",
        "human": {},
        "relevance_confidence": f.get("Relevance Confidence"),
        "discovered_on": str(f.get("Discovered On") or "")[:10],
    }


def waiting_rows(pending: list[dict]) -> list[dict]:
    """Every Pending Review row no reviewer has been shown yet ("Flags open" never written),
    oldest first. Nothing is left out for its age (UIC, 2026-12-09)."""
    out = []
    for rec in pending:
        f = rec.get("fields") or {}
        if f.get("Review Status") != "Pending Review" or f.get("Flags open") is not None:
            continue
        if rec["id"] in ep.RUSHIKA_RECORD_IDS or rec["id"] in ep.NO_URL_RECORD_IDS or not ep.record_url(f):
            continue
        out.append(rec)
    out.sort(key=lambda r: (str((r.get("fields") or {}).get("Discovered On") or "")[:10], r["id"]))
    return out


def open_in_portal(pending: list[dict], settled_items: set[str], set_aside: set[str] = frozenset()) -> list[str]:
    """Pending Review rows with flagged answers a reviewer hasn't settled in the portal yet.
    Rows set aside for a rule manager take no room in the wave."""
    from needs_check import flagged_fields

    out = []
    for rec in pending:
        f = rec.get("fields") or {}
        if f.get("Review Status") != "Pending Review" or not f.get("Flags open") or rec["id"] in set_aside:
            continue
        fields = flagged_fields(str(f.get("Needs check") or ""))
        if any(f"{rec['id']}:{k}" not in settled_items for k in fields):
            out.append(rec["id"])
    return out


def settled_portal_items(db_path: str) -> set[str]:
    """Item ids ("<record id>:<field key>") a reviewer has answered in the portal (read-only)."""
    import sqlite3

    if not db_path or not Path(db_path).exists():
        return set()
    import nightly_state

    conn = nightly_state.review_db_connect(db_path)
    try:
        return {r[0] for r in conn.execute("SELECT item_id FROM answers WHERE status IN ('recorded', 'pending')")}
    finally:
        conn.close()


def plan_wave(
    pending: list[dict],
    *,
    settled_items: set[str],
    set_aside: set[str] = frozenset(),
    reusable: dict[str, str],
    state: dict,
    now: datetime,
    size: int = WAVE_SIZE,
    new_days: int = 3,
) -> dict:
    """Tonight's additions to the review portal's rolling wave of ``size`` documents.

    New arrivals (discovered in the last ``new_days`` days) and documents a reviewer asked to
    review now always go in, so the morning Slack post can link them. The rest of the room
    goes to the oldest waiting documents: first ones an earlier vote already scored (``reusable``: record id -> that run's release report, no
    model time), then ones that need a fresh vote. A document that failed ``MAX_FAILURES``
    nights is parked and named in the digest rather than retried forever."""
    agreed = set(state.get("agreed") or [])  # all versions agreed: waits for auto-release, takes no room
    waiting = [r for r in waiting_rows(pending) if r["id"] not in agreed and r["id"] not in set_aside]
    open_now = open_in_portal(pending, settled_items, set_aside)
    failures = state.get("failures") or {}
    parked = [r["id"] for r in waiting if failures.get(r["id"], 0) >= MAX_FAILURES]
    cutoff = (now.date()).toordinal() - new_days
    def is_new(r: dict) -> bool:
        found = str((r.get("fields") or {}).get("Discovered On") or "")[:10]
        try:
            return date.fromisoformat(found).toordinal() >= cutoff
        except ValueError:
            return False
    asked = [x for x in (state.get("review_now") or [])]  # a reviewer asked: review now
    live = [r for r in waiting if r["id"] not in parked]
    live.sort(key=lambda r: (r["id"] not in asked,))  # requested first, then oldest first (stable)
    new = [r for r in live if is_new(r)]
    room = max(0, size - len(open_now) - len(new))
    skipped_reuse = set(state.get("reuse_skipped") or [])
    reuse, fresh = [], []
    for r in live:
        # A reviewer's "Review now" always goes in, like a new arrival; the rest wait for room.
        if is_new(r) or (room <= 0 and r["id"] not in asked):
            continue
        if r["id"] in reusable and r["id"] not in skipped_reuse:
            reuse.append(r["id"])
        else:
            fresh.append(r["id"])
        room -= 1
    by_report: dict[str, list[str]] = {}
    for rid in reuse:
        by_report.setdefault(reusable[rid], []).append(rid)
    return {
        "open_before": len(open_now),
        "waiting": len(waiting),
        "agreed_waiting": len(agreed),
        "set_aside": sorted(set_aside),
        "new": [r["id"] for r in new],
        "fresh": fresh,
        "reuse": by_report,
        "parked": parked,
        "full_review_ids": [r["id"] for r in live if r["id"] in asked and (is_new(r) or r["id"] in set(reuse) | set(fresh))],
        "vote": [_work_item(r) for r in new] + [_work_item(r) for r in live if r["id"] in set(fresh)],
    }


def reusable_votes(report_paths: list[str]) -> dict[str, str]:
    """record id -> the release report (a finished vote) that already scored it, newest report
    wins. Used to place backlog documents in the wave without running the models again."""
    out: dict[str, str] = {}
    for path in report_paths:
        try:
            records = json.loads(Path(path).read_text()).get("records") or []
        except (OSError, json.JSONDecodeError):
            logger.warning("prepare-wave: can't read %s", path)
            continue
        for r in records:
            if r.get("bill_data"):
                out[r["record_id"]] = path
    return out


def cmd_prepare_wave(args) -> int:
    from airtable_client import AirtableClient

    client = AirtableClient()
    pending = client.pending_table.all()
    live = client.live_table.all()
    rd = run_dir(args)
    (rd / "snapshot.json").write_text(
        json.dumps({"taken_at": datetime.now(timezone.utc).isoformat(), "pending": pending, "live": live}, ensure_ascii=False, default=str)
    )
    import nightly_state as ns

    # Requests from the portal (review now / try again) count from tonight; the job's final
    # step (scripts/nightly_wave_finish.py) records them in its saved state.
    state, applied_requests = ns.apply_requests(ns.load_state(), ns.read_requests())
    reports = [p for p in os.getenv("NIGHTLY_VOTE_REUSE", "").split(",") if p.strip()]
    plan = plan_wave(
        pending,
        settled_items=settled_portal_items(os.getenv("NIGHTLY_REVIEW_DB", "")),
        set_aside=ns.set_aside_records(os.getenv("NIGHTLY_REVIEW_DB", "")),
        reusable=reusable_votes(reports),
        state=state,
        now=datetime.now(timezone.utc),
        size=int(os.getenv("NIGHTLY_WAVE_SIZE", str(WAVE_SIZE))),
        new_days=int(os.getenv("NIGHTLY_VOTE_DAYS", "3")),
    )
    family = ep.load_family_types(ROOT / "docs" / "pending_family_map.csv")
    for item in plan["vote"]:
        item["doc_type"] = family.get(item["record_id"]) or item["doc_type"]
    (rd / "items.json").write_text(json.dumps(plan.pop("vote"), ensure_ascii=False, default=str, indent=1))
    plan["requests_applied"] = applied_requests
    (rd / "full_review.ids").write_text("\n".join(plan["full_review_ids"]) + "\n")
    (rd / "wave_plan.json").write_text(json.dumps(plan, indent=1))
    if getattr(args, "mark_started", False):
        ns.mark_started(rd.name.removeprefix("run-"), [r["id"] for r in applied_requests])
    logger.info(
        "prepare-wave: %d open, %d waiting; adding %d new, %d reused, %d to vote fresh; %d parked",
        plan["open_before"], plan["waiting"], len(plan["new"]), sum(len(v) for v in plan["reuse"].values()), len(plan["fresh"]), len(plan["parked"]),
    )
    print(json.dumps({k: (len(v) if isinstance(v, (list, dict)) else v) for k, v in plan.items()}))
    return 0


def cmd_snapshot(args) -> int:
    from airtable_client import AirtableClient

    client = AirtableClient()
    pending = client.pending_table.all()
    live = client.live_table.all()
    out = run_dir(args) / "snapshot.json"
    out.write_text(
        json.dumps(
            {"taken_at": datetime.now(timezone.utc).isoformat(), "pending": pending, "live": live},
            ensure_ascii=False,
            default=str,
        )
    )
    gold = ep.load_gold_labels(ROOT / "docs" / "gold_lineage_labels.csv")
    items, counts = ep.select_work_items(
        pending, live, gold, ep.load_family_types(ROOT / "docs" / "pending_family_map.csv")
    )
    items = ep.apply_answer_corrections(items, ROOT / "docs" / "gold_answer_corrections.json")
    items = _with_blind_gold(items, {"pending": pending, "live": live})
    (run_dir(args) / "items.json").write_text(json.dumps(items, ensure_ascii=False, default=str, indent=1))
    logger.info("snapshot: %d pending, %d live -> %s", len(pending), len(live), counts)
    print(json.dumps(counts))
    return 0


def cmd_prepare_gold(args) -> int:
    """Reviewed documents only, re-using an earlier run's saved list and answer key."""
    import shutil

    src = Path(args.out) / f"run-{args.from_run}"
    snapshot = _read_json(src / "snapshot.json")
    items = _with_blind_gold(json.loads((src / "items.json").read_text()), snapshot)
    items = [i for i in items if i["role"] == "gold"]
    items = ep.apply_answer_corrections(items, ROOT / "docs" / "gold_answer_corrections.json")
    (run_dir(args) / "items.json").write_text(json.dumps(items, ensure_ascii=False, default=str, indent=1))
    shutil.copy(src / "snapshot.json", run_dir(args) / "snapshot.json")
    logger.info("prepare-gold: %d reviewed documents from run %s", len(items), args.from_run)
    return 0


def _still_pending_review() -> set[str]:
    from airtable_client import AirtableClient

    client = AirtableClient()
    return {
        r["id"]
        for r in client.pending_table.all()
        if (r.get("fields") or {}).get("Review Status") == "Pending Review"
    }


def _with_blind_gold(items: list[dict], snapshot: dict) -> list[dict]:
    """Merge UIC's blind-review documents into gold when BLIND_GOLD_PATH points at the
    server-side file built by scripts/build_blind_gold.py (it is not in the public repo)."""
    path = os.getenv("BLIND_GOLD_PATH", "")
    if not path:
        return items
    blind = _read_json(Path(path))
    if not blind:
        logger.warning("BLIND_GOLD_PATH %s is missing or empty; blind-review documents stay out of gold", path)
        return items
    return ep.merge_blind_gold(items, blind, snapshot)


def cmd_merge_gold(args) -> int:
    """Re-label an existing run's documents with the blind-review gold, then re-run report.
    The run's earlier list is kept as items.pre-merge.json."""
    rd = run_dir(args)
    before = rd / "items.pre-merge.json"
    if not before.exists():
        before.write_text((rd / "items.json").read_text())
    items = _with_blind_gold(json.loads(before.read_text()), _read_json(rd / "snapshot.json"))
    (rd / "items.json").write_text(json.dumps(items, ensure_ascii=False, default=str, indent=1))
    roles = Counter(i["role"] for i in items)
    logger.info("merge-gold: %s", dict(roles))
    print(json.dumps(dict(roles)))
    return 0


def cmd_prepare_review(args) -> int:
    """The review list's bills and resolutions that are still waiting for a reviewer."""
    import csv
    import shutil

    import review_sheet

    src = Path(args.out) / f"run-{args.from_run}"
    source_items = json.loads((src / "items.json").read_text())
    rows = list(csv.DictReader(open(ROOT / "docs" / "gold_expansion_review_list.csv", encoding="utf-8-sig")))
    items = review_sheet.select_review_items(rows, source_items, _still_pending_review())
    (run_dir(args) / "items.json").write_text(json.dumps(items, ensure_ascii=False, default=str, indent=1))
    shutil.copy(src / "snapshot.json", run_dir(args) / "snapshot.json")
    logger.info("prepare-review: %d bills/resolutions still pending review", len(items))
    return 0


def cmd_review_sheet(args) -> int:
    import review_sheet
    from airtable_client import AirtableClient

    rd = run_dir(args)
    items = json.loads((rd / "items.json").read_text())
    staged = ep.latest_by_record(ep.read_jsonl(rd / "staging.jsonl"))
    snap = _read_json(rd / "snapshot.json")
    old = {}
    for r in snap.get("pending", []):
        f = r.get("fields") or {}
        old[r["id"]] = {key: f.get(col) for key, col in ep.EVAL_FIELDS.items()}
    client = AirtableClient()
    tables = {t.name: t.id for t in client.pending_table.base.schema().tables}
    base = client.pending_table.base.id
    links = {i["record_id"]: f"https://airtable.com/{base}/{tables[client.pending_table.name]}/{i['record_id']}" for i in items}
    looks = ep.latest_by_record(ep.read_jsonl(rd / "second-look.jsonl"))
    rows = review_sheet.build_review_rows(items, staged, old, links, looks)
    out = rd / f"review-sheet-{args.run_date}.csv"
    review_sheet.write_csv(rows, out)
    logger.info("review sheet: %d rows -> %s", len(rows), out)
    print(out)
    return 0


def load_items(args) -> list[dict]:
    items = json.loads((run_dir(args) / "items.json").read_text())
    # Gold first: scoring depends on it, and it is the smallest set.
    return sorted(items, key=lambda i: (i["role"] != "gold", i["record_id"]))


# --- reanalyze ------------------------------------------------------------------


def _processor():
    from api_client import APIClient
    from bill_processor import BillProcessor
    from document_processor import DocumentProcessor
    from indigenous_database import IndigenousDatabase
    from llm.factory import get_llm_provider

    llm = get_llm_provider()
    db = IndigenousDatabase()
    db.ensure_loaded()
    return BillProcessor(APIClient(os.environ["LEGISCAN_KEY"]), llm, DocumentProcessor(llm), db)


_COMPILED_KEYS = (
    "chat_summary",
    *(f"{k}_eval" for k in ep.EVAL_FIELDS),
    *(f"{k}_expl" for k in ep.EVAL_FIELDS),
    "categories_eval",
    "uic_pros",
    "uic_cons",
    "validation_warnings",
    "document_type",
    "authorizing_instruments",
    "parent_requirement_findings",
    "analysis_provenance",
    "implements",
)


def _status_from_message(message: str) -> str:
    lowered = (message or "").lower()
    if "needs_text" in lowered:
        return "needs_text"
    if "doc_too_large" in lowered:
        return "doc_too_large"
    return "error"


def cmd_reanalyze(args) -> int:
    rd = run_dir(args)
    staging = rd / "staging.jsonl"
    done = {r["record_id"] for r in ep.read_jsonl(staging)}
    items = [i for i in load_items(args) if i["record_id"] not in done]
    if args.limit:
        items = items[: args.limit]
    processor = _processor()
    timings: list[float] = []
    total_scope = len(json.loads((rd / "items.json").read_text()))
    for n, item in enumerate(items, 1):
        processor.compiled_bill = {}
        started = time.monotonic()
        row = {"record_id": item["record_id"], "role": item["role"], "url": item["url"]}
        if not item["url"]:
            row.update(status="error", error="record has no URL")
        else:
            try:
                ok, message = processor.process_bill(item["url"])
            except Exception as exc:  # noqa: BLE001 - one bad record must not stop the night
                ok, message = False, f"{type(exc).__name__}: {exc}"
            cb = processor.compiled_bill
            if ok:
                row["status"] = "ok"
                row["compiled"] = {k: cb.get(k) for k in _COMPILED_KEYS if k in cb}
                row["bill_data"] = {
                    k: v for k, v in (cb.get("bill_data") or {}).items() if k not in ("Analysis Provenance",)
                }
                text_dir = rd / "texts"
                text_dir.mkdir(exist_ok=True)
                (text_dir / f"{item['record_id']}.json").write_text(
                    json.dumps(
                        {"primary": cb.get("decoded_text") or "", "related": cb.get("related_context") or ""},
                        ensure_ascii=False,
                    )
                )
            else:
                row.update(status=_status_from_message(message), error=str(message)[:2000])
        row["seconds"] = round(time.monotonic() - started, 1)
        ep.append_jsonl(staging, row)
        timings.append(row["seconds"])
        logger.info("[%d/%d] %s %s %.0fs", n, len(items), item["record_id"], row["status"], row["seconds"])
        if len(timings) == 10 or (args.limit and n == len(items)):
            _write_timing(rd, timings, total_scope)
    _write_timing(rd, timings, total_scope)
    return 0


def _write_timing(rd: Path, timings: list[float], total_scope: int) -> None:
    if not timings:
        return
    per = sum(timings) / len(timings)
    payload = {
        "measured_records": len(timings),
        "seconds_per_record_draft": round(per, 1),
        "scope_records": total_scope,
        "projected_draft_hours": round(per * total_scope / 3600, 2),
        "written_at": datetime.now(timezone.utc).isoformat(),
    }
    (rd / "timing.json").write_text(json.dumps(payload, indent=2))


# --- score ----------------------------------------------------------------------


def cmd_score(args) -> int:
    from llm.openai_compat import OpenAICompatProvider

    rd = run_dir(args)
    out = rd / f"score-{args.tag}.jsonl"
    done = {r["record_id"] for r in ep.read_jsonl(out)}
    staged = [r for r in ep.read_jsonl(rd / "staging.jsonl") if r.get("status") == "ok"]
    staged = list(ep.latest_by_record(staged).values())
    staged.sort(key=lambda r: (r["role"] != "gold", r["record_id"]))
    provider = OpenAICompatProvider(base_url=args.base_url, model=args.model_name)
    for n, s in enumerate(staged, 1):
        if s["record_id"] in done:
            continue
        if args.limit and n > args.limit:
            break
        texts = json.loads((rd / "texts" / f"{s['record_id']}.json").read_text())
        primary, related = texts["primary"], texts["related"]
        source = f"{primary}\n{related}"
        row = {"record_id": s["record_id"], "role": s["role"], "model": args.model_name, "tag": args.tag}
        started = time.monotonic()
        try:
            user, cut1 = ep.build_rederive_user(
                primary, related, primary_limit=args.primary_limit, sponsors=ep.sponsor_note(s, primary)
            )
            raw = _complete(provider, ep.REDERIVE_SYSTEM, user, ep.REDERIVE_SCHEMA)
            row["rederive_raw"] = raw
            row["rederive"] = ep.parse_rederive(raw, source)
            user, cut2 = ep.build_claimcheck_user(s, primary, related, primary_limit=args.primary_limit)
            raw = _complete(provider, ep.CLAIMCHECK_SYSTEM, user, ep.CLAIMCHECK_SCHEMA)
            row["claimcheck_raw"] = raw
            claim_source = f"{source}\n{ep.record_metadata(s)}"
            row["claimcheck"] = ep.parse_claimcheck(raw, claim_source, truncated=cut2)
            row["truncated"] = cut1 or cut2
            row["status"] = "ok"
        except Exception as exc:  # noqa: BLE001
            row.update(status="error", error=f"{type(exc).__name__}: {exc}"[:2000])
        row["seconds"] = round(time.monotonic() - started, 1)
        ep.append_jsonl(out, row)
        logger.info("[%s %d/%d] %s %s %.0fs", args.tag, n, len(staged), s["record_id"], row["status"], row["seconds"])
    return 0


def _complete(provider, system: str, user: str, schema: dict) -> dict:
    last = None
    for _ in range(2):
        try:
            return provider.complete_json(system, user, schema=schema)
        except ValueError as exc:  # malformed JSON: one retry
            last = exc
    raise last  # type: ignore[misc]


# --- second look ----------------------------------------------------------------


def cmd_second_look(args) -> int:
    """Ask Indigenous representation again on its own, quotes first. Resumable; a record
    left without one is held by the report."""
    from llm.openai_compat import OpenAICompatProvider

    rd = run_dir(args)
    out = rd / "second-look.jsonl"
    done = {r["record_id"] for r in ep.read_jsonl(out) if r.get("status") == "ok"}
    staged = [r for r in ep.latest_by_record(ep.read_jsonl(rd / "staging.jsonl")).values() if r.get("status") == "ok"]
    staged.sort(key=lambda r: (r["role"] != "gold", r["record_id"]))
    todo = [s for s in staged if s["record_id"] not in done]
    if args.limit:
        todo = todo[: args.limit]
    provider = OpenAICompatProvider(base_url=args.base_url, model=args.model_name)
    for n, s in enumerate(todo, 1):
        rid = s["record_id"]
        row = {"record_id": rid, "role": s["role"], "model": args.model_name}
        started = time.monotonic()
        try:
            texts = json.loads((rd / "texts" / f"{rid}.json").read_text())
            primary, related = texts["primary"], texts["related"]
            user, row["truncated"] = ep.build_second_look_user(primary, related)
            raw = _complete(provider, ep.SECOND_LOOK_SYSTEM, user, ep.SECOND_LOOK_SCHEMA)
            row["raw"] = raw
            row["second_look"] = ep.parse_second_look(raw, f"{primary}\n{related}")
            row["status"] = "ok"
        except Exception as exc:  # noqa: BLE001
            row.update(status="error", error=f"{type(exc).__name__}: {exc}"[:2000])
        row["seconds"] = round(time.monotonic() - started, 1)
        ep.append_jsonl(out, row)
        logger.info("[second-look %d/%d] %s %s %.0fs", n, len(todo), rid, row["status"], row["seconds"])
    return 0


# --- per-question pass ----------------------------------------------------------


def cmd_perq(args) -> int:
    """Each question asked on its own (quotes first, settled examples, keyword hints): the
    second Qwen version in the release vote. Resumable."""
    import release_vote as rv
    from llm.openai_compat import OpenAICompatProvider

    rd = run_dir(args)
    # Targeted re-run: PERQ_QUESTIONS names the questions to ask again; every other answer
    # is carried over from PERQ_BASE (an earlier perq-style file). PERQ_OUT names the output.
    only = [q for q in os.getenv("PERQ_QUESTIONS", "").split(",") if q.strip()]
    unknown = [q for q in only if q not in ep.EVAL_FIELDS]
    if unknown:
        raise SystemExit(f"PERQ_QUESTIONS has unknown questions: {unknown}")
    base_path = os.getenv("PERQ_BASE", "")
    base = ep.latest_by_record(ep.read_jsonl(Path(base_path))) if base_path else {}
    if only and not base:
        raise SystemExit("PERQ_QUESTIONS needs PERQ_BASE with the answers to carry over")
    out = rd / os.getenv("PERQ_OUT", "perq.jsonl")
    done = {r["record_id"] for r in ep.read_jsonl(out) if r.get("status") == "ok"}
    staged = [r for r in ep.latest_by_record(ep.read_jsonl(rd / "staging.jsonl")).values() if r.get("status") == "ok"]
    staged.sort(key=lambda r: (r["role"] != "gold", r["record_id"]))
    if only:
        staged = [s for s in staged if (base.get(s["record_id"]) or {}).get("status") == "ok"]
    todo = [s for s in staged if s["record_id"] not in done]
    if args.limit:
        todo = todo[: args.limit]
    examples = rv.load_examples()
    logger.info("per-question pass: %d records, %d example sets", len(todo), len(examples))
    provider = OpenAICompatProvider(base_url=args.base_url, model=args.model_name)
    for n, s in enumerate(todo, 1):
        rid = s["record_id"]
        row = {"record_id": rid, "role": s["role"], "model": args.model_name, "answers": {}}
        if only:
            row["answers"] = {q: a for q, a in (base[rid].get("answers") or {}).items() if q not in only}
            row["rerun_questions"] = only
        started = time.monotonic()
        try:
            texts = json.loads((rd / "texts" / f"{rid}.json").read_text())
            primary, related = texts["primary"], texts["related"]
            source = f"{primary}\n{related}"
            truncated = bool(only and base[rid].get("truncated"))
            for q in (only or ep.EVAL_FIELDS):
                user, cut = rv.build_perq_user(q, rid, primary, related, ep.sponsor_note(s, primary), examples)
                truncated = truncated or cut
                row["answers"][q] = rv.parse_perq(_complete(provider, rv.PERQ_SYSTEM, user, rv.PERQ_SCHEMA), source)
            row["truncated"] = truncated
            row["status"] = "ok" if all(a.get("answer") for a in row["answers"].values()) else "incomplete"
        except Exception as exc:  # noqa: BLE001
            row.update(status="error", error=f"{type(exc).__name__}: {exc}"[:2000])
        row["seconds"] = round(time.monotonic() - started, 1)
        ep.append_jsonl(out, row)
        logger.info("[perq %d/%d] %s %s %.0fs", n, len(todo), rid, row["status"], row["seconds"])
    return 0


# --- explanation pass (answers locked) ---------------------------------------------


def _url_of(fields: dict) -> str:
    for name in ("Bill Overview (Link)", "Bill Overview", "Bill Text"):
        value = fields.get(name)
        if isinstance(value, str) and value.strip():
            return value.strip()
    return ""


def _norm_url(url: str) -> str:
    import re as _re

    return _re.sub(r"^https?://(www\.)?", "", (url or "").strip().split("#")[0].rstrip("/").lower())


def cmd_prepare_live(args) -> int:
    """items.json for every live (Main v3) record, with its published answers locked in
    ``final``. Reads the run's snapshot.json (take one with the snapshot stage first)."""
    rd = run_dir(args)
    snapshot = _read_json(rd / "snapshot.json") or {}
    items = []
    for r in snapshot.get("live") or []:
        f = r.get("fields") or {}
        final = {q: f.get(col) for q, col in ep.EVAL_FIELDS.items()}
        current = {q: f.get(col[:-1]) for q, col in ep.EVAL_FIELDS.items()}
        items.append({"record_id": r["id"], "table": "Live", "role": "live", "url": _url_of(f),
                      "state": f.get("State") or "", "title": f.get("Name") or "",
                      "final": final, "current": current,
                      "sponsors": str(f.get("Indigenous Sponsorship") or "")})
    (rd / "items.json").write_text(json.dumps(items, ensure_ascii=False, indent=1))
    logger.info("prepare-live: %d live records", len(items))
    return 0


def settled_portal_answers(db_path: str) -> dict[str, dict]:
    """item id -> the reviewer's final answer, for answers recorded in the portal (read-only).
    Only 'recorded' counts: a 'pending' answer can still change once the model's pushback
    comes back. The latest recorded answer per item wins."""
    import sqlite3

    if not db_path or not Path(db_path).exists():
        return {}
    import nightly_state

    conn = nightly_state.review_db_connect(db_path)
    conn.row_factory = sqlite3.Row
    try:
        rows = conn.execute(
            "SELECT a.id, a.item_id, a.final_answer, a.first_answer, a.draft_answer, a.why, a.settled, p.name AS person "
            "FROM answers a LEFT JOIN people p ON p.id = a.person_id WHERE a.status = 'recorded' ORDER BY a.id"
        ).fetchall()
    finally:
        conn.close()
    out: dict[str, dict] = {}
    for r in rows:
        out[r["item_id"]] = {
            "answer": (r["final_answer"] or r["first_answer"] or "").strip(),
            "draft": r["draft_answer"] or "",
            "why": r["why"] or "",
            "settled": r["settled"] or "",
            "person": r["person"] or "",
        }
    return out


def settled_items(pending: list[dict], answers: dict[str, dict], set_aside: set[str] = frozenset()) -> list[dict]:
    """Pending rows whose every flagged answer has a recorded portal answer: ready to close.
    ``final`` holds the reviewer's answer where one was flagged and the row's answer
    elsewhere, for the answer-locked explanation pass. Rows a reviewer set aside as not
    belonging wait for a rule manager and are never closed here."""
    from needs_check import flagged_fields

    out = []
    for rec in pending:
        f = rec.get("fields") or {}
        if f.get("Review Status") != "Pending Review" or not f.get("Flags open") or rec["id"] in set_aside:
            continue
        flagged = flagged_fields(str(f.get("Needs check") or ""))
        if not flagged or any(f"{rec['id']}:{q}" not in answers for q in flagged):
            continue
        final = {q: f.get(col) for q, col in ep.EVAL_FIELDS.items()}
        reviewed = {}
        for q in flagged:
            a = answers[f"{rec['id']}:{q}"]
            final[q] = a["answer"] or final[q]
            reviewed[q] = a
        out.append(
            {
                "record_id": rec["id"], "table": "Pending", "role": "settled", "url": ep.record_url(f),
                "state": f.get("State") or "", "title": f.get("Name") or "",
                "final": final, "current": {q: f.get(col[:-1]) for q, col in ep.EVAL_FIELDS.items()},
                "sponsors": str(f.get("Indigenous Sponsorship") or ""), "reviewed": reviewed,
            }
        )
    return out


def cmd_prepare_settled(args) -> int:
    """Close the review loop (UIC, 2026-12-09): the Pending rows a reviewer has finished in the
    portal, with their answers locked in, ready for the explanation pass and approval
    (scripts/close_review_loop.py). Read-only."""
    from airtable_client import AirtableClient

    client = AirtableClient()
    pending = client.pending_table.all()
    rd = run_dir(args)
    (rd / "snapshot.json").write_text(
        json.dumps({"taken_at": datetime.now(timezone.utc).isoformat(), "pending": pending, "live": []}, ensure_ascii=False, default=str)
    )
    import nightly_state as ns

    db = os.getenv("NIGHTLY_REVIEW_DB", "")
    items = settled_items(pending, settled_portal_answers(db), ns.set_aside_records(db))
    (rd / "items.json").write_text(json.dumps(items, ensure_ascii=False, default=str, indent=1))
    logger.info("prepare-settled: %d Pending rows finished in the portal", len(items))
    print(json.dumps({"settled": len(items)}))
    return 0


def cmd_texts(args) -> int:
    """Fill texts/<record>.json without fetching anything: copy the text an earlier run saved
    for the same URL (EXPLAIN_TEXT_RUNS, comma-separated run names), else use the
    document text cache with no related context. Records with neither are listed."""
    from document_text_store import get_document_text_store

    rd = run_dir(args)
    (rd / "texts").mkdir(exist_ok=True)
    items = json.loads((rd / "items.json").read_text())
    by_id: dict[tuple[str, str], Path] = {}  # (record, link): a fixed source link never reuses the old text
    by_url: dict[str, Path] = {}
    for name in [n.strip() for n in os.getenv("EXPLAIN_TEXT_RUNS", "").split(",") if n.strip()]:
        src = Path(name) if name.startswith("/") else Path(args.out) / f"run-{name}"  # a run name, or a run directory
        for item in json.loads((src / "items.json").read_text()) if (src / "items.json").exists() else []:
            p = src / "texts" / f"{item['record_id']}.json"
            if p.exists():
                by_id.setdefault((item["record_id"], _norm_url(item.get("url") or "")), p)
                by_url.setdefault(_norm_url(item.get("url") or ""), p)
    store = get_document_text_store()
    copied = cached = missing = 0
    for item in items:
        out = rd / "texts" / f"{item['record_id']}.json"
        if out.exists():
            continue
        url = _norm_url(item.get("url") or "")
        p = by_id.get((item["record_id"], url)) or by_url.get(url)
        if p:
            out.write_text(p.read_text())
            copied += 1
            continue
        saved = store.get_usable(item["url"]) if (store and item.get("url")) else None
        if saved and saved.get("decoded_text"):
            out.write_text(json.dumps({"primary": saved["decoded_text"], "related": "", "related_missing": True}, ensure_ascii=False))
            cached += 1
        else:
            missing += 1
            logger.warning("no saved text for %s %s", item["record_id"], item.get("url"))
    logger.info("texts: %d copied from earlier runs, %d from the text cache, %d missing", copied, cached, missing)
    return 0


def cmd_explain(args) -> int:
    """Rewrite the six explanations per record in the house style, answers locked (from each
    item's ``final``). One call per record, one retry with the problems listed. Resumable;
    writes explanations.jsonl. Nothing is written to Airtable."""
    import explanation_pass as xp
    from llm.openai_compat import OpenAICompatProvider

    rd = run_dir(args)
    out = rd / "explanations.jsonl"
    done = {r["record_id"] for r in ep.read_jsonl(out) if r.get("status") in ("ok", "needs_review")}
    items = [i for i in json.loads((rd / "items.json").read_text()) if i.get("final") and i["record_id"] not in done]
    if args.limit:
        items = items[: args.limit]
    provider = OpenAICompatProvider(base_url=args.base_url, model=args.model_name)
    for n, item in enumerate(items, 1):
        rid = item["record_id"]
        started = time.monotonic()
        row: dict = {"record_id": rid, "role": item.get("role"), "model": args.model_name}
        try:
            tp = rd / "texts" / f"{rid}.json"
            if not tp.exists():
                raise FileNotFoundError("no saved text for this record")
            texts = json.loads(tp.read_text())
            primary, related = texts.get("primary") or "", texts.get("related") or ""
            source = f"{primary}\n{related}"
            answers = {q: ep.normalize_answer(item["final"].get(q)) or item["final"].get(q) for q in xp.FIELDS}
            feedback = ""
            for attempt in (1, 2):
                user, cut = xp.build_user(primary=primary, related=related, answers=answers,
                                          sponsors=item.get("sponsors") or "", title=item.get("title") or "",
                                          current=item.get("current"), feedback=feedback)
                parsed = xp.parse(_complete(provider, xp.EXPLAIN_SYSTEM, user, xp.schema()), answers, source)
                bad = {q: e["problems"] for q, e in parsed.items() if e["problems"]}
                if not bad:
                    break
                feedback = "\n".join(f"- {q}: " + "; ".join(p) for q, p in bad.items())
            row.update(explanations=parsed, attempts=attempt, truncated=cut,
                       related_missing=bool(texts.get("related_missing")))
            flagged = [q for q, e in parsed.items() if e["problems"] or not e["supported"]]
            row["flagged"] = flagged
            row["status"] = "needs_review" if flagged else "ok"
        except Exception as exc:  # noqa: BLE001
            row.update(status="error", error=f"{type(exc).__name__}: {exc}"[:2000])
        row["seconds"] = round(time.monotonic() - started, 1)
        ep.append_jsonl(out, row)
        logger.info("[explain %d/%d] %s %s %.0fs", n, len(items), rid, row["status"], row["seconds"])
    rows = list(ep.latest_by_record(ep.read_jsonl(out)).values())
    repeats = xp.repeated_closings(rows)
    (rd / "explanation_repeats.json").write_text(json.dumps(repeats, ensure_ascii=False, indent=1))
    logger.info("explain: %d records; %d closing sentences reused across records", len(rows), len(repeats))
    return 0


# --- report ---------------------------------------------------------------------


def cmd_report(args) -> int:
    from score_gold import score_gold

    rd = run_dir(args)
    items = {i["record_id"]: i for i in json.loads((rd / "items.json").read_text())}
    staged = ep.latest_by_record(ep.read_jsonl(rd / "staging.jsonl"))
    qwen = ep.latest_by_record(ep.read_jsonl(rd / "score-qwen.jsonl"))
    gemma = ep.latest_by_record(ep.read_jsonl(rd / "score-gemma.jsonl"))

    # Every Qwen/Gemma discrepancy, with both answers and the evidence each used.
    disc_path = rd / "discrepancies.jsonl"
    disc_path.unlink(missing_ok=True)
    n_disc = 0
    for rid, s in staged.items():
        for d in ep.discrepancies(s, qwen.get(rid), gemma.get(rid)):
            ep.append_jsonl(disc_path, {"record_id": rid, "role": items.get(rid, {}).get("role"), **d})
            n_disc += 1

    import release_vote as rv

    perq = ep.latest_by_record(ep.read_jsonl(rd / "perq.jsonl"))
    voters = rv.configured_voters()
    gold = score_gold(items, staged, qwen, gemma, sha=git_sha(), perq=perq, voters=voters)
    (rd / f"gold-{git_sha()[:12]}.json").write_text(json.dumps(gold, indent=2, default=str))

    looks = ep.latest_by_record(ep.read_jsonl(rd / "second-look.jsonl"))
    edited = _human_edits(rd, items)
    thresholds = gold["thresholds"]
    rows = []
    for rid, item in items.items():
        if item["role"] != "backlog":
            continue
        s = staged.get(rid)
        d = rv.decide(item, s, qwen.get(rid), gemma.get(rid), perq.get(rid), looks.get(rid), human_edited=edited.get(rid), voters=voters)
        reasons, conf, decision = d["reasons"], d["conf"], d["decision"]
        th = thresholds.get(item["doc_type"], {})
        if decision == "release":
            if not th.get("release_enabled"):
                reasons.append(th.get("why_disabled") or "no validated threshold for this type")
            elif conf.score < th["threshold"]:
                reasons.append(f"score {conf.score:.2f} below threshold {th['threshold']:.2f}")
            if reasons:
                decision = "hold"
        rows.append(
            {
                "record_id": rid,
                "state": item["state"],
                "title": item["title"],
                "doc_type": item["doc_type"],
                "url": item["url"],
                "decision": decision,
                "score": conf.score if conf else "",
                "agreement": conf.agreement if conf else "",
                "claim_precision": conf.claim_precision if conf else "",
                "hold_reasons": "; ".join(reasons),
                "flags_open": d["flags_open"],
                "needs_check": d["needs_check"],
                "full_review": d.get("full_review", ""),
                "full_review_flags": d.get("full_review_flags", 0),
                "dropped_bullets": len(d["dropped"]),
                "summary": ((s or {}).get("compiled") or {}).get("chat_summary", ""),
                "bill_data": d["bill_data"],
            }
        )
    from report_release import write_release_report

    paths = write_release_report(
        rd, args.run_date, rows, gold, n_disc, sha=git_sha(), timing=_read_json(rd / "timing.json")
    )
    if not args.no_slack:
        from slack_client import SlackNotifier

        SlackNotifier(backfill_summary=True).notify_release_report(paths["summary"])
    print(json.dumps(paths["summary"], indent=2, default=str))
    return 0


def _read_json(path: Path):
    try:
        return json.loads(path.read_text())
    except (OSError, json.JSONDecodeError):
        return {}


def _human_edits(rd: Path, items: dict) -> dict[str, bool | None]:
    """True if a reviewer changed the record since the automated draft; None = no baseline."""
    import automated_baseline as ab

    snap = _read_json(rd / "snapshot.json")
    pending = [r for r in snap.get("pending", []) if r["id"] in items]
    result = ab.compare_to_current(ab.load_baseline(), [("Pending", r) for r in pending])
    out: dict[str, bool | None] = {rid: None for rid in items}
    for rec in result["records"]:
        out[rec["current_record_id"]] = bool(rec["changed"])
    return out


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("stage", choices=["snapshot", "prepare-wave", "prepare-settled", "prepare-gold", "merge-gold", "prepare-review", "review-sheet", "reanalyze", "score", "second-look", "perq", "report", "prepare-live", "texts", "explain"])
    parser.add_argument("--from-run", default="")
    parser.add_argument("--out", default=str(ROOT / "data" / "eval"))
    parser.add_argument("--run-date", default=date.today().isoformat())
    parser.add_argument("--limit", type=int, default=0)
    parser.add_argument("--tag", default="qwen")
    parser.add_argument("--base-url", default=os.getenv("LLM_BASE_URL", ""))
    parser.add_argument("--model-name", default=os.getenv("LLM_MODEL", ""))
    parser.add_argument("--primary-limit", type=int, default=400_000)
    parser.add_argument("--no-slack", action="store_true")
    parser.add_argument("--mark-started", action="store_true", help="prepare-wave: record which portal requests tonight read (real runs only)")
    args = parser.parse_args()

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    from dotenv import load_dotenv

    load_dotenv(ROOT / ".env")
    block_airtable_writes()
    sys.path.insert(0, str(ROOT / "scripts"))
    return {"snapshot": cmd_snapshot, "prepare-wave": cmd_prepare_wave, "prepare-settled": cmd_prepare_settled, "prepare-gold": cmd_prepare_gold, "merge-gold": cmd_merge_gold, "prepare-review": cmd_prepare_review, "review-sheet": cmd_review_sheet, "reanalyze": cmd_reanalyze, "score": cmd_score, "second-look": cmd_second_look, "perq": cmd_perq, "report": cmd_report, "prepare-live": cmd_prepare_live, "texts": cmd_texts, "explain": cmd_explain}[
        args.stage
    ](args)


if __name__ == "__main__":
    raise SystemExit(main())
