#!/usr/bin/env python3
"""Create the Airtable table the review panel writes answers to ("Review Answers").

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
from review.airtable_answers import COLUMNS  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()
    name = config.airtable_answers_table()
    fields = [{"name": col, **spec} for col, spec in COLUMNS]
    print(f"Table: {name}")
    for f in fields:
        print(f"  - {f['name']} ({f['type']})")
    if not args.apply:
        print("Dry run. Pass --apply to create it.")
        return 0
    from airtable_client import AirtableClient

    client = AirtableClient()
    existing = {t.get("name") for t in client.get_base_schema().get("tables", [])}
    if name in existing:
        print(f"'{name}' already exists; nothing to do.")
        return 0
    base_id = os.environ["AIRTABLE_BASE_ID"]
    client.rest("POST", f"meta/bases/{base_id}/tables", {"name": name, "description": "Answers recorded in the review panel (one row per reviewer answer).", "fields": fields})
    print(f"Created '{name}'. Set REVIEW_AIRTABLE_ANSWERS=on to start syncing.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
