#!/usr/bin/env python3
"""Morning step: apply an approved release batch (docs/ANALYSIS_EVAL_PLAN.md Phase 5).

  python scripts/apply_release_batch.py --report data/eval/run-YYYY-MM-DD/release-YYYY-MM-DD.json          # dry run
  python scripts/apply_release_batch.py --report ... --apply                                             # writes

For each record the report marked ``release``: write the staged (scored) analysis fields
into its Pending row and set Review Status = Approved, so the normal approval sync
publishes exactly what was evaluated — not the older text still in Pending.

For each record marked ``needs check``: write the same analysis fields plus "Needs check"
(only the flagged items, with each version's answer and quotes) and "Flags open", and leave
Review Status at Pending Review. A person confirms or corrects those items in Airtable and
approves the row there. Both columns are written only if they exist.

Skips a record if its Pending row changed since the overnight snapshot (a reviewer
edited it), or is no longer Pending Review. Writes ``Analysis Provenance = auto-released``
only if that column exists; every released id is also appended to
``auto_released.jsonl`` next to the report, so the batch can be pulled later.

Review-portal mode (``--flags-only``, UIC 2026-12-09): nothing is approved. Every voted
record (release, needs check, or a hold the vote could still score) gets its analysis fields
plus "Needs check" / "Flags open", so it shows up in the review portal's waves:

  --full-review-unflagged   a record with nothing flagged gets all six answers to check
                            (new arrivals, so each one reaches the portal)
  --sample-full-review K    K records of the batch, picked at random (``--seed``), get all six
                            answers to check: an honest sample of the answers the versions agreed on
  --ids FILE / --limit N    only these records / the first N not yet flagged (backlog batches)
  --full-review-ids FILE    these records get all six answers to check (a reviewer asked: "review now")
  --results PATH            what was written per record, for the Slack post (JSON)

Holds the vote can't score (reanalysis failed) and rows a person edited are never written.
"""

from __future__ import annotations

import argparse
import json
import random
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

# Fields the overnight run analyzed; status/progression and workflow columns are left alone.
ANALYSIS_FIELDS = (
    "Summary", "UIC Pros", "UIC Cons",
    "Mechanisms for Evaluation?", "Mechanisms for Evaluation",
    "Gender Inclusive Language?", "Gender Inclusive Language",
    "Prevention Efforts?", "Prevention Efforts",
    "Level of Survivor / Relative Input?", "Level of Survivor / Relative Input",
    "Centering of Indigenous Voices?", "Centering of Indigenous Voices",
    "Indigenous Representation Required?", "Indigenous Representation Required",
    "Categories", "Validation Warnings",
)


from needs_check import flagged_fields  # noqa: E402


def _never_write(rec: dict) -> str:
    """Why a record must not be written in flags-only mode ('' when it can be)."""
    reasons = str(rec.get("hold_reasons") or "")
    if not rec.get("bill_data"):
        return "no scored analysis"
    if "reanalysis failed" in reasons:
        return "reanalysis failed"
    if "human edit" in reasons:
        return "a person edited the row since the automated draft"
    return ""


def pick_batch(records: list[dict], ids: set[str] | None, limit: int) -> list[dict]:
    batch = [r for r in records if ids is None or r["record_id"] in ids]
    return batch[:limit] if limit else batch


def full_review_ids(batch: list[dict], k: int, seed: str) -> set[str]:
    pool = sorted(r["record_id"] for r in batch if r.get("full_review"))
    return set(random.Random(seed).sample(pool, min(k, len(pool)))) if k > 0 else set()


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--report", required=True)
    parser.add_argument("--apply", action="store_true")
    parser.add_argument("--flags-only", action="store_true", help="never approve; flag every voted record for the review portal")
    parser.add_argument("--full-review-unflagged", action="store_true")
    parser.add_argument("--sample-full-review", type=int, default=0)
    parser.add_argument("--seed", default="")
    parser.add_argument("--full-review-ids", default="", help="file of record ids a reviewer asked to see in full (review now)")
    parser.add_argument("--ids", default="", help="file with one record id per line")
    parser.add_argument("--limit", type=int, default=0)
    parser.add_argument("--results", default="")
    args = parser.parse_args()
    if (args.full_review_unflagged or args.sample_full_review or args.ids or args.limit or args.full_review_ids) and not args.flags_only:
        parser.error("--full-review-unflagged, --sample-full-review, --ids and --limit need --flags-only")

    from dotenv import load_dotenv

    load_dotenv(ROOT / ".env")
    from airtable_client import AirtableClient
    from airtable_coercion import coerce_bill_fields
    from airtable_fields import REVIEW_STATUS_APPROVED, REVIEW_STATUS_PENDING

    report_path = Path(args.report)
    report = json.loads(report_path.read_text())
    snapshot = json.loads((report_path.parent / "snapshot.json").read_text())
    snap = {r["id"]: r.get("fields") or {} for r in snapshot["pending"]}
    if args.flags_only:
        ids = {x.strip() for x in Path(args.ids).read_text().split() if x.strip()} if args.ids else None
        batch = pick_batch(report["records"], ids, args.limit)
        sampled = full_review_ids(batch, args.sample_full_review, args.seed or report.get("run_date") or "")
        if args.full_review_ids and Path(args.full_review_ids).exists():
            sampled |= {x.strip() for x in Path(args.full_review_ids).read_text().split() if x.strip()}
    else:
        batch = [r for r in report["records"] if r["decision"] in ("release", "needs check")]
        sampled = set()
    results: list[dict] = []

    client = AirtableClient()
    columns = {
        f.get("name")
        for t in client.get_base_schema().get("tables", [])
        if t.get("name") == client.pending_table_name
        for f in t.get("fields", [])
    }
    has_provenance = "Analysis Provenance" in columns
    has_flags = {"Needs check", "Flags open"} <= columns
    log_path = report_path.parent / ("flagged.jsonl" if args.flags_only else "auto_released.jsonl")
    applied = skipped = 0
    for rec in batch:
        rid = rec["record_id"]
        result = {"record_id": rid, "state": rec.get("state", ""), "title": rec.get("title", ""), "doc_type": rec.get("doc_type", ""), "decision": rec["decision"],
                  "hold_reasons": rec.get("hold_reasons", ""), "written": False, "full_review": False, "flags_open": 0, "waves": [], "skipped": ""}
        results.append(result)
        if args.flags_only and (why := _never_write(rec)):
            print(f"skip {rid}: {why}")
            result["skipped"] = why
            skipped += 1
            continue
        current = client.pending_table.get(rid).get("fields") or {}
        if current.get("Review Status") != REVIEW_STATUS_PENDING:
            print(f"skip {rid}: Review Status is {current.get('Review Status')!r}")
            result["skipped"] = f"Review Status is {current.get('Review Status')}"
            skipped += 1
            continue
        if any(current.get(f) != snap.get(rid, {}).get(f) for f in ANALYSIS_FIELDS):
            print(f"skip {rid}: changed since the overnight snapshot (reviewer edit?)")
            result["skipped"] = "changed since the snapshot"
            skipped += 1
            continue
        release = rec["decision"] == "release" and not args.flags_only
        if not release and not has_flags:
            print(f"skip {rid}: needs a check, but the Needs check / Flags open columns don't exist yet")
            result["skipped"] = "no flag columns"
            skipped += 1
            continue
        text, n_flags = rec.get("needs_check") or "", int(rec.get("flags_open") or 0)
        full = args.flags_only and rec.get("full_review") and (rid in sampled or (args.full_review_unflagged and not n_flags))
        if full:
            text, n_flags = rec["full_review"], int(rec.get("full_review_flags") or 0)
        if args.flags_only and not n_flags:
            print(f"skip {rid}: nothing to check (all versions agree); not flagged")
            result["skipped"] = "nothing flagged"
            skipped += 1
            continue
        staged = coerce_bill_fields(rec.get("bill_data") or {})
        fields = {f: staged[f] for f in ANALYSIS_FIELDS if f in staged}
        if release:
            fields["Review Status"] = REVIEW_STATUS_APPROVED
            if has_provenance:
                fields["Analysis Provenance"] = "auto-released"
        if has_flags:
            fields["Needs check"] = text
            fields["Flags open"] = n_flags
        if args.apply:
            client.pending_table.update(rid, fields)
            with open(log_path, "a", encoding="utf-8") as handle:
                handle.write(json.dumps({"record_id": rid, "decision": rec["decision"], "applied_at": datetime.now(timezone.utc).isoformat(), "sha": report.get("sha")}) + "\n")
        result.update(written=bool(args.apply), full_review=bool(full), flags_open=n_flags, waves=flagged_fields(text), needs_check_text=text)
        verb = "release" if release else f"flag {n_flags} item(s){' (full review)' if full else ''} on"
        print(f"{'applied' if args.apply else 'would'} {verb} {rid} ({rec['state']} {rec['title'][:60]})")
        applied += 1
    if args.results:
        Path(args.results).write_text(json.dumps({"report": str(report_path), "applied": bool(args.apply), "finished_at": datetime.now(timezone.utc).isoformat(), "records": results}, indent=1))
    print(f"{'Applied' if args.apply else 'Dry run'}: {applied} written, {skipped} skipped. Provenance column present: {has_provenance}; flag columns present: {has_flags}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
