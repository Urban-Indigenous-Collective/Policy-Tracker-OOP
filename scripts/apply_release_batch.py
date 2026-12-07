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
"""

from __future__ import annotations

import argparse
import json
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


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--report", required=True)
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()

    from dotenv import load_dotenv

    load_dotenv(ROOT / ".env")
    from airtable_client import AirtableClient
    from airtable_coercion import coerce_bill_fields
    from airtable_fields import REVIEW_STATUS_APPROVED, REVIEW_STATUS_PENDING

    report_path = Path(args.report)
    report = json.loads(report_path.read_text())
    snapshot = json.loads((report_path.parent / "snapshot.json").read_text())
    snap = {r["id"]: r.get("fields") or {} for r in snapshot["pending"]}
    batch = [r for r in report["records"] if r["decision"] in ("release", "needs check")]

    client = AirtableClient()
    columns = {
        f.get("name")
        for t in client.get_base_schema().get("tables", [])
        if t.get("name") == client.pending_table_name
        for f in t.get("fields", [])
    }
    has_provenance = "Analysis Provenance" in columns
    has_flags = {"Needs check", "Flags open"} <= columns
    log_path = report_path.parent / "auto_released.jsonl"
    applied = skipped = 0
    for rec in batch:
        rid = rec["record_id"]
        current = client.pending_table.get(rid).get("fields") or {}
        if current.get("Review Status") != REVIEW_STATUS_PENDING:
            print(f"skip {rid}: Review Status is {current.get('Review Status')!r}")
            skipped += 1
            continue
        if any(current.get(f) != snap.get(rid, {}).get(f) for f in ANALYSIS_FIELDS):
            print(f"skip {rid}: changed since the overnight snapshot (reviewer edit?)")
            skipped += 1
            continue
        release = rec["decision"] == "release"
        if not release and not has_flags:
            print(f"skip {rid}: needs a check, but the Needs check / Flags open columns don't exist yet")
            skipped += 1
            continue
        staged = coerce_bill_fields(rec.get("bill_data") or {})
        fields = {f: staged[f] for f in ANALYSIS_FIELDS if f in staged}
        if release:
            fields["Review Status"] = REVIEW_STATUS_APPROVED
            if has_provenance:
                fields["Analysis Provenance"] = "auto-released"
        if has_flags:
            fields["Needs check"] = rec.get("needs_check") or ""
            fields["Flags open"] = int(rec.get("flags_open") or 0)
        if args.apply:
            client.pending_table.update(rid, fields)
            with open(log_path, "a", encoding="utf-8") as handle:
                handle.write(json.dumps({"record_id": rid, "decision": rec["decision"], "applied_at": datetime.now(timezone.utc).isoformat(), "sha": report.get("sha")}) + "\n")
        verb = "release" if release else f"flag {rec.get('flags_open')} item(s) on"
        print(f"{'applied' if args.apply else 'would'} {verb} {rid} ({rec['state']} {rec['title'][:60]})")
        applied += 1
    print(f"{'Applied' if args.apply else 'Dry run'}: {applied} written, {skipped} skipped. Provenance column present: {has_provenance}; flag columns present: {has_flags}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
