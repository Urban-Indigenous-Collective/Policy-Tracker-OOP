"""The nightly job's shared files for the review portal: state, requests, results, the 95% bar."""

import json
import sqlite3
import sys
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import agreement_bar  # noqa: E402
import nightly_state as ns  # noqa: E402
import overnight_eval  # noqa: E402

LINE_AGREE = "• Prevention Efforts? proposed Yes (draft Yes; per-question pass Yes; Gemma re-check Yes)"
LINE_SPLIT = "• Mechanisms for Evaluation? proposed No (draft No; per-question pass Yes; Gemma re-check no answer)"


def test_files_live_next_to_the_deferred_report(monkeypatch, tmp_path):
    monkeypatch.delenv("NIGHTLY_VOTE_DIR", raising=False)
    monkeypatch.setenv("DISCOVERY_DB_PATH", str(tmp_path / "discovery.db"))
    assert ns.state_path() == tmp_path / "nightly_vote_state.json"
    assert ns.requests_path().parent == ns.results_path().parent == ns.items_log_path().parent == tmp_path


def test_state_round_trips_with_defaults(tmp_path):
    p = tmp_path / "s.json"
    assert ns.load_state(p)["agreed"] == [] and ns.load_state(p)["review_now"] == []
    ns.save_state({"agreed": ["recA"], "failures": {"recB": 2}}, p)
    s = ns.load_state(p)
    assert s["agreed"] == ["recA"] and s["failures"] == {"recB": 2} and s["updated_at"]


def test_requests_are_validated_appended_and_applied_once(tmp_path):
    p = tmp_path / "r.jsonl"
    try:
        ns.append_request("delete", "recA", by="a@x", path=p)
        raise AssertionError("unknown action accepted")
    except ValueError:
        pass
    try:
        ns.append_request("try_again", "../etc", by="a@x", path=p)
        raise AssertionError("bad record id accepted")
    except ValueError:
        pass
    ns.append_request("review_now", "recAgreed", by="a@x", path=p)
    ns.append_request("try_again", "recParked", by="a@x", path=p)
    reqs = ns.read_requests(p)
    state = {"agreed": ["recAgreed", "recOther"], "failures": {"recParked": 3}, "reuse_skipped": [], "review_now": [], "requests_done": {}}
    s1, applied = ns.apply_requests(state, reqs, today=date(2026, 12, 11))
    assert len(applied) == 2
    assert s1["agreed"] == ["recOther"] and s1["review_now"] == ["recAgreed"]
    assert "recParked" not in s1["failures"] and "recParked" in s1["reuse_skipped"]
    s2, again = ns.apply_requests(s1, reqs, today=date(2026, 12, 12))
    assert again == [] and s2["review_now"] == ["recAgreed"]
    s3, _ = ns.apply_requests(s2, [], today=date(2027, 3, 1))
    assert s3["requests_done"] == {}  # pruned after 60 days


def _row(rid, found="2026-08-01"):
    return {"id": rid, "fields": {"Review Status": "Pending Review", "Discovered On": found, "Bill Overview (Link)": "https://x.gov/a", "Name": rid}}


def test_review_now_goes_first_and_is_marked_for_a_full_review():
    from datetime import datetime, timezone

    rows = [_row("recOld1", "2026-08-01"), _row("recOld2", "2026-08-02"), _row("recAsked", "2026-08-30")]
    plan = overnight_eval.plan_wave(rows, settled_items=set(), reusable={}, state={"review_now": ["recAsked"]},
                                    now=datetime(2026, 12, 11, tzinfo=timezone.utc), size=2)
    assert plan["fresh"] == ["recAsked", "recOld1"] and plan["full_review_ids"] == ["recAsked"]


def test_item_log_records_each_answer_and_whether_versions_agreed():
    lines = ns.item_log_lines({"record_id": "recA", "doc_type": "bill", "full_review": True,
                               "needs_check_text": LINE_AGREE + '\n    draft: "a quote"\n' + LINE_SPLIT}, night="2026-12-11")
    by = {l["field"]: l for l in lines}
    assert by["prevention_efforts"]["unanimous"] and by["prevention_efforts"]["proposed"] == "Yes"
    assert not by["mechanisms"]["unanimous"] and by["mechanisms"]["versions"]["Gemma re-check"] is None
    assert by["mechanisms"]["item_id"] == "recA:mechanisms" and by["mechanisms"]["full_review"]


def test_finish_night_updates_state_and_results():
    plan = {"open_before": 4, "waiting": 30, "new": ["recN"], "fresh": ["recF"], "parked": ["recP"],
            "requests_applied": [{"id": "1", "action": "review_now", "record_id": "recR"}]}
    applied = [
        {"record_id": "recN", "written": True, "full_review": False, "flags_open": 1, "needs_check_text": LINE_SPLIT, "doc_type": "bill", "_file": "applied-fresh.json"},
        {"record_id": "recR", "written": True, "full_review": True, "flags_open": 6, "needs_check_text": LINE_AGREE, "doc_type": "press_release", "_file": "applied-reuse-0.json"},
        {"record_id": "recU", "written": False, "skipped": "nothing flagged", "_file": "applied-reuse-0.json"},
        {"record_id": "recE", "written": False, "skipped": "changed since the snapshot", "_file": "applied-reuse-0.json"},
    ]
    state = {"agreed": [], "failures": {"recN": 1}, "reuse_skipped": [], "review_now": ["recR"], "requests_done": {}}
    closed = {"held": [{"record_id": "recH", "why": "explanations for mechanisms need a look", "kind": "explanation"}],
              "approved": [{"record_id": "recA", "state": "MT", "title": "T", "url": "https://x.gov/a", "bill": "HB 1", "changed_answers": {}, "removed_sentences": []}]}
    new, results, log = ns.finish_night(plan=plan, applied=applied, reused_files={"applied-reuse-0.json"}, closed=closed,
                                        snapshot_pending=[{"id": "recP", "fields": {"Name": "Parked", "State": "WI"}}], state=state, night="x")
    assert new["failures"] == {"recF": 1}  # recN written; recF never reached the report
    assert new["agreed"] == ["recU"] and new["reuse_skipped"] == ["recE"] and new["review_now"] == []
    w = results["wave"]
    assert w["added"] == 2 and w["full_review"] == 1 and w["held"][0]["kind"] == "explanation"
    assert w["parked"][0]["title"] == "Parked" and w["requests_applied"][0]["record_id"] == "recR"
    assert all("needs_check_text" not in r for r in results["records"])
    assert w["approved"][0]["url"] == "https://x.gov/a" and w["approved"][0]["bill"] == "HB 1"
    assert {l["item_id"] for l in log} == {"recN:mechanisms", "recR:prevention_efforts"}


def _db(tmp_path, rows):
    db = tmp_path / "review.db"
    c = sqlite3.connect(db)
    c.execute("CREATE TABLE answers (id INTEGER, item_id TEXT, first_answer TEXT, status TEXT)")
    c.executemany("INSERT INTO answers VALUES (?,?,?,?)", rows)
    c.commit()
    c.close()
    return db


def test_first_answers_are_the_blind_ones(tmp_path):
    db = _db(tmp_path, [(1, "recA:m", "Yes", "recorded"), (2, "recA:m", "No", "recorded"), (3, "recB:m", "Yes", "undone"), (4, "recB:m", "No", "recorded"), (5, "recC:m", "Somewhat", "open")])
    # the earliest row per item, whatever its status: an undone first answer was still blind
    assert agreement_bar.first_answers(db) == {"recA:m": "Yes", "recB:m": "Yes", "recC:m": "Somewhat"}


def test_progress_counts_only_agreed_answers_and_needs_the_interval_above_the_bar():
    log = [{"item_id": f"rec{i}:m", "doc_type": "bill", "unanimous": True, "proposed": "Yes"} for i in range(100)]
    log += [{"item_id": "recS:m", "doc_type": "bill", "unanimous": False, "proposed": "No"}]
    answers = {f"rec{i}:m": ("Yes" if i < 98 else "No") for i in range(100)} | {"recS:m": "Yes"}
    r = agreement_bar.progress(log, answers)
    o = r["overall"]
    assert o["answers"] == 100 and o["correct"] == 98 and o["accuracy"] == 0.98
    assert not o["proven"]  # 98/100: the interval still reaches below 95%
    big = agreement_bar.progress(
        [{"item_id": f"r{i}", "doc_type": "bill", "unanimous": True, "proposed": "Yes"} for i in range(600)],
        {f"r{i}": ("Yes" if i < 594 else "No") for i in range(600)},
    )
    assert big["by_type"]["bill"]["proven"] and len(big["misses"]) == 6


def test_held_explanations_carry_what_the_checks_found():
    import close_review_loop

    item = {"final": {q: "Yes" for q in overnight_eval.ep.EVAL_FIELDS}}
    row = {"status": "needs_review", "flagged": ["mechanisms"],
           "explanations": {"mechanisms": {"explanation": "Yes. ...", "supported": False, "problems": ["quote not found in the text: 'x'"]}}}
    d = close_review_loop.explanation_details(item, row)
    assert d["mechanisms"]["flagged"] and d["mechanisms"]["problems"] == ["quote not found in the text: 'x'"]
    assert d["gender_inclusive"]["problems"] == [] and not d["gender_inclusive"]["flagged"]


def _req(rid, action, rec="recA", **kw):
    return {"id": rid, "at": "2026-12-10T01:00:00+00:00", "by": "a@x", "action": action, "record_id": rec, "note": "", **kw}


def test_a_cancel_takes_back_a_request_before_the_night_applies_it():
    state = ns.load_state(Path("/nonexistent"))
    reqs = [_req("r1", "review_now"), _req("c1", "cancel", cancels="r1"), _req("r2", "try_again", rec="recB")]
    tonight, applied = ns.apply_requests(state, reqs, today=date(2026, 12, 10))
    assert tonight["review_now"] == [] and {"r1", "c1", "r2"} <= set(tonight["requests_done"])
    assert [r["id"] for r in applied] == ["c1", "r2"] and applied[0]["took_back"]
    # the job's final step re-applies only the applied list to the saved state
    saved, _ = ns.apply_requests(state, applied, today=date(2026, 12, 10))
    assert "r1" in saved["requests_done"]
    again, applied2 = ns.apply_requests(saved, reqs, today=date(2026, 12, 11))
    assert again["review_now"] == [] and applied2 == []


def test_a_cancel_after_the_night_took_its_target_does_nothing():
    state, _ = ns.apply_requests(ns.load_state(Path("/nonexistent")), [_req("r1", "review_now")], today=date(2026, 12, 10))
    later, applied = ns.apply_requests(state, [_req("r1", "review_now"), _req("c1", "cancel", cancels="r1")], today=date(2026, 12, 11))
    assert later["review_now"] == ["recA"] and applied[0]["took_back"] is False and "c1" in later["requests_done"]


def test_a_cancel_must_name_the_same_record():
    reqs = [_req("r1", "review_now"), _req("c1", "cancel", rec="recB", cancels="r1")]
    state, applied = ns.apply_requests(ns.load_state(Path("/nonexistent")), reqs, today=date(2026, 12, 10))
    assert state["review_now"] == ["recA"] and applied[1]["took_back"] is False


def test_append_request_writes_cancels_and_read_keeps_them(tmp_path):
    p = tmp_path / "r.jsonl"
    first = ns.append_request("try_again", "recA", by="a@x", path=p)
    undo = ns.append_request("cancel", "recA", by="a@x", cancels=first["id"], path=p)
    assert [r["id"] for r in ns.read_requests(p)] == [first["id"], undo["id"]] and undo["cancels"] == first["id"]
    for bad in (dict(action="cancel"), dict(action="review_now", cancels=first["id"])):
        try:
            ns.append_request(bad.pop("action"), "recA", by="a@x", path=p, **bad)
            raise AssertionError("accepted")
        except ValueError:
            pass


def test_a_request_read_by_a_running_night_cant_be_taken_back(tmp_path, monkeypatch):
    monkeypatch.setenv("NIGHTLY_VOTE_DIR", str(tmp_path))
    assert not ns.request_taken("r1")
    ns.mark_started("2026-12-10", ["r1"])
    assert ns.request_taken("r1") and not ns.request_taken("r2")
    ns.save_state({"requests_done": {"r2": "2026-12-10"}})
    assert ns.request_taken("r2")


def test_held_rows_keep_the_text_their_explanations_were_checked_against(tmp_path, monkeypatch):
    monkeypatch.setenv("NIGHTLY_VOTE_DIR", str(tmp_path / "vol"))
    close = tmp_path / "close"
    (close / "texts").mkdir(parents=True)
    (close / "texts" / "recA.json").write_text(json.dumps({"primary": "The bill text.", "related": "The program page."}))
    (close / "texts" / "recB.json").write_text(json.dumps({"primary": "Other."}))
    ns.save_held_texts(close, ["recA"])
    assert ns.held_source_text("recA") == "The bill text.\nThe program page."
    assert ns.held_source_text("recB") is None and ns.held_source_text("../etc") is None
    ns.save_held_texts(close, ["recB"])  # next night: recA isn't held any more
    assert ns.held_source_text("recA") is None and ns.held_source_text("recB") == "Other.\n"


def test_review_now_goes_in_even_when_the_wave_is_full():
    full = [{"id": f"recOpen{i}", "fields": {"Review Status": "Pending Review", "Flags open": 1, "Needs check": LINE_SPLIT,
                                              "Bill Overview (Link)": "https://x.gov/a", "Discovered On": "2026-08-01"}} for i in range(20)]
    asked = {"id": "recAsked", "fields": {"Review Status": "Pending Review", "Bill Overview (Link)": "https://x.gov/b", "Discovered On": "2026-08-02"}}
    other = {"id": "recOther", "fields": {"Review Status": "Pending Review", "Bill Overview (Link)": "https://x.gov/c", "Discovered On": "2026-08-01"}}
    from datetime import datetime, timezone

    plan = overnight_eval.plan_wave(full + [asked, other], settled_items=set(), reusable={}, state={"review_now": ["recAsked"]},
                                    now=datetime(2026, 12, 10, tzinfo=timezone.utc))
    assert plan["fresh"] == ["recAsked"] and plan["full_review_ids"] == ["recAsked"]


def test_review_db_falls_back_to_a_copy_when_it_cant_be_opened_in_place(tmp_path, monkeypatch):
    db = tmp_path / "review.db"
    writer = sqlite3.connect(db)
    writer.execute("PRAGMA journal_mode=WAL")
    writer.execute("CREATE TABLE flags (record_id TEXT, status TEXT)")
    writer.execute("INSERT INTO flags VALUES ('recA', 'waiting')")
    writer.commit()  # still in the -wal file while the writer is open
    real = sqlite3.connect

    def refuse_in_place(target, *a, **k):
        if str(target).startswith("file:") and "mode=ro" in str(target):
            raise sqlite3.OperationalError("unable to open database file")
        return real(target, *a, **k)

    monkeypatch.setattr(sqlite3, "connect", refuse_in_place)
    assert ns.set_aside_records(str(db)) == {"recA"}
    writer.close()
