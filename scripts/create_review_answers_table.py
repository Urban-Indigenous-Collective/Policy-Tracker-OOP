#!/usr/bin/env python3
"""Create the Airtable tables the review panel writes its trail to: "Review Answers" (one row per
reviewer answer) and "Review Actions" (one row per flag, decision, detail edit, explanation
approval and request to the nightly job; review/audit.py).

Dry run by default: prints the columns it would create. Pass --apply to create the table in
the base from AIRTABLE_BASE_ID. Needs a token with schema.bases:write. Afterwards set
REVIEW_AIRTABLE_ANSWERS=on on the server so answers start syncing.

    python scripts/create_review_answers_table.py           # show what it would do
    python scripts/create_review_answers_table.py --apply   # create it
"""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from dotenv import load_dotenv  # noqa: E402

load_dotenv()

from review import config  # noqa: E402
from review import audit  # noqa: E402
from review.airtable_answers import COLUMNS  # noqa: E402


TABLES = [
    (lambda: config.airtable_answers_table(), COLUMNS, "Answers recorded in the review panel (one row per reviewer answer)."),
    (audit.table_name, audit.COLUMNS, "Actions taken in the review panel: flags and decisions, detail edits, explanation approvals, requests to the nightly job."),
]


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()
    plan = []
    for name_fn, columns, description in TABLES:
        name = name_fn()
        fields = [{"name": col, **spec} for col, spec in columns]
        plan.append((name, fields, description))
        print(f"Table: {name}")
        for f in fields:
            print(f"  - {f['name']} ({f['type']})")
    if not args.apply:
        print("Dry run. Pass --apply to create them.")
        return 0
    from airtable_client import AirtableClient

    client = AirtableClient()
    tables = {t.get("name"): t for t in client.get_base_schema().get("tables", [])}
    base_id = os.environ["AIRTABLE_BASE_ID"]
    for name, fields, description in plan:
        if name in tables:
            have = {f.get("name") for f in tables[name].get("fields", [])}
            missing = [f for f in fields if f["name"] not in have]
            for f in missing:  # columns added since the table was made
                client.rest("POST", f"meta/bases/{base_id}/tables/{tables[name]['id']}/fields", f)
                print(f"'{name}': added column '{f['name']}'.")
            if not missing:
                print(f"'{name}' already exists with every column; nothing to do.")
            continue
        client.rest("POST", f"meta/bases/{base_id}/tables", {"name": name, "description": description, "fields": fields})
        print(f"Created '{name}'.")
    print("Set REVIEW_AIRTABLE_ANSWERS=on on the server to start syncing both.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
