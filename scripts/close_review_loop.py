#!/usr/bin/env python3
"""Close the review loop (UIC, 2026-12-09): a Pending row finished in the review portal is approved.

  python scripts/close_review_loop.py --run-dir data/eval/run-<night>-close            # dry run
  python scripts/close_review_loop.py --run-dir ... --apply --results <path>           # writes

Reads what the nightly job prepared in the run directory:
  items.json          rows whose every flagged answer a reviewer recorded in the portal
                      (overnight_eval.py prepare-settled), answers locked in ``final``
  explanations.jsonl  the answer-locked explanation pass on them (overnight_eval.py explain)
  snapshot.json       each row as it was before, the backup

For each row whose six explanations passed their checks: write the reviewer's answers and
the new explanations, drop any summary sentence a source contradicts (the vote flagged it;
UIC decided summary sentences don't need a person, 2026-12-09), set Flags open to 0 and
Review Status to Approved. The approval sync then publishes it to the site. A row whose
explanations failed their checks, or that changed since the snapshot, is held and named in
the results for the morning Slack post. A held row carries ``kind`` (explanation / changed /
status / set_aside / source_changed); an explanation hold also carries each question's answer, explanation, and the
problems the checks found, for the portal's "needs a person" view.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import eval_pipeline as ep  # noqa: E402
import nightly_state as ns  # noqa: E402

_SENTENCE = re.compile(r'^•\s+(?P<where>\w+) sentence to confirm: "(?P<claim>.*)" \((?P<why>[^,]+), (?P<checker>[^)]*)\)$')


def contradicted_sentences(needs_check: str) -> list[str]:
    """Summary sentences the vote flagged because a source says otherwise."""
    out = []
    for line in (needs_check or "").splitlines():
        m = _SENTENCE.match(line.strip())
        if m and m.group("where").lower() == "summary" and m.group("why") == "a source says otherwise":
            out.append(m.group("claim").strip())
    return out


def drop_sentences(summary: str, sentences: list[str]) -> tuple[str, list[str]]:
    """``summary`` without the given sentences (exact matches only), and which were removed."""
    removed = []
    text = summary or ""
    for s in sentences:
        if s and s in text:
            text = text.replace(s, "")
            removed.append(s)
    return re.sub(r"[ \t]{2,}", " ", text).strip(), removed


def closing_fields(item: dict, explanations: dict, current: dict) -> tuple[dict, dict]:
    """(fields to write, notes) for one settled row."""
    fields: dict = {}
    for q, col in ep.EVAL_FIELDS.items():
        answer = ep.normalize_answer(item["final"].get(q)) or item["final"].get(q)
        if answer:
            fields[col] = answer
        text = ((explanations or {}).get(q) or {}).get("explanation") or ""
        if text:
            fields[col[:-1]] = text
    summary, removed = drop_sentences(str(current.get("Summary") or ""), contradicted_sentences(str(current.get("Needs check") or "")))
    if removed:
        fields["Summary"] = summary
    changed = {
        q: {"draft": a.get("draft"), "final": a.get("answer"), "by": a.get("person")}
        for q, a in (item.get("reviewed") or {}).items()
        if (a.get("answer") or "") != (a.get("draft") or "")
    }
    return fields, {"removed_sentences": removed, "changed_answers": changed}


def explanation_details(item: dict, row: dict) -> dict:
    """Per question, for the portal's "needs a person" view: the locked answer, the explanation
    the pass wrote, whether the text supports the answer, and what the checks found
    (explanation_pass.check). Questions that passed have no problems listed."""
    out = {}
    for q in ep.EVAL_FIELDS:
        e = (row.get("explanations") or {}).get(q) or {}
        out[q] = {
            "answer": ep.normalize_answer(item["final"].get(q)) or item["final"].get(q),
            "explanation": e.get("explanation", ""),
            "supported": e.get("supported", True),
            "problems": list(e.get("problems") or []),
            "flagged": q in (row.get("flagged") or []),
        }
    return out


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--run-dir", required=True)
    parser.add_argument("--apply", action="store_true")
    parser.add_argument("--results", default="")
    args = parser.parse_args()

    from dotenv import load_dotenv

    load_dotenv(ROOT / ".env")
    from airtable_client import AirtableClient
    from airtable_fields import REVIEW_STATUS_APPROVED, REVIEW_STATUS_PENDING

    rd = Path(args.run_dir)
    items = json.loads((rd / "items.json").read_text()) if (rd / "items.json").exists() else []
    expl = ep.latest_by_record(ep.read_jsonl(rd / "explanations.jsonl"))
    snap = {r["id"]: r.get("fields") or {} for r in (json.loads((rd / "snapshot.json").read_text()).get("pending") or [])} if (rd / "snapshot.json").exists() else {}
    client = AirtableClient() if items else None
    # Re-read at apply time: the explanation pass runs for hours after prepare-settled.
    set_aside = ns.set_aside_records(os.getenv("NIGHTLY_REVIEW_DB", "")) if items else set()
    source_changed = ns.source_changed_records(os.getenv("NIGHTLY_REVIEW_DB", "")) if items else set()
    approved, held = [], []
    for item in items:
        rid = item["record_id"]
        base = {"record_id": rid, "state": item.get("state", ""), "title": item.get("title", "")}
        e = expl.get(rid) or {}
        if e.get("status") != "ok":
            why = (
                "explanations for " + ", ".join(e.get("flagged") or []) + " need a look"
                if e.get("status") == "needs_review"
                else f"the explanation pass didn't finish ({e.get('error') or 'not run'})"
            )
            held.append({**base, "why": why, "kind": "explanation", "explanations": explanation_details(item, e)})
            continue
        if rid in set_aside:  # flagged "doesn't belong" after prepare-settled: a rule manager decides
            held.append({**base, "why": "a reviewer set it aside as not belonging", "kind": "set_aside"})
            continue
        current = client.pending_table.get(rid).get("fields") or {}
        if rid in source_changed or ep.record_url(current) != item.get("url", ep.record_url(current)):
            held.append({**base, "why": "a reviewer changed its source link, so its answers came from the old document; it needs a fresh vote",
                         "kind": "source_changed"})
            continue
        if current.get("Review Status") != REVIEW_STATUS_PENDING:
            held.append({**base, "why": f"Review Status is {current.get('Review Status')}", "kind": "status"})
            continue
        if str(current.get("Needs check") or "") != str(snap.get(rid, {}).get("Needs check") or ""):
            held.append({**base, "why": "its flags changed since tonight's snapshot", "kind": "changed"})
            continue
        fields, notes = closing_fields(item, e.get("explanations") or {}, current)
        fields.update({"Flags open": 0, "Review Status": REVIEW_STATUS_APPROVED})
        if args.apply:
            (rd / "backups").mkdir(exist_ok=True)
            (rd / "backups" / f"Pending_{rid}.json").write_text(json.dumps({"id": rid, "fields": current}, ensure_ascii=False, indent=1))
            client.pending_table.update(rid, fields)
        # The approval sync moves the row to Main v3 under a new id and matches it by its link,
        # so the portal finds the published record by url (G8).
        approved.append({**base, **notes, "url": ep.record_url(current), "bill": str(current.get("Bill Number") or "").strip(),
                         "written": bool(args.apply)})
        print(f"{'approved' if args.apply else 'would approve'} {rid} ({base['state']} {base['title'][:60]}); "
              f"{len(notes['changed_answers'])} answer(s) changed by the reviewer, {len(notes['removed_sentences'])} sentence(s) removed")
    for h in held:
        print(f"held {h['record_id']} ({h['title'][:60]}): {h['why']}")
    if args.results:
        Path(args.results).write_text(json.dumps(
            {"finished_at": datetime.now(timezone.utc).isoformat(), "applied": bool(args.apply), "approved": approved, "held": held}, indent=1))
    print(f"{'Applied' if args.apply else 'Dry run'}: {len(approved)} approved, {len(held)} held")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
