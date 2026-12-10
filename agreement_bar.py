"""How often answers every version agreed on are right: progress toward UIC's 95% bar (2026-12-09).

Answers all three versions (draft, per-question pass, Gemma 4) agree on can publish without a
person once they're proven at least 95% right. The proof comes from full reviews: documents the
nightly job puts in the portal with all six answers to check. The portal hides the proposed
answer until the reviewer records theirs, so a reviewer's first answer is blind. For every
agreed answer a reviewer saw in a full review, compare that first answer with the agreed one.

"Proven" means the lower end of the 95% interval (Wilson) is at or above the bar, so a run of
lucky answers on a small sample doesn't count. Reported overall and per document type.

Inputs: the nightly job's answer log (``nightly_state.items_log_path()``) and the portal's
database (read-only). ``python agreement_bar.py`` prints the table; the portal can call
``progress()`` and show the same numbers.
"""

from __future__ import annotations

import json
import math
import os
import sqlite3
from pathlib import Path
from typing import Any

BAR = 0.95
Z = 1.96  # 95% interval


def wilson(correct: int, n: int, z: float = Z) -> tuple[float, float]:
    if n == 0:
        return 0.0, 1.0
    p = correct / n
    denom = 1 + z * z / n
    centre = (p + z * z / (2 * n)) / denom
    half = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / denom
    return max(0.0, centre - half), min(1.0, centre + half)


def _norm(a: Any) -> str:
    return str(a or "").strip().lower()


def load_items_log(path: Path) -> list[dict[str, Any]]:
    if not path.exists():
        return []
    out = []
    for line in path.read_text(encoding="utf-8").splitlines():
        try:
            out.append(json.loads(line))
        except json.JSONDecodeError:
            continue
    return out


def first_answers(db_path: str | Path) -> dict[str, str]:
    """item id -> the reviewer's blind answer: ``first_answer`` on the item's earliest row,
    whatever its status. The portal shows the proposed answer only after that first answer is
    recorded, and re-answering (undo, going over a wave again, a rule change reopening it)
    adds a new row from someone who has seen it. Dropping or replacing undone rows would
    leave out exactly the answers a reviewer changed after seeing the proposal, pushing
    accuracy up."""
    if not db_path or not Path(db_path).exists():
        return {}
    import nightly_state

    conn = nightly_state.review_db_connect(db_path)
    try:
        rows = conn.execute("SELECT item_id, first_answer FROM answers ORDER BY id").fetchall()
    finally:
        conn.close()
    out: dict[str, str] = {}
    for item_id, first in rows:
        out.setdefault(item_id, first or "")
    return out


def progress(items_log: list[dict[str, Any]], answers: dict[str, str], bar: float = BAR) -> dict[str, Any]:
    """Accuracy of agreed answers against blind first answers, overall and per document type."""
    seen: dict[str, dict[str, Any]] = {}
    for it in items_log:
        if it.get("unanimous") and it.get("item_id") in answers:
            seen[it["item_id"]] = it  # latest log line per item wins

    def summary(rows: list[dict[str, Any]]) -> dict[str, Any]:
        n = len(rows)
        correct = sum(1 for r in rows if _norm(answers[r["item_id"]]) == _norm(r.get("proposed")))
        low, high = wilson(correct, n)
        return {
            "answers": n, "correct": correct, "accuracy": round(correct / n, 4) if n else None,
            "low": round(low, 4), "high": round(high, 4), "proven": n > 0 and low >= bar,
        }

    rows = list(seen.values())
    by_type: dict[str, list[dict[str, Any]]] = {}
    for r in rows:
        by_type.setdefault(r.get("doc_type") or "other", []).append(r)
    misses = [
        {"item_id": r["item_id"], "doc_type": r.get("doc_type"), "agreed": r.get("proposed"), "reviewer": answers[r["item_id"]]}
        for r in rows if _norm(answers[r["item_id"]]) != _norm(r.get("proposed"))
    ]
    return {"bar": bar, "overall": summary(rows), "by_type": {t: summary(v) for t, v in sorted(by_type.items())}, "misses": misses}


def main() -> int:
    import nightly_state as ns

    db = os.getenv("REVIEW_DB_PATH", "data/review.db")
    result = progress(load_items_log(ns.items_log_path()), first_answers(db))
    print(f"Agreed answers vs blind reviewer answers (bar {result['bar']:.0%}, proven = interval low end >= bar)")
    for name, s in [("overall", result["overall"]), *result["by_type"].items()]:
        acc = f"{s['accuracy']:.1%}" if s["accuracy"] is not None else "n/a"
        print(f"  {name:14s} {s['correct']}/{s['answers']} = {acc}  (95% interval {s['low']:.1%}–{s['high']:.1%})  {'PROVEN' if s['proven'] else 'not yet'}")
    for m in result["misses"][:20]:
        print(f"  miss: {m['item_id']} ({m['doc_type']}) agreed {m['agreed']}, reviewer {m['reviewer']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
