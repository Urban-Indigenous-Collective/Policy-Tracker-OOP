"""UIC's blind-review documents as gold (2026-12-07): fixed split, merge, no lineage scoring."""

from __future__ import annotations

import sys
from pathlib import Path

import eval_pipeline as ep
from tests.test_eval_pipeline import _score, _staged

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

QS = list(ep.EVAL_FIELDS)


def _rows(rid, doc, answers):
    return [{"record_id": rid, "document": doc, "question": q, "answer": a} for q, a in answers.items()]


def _blind():
    rows = []
    for n in range(1, 7):
        rows += _rows(f"recB{n}", f"Bill {n}", {q: "No" for q in QS})
    for n in range(1, 5):
        rows += _rows(f"recR{n}", f"Res {n}", {q: "Yes" for q in QS})
    rows += _rows("recOut", "Sympathy", {"indigenous_representation": ep.NOT_IN_TRACKER})
    types = {f"recB{n}": "bill" for n in range(1, 7)} | {f"recR{n}": "resolution" for n in range(1, 5)}
    return rows, types


def test_split_is_balanced_by_type_and_puts_least_used_examples_in_test():
    rows, types = _blind()
    uses = {f"recB{n}": 1 for n in range(1, 7)} | {"recB6": 0, "recB5": 0, "recB4": 0, "recR1": 3}
    blind = ep.build_blind_gold(rows, types, uses)
    assert blind["excluded"] == ["recOut"]
    split = {e["record_id"]: e["split"] for e in blind["entries"]}
    assert sorted(r for r, s in split.items() if s == "test" and r.startswith("recB")) == ["recB4", "recB5", "recB6"]
    assert sum(1 for r, s in split.items() if s == "test" and r.startswith("recR")) == 2
    assert split["recR1"] == "dev"  # the most-used example document stays in dev
    assert blind == ep.build_blind_gold(rows, types, uses)  # deterministic


def test_merge_makes_backlog_gold_excludes_doesnt_belong_and_finds_live_records():
    rows, types = _blind()
    blind = ep.build_blind_gold(rows, types)
    items = [
        {"record_id": "recB1", "role": "backlog", "doc_type": "bill", "url": "u", "human": {}},
        {"record_id": "recOut", "role": "backlog", "doc_type": "bill", "url": "u", "human": {}},
        {"record_id": "recOther", "role": "backlog", "doc_type": "bill", "url": "u", "human": {}},
    ]
    snapshot = {"pending": [], "live": [{"id": "recR2", "fields": {"Name": "Res 2", "State": "NJ", "Bill Overview (Link)": "https://x"}}]}
    out = {i["record_id"]: i for i in ep.merge_blind_gold(items, blind, snapshot)}
    assert out["recB1"]["role"] == "gold" and out["recB1"]["lineage_labels"] is False
    assert out["recB1"]["human"]["mechanisms"] == "No"
    assert out["recOut"]["role"] == "excluded"
    assert out["recOther"]["role"] == "backlog"
    assert out["recR2"]["role"] == "gold" and out["recR2"]["table"] == "Live" and out["recR2"]["url"] == "https://x"
    assert items[0]["role"] == "backlog"  # input not changed in place


def test_blind_gold_counts_answers_but_not_categories_or_lineage():
    from score_gold import score_gold

    item = {
        "record_id": "recB1", "role": "gold", "gold_no": "B1", "split": "dev", "doc_type": "bill",
        "human": {q: "No" for q in QS}, "gold_law_or_eo": "", "gold_other_lineage": [], "lineage_labels": False,
    }
    staged = {"recB1": {**_staged(), "record_id": "recB1", "role": "gold"}}
    perq = {"recB1": {"status": "ok", "answers": {q: {"answer": "No"} for q in QS}}}
    result = score_gold({"recB1": item}, staged, {"recB1": _score(laws=["EO 14053"])}, {"recB1": _score()}, perq=perq, voters=("draft", "perq", "gemma"))
    dev = result["metrics"]["draft"]["dev"]
    assert dev["evals_overall_accuracy"] == 1.0 and sum(v["n"] for v in dev["evals"].values()) == len(QS)
    assert dev["categories_f1"] is None
    assert dev["law_or_eo_exact"]["n"] == 0 and dev["other_lineage_recall"] is None
    assert result["discrepancy_resolution"]["law_or_eo"] == {"qwen_right": 0, "gemma_right": 0, "both_wrong": 0}


def test_dev_only_examples_drop_test_documents():
    from build_blind_gold import dev_only_examples

    entries = [{"record_id": "recA", "split": "dev"}, {"record_id": "recB", "split": "test"}]
    ex = {"mechanisms": [{"rid": "recA"}, {"rid": "recB"}, {"rid": "recElsewhere"}]}
    assert dev_only_examples(ex, entries) == {"mechanisms": [{"rid": "recA"}, {"rid": "recElsewhere"}]}
