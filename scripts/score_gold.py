#!/usr/bin/env python3
"""Score the Qwen draft, Qwen re-derivation and Gemma re-derivation against the gold set.

Usage: python scripts/score_gold.py --run data/eval/run-YYYY-MM-DD

- 5 evals: agreement + weighted error (Yes<->No = 2, Somewhat miss = 1), human answers
  from the record's current Airtable fields (snapshot).
- Categories: set F1. Document type: exact vs reviewed labels.
- law_or_EO_carried_out: exact set match (registry ids). Other lineage: recall.
- Each Qwen/Gemma disagreement on gold is resolved against the human answer.
- Release threshold per type is chosen on DEV and confirmed once on TEST (the test
  split is never used to choose it — plan §4 Phase 5).
HOLD rows (#9, #30) and the relevance-only row are excluded.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import eval_pipeline as ep  # noqa: E402

MODELS = ("draft", "qwen", "gemma")
# Answer-only versions (no categories, document type or lineage): the per-question pass and
# the vote's proposed answers.
ANSWER_MODELS = ("perq", "vote")


def _views(staged, qwen, gemma) -> dict[str, dict | None]:
    return {
        "draft": ep.draft_view(staged) if staged and staged.get("status") == "ok" else None,
        "qwen": ep.rederive_view(qwen),
        "gemma": ep.rederive_view(gemma),
    }


def _blank_metrics() -> dict[str, Any]:
    return {
        "evals": {k: {"agree": 0, "n": 0, "weighted_error": 0} for k in ep.EVAL_FIELDS},
        "categories_f1": [],
        "doc_type": {"agree": 0, "n": 0},
        "law_or_eo_exact": {"agree": 0, "n": 0},
        "other_lineage_recall": [],
    }


def _finish(m: dict[str, Any]) -> dict[str, Any]:
    out = {"evals": {}}
    agree = n = 0
    for k, v in m["evals"].items():
        out["evals"][k] = {**v, "accuracy": round(v["agree"] / v["n"], 3) if v["n"] else None}
        agree += v["agree"]
        n += v["n"]
    out["evals_overall_accuracy"] = round(agree / n, 3) if n else None
    out["evals_weighted_error"] = sum(v["weighted_error"] for v in m["evals"].values())
    f1 = m["categories_f1"]
    out["categories_f1"] = round(sum(f1) / len(f1), 3) if f1 else None
    for key in ("doc_type", "law_or_eo_exact"):
        v = m[key]
        out[key] = {**v, "accuracy": round(v["agree"] / v["n"], 3) if v["n"] else None}
    rec = m["other_lineage_recall"]
    out["other_lineage_recall"] = round(sum(rec) / len(rec), 3) if rec else None
    return out


def score_gold(items, staged, qwen, gemma, *, sha: str = "", perq=None, voters=None) -> dict[str, Any]:
    import release_vote as rv

    perq = perq or {}
    voters = tuple(voters or rv.configured_voters())
    metrics = {model: {split: _blank_metrics() for split in ("dev", "test")} for model in (*MODELS, *ANSWER_MODELS)}
    vote_records: list[dict[str, Any]] = []
    resolution = {f: {"qwen_right": 0, "gemma_right": 0, "both_wrong": 0} for f in ep.AGREEMENT_FIELDS}
    per_type: dict[str, dict[str, list[int]]] = {"dev": {}, "test": {}}
    threshold_rows: dict[str, dict[str, list[dict]]] = {"dev": {}, "test": {}}
    gold_rows = []
    missing = []

    for rid, item in items.items():
        if item["role"] != "gold" or item["split"] not in ("dev", "test"):
            continue
        s, q, g = staged.get(rid), qwen.get(rid), gemma.get(rid)
        views = _views(s, q, g)
        if views["draft"] is None:
            missing.append(item["gold_no"])
            continue
        split, human = item["split"], item["human"]
        gold_law = ep.law_or_eo_set([item.get("gold_law_or_eo") or ""])
        has_lineage = item.get("lineage_labels", True)
        for model in MODELS:
            v = views[model]
            if v is None:
                continue
            m = metrics[model][split]
            for k in ep.EVAL_FIELDS:
                if human.get(k) is None or v[k] is None:
                    continue
                cell = m["evals"][k]
                cell["n"] += 1
                cell["agree"] += int(v[k] == human[k])
                cell["weighted_error"] += ep.answer_error_weight(v[k], human[k])
            if human.get("categories") is not None:  # blind-review gold has no category answers
                f1 = ep.category_f1(v["categories"], human["categories"])
                if f1 is not None:
                    m["categories_f1"].append(f1)
            m["doc_type"]["n"] += 1
            m["doc_type"]["agree"] += int(v["document_type"] == item["doc_type"])
            if not has_lineage:
                continue
            m["law_or_eo_exact"]["n"] += 1
            m["law_or_eo_exact"]["agree"] += int(frozenset(v["law_or_eo"]) == gold_law)
            rec = ep.lineage_recall(item.get("gold_other_lineage") or [], v["other_lineage"])
            if rec is not None:
                m["other_lineage_recall"].append(rec)

        # Resolve each Qwen/Gemma disagreement against the human answer.
        if views["qwen"] and views["gemma"]:
            human_full = {**human, "document_type": item["doc_type"], "law_or_eo": gold_law if has_lineage else None}
            for f in ep.AGREEMENT_FIELDS:
                qa, ga, h = views["qwen"][f], views["gemma"][f], human_full.get(f)
                if h is None or ep._freeze(qa) == ep._freeze(ga):
                    continue
                if ep._freeze(qa) == ep._freeze(h):
                    resolution[f]["qwen_right"] += 1
                elif ep._freeze(ga) == ep._freeze(h):
                    resolution[f]["gemma_right"] += 1
                else:
                    resolution[f]["both_wrong"] += 1

        matches, total = ep.eval_match_counts(s, human)
        bucket = per_type[split].setdefault(item["doc_type"], [0, 0])
        bucket[0] += matches
        bucket[1] += total

        # The vote: answers every version agrees on are released as they are; shaky answers
        # go to a person. Thresholds are chosen on the rows that would release untouched.
        all_views = rv.views_for(s, q, g, perq.get(rid))
        votes = rv.vote_fields(all_views, voters)
        vote_view = {k: v["answer"] for k, v in votes.items()}
        for model, v in (("perq", all_views["perq"]), ("vote", vote_view)):
            if v is None:
                continue
            m = metrics[model][split]
            for k in ep.EVAL_FIELDS:
                if human.get(k) is None or v.get(k) is None:
                    continue
                cell = m["evals"][k]
                cell["n"] += 1
                cell["agree"] += int(v[k] == human[k])
                cell["weighted_error"] += ep.answer_error_weight(v[k], human[k])
        vote_records.append({"human": human, "views": all_views})
        checks = [("Qwen", (q or {}).get("claimcheck")), ("Gemma", (g or {}).get("claimcheck"))]
        _, dropped, claim_flags = rv.apply_option_a(s.get("bill_data") or {}, rv.flagged_claims(checks))
        shaky = sum(1 for v in votes.values() if v["shaky"])
        conf = rv.vote_confidence(s, q, g, perq.get(rid), voters, n_summary_flags=len(claim_flags), n_dropped=len(dropped))
        if not shaky and not claim_flags:
            vm = sum(1 for k in ep.EVAL_FIELDS if human.get(k) is not None and vote_view.get(k) == human[k])
            vt = sum(1 for k in ep.EVAL_FIELDS if human.get(k) is not None)
            threshold_rows[split].setdefault(item["doc_type"], []).append(
                {
                    "gold_no": item["gold_no"],
                    "score": conf.score,
                    "eval_matches": vm,
                    "eval_total": vt,
                    "n_unsupported": conf.n_unsupported,
                }
            )
        gold_rows.append({"gold_no": item["gold_no"], "split": split, "human": human, **views})

    thresholds = {}
    for doc_type in ep.RELEASE_TYPES:
        dev = threshold_rows["dev"].get(doc_type, [])
        test = threshold_rows["test"].get(doc_type, [])
        t = ep.choose_threshold(dev)
        entry: dict[str, Any] = {"threshold": t, "dev_records": len(dev), "test_records": len(test)}
        if t is None:
            entry.update(release_enabled=False, why_disabled=f"no {doc_type} threshold meets the bar on dev")
        else:
            above = [r for r in test if r["score"] >= t]
            m = sum(r["eval_matches"] for r in above)
            n = sum(r["eval_total"] for r in above)
            entry.update(
                dev_above=sum(1 for r in dev if r["score"] >= t),
                test_above=len(above),
                test_accuracy_above=round(m / n, 3) if n else None,
                test_unsupported_above=sum(r["n_unsupported"] for r in above),
                test_pass=ep.meets_bar(above),
            )
            entry["release_enabled"] = entry["test_pass"]
            if not entry["test_pass"]:
                entry["why_disabled"] = (
                    f"{doc_type} threshold {t:.2f} failed on test"
                    if above
                    else f"no {doc_type} test records score above {t:.2f}, so it is unconfirmed"
                )
        thresholds[doc_type] = entry

    return {
        "sha": sha,
        "metrics": {model: {split: _finish(m) for split, m in by.items()} for model, by in metrics.items()},
        "voters": "+".join(voters),
        "voter_sets": rv.compare_voter_sets(vote_records),
        "draft_accuracy_by_type": {
            split: {t: {"matches": v[0], "total": v[1], "accuracy": round(v[0] / v[1], 3) if v[1] else None} for t, v in d.items()}
            for split, d in per_type.items()
        },
        "discrepancy_resolution": resolution,
        "thresholds": thresholds,
        "threshold_rows": threshold_rows,
        "suggestions": ep.suggest_fixes(gold_rows),
        "gold_missing_draft": missing,
    }


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--run", required=True, help="data/eval/run-YYYY-MM-DD directory")
    args = parser.parse_args()
    rd = Path(args.run)
    items = {i["record_id"]: i for i in json.loads((rd / "items.json").read_text())}
    result = score_gold(
        items,
        ep.latest_by_record(ep.read_jsonl(rd / "staging.jsonl")),
        ep.latest_by_record(ep.read_jsonl(rd / "score-qwen.jsonl")),
        ep.latest_by_record(ep.read_jsonl(rd / "score-gemma.jsonl")),
        perq=ep.latest_by_record(ep.read_jsonl(rd / "perq.jsonl")),
    )
    print(json.dumps(result, indent=2, default=str))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
