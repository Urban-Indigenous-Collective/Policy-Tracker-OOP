#!/usr/bin/env python3
"""Rule changes approved in the review panel, for the next release.

Approved changes show to reviewers right away but reach UIC's AI model only at the next
release, after a run against the answer key. This lists what's waiting, so the wording can be
folded into the rubrics in constants.py, and marks it released once that release ships.

    python scripts/review_rule_changes.py               # list approved, unreleased changes
    python scripts/review_rule_changes.py --release v15 # mark them released as v15
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from dotenv import load_dotenv  # noqa: E402

load_dotenv()

from review.proposals import mark_released, unreleased  # noqa: E402
from review.rules import RULES  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--release", metavar="LABEL", help="mark every approved, unreleased change as released under LABEL")
    args = parser.parse_args()
    if args.release:
        n = mark_released(args.release)
        print(f"Marked {n} change(s) released as {args.release}.")
        return 0
    changes = unreleased()
    if not changes:
        print("No approved changes waiting for a release.")
        return 0
    for c in changes:
        title = RULES.get(c["wave"], {}).get("title", c["wave"])
        print(f"#{c['id']} · {title} · {c['line']} line · from {c['bill_label'] or '—'} · {c['proposed_by_name']} · approved {str(c['decided_at'])[:10]}")
        print(f"  Line now reads: {c['final_text'] or c['proposed_text']}")
        print()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
