#!/usr/bin/env python3
"""Morning step: apply an approved release batch (docs/ANALYSIS_EVAL_PLAN.md Phase 5).

  python scripts/apply_release_batch.py --report data/eval/run-YYYY-MM-DD/release-YYYY-MM-DD.json          # dry run
  python scripts/apply_release_batch.py --report ... --apply                                             # writes

For each record the report marked ``release``: write the staged (scored) analysis fields
into its Pending row and set Review Status = Approved, so the normal approval sync
publishes exactly what was evaluated — not the older text still in Pending.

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
    batch = [r for r in report["records"] if r["decision"] == "release"]

    client = AirtableClient()
    has_provenance = any(
        f.get("name") == "Analysis Provenance"
        for t in client.get_base_schema().get("tables", [])
        if t.get("name") == client.pending_table_name
        for f in t.get("fields", [])
    )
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
        staged = coerce_bill_fields(rec.get("bill_data") or {})
        fields = {f: staged[f] for f in ANALYSIS_FIELDS if f in staged}
        fields["Review Status"] = REVIEW_STATUS_APPROVED
        if has_provenance:
            fields["Analysis Provenance"] = "auto-released"
        if args.apply:
            client.pending_table.update(rid, fields)
            with open(log_path, "a", encoding="utf-8") as handle:
                handle.write(json.dumps({"record_id": rid, "applied_at": datetime.now(timezone.utc).isoformat(), "sha": report.get("sha")}) + "\n")
        print(f"{'applied' if args.apply else 'would apply'} {rid} ({rec['state']} {rec['title'][:60]})")
        applied += 1
    print(f"{'Applied' if args.apply else 'Dry run'}: {applied} released, {skipped} skipped. Provenance column present: {has_provenance}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
