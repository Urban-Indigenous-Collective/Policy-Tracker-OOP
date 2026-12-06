"""Confirm-or-correct sheet for reviewers: the current drafts for the bills and resolutions
UIC has not reviewed yet, with the answer, the quote it rests on, and what changed from the
draft already in Airtable. Read-only: nothing here writes to Airtable."""

from __future__ import annotations

import csv
import io
from pathlib import Path
from typing import Any

import eval_pipeline as ep

QUESTION_LABELS = {
    "gender_inclusive": "Gender inclusive language",
    "mechanisms": "Mechanisms for evaluation",
    "prevention_efforts": "Prevention efforts",
    "centering_indigenous_voices": "Centering Indigenous voices",
    "survivor_relative_input": "Survivor / relative input",
    "indigenous_representation": "Indigenous representation required",
}
RELEASE_TYPES = ("bill", "resolution")

REVIEWER_COLUMNS = ["All answers OK? (Y/N)", "Corrections (question: right answer)", "Notes"]


def select_review_items(
    review_rows: list[dict[str, str]], source_items: list[dict[str, Any]], still_pending: set[str]
) -> list[dict[str, Any]]:
    """Review-list rows that are bills/resolutions still waiting in Pending Review."""
    by_id = {i["record_id"]: i for i in source_items if i.get("role") == "backlog"}
    out = []
    for row in review_rows:
        rid = (row.get("record_id") or "").strip()
        if row.get("document_type") not in RELEASE_TYPES or rid not in by_id or rid not in still_pending:
            continue
        item = dict(by_id[rid])
        item.update(
            review_priority=row.get("priority", ""),
            review_order=row.get("order", ""),
            family_similar=row.get("similar_records_in_family", ""),
        )
        out.append(item)
    return out


def _why(compiled: dict[str, Any], key: str) -> str:
    expl = compiled.get(f"{key}_expl")
    if isinstance(expl, list):
        return " | ".join(str(e).strip() for e in expl if str(e).strip())
    text = str(expl or "").strip()
    return "" if text in ("No", "Somewhat", "Yes") else text


def _second_look_cells(label: str, staged: dict[str, Any], row: dict[str, Any] | None) -> dict[str, str]:
    look = (row or {}).get("second_look") or {}
    quotes = " | ".join(look.get("quotes") or [])
    dropped = look.get("unverified_quotes") or 0
    if dropped:
        quotes = f"{quotes} ({dropped} quote(s) not found in the text, left out)".strip()
    return {
        f"{label}: second look": look.get("answer") or "",
        f"{label}: second look quotes": quotes,
        f"{label}: needs your decision": ep.second_look_hold_reason(staged, row),
    }


def build_review_rows(
    items: list[dict[str, Any]],
    staged: dict[str, dict[str, Any]],
    old_answers: dict[str, dict[str, Any]],
    airtable_links: dict[str, str],
    second_looks: dict[str, dict[str, Any]] | None = None,
) -> list[dict[str, str]]:
    rows = []
    for item in sorted(items, key=lambda i: (i.get("review_priority", ""), int(i.get("review_order") or 0))):
        rid = item["record_id"]
        s = staged.get(rid) or {}
        c = s.get("compiled") or {}
        row: dict[str, str] = {
            "Priority": item.get("review_priority", ""),
            "Type": item.get("doc_type", ""),
            "State": item.get("state", ""),
            "Bill": str((s.get("bill_data") or {}).get("Bill Number") or ""),
            "Title": item.get("title", ""),
            "Document link": item.get("url", ""),
            "Airtable link": airtable_links.get(rid, ""),
            "Similar records in family": str(item.get("family_similar", "")),
        }
        for col in REVIEWER_COLUMNS:
            row[col] = ""
        if s.get("status") != "ok":
            row["Notes"] = f"Draft failed ({s.get('status', 'missing')}): review from scratch."
            rows.append(row)
            continue
        changed = []
        for key, label in QUESTION_LABELS.items():
            answer = ep.normalize_answer(c.get(f"{key}_eval")) or str(c.get(f"{key}_eval") or "")
            row[f"{label}: proposed"] = answer
            row[f"{label}: why"] = _why(c, key)
            was = ep.normalize_answer((old_answers.get(rid) or {}).get(key))
            if was and was != answer:
                changed.append(f"{label} ({was} -> {answer})")
            if key == "indigenous_representation" and second_looks is not None:
                row.update(_second_look_cells(label, s, second_looks.get(rid)))
        row["Categories"] = str(c.get("categories_eval") or "")
        row["Parent law or order"] = "; ".join(
            f"{i.get('name', '')} {i.get('cite', '')}".strip()
            for i in c.get("authorizing_instruments") or []
            if i.get("kind") == "law_or_eo"
        )
        row["Summary"] = str(c.get("chat_summary") or "")
        row["UIC pros"] = str(c.get("uic_pros") or "")
        row["UIC cons"] = str(c.get("uic_cons") or "")
        row["Flags from the checks"] = str(c.get("validation_warnings") or "")
        row["Changed from the draft now in Airtable"] = "; ".join(changed)
        rows.append(row)
    return rows


def write_csv(rows: list[dict[str, str]], path: Path) -> None:
    columns: list[str] = []
    for row in rows:
        for col in row:
            if col not in columns:
                columns.append(col)
    # reviewer columns sit right after the title so they are not off-screen
    lead = ["Priority", "Type", "State", "Bill", "Title", "Document link", "Airtable link", *REVIEWER_COLUMNS]
    columns = lead + [c for c in columns if c not in lead]
    buf = io.StringIO()
    writer = csv.DictWriter(buf, fieldnames=columns, extrasaction="ignore")
    writer.writeheader()
    writer.writerows(rows)
    path.write_text(buf.getvalue(), encoding="utf-8-sig")
