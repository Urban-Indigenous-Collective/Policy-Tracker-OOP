#!/usr/bin/env python3
"""Build the blind-review gold file (UIC, 2026-12-07) and the dev-only per-question examples.

UIC answered these documents blind. Adding them to gold doubles the documents the release
thresholds are chosen and checked on. Run once on the server; keep both outputs there, not in
the public repo, and point BLIND_GOLD_PATH and PERQ_EXAMPLES_PATH at them.

  python scripts/build_blind_gold.py --answers blind_review_answers.csv \\
      --items data/eval/run-X/items.json --examples perq_examples.json \\
      --out blind_gold.json --examples-out perq_examples_dev.json

The split is fixed once written: re-running refuses to overwrite --out unless --force, so the
test half stays unseen across runs.
"""

from __future__ import annotations

import argparse
import csv
import json
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import eval_pipeline as ep  # noqa: E402


def dev_only_examples(examples: dict[str, list[dict]], entries: list[dict]) -> dict[str, list[dict]]:
    """Keep only examples taken from dev-half documents (or from documents outside the blind set)."""
    test = {e["record_id"] for e in entries if e["split"] == "test"}
    return {q: [x for x in rows if x.get("rid") not in test] for q, rows in examples.items()}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--answers", required=True)
    ap.add_argument("--items", required=True, help="an earlier run's items.json, for each document's type")
    ap.add_argument("--examples", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--examples-out", required=True)
    ap.add_argument("--force", action="store_true")
    args = ap.parse_args()

    out = Path(args.out)
    if out.exists() and not args.force:
        print(f"{out} exists; the split is fixed (use --force only to deliberately re-split)")
        return 1
    rows = list(csv.DictReader(open(args.answers, encoding="utf-8-sig")))
    doc_types = {i["record_id"]: i["doc_type"] for i in json.loads(Path(args.items).read_text())}
    examples = json.loads(Path(args.examples).read_text())
    uses = Counter(x["rid"] for xs in examples.values() for x in xs)
    blind = ep.build_blind_gold(rows, doc_types, uses)
    missing = [e["document"] for e in blind["entries"] if e["doc_type"] not in ep.RELEASE_TYPES]
    if missing:
        print(f"no bill/resolution type for: {missing}")
        return 1
    out.write_text(json.dumps(blind, indent=1, ensure_ascii=False))
    dev_examples = dev_only_examples(examples, blind["entries"])
    Path(args.examples_out).write_text(json.dumps(dev_examples, indent=1, ensure_ascii=False))

    for split in ("dev", "test"):
        docs = [e for e in blind["entries"] if e["split"] == split]
        print(f"{split}: {len(docs)} — " + ", ".join(f'{e["document"]} ({e["doc_type"][:3]})' for e in docs))
    print(f"excluded (doesn't belong): {len(blind['excluded'])}")
    print("examples kept: " + ", ".join(f"{q} {len(dev_examples[q])}/{len(examples[q])}" for q in examples))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
