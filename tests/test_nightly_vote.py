"""Nightly vote for new arrivals and the Slack links to their review waves (UIC, 2026-12-09)."""

import json
import sys
from types import SimpleNamespace
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import MagicMock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import overnight_eval  # noqa: E402
from discovery import vote_links  # noqa: E402
from slack_client import SlackNotifier  # noqa: E402


def _row(rid, *, found, status="Pending Review", flags=None, url="https://x.gov/a"):
    f = {"Review Status": status, "Discovered On": found, "Bill Overview (Link)": url, "Name": rid, "State": "MS"}
    if flags is not None:
        f["Flags open"] = flags
    return {"id": rid, "fields": f}


NOW = datetime(2026, 12, 11, 8, tzinfo=timezone.utc)
_NC = '• Mechanisms for Evaluation? proposed No (draft No; per-question pass Yes; Gemma re-check No)'


def _plan(rows, **kw):
    kw.setdefault("settled_items", set())
    kw.setdefault("reusable", {})
    kw.setdefault("state", {})
    return overnight_eval.plan_wave(rows, now=NOW, **kw)


def test_new_arrivals_always_go_in_and_the_oldest_waiting_fill_the_rest():
    rows = [_row(f"recOld{i}", found=f"2026-08-{i + 10:02d}") for i in range(30)] + [
        _row("recNew", found="2026-12-10"),
        _row("recLive", found="2026-08-01", status="Approved"),
        _row("recNoUrl", found="2026-08-01", url=""),
    ]
    plan = _plan(rows, size=5)
    assert plan["new"] == ["recNew"]
    assert plan["fresh"] == ["recOld0", "recOld1", "recOld2", "recOld3"]
    assert [i["record_id"] for i in plan["vote"]] == ["recNew", "recOld0", "recOld1", "recOld2", "recOld3"]
    assert plan["waiting"] == 31  # nothing dropped for its age


def test_documents_still_open_in_the_portal_take_room_until_settled():
    open_row = _row("recOpen", found="2026-08-01", flags=1)
    open_row["fields"]["Needs check"] = _NC
    rows = [open_row] + [_row(f"recW{i}", found=f"2026-08-{i + 10:02d}") for i in range(5)]
    assert len(_plan(rows, size=3)["fresh"]) == 2
    done = _plan(rows, size=3, settled_items={"recOpen:mechanisms"})
    assert done["open_before"] == 0 and len(done["fresh"]) == 3


def test_backlog_already_voted_is_reused_and_a_rejected_reuse_gets_a_fresh_vote():
    rows = [_row("recA", found="2026-08-01"), _row("recB", found="2026-08-02"), _row("recC", found="2026-08-03")]
    plan = _plan(rows, reusable={"recA": "r.json", "recB": "r.json"}, state={"reuse_skipped": ["recB"]})
    assert plan["reuse"] == {"r.json": ["recA"]}
    assert plan["fresh"] == ["recB", "recC"]
    assert [i["record_id"] for i in plan["vote"]] == ["recB", "recC"]


def test_a_document_that_keeps_failing_is_parked_not_retried_forever():
    rows = [_row("recBad", found="2026-08-01"), _row("recOk", found="2026-08-02")]
    plan = _plan(rows, state={"failures": {"recBad": overnight_eval.MAX_FAILURES}})
    assert plan["parked"] == ["recBad"] and plan["fresh"] == ["recOk"]


def test_parser_matches_the_portals():
    from needs_check import flagged_fields
    from review.waves import parse_needs_check

    text = _NC + '\n    draft: "a quote"\n• Prevention Efforts? proposed Yes (draft Yes; per-question pass No; Gemma re-check Yes)'
    assert set(flagged_fields(text)) == set(parse_needs_check(text))
    assert flagged_fields(text) == ["prevention_efforts", "mechanisms"]


def test_settled_portal_items_reads_recorded_and_pending_answers(tmp_path):
    import sqlite3

    db = tmp_path / "review.db"
    c = sqlite3.connect(db)
    c.execute("CREATE TABLE answers (item_id TEXT, status TEXT)")
    c.executemany("INSERT INTO answers VALUES (?, ?)", [("recA:mechanisms", "recorded"), ("recB:mechanisms", "open"), ("recC:mechanisms", "pending"), ("recD:mechanisms", "undone")])
    c.commit()
    c.close()
    assert overnight_eval.settled_portal_items(str(db)) == {"recA:mechanisms", "recC:mechanisms"}
    assert overnight_eval.settled_portal_items(str(tmp_path / "missing.db")) == set()


def test_portal_link_opens_the_records_first_wave(monkeypatch):
    monkeypatch.setenv("REVIEW_PUBLIC_ORIGIN", "https://policy.example.org/")
    assert vote_links.portal_url("recA", ["survivor_relative_input", "mechanisms"]) == (
        "https://policy.example.org/review?wave=survivor_relative_input&record=recA"
    )
    assert vote_links.portal_url("recA", []) == "https://policy.example.org/review"


def _results(**extra):
    return {"finished_at": datetime.now(timezone.utc).isoformat(), **extra}


def test_attach_votes_links_flagged_and_full_review_items_and_explains_the_rest(monkeypatch):
    monkeypatch.setenv("REVIEW_PUBLIC_ORIGIN", "https://p.org")
    results = _results(records=[
        {"record_id": "recF", "written": True, "flags_open": 2, "waves": ["mechanisms"], "full_review": False},
        {"record_id": "recU", "written": True, "flags_open": 6, "waves": ["centering_indigenous_voices"], "full_review": True},
        {"record_id": "recS", "written": False, "skipped": "reanalysis failed"},
    ])
    items = vote_links.attach_votes([{"record_id": r} for r in ("recF", "recU", "recS", "recX")], results)
    f, u, s, x = items
    assert f["portal_url"] == "https://p.org/review?wave=mechanisms&record=recF" and "2 items flagged" in f["vote_note"]
    assert u["portal_url"].endswith("record=recU") and "full review" in u["vote_note"]
    assert s["portal_url"] == "" and "reanalysis failed" in s["vote_note"]
    assert x["portal_url"] == "" and "not in tonight's vote" in x["vote_note"]
    skipped = vote_links.attach_votes([{"record_id": "recF"}], _results(skipped="an eval run held the model"))
    assert "an eval run held the model" in skipped[0]["vote_note"]


def test_results_from_an_earlier_night_are_ignored(tmp_path):
    p = tmp_path / "nightly_vote_results.json"
    p.write_text(json.dumps({"finished_at": (datetime.now(timezone.utc) - timedelta(days=2)).isoformat(), "records": [{"record_id": "recA"}]}))
    assert vote_links.load_vote_results(p) == {}
    p.write_text(json.dumps(_results(records=[])))
    assert vote_links.load_vote_results(p)["records"] == []


def test_slack_card_puts_the_portal_first_and_airtable_second():
    blocks = SlackNotifier(webhook_url="x")._build_discovery_blocks(
        "MS", "A release", "summary", "Taskforce", 0.9, "https://src", "https://airtable.com/app/tbl/recA",
        "https://p.org/review?wave=mechanisms&record=recA", "2 items flagged for review",
    )
    buttons = blocks[-1]["elements"]
    assert [b["text"]["text"] for b in buttons] == ["Review in portal", "Open in Airtable", "View Source"]
    assert buttons[0]["style"] == "primary" and buttons[0]["url"].endswith("record=recA")
    assert any("2 items flagged" in e["text"] for e in blocks[2]["elements"])


def test_slack_card_without_a_vote_links_airtable_only():
    blocks = SlackNotifier(webhook_url="x")._build_discovery_blocks("MS", "T", "s", "", 0.5, "https://src", "https://airtable.com/a/t/r")
    assert [b["text"]["text"] for b in blocks[-1]["elements"]] == ["Open in Airtable", "View Source"]


def test_large_batch_lists_each_policy_with_its_links(monkeypatch):
    monkeypatch.setenv("REVIEW_PUBLIC_ORIGIN", "https://p.org")
    notifier = SlackNotifier(webhook_url="x")
    sent = []
    monkeypatch.setattr(notifier, "_post", lambda payload: sent.append(payload) or True)
    items = [{"state": "MS", "title": f"T{i}", "summary": "", "categories": "", "confidence": 0.9, "source_url": "s",
              "record_id": f"rec{i}", "pending_url": f"https://airtable.com/a/t/rec{i}", "portal_url": f"https://p.org/review?wave=mechanisms&record=rec{i}",
              "vote_note": "1 item flagged for review"} for i in range(7)]
    assert notifier.notify_discovery_batch(items)
    text = json.dumps(sent[0])
    assert "record=rec6|Review in portal" in text and "rec6|Airtable" in text
    assert sent[0]["blocks"][-1]["elements"][0]["url"] == "https://p.org/review"


def test_small_batch_accepts_the_new_item_keys(monkeypatch):
    notifier = SlackNotifier(webhook_url="x")
    sent = []
    monkeypatch.setattr(notifier, "_post", lambda payload: sent.append(payload) or True)
    item = {"state": "MS", "title": "T", "summary": "", "categories": "", "confidence": 0.9, "source_url": "s",
            "record_id": "recA", "pending_url": "https://airtable.com/a/t/recA", "portal_url": "", "vote_note": "n"}
    assert notifier.notify_discovery_batch([item])


def test_pending_record_url_uses_the_table_id(monkeypatch):
    from airtable_client import AirtableClient

    monkeypatch.setenv("AIRTABLE_BASE_ID", "appBASE")
    client = AirtableClient.__new__(AirtableClient)
    client.pending_table = MagicMock(id="tblPEND")
    assert client.pending_record_url("recA") == "https://airtable.com/appBASE/tblPEND/recA"
    assert client.pending_record_url("") == ""


def test_all_agreed_documents_wait_outside_the_wave():
    rows = [_row("recAgreed", found="2026-08-01"), _row("recNext", found="2026-08-02")]
    plan = _plan(rows, state={"agreed": ["recAgreed"]})
    assert plan["fresh"] == ["recNext"] and plan["agreed_waiting"] == 1 and plan["waiting"] == 1


def test_slack_note_for_an_all_agreed_new_arrival_and_the_wave_summary(monkeypatch):
    monkeypatch.setenv("REVIEW_PUBLIC_ORIGIN", "https://p.org")
    res = _results(records=[{"record_id": "recA", "written": False, "skipped": "nothing flagged"}],
                   wave={"open_before": 12, "added": 8, "added_new": 1, "full_review": 2, "waiting_after": 150, "agreed_waiting": 30,
                         "parked": [{"record_id": "recBad", "title": "Broken page", "state": "WI"}], "not_written": []})
    item = vote_links.attach_votes([{"record_id": "recA"}], res)[0]
    assert item["portal_url"] == "" and "auto-release" in item["vote_note"]
    text = vote_links.wave_summary(res)
    assert "20 documents open" in text and "150 still waiting" in text and "30 all-agreed" in text
    assert "Broken page" in text and "<https://p.org/review|Open the portal>" in text


# --- closing the loop ---------------------------------------------------------------------

import close_review_loop  # noqa: E402


def _flagged_row(rid, needs, **fields):
    f = {"Review Status": "Pending Review", "Flags open": 2, "Needs check": needs, "Name": rid, "State": "MS",
         "Bill Overview (Link)": "https://x.gov/a", "Mechanisms for Evaluation?": "No", "Prevention Efforts?": "Yes", **fields}
    return {"id": rid, "fields": f}


_TWO = (
    "• Prevention Efforts? proposed Yes (draft Yes; per-question pass No; Gemma re-check Yes)\n"
    "• Mechanisms for Evaluation? proposed No (draft No; per-question pass Yes; Gemma re-check No)\n"
    '• Summary sentence to confirm: "It funds ten new officers." (a source says otherwise, Gemma)\n'
    '• Summary sentence to confirm: "It began in 2019." (no supporting text found, Qwen)'
)


def test_a_row_is_ready_to_close_only_when_every_flagged_answer_is_recorded():
    rows = [_flagged_row("recDone", _TWO), _flagged_row("recHalf", _TWO), _flagged_row("recApproved", _TWO, **{"Review Status": "Approved"})]
    answers = {
        "recDone:prevention_efforts": {"answer": "No", "draft": "Yes", "person": "Austin"},
        "recDone:mechanisms": {"answer": "No", "draft": "No", "person": "Austin"},
        "recHalf:prevention_efforts": {"answer": "Yes", "draft": "Yes"},
        "recApproved:prevention_efforts": {"answer": "Yes", "draft": "Yes"}, "recApproved:mechanisms": {"answer": "No", "draft": "No"},
    }
    items = overnight_eval.settled_items(rows, answers)
    assert [i["record_id"] for i in items] == ["recDone"]
    assert items[0]["final"]["prevention_efforts"] == "No" and items[0]["final"]["mechanisms"] == "No"


def test_portal_answers_count_only_once_recorded(tmp_path):
    import sqlite3

    db = tmp_path / "review.db"
    c = sqlite3.connect(db)
    c.execute("CREATE TABLE people (id INTEGER, name TEXT)")
    c.execute("CREATE TABLE answers (id INTEGER, item_id TEXT, final_answer TEXT, first_answer TEXT, draft_answer TEXT, why TEXT, settled TEXT, status TEXT, person_id INTEGER)")
    c.execute("INSERT INTO people VALUES (1, 'Austin')")
    c.executemany("INSERT INTO answers VALUES (?,?,?,?,?,?,?,?,1)", [
        (1, "recA:mechanisms", "No", "Yes", "Yes", "", "changed", "recorded"),
        (2, "recA:prevention_efforts", None, "Yes", "No", "", "", "pending"),
        (3, "recA:mechanisms", "Somewhat", "Somewhat", "Yes", "", "kept", "recorded"),
    ])
    c.commit()
    c.close()
    got = overnight_eval.settled_portal_answers(str(db))
    assert set(got) == {"recA:mechanisms"} and got["recA:mechanisms"]["answer"] == "Somewhat" and got["recA:mechanisms"]["person"] == "Austin"


def test_closing_writes_answers_explanations_and_drops_only_contradicted_sentences():
    item = {"final": {q: None for q in overnight_eval.ep.EVAL_FIELDS} | {"prevention_efforts": "No", "mechanisms": "No"},
            "reviewed": {"prevention_efforts": {"answer": "No", "draft": "Yes", "person": "Austin"}, "mechanisms": {"answer": "No", "draft": "No"}}}
    expl = {"prevention_efforts": {"explanation": "No. ... It is No because ..."}}
    current = {"Summary": "It creates a task force. It funds ten new officers. It began in 2019.", "Needs check": _TWO}
    fields, notes = close_review_loop.closing_fields(item, expl, current)
    assert fields["Prevention Efforts?"] == "No" and fields["Prevention Efforts"].startswith("No.")
    assert fields["Summary"] == "It creates a task force. It began in 2019."
    assert notes["removed_sentences"] == ["It funds ten new officers."]
    assert notes["changed_answers"] == {"prevention_efforts": {"draft": "Yes", "final": "No", "by": "Austin"}}


def _close_run(tmp_path, monkeypatch, explanation_status, current_fields):
    rd = tmp_path / "run"
    rd.mkdir(parents=True)
    row = _flagged_row("recDone", _TWO)
    (rd / "snapshot.json").write_text(json.dumps({"pending": [row]}))
    item = overnight_eval.settled_items([row], {"recDone:prevention_efforts": {"answer": "No", "draft": "Yes"}, "recDone:mechanisms": {"answer": "No", "draft": "No"}})[0]
    (rd / "items.json").write_text(json.dumps([item]))
    expl = {q: {"explanation": f"Yes. ... It is Yes because {q}."} for q in overnight_eval.ep.EVAL_FIELDS}
    (rd / "explanations.jsonl").write_text(json.dumps({"record_id": "recDone", "status": explanation_status, "explanations": expl, "flagged": ["gender_inclusive"]}) + "\n")
    client = MagicMock()
    client.pending_table.get.return_value = {"fields": current_fields}
    monkeypatch.setattr("airtable_client.AirtableClient", lambda: client)
    monkeypatch.setattr(sys, "argv", ["x", "--run-dir", str(rd), "--apply", "--results", str(rd / "closed.json")])
    close_review_loop.main()
    return client, json.loads((rd / "closed.json").read_text()), rd


def test_close_approves_a_finished_row_and_backs_it_up(tmp_path, monkeypatch):
    client, out, rd = _close_run(tmp_path, monkeypatch, "ok", _flagged_row("recDone", _TWO)["fields"])
    rid, fields = client.pending_table.update.call_args.args
    assert rid == "recDone" and fields["Review Status"] == "Approved" and fields["Flags open"] == 0
    assert fields["Prevention Efforts?"] == "No"
    assert (rd / "backups" / "Pending_recDone.json").exists()
    assert out["approved"][0]["record_id"] == "recDone" and not out["held"]
    assert out["approved"][0]["url"] == "https://x.gov/a" and "bill" in out["approved"][0]


def test_close_holds_rows_whose_explanations_failed_or_that_changed(tmp_path, monkeypatch):
    client, out, _ = _close_run(tmp_path, monkeypatch, "needs_review", _flagged_row("recDone", _TWO)["fields"])
    client.pending_table.update.assert_not_called()
    assert "gender_inclusive" in out["held"][0]["why"]
    changed = _flagged_row("recDone", "• Prevention Efforts? proposed No (draft No)")["fields"]
    client2, out2, _ = _close_run(tmp_path / "b", monkeypatch, "ok", changed)
    client2.pending_table.update.assert_not_called()
    assert "changed since" in out2["held"][0]["why"]


def test_needs_check_and_flags_never_reach_the_live_table():
    import approval_sync

    assert "Needs check" not in approval_sync._LIVE_WRITABLE_FIELDS
    assert "Flags open" not in approval_sync._LIVE_WRITABLE_FIELDS


def _flags_db(tmp_path, rows):
    import sqlite3

    db = tmp_path / "review.db"
    c = sqlite3.connect(db)
    c.execute("CREATE TABLE flags (id INTEGER PRIMARY KEY, record_id TEXT, status TEXT)")
    c.executemany("INSERT INTO flags (record_id, status) VALUES (?, ?)", rows)
    c.commit()
    c.close()
    return db


def test_set_aside_rows_come_from_open_doesnt_belong_flags_only(tmp_path):
    import sqlite3

    import nightly_state as ns

    db = _flags_db(tmp_path, [("recWait", "waiting"), ("recDeciding", "deciding"), ("recGone", "approved"),
                              ("recBack", "declined"), ("recPulled", "withdrawn")])
    assert ns.set_aside_records(str(db)) == {"recWait", "recDeciding", "recGone"}
    old = tmp_path / "old.db"  # prod before G1 deploys: no flags table yet
    sqlite3.connect(old).close()
    assert ns.set_aside_records(str(old)) == set() and ns.set_aside_records("") == set()


def test_a_set_aside_row_is_never_closed_or_counted_in_the_wave():
    done = {"recDone:prevention_efforts": {"answer": "No", "draft": "Yes"}, "recDone:mechanisms": {"answer": "No", "draft": "No"}}
    rows = [_flagged_row("recDone", _TWO)]
    assert overnight_eval.settled_items(rows, done, {"recDone"}) == []
    assert overnight_eval.open_in_portal(rows, set(), {"recDone"}) == []
    waiting = [_row("recWaiting", found="2026-08-10")]
    plan = _plan(waiting + rows, set_aside={"recDone", "recWaiting"})
    assert plan["open_before"] == 0 and plan["waiting"] == 0 and plan["set_aside"] == ["recDone", "recWaiting"]


def test_close_holds_a_row_set_aside_after_prepare_settled(tmp_path, monkeypatch):
    db = _flags_db(tmp_path, [("recDone", "waiting")])
    monkeypatch.setenv("NIGHTLY_REVIEW_DB", str(db))
    client, out, _ = _close_run(tmp_path / "run_b", monkeypatch, "ok", _flagged_row("recDone", _TWO)["fields"])
    client.pending_table.update.assert_not_called()
    assert out["held"][0]["kind"] == "set_aside" and not out["approved"]


def test_close_holds_a_row_whose_source_link_changed(tmp_path, monkeypatch):
    import sqlite3

    db = tmp_path / "review.db"
    c = sqlite3.connect(db)
    c.execute("CREATE TABLE detail_edits (id INTEGER PRIMARY KEY, record_id TEXT, before TEXT, after TEXT, created_at TEXT)")
    c.execute("INSERT INTO detail_edits (record_id, before, after, created_at) VALUES ('recDone', '{}', ?, '2026-12-09')",
              (json.dumps({"Bill Overview (Link)": "https://x.gov/b"}),))
    c.execute("INSERT INTO detail_edits (record_id, before, after, created_at) VALUES ('recOther', '{}', ?, '2026-12-09')",
              (json.dumps({"Name": "A better name"}),))
    c.commit()
    c.close()
    import nightly_state as ns

    assert ns.source_changed_records(str(db)) == {"recDone"}
    monkeypatch.setenv("NIGHTLY_REVIEW_DB", str(db))
    client, out, _ = _close_run(tmp_path / "run_a", monkeypatch, "ok", _flagged_row("recDone", _TWO)["fields"])
    client.pending_table.update.assert_not_called()
    assert out["held"][0]["kind"] == "source_changed"


def test_close_holds_a_row_whose_link_changed_after_prepare_settled(tmp_path, monkeypatch):
    monkeypatch.delenv("NIGHTLY_REVIEW_DB", raising=False)
    moved = _flagged_row("recDone", _TWO, **{"Bill Overview (Link)": "https://x.gov/b"})["fields"]
    client, out, _ = _close_run(tmp_path, monkeypatch, "ok", moved)
    client.pending_table.update.assert_not_called()
    assert out["held"][0]["kind"] == "source_changed"


def test_texts_never_reuse_an_old_documents_text_after_a_link_fix(tmp_path, monkeypatch):
    out = tmp_path / "eval"
    old = out / "run-old"
    (old / "texts").mkdir(parents=True)
    (old / "items.json").write_text(json.dumps([{"record_id": "recA", "url": "https://x.gov/wrong"}]))
    (old / "texts" / "recA.json").write_text(json.dumps({"primary": "OLD DOCUMENT"}))
    new = out / "run-new"
    new.mkdir()
    (new / "items.json").write_text(json.dumps([{"record_id": "recA", "url": "https://x.gov/right"}]))
    monkeypatch.setenv("EXPLAIN_TEXT_RUNS", "old")
    monkeypatch.setattr("document_text_store.get_document_text_store", lambda: None)
    overnight_eval.cmd_texts(SimpleNamespace(out=str(out), run_date="new"))
    assert not (new / "texts" / "recA.json").exists()
    (new / "items.json").write_text(json.dumps([{"record_id": "recA", "url": "https://x.gov/wrong"}]))
    overnight_eval.cmd_texts(SimpleNamespace(out=str(out), run_date="new"))
    assert "OLD DOCUMENT" in (new / "texts" / "recA.json").read_text()
