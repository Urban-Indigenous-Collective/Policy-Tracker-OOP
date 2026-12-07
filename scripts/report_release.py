"""Write data/eval/<run>/release-<date>.md, .csv and .json (the morning go/no-go)."""

from __future__ import annotations

import csv
import json
from collections import Counter
from pathlib import Path
from typing import Any

CSV_COLUMNS = (
    "decision", "record_id", "state", "doc_type", "title", "score", "agreement",
    "claim_precision", "flags_open", "needs_check", "dropped_bullets", "hold_reasons", "url", "summary",
)
_ORDER = {"release": 0, "needs check": 1, "hold": 2}


def _pct(value) -> str:
    return "n/a" if value is None else f"{value * 100:.0f}%"


def write_release_report(
    rd: Path, run_date: str, rows: list[dict[str, Any]], gold: dict[str, Any], n_disc: int,
    *, sha: str, timing: dict[str, Any],
) -> dict[str, Any]:
    release = [r for r in rows if r["decision"] == "release"]
    check = [r for r in rows if r["decision"] == "needs check"]
    held = [r for r in rows if r["decision"] == "hold"]
    reasons = Counter()
    for r in held:
        for reason in r["hold_reasons"].split("; "):
            reasons[reason.split(":")[0]] += 1

    md_path = rd / f"release-{run_date}.md"
    csv_path = rd / f"release-{run_date}.csv"
    json_path = rd / f"release-{run_date}.json"

    with open(csv_path, "w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=CSV_COLUMNS, extrasaction="ignore")
        writer.writeheader()
        for r in sorted(rows, key=lambda r: (_ORDER.get(r["decision"], 3), r.get("flags_open") or 0, -(r["score"] or 0))):
            writer.writerow(r)
    # The JSON keeps the staged Airtable-ready fields: releasing a record must publish the
    # analysis that was scored here, not the older text still sitting in Pending.
    json_path.write_text(json.dumps({"sha": sha, "run_date": run_date, "records": rows}, indent=1, default=str))

    th = gold["thresholds"]
    m = gold["metrics"]
    lines = [
        f"# Release report — {run_date}",
        "",
        f"Code: `{sha[:12]}`. Nothing has been written to Airtable. Approve or reject this batch as a whole.",
        "",
        f"**{len(release)} release candidates, {len(check)} need a check, {len(held)} held** (of {len(rows)} Pending Review bills/resolutions).",
        "",
        "A row that needs a check releases once a person confirms or corrects only its flagged items: "
        "answers the versions disagreed on and summary sentences no source supported. Pro and con "
        "bullets no source supported were removed and are listed for information.",
        "",
        "## Gold test-split accuracy (Qwen draft vs reviewers, 5 Yes/No answers)",
        "",
        "| Document type | Matches | Accuracy |",
        "|---|---|---|",
    ]
    for doc_type, v in sorted(gold["draft_accuracy_by_type"].get("test", {}).items()):
        lines.append(f"| {doc_type} | {v['matches']}/{v['total']} | {_pct(v['accuracy'])} |")
    lines += [
        "",
        "## Thresholds",
        "",
        "Chosen on the dev split as the lowest confidence score where every dev record above it "
        "matches the reviewers' Yes/No answers ≥95% with zero unsupported claims, then checked once "
        "on the test split. A type releases only if the test check passes.",
        "",
        "| Type | Threshold | Dev records | Test records above | Test accuracy above | Releases? |",
        "|---|---|---|---|---|---|",
    ]
    for doc_type, t in th.items():
        thr = "none" if t["threshold"] is None else f"{t['threshold']:.2f}"
        lines.append(
            f"| {doc_type} | {thr} | {t['dev_records']} | {t.get('test_above', '-')} | "
            f"{_pct(t.get('test_accuracy_above'))} | {'yes' if t['release_enabled'] else 'no — ' + t.get('why_disabled', '')} |"
        )
    lines += ["", "## Model scores on gold (dev / test)", "", "| Model | Evals dev | Evals test | Law/EO exact test | Other lineage recall test |", "|---|---|---|---|---|"]
    for model, label in (("draft", "Qwen draft"), ("perq", "Qwen per-question"), ("qwen", "Qwen re-check"), ("gemma", "Gemma"), ("vote", f"Vote ({gold.get('voters', '')})")):
        if model not in m:
            continue
        d, t = m[model]["dev"], m[model]["test"]
        lines.append(
            f"| {label} | {_pct(d['evals_overall_accuracy'])} | {_pct(t['evals_overall_accuracy'])} | "
            f"{_pct(t['law_or_eo_exact']['accuracy']) if model in ('draft', 'qwen', 'gemma') else '-'} | "
            f"{_pct(t['other_lineage_recall']) if model in ('draft', 'qwen', 'gemma') else '-'} |"
        )
    if gold.get("voter_sets"):
        lines += [
            "", "## Which versions should vote (all gold)", "",
            "| Voters | Docs | Accuracy | When all agree | Answers to check | Docs with nothing to check | After checking |",
            "|---|---|---|---|---|---|---|",
        ]
        for v in gold["voter_sets"]:
            lines.append(
                f"| {v['voters']} | {v['documents']} | {_pct(v['accuracy'])} | {_pct(v['all_agree_accuracy'])} "
                f"({v['all_agree_answers']}) | {v['shaky_answers']} | {v['documents_without_flags']} | {_pct(v['accuracy_after_check'])} |"
            )
    lines += ["", "## Release candidates", "", "| Score | State | Title | Record |", "|---|---|---|---|"]
    for r in sorted(release, key=lambda r: -r["score"]):
        lines.append(f"| {r['score']:.2f} | {r['state']} | {r['title'][:90]} | {r['record_id']} |")
    lines += ["", "## Need a check", "", "| Flags | State | Title | Record |", "|---|---|---|---|"]
    for r in sorted(check, key=lambda r: r.get("flags_open") or 0):
        lines.append(f"| {r.get('flags_open')} | {r['state']} | {r['title'][:90]} | {r['record_id']} |")
    lines += ["", "## Held records", "", "| Reason | Count |", "|---|---|"]
    for reason, n in reasons.most_common():
        lines.append(f"| {reason} | {n} |")
    lines += ["", "Every held record and its reasons are in the CSV.", "", "## Model disagreements", ""]
    lines.append(f"{n_disc} Qwen/Gemma field disagreements logged in `discrepancies.jsonl` (both answers and the source text each used).")
    lines += ["", "On gold, who was right when they disagreed:", "", "| Field | Qwen right | Gemma right | Both wrong |", "|---|---|---|---|"]
    for f, v in gold["discrepancy_resolution"].items():
        if any(v.values()):
            lines.append(f"| {f} | {v['qwen_right']} | {v['gemma_right']} | {v['both_wrong']} |")
    lines += ["", "### Suggested prompt or rule fixes", ""]
    lines += [f"- {s}" for s in gold["suggestions"]] or ["- No recurring gold misses (2+ records) found."]
    if timing:
        lines += ["", f"_Draft pass: {timing.get('seconds_per_record_draft')} s/record over {timing.get('measured_records')} records._"]
    md_path.write_text("\n".join(lines) + "\n", encoding="utf-8")

    import os

    host_prefix = os.getenv("EVAL_HOST_OUT", "")

    def _host(path: Path) -> str:
        text = str(path)
        container_prefix = os.getenv("EVAL_CONTAINER_OUT", "/app/data/eval")
        return text.replace(container_prefix, host_prefix, 1) if host_prefix else text

    summary = {
        "candidates": [
            {"score": r["score"], "state": r["state"], "title": r["title"]}
            for r in sorted(release, key=lambda r: -r["score"])
        ],
        "run_date": run_date,
        "sha": sha[:12],
        "release": len(release),
        "needs_check": len(check),
        "flags_open": sum(r.get("flags_open") or 0 for r in check),
        "held": len(held),
        "top_hold_reasons": reasons.most_common(5),
        "thresholds": {k: {"threshold": v["threshold"], "release_enabled": v["release_enabled"], "why": v.get("why_disabled", "")} for k, v in th.items()},
        "test_accuracy": {k: v["accuracy"] for k, v in gold["draft_accuracy_by_type"].get("test", {}).items()},
        "disagreements": n_disc,
        "report_md": _host(md_path),
        "report_csv": _host(csv_path),
    }
    return {"md": md_path, "csv": csv_path, "json": json_path, "summary": summary}
