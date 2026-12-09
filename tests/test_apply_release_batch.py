"""Morning release step: writes the scored analysis + Approved, skips edited or moved rows."""

import json
import sys
from pathlib import Path
from unittest.mock import MagicMock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import apply_release_batch  # noqa: E402


def _setup(tmp_path, current_fields):
    snap_fields = {"Review Status": "Pending Review", "Summary": "old text"}
    (tmp_path / "snapshot.json").write_text(json.dumps({"pending": [{"id": "recA", "fields": snap_fields}]}))
    report = tmp_path / "release-2026-12-01.json"
    report.write_text(json.dumps({"sha": "abc", "records": [
        {"record_id": "recA", "decision": "release", "state": "NM", "title": "A bill",
         "bill_data": {"Summary": "new scored text", "Gender Inclusive Language?": "No"}},
        {"record_id": "recB", "decision": "hold", "state": "NM", "title": "B", "bill_data": {}},
    ]}))
    client = MagicMock()
    client.pending_table_name = "Pending"
    client.get_base_schema.return_value = {"tables": [{"name": "Pending", "fields": [{"name": "Summary"}]}]}
    client.pending_table.get.return_value = {"fields": current_fields}
    return report, client


def _run(monkeypatch, report, client, *flags):
    monkeypatch.setattr("airtable_client.AirtableClient", lambda: client)
    monkeypatch.setattr(sys, "argv", ["x", "--report", str(report), *flags])
    return apply_release_batch.main()


def test_dry_run_writes_nothing(tmp_path, monkeypatch):
    report, client = _setup(tmp_path, {"Review Status": "Pending Review", "Summary": "old text"})
    _run(monkeypatch, report, client)
    client.pending_table.update.assert_not_called()


def test_apply_writes_scored_fields_and_approved(tmp_path, monkeypatch):
    report, client = _setup(tmp_path, {"Review Status": "Pending Review", "Summary": "old text"})
    _run(monkeypatch, report, client, "--apply")
    rid, fields = client.pending_table.update.call_args.args
    assert rid == "recA"
    assert fields["Summary"] == "new scored text"
    assert fields["Review Status"] == "Approved"
    assert "Analysis Provenance" not in fields  # column doesn't exist yet
    assert (tmp_path / "auto_released.jsonl").read_text().count("recA") == 1


def test_apply_skips_row_edited_since_snapshot(tmp_path, monkeypatch):
    report, client = _setup(tmp_path, {"Review Status": "Pending Review", "Summary": "a reviewer changed this"})
    _run(monkeypatch, report, client, "--apply")
    client.pending_table.update.assert_not_called()


# --- review-portal mode (--flags-only) ---------------------------------------------------

_NC = '• Prevention Efforts? proposed Yes (draft Yes; per-question pass No; Gemma re-check Yes)\n    draft: "to aid in the prevention"'
_FULL = (
    '• Centering of Indigenous Voices? proposed Yes (draft Yes; per-question pass Yes; Gemma re-check Yes)\n'
    '• Prevention Efforts? proposed Yes (draft Yes; per-question pass Yes; Gemma re-check Yes)'
)


def _portal_setup(tmp_path, records, current=None):
    snap = {"Review Status": "Pending Review", "Summary": "old"}
    (tmp_path / "snapshot.json").write_text(json.dumps({"pending": [{"id": r["record_id"], "fields": snap} for r in records]}))
    report = tmp_path / "release-2026-12-10.json"
    report.write_text(json.dumps({"sha": "abc", "run_date": "2026-12-10", "records": records}))
    client = MagicMock()
    client.pending_table_name = "Pending"
    client.get_base_schema.return_value = {"tables": [{"name": "Pending", "fields": [{"name": "Needs check"}, {"name": "Flags open"}]}]}
    client.pending_table.get.return_value = {"fields": current or snap}
    return report, client


def _rec(rid, decision, *, nc="", flags=0, full=_FULL, reasons=""):
    return {"record_id": rid, "decision": decision, "state": "MS", "title": rid, "hold_reasons": reasons,
            "needs_check": nc, "flags_open": flags, "full_review": full, "full_review_flags": 2,
            "bill_data": {"Summary": "voted text", "Prevention Efforts?": "Yes"}}


def _written(client):
    return {c.args[0]: c.args[1] for c in client.pending_table.update.call_args_list}


def test_flags_only_never_approves_and_flags_holds_the_vote_scored(tmp_path, monkeypatch):
    recs = [_rec("recR", "release", nc=_NC, flags=1), _rec("recH", "hold", nc=_NC, flags=1, reasons="document type not bill/resolution")]
    report, client = _portal_setup(tmp_path, recs)
    _run(monkeypatch, report, client, "--apply", "--flags-only")
    w = _written(client)
    assert set(w) == {"recR", "recH"}
    assert all("Review Status" not in f for f in w.values())
    assert w["recH"]["Needs check"] == _NC and w["recH"]["Flags open"] == 1


def test_flags_only_skips_failed_and_human_edited_rows(tmp_path, monkeypatch):
    recs = [_rec("recF", "hold", reasons="reanalysis failed: error"), _rec("recE", "hold", nc=_NC, flags=1, reasons="human edit detected since automated draft")]
    report, client = _portal_setup(tmp_path, recs)
    _run(monkeypatch, report, client, "--apply", "--flags-only")
    client.pending_table.update.assert_not_called()


def test_unflagged_record_gets_a_full_review_only_when_asked(tmp_path, monkeypatch):
    report, client = _portal_setup(tmp_path, [_rec("recU", "release")])
    _run(monkeypatch, report, client, "--apply", "--flags-only")
    client.pending_table.update.assert_not_called()
    _run(monkeypatch, report, client, "--apply", "--flags-only", "--full-review-unflagged", "--results", str(tmp_path / "r.json"))
    f = _written(client)["recU"]
    assert f["Needs check"] == _FULL and f["Flags open"] == 2
    out = json.loads((tmp_path / "r.json").read_text())["records"][0]
    assert out["full_review"] and out["waves"] == ["centering_indigenous_voices", "prevention_efforts"]


def test_random_full_review_sample_is_repeatable_and_limited_to_k(tmp_path, monkeypatch):
    recs = [_rec(f"rec{i}", "needs check", nc=_NC, flags=1) for i in range(20)]
    report, client = _portal_setup(tmp_path, recs)
    picks = []
    for _ in range(2):
        client.pending_table.update.reset_mock()
        _run(monkeypatch, report, client, "--apply", "--flags-only", "--sample-full-review", "4", "--seed", "batch-1")
        picks.append({rid for rid, f in _written(client).items() if f["Needs check"] == _FULL})
    assert len(picks[0]) == 4 and picks[0] == picks[1]


def test_ids_and_limit_pick_the_batch(tmp_path, monkeypatch):
    recs = [_rec(f"rec{i}", "needs check", nc=_NC, flags=1) for i in range(5)]
    report, client = _portal_setup(tmp_path, recs)
    (tmp_path / "ids.txt").write_text("rec1\nrec3\n")
    _run(monkeypatch, report, client, "--apply", "--flags-only", "--ids", str(tmp_path / "ids.txt"))
    assert set(_written(client)) == {"rec1", "rec3"}
    client.pending_table.update.reset_mock()
    _run(monkeypatch, report, client, "--apply", "--flags-only", "--limit", "2")
    assert set(_written(client)) == {"rec0", "rec1"}


def test_full_review_text_lists_every_answer_in_the_portal_format():
    import release_vote as rv
    from review.waves import parse_needs_check

    votes = {f: {"answer": "Yes", "shaky": f == "mechanisms", "versions": {"draft": "Yes", "perq": "Yes", "gemma": "Yes" if f != "mechanisms" else "No"}}
             for f in rv.ep.EVAL_FIELDS}
    evidence = {f: {"draft": "a quote long enough to keep"} for f in rv.ep.EVAL_FIELDS}
    full = rv.needs_check_text(votes, evidence, [], [], "", all_answers=True)
    shaky = rv.needs_check_text(votes, evidence, [], [], "")
    assert set(parse_needs_check(full)) == set(rv.ep.EVAL_FIELDS)
    assert set(parse_needs_check(shaky)) == {"mechanisms"}
