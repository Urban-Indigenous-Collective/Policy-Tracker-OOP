"""Release review (UIC 2026-12-06): three-version vote, shaky-answer flags, Option A claims."""

from __future__ import annotations

import json
import sys
from pathlib import Path
from unittest.mock import MagicMock

import eval_pipeline as ep
import release_vote as rv
from tests.test_eval_pipeline import _item, _score, _staged

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

VOTERS = ("draft", "perq", "qwen")


def _perq(answers=None, quotes=None):
    answers = answers or {}
    return {
        "status": "ok",
        "answers": {k: {"answer": answers.get(k, "No"), "quotes": (quotes or {}).get(k, [])} for k in ep.EVAL_FIELDS},
    }


def _with_bill_data(staged, pros="1. Creates a task force.\n2. Funds training for officers.", cons="1. Has no deadline."):
    staged["bill_data"] = {"Summary": "Creates a task force.", "UIC Pros": pros, "UIC Cons": cons}
    return staged


def _claim(where, claim, verdict="unsupported", evidence=""):
    return {"where": where, "claim": claim, "type": "fact", "verdict": verdict, "evidence": evidence}


# --- the vote -------------------------------------------------------------------------


def test_majority_wins_and_any_disagreement_is_shaky():
    views = {
        "draft": {k: "No" for k in ep.EVAL_FIELDS} | {"mechanisms": "Yes"},
        "perq": {k: "No" for k in ep.EVAL_FIELDS},
        "qwen": {k: "No" for k in ep.EVAL_FIELDS},
    }
    votes = rv.vote_fields(views, VOTERS)
    assert votes["mechanisms"] == {"answer": "No", "shaky": True, "versions": {"draft": "Yes", "perq": "No", "qwen": "No"}}
    assert votes["gender_inclusive"]["shaky"] is False


def test_three_way_split_or_missing_version_falls_back_to_the_draft_and_is_shaky():
    views = {
        "draft": {k: "Somewhat" for k in ep.EVAL_FIELDS},
        "perq": {k: "Yes" for k in ep.EVAL_FIELDS},
        "qwen": {k: "No" for k in ep.EVAL_FIELDS},
    }
    assert rv.vote_fields(views, VOTERS)["centering_indigenous_voices"] == {
        "answer": "Somewhat", "shaky": True, "versions": {"draft": "Somewhat", "perq": "Yes", "qwen": "No"}
    }
    views["perq"] = None
    views["qwen"] = {k: "Somewhat" for k in ep.EVAL_FIELDS}
    vote = rv.vote_fields(views, VOTERS)["centering_indigenous_voices"]
    assert vote["answer"] == "Somewhat" and vote["shaky"] is True  # a missing version is never "agreement"


def test_voters_come_from_env_and_ignore_unknown_names(monkeypatch):
    monkeypatch.delenv("RELEASE_VOTERS", raising=False)
    assert rv.configured_voters() == ("draft", "perq", "gemma")
    monkeypatch.setenv("RELEASE_VOTERS", "draft, perq, qwen, gemma, bogus")
    assert rv.configured_voters() == ("draft", "perq", "qwen", "gemma")


# --- claims, Option A -----------------------------------------------------------------


def test_unverified_pro_bullet_is_dropped_and_the_rest_renumbered():
    data = {"UIC Pros": "1. Creates a task force.\n2. Funds training for officers.", "UIC Cons": "1. Has no deadline."}
    flagged = [{**_claim("pro", "Funds training for officers"), "checker": "Qwen"}]
    out, dropped, flags = rv.apply_option_a(data, flagged)
    assert out["UIC Pros"] == "1. Creates a task force."
    assert dropped == [{"field": "UIC Pros", "text": "Funds training for officers.", "verdict": "unsupported", "checker": "Qwen"}]
    assert flags == []
    assert data["UIC Pros"].startswith("1. Creates")  # the input is not changed in place


def test_summary_claims_and_unmatched_bullet_claims_become_flags_once():
    data = {"UIC Pros": "1. Creates a task force.", "UIC Cons": ""}
    flagged = [
        {**_claim("summary", "Appropriates $5 million."), "checker": "Qwen"},
        {**_claim("summary", "Appropriates $5 million."), "checker": "Gemma"},
        {**_claim("pro", "Requires annual audits of every sheriff"), "checker": "Gemma"},
    ]
    out, dropped, flags = rv.apply_option_a(data, flagged)
    assert out["UIC Pros"] == "1. Creates a task force." and dropped == []
    assert [f["where"] for f in flags] == ["pro", "summary"]


def test_citation_in_the_source_supports_a_reference_claim_only():
    source = "The resolution cites Savanna's Act (Pub. L. 116-165). AMENDS: 63I-2-236"
    assert ep.citation_found("The resolution references Savanna's Act (Pub. L. 116-165).", source)
    assert ep.citation_found("This bill amends Utah Code Section 63I-2-236.", source)
    assert not ep.citation_found("The resolution implements Savanna's Act.", source)  # a name can't prove "implements"
    assert not ep.citation_found("The resolution references the Not Invisible Act.", source)
    raw = {"claims": [{"where": "summary", "claim": "The resolution references Savanna's Act (Pub. L. 116-165).", "type": "fact", "verdict": "unsupported", "evidence": ""}]}
    parsed = ep.parse_claimcheck(raw, source)
    assert parsed["claims"][0]["verdict"] == "supported" and parsed["claims"][0]["citation_found"] is True
    raw["claims"][0]["verdict"] = "contradicted"
    assert ep.parse_claimcheck(raw, source)["claims"][0]["verdict"] == "contradicted"


# --- per-record decision ------------------------------------------------------------------


def test_all_versions_agree_and_no_flagged_claims_is_a_release_candidate():
    d = rv.decide(_item(), _with_bill_data(_staged()), _score(), _score(), _perq(), None, human_edited=False, voters=VOTERS)
    assert d["decision"] == "release" and d["flags_open"] == 0 and d["needs_check"] == ""
    assert d["conf"].agreement == 1.0


def test_shaky_answer_and_flagged_summary_need_a_check_not_a_hold():
    q = _score({"mechanisms": "Yes"})
    q["rederive"]["mechanisms"]["evidence"] = "shall report annually"
    q["claimcheck"]["claims"] = [_claim("summary", "Appropriates $5 million.", evidence="no appropriation"), _claim("pro", "Funds training for officers")]
    d = rv.decide(_item(), _with_bill_data(_staged()), q, _score(), _perq(quotes={"mechanisms": ["the office may report"]}), None, human_edited=False, voters=VOTERS)
    assert d["decision"] == "needs check"
    assert d["flags_open"] == 2  # one shaky answer + one summary sentence; the dropped bullet is not a flag
    assert not any(r.startswith(("model disagreement", "unsupported")) for r in d["reasons"])
    text = d["needs_check"]
    assert "Mechanisms for Evaluation? proposed No (draft No; per-question pass No; Qwen re-check Yes)" in text
    assert 'Qwen re-check: "shall report annually"' in text
    assert 'Summary sentence to confirm: "Appropriates $5 million."' in text
    assert 'Removed automatically' in text and "Funds training for officers." in text
    assert d["bill_data"]["UIC Pros"] == "1. Creates a task force."


def test_counted_claim_reason_becomes_a_flag_not_a_hold():
    # The hard gate words this reason with its count first ("2 unsupported/contradicted
    # claim(s)"); on the 2026-12-07 run a prefix match missed it and held 9 of 25 rows.
    q = _score()
    q["claimcheck"]["claims"] = [_claim("summary", "Appropriates $5 million."), _claim("pro", "Funds training for officers")]
    q["claimcheck"]["n_unsupported"] = 2
    staged = _with_bill_data(_staged())
    assert any("unsupported/contradicted claim" in r for r in ep.hard_gate_reasons(_item(), staged, q, _score(), human_edited=False))
    d = rv.decide(_item(), staged, q, _score(), _perq(), None, human_edited=False, voters=VOTERS)
    assert not any("unsupported" in r for r in d["reasons"])
    assert d["decision"] == "needs check" and d["flags_open"] == 1  # the summary sentence; the bullet is dropped


def test_other_gates_still_hold_and_missing_per_question_pass_holds():
    staged = _with_bill_data(_staged())
    held = rv.decide(_item(relevance_confidence=None), staged, _score(), _score(), _perq(), None, human_edited=False, voters=VOTERS)
    assert held["decision"] == "hold" and any("relevance" in r for r in held["reasons"])
    no_perq = rv.decide(_item(), staged, _score(), _score(), None, None, human_edited=False, voters=VOTERS)
    assert no_perq["decision"] == "hold" and "no per-question pass" in no_perq["reasons"]


def test_gemma_answers_only_count_when_gemma_votes():
    staged = _with_bill_data(_staged())
    gemma = _score({k: "Yes" for k in ep.EVAL_FIELDS})
    assert rv.decide(_item(), staged, _score(), gemma, _perq(), None, human_edited=False, voters=VOTERS)["decision"] == "release"
    assert rv.decide(_item(), staged, _score(), gemma, _perq(), None, human_edited=False, voters=(*VOTERS, "gemma"))["decision"] == "needs check"


def test_compare_voter_sets_reports_agreement_accuracy_and_checks():
    human = {k: "No" for k in ep.EVAL_FIELDS}
    rec = {"human": human, "views": {
        "draft": dict(human), "perq": dict(human), "qwen": human | {"mechanisms": "Yes"}, "gemma": human | {"mechanisms": "Yes", "gender_inclusive": "Yes"},
    }}
    rows = {r["voters"]: r for r in rv.compare_voter_sets([rec])}
    base = rows["draft+perq+qwen"]
    assert base["accuracy"] == 1.0 and base["shaky_answers"] == 1 and base["documents_without_flags"] == 0
    assert base["all_agree_accuracy"] == 1.0 and base["accuracy_after_check"] == 1.0
    assert rows["draft+perq+qwen+gemma"]["shaky_answers"] == 2


# --- per-question pass ---------------------------------------------------------------------


def test_perq_prompt_never_shows_a_document_its_own_example(tmp_path, monkeypatch):
    path = tmp_path / "examples.json"
    path.write_text(json.dumps({"mechanisms": [
        {"rid": "recSelf", "quote": "own quote", "answer": "Yes", "why": "x", "from_parent": False},
        {"rid": "recOther", "quote": "shall submit a report", "answer": "Yes", "why": "A required report.", "from_parent": False},
    ]}))
    monkeypatch.setenv("PERQ_EXAMPLES_PATH", str(path))
    examples = rv.load_examples()
    user, cut = rv.build_perq_user("mechanisms", "recSelf", "The task force shall report to the legislature.", "", "", examples)
    assert "shall submit a report" in user and "own quote" not in user
    assert user.startswith("Primary document:") and "Answer with exactly one of: Yes | No | Somewhat." in user and cut is False
    parsed = rv.parse_perq({"answer": "yes", "phrases": ["shall report to the legislature", "invented phrase"]}, "The task force shall report to the legislature.")
    assert parsed["answer"] == "Yes" and parsed["quotes"] == ["shall report to the legislature"]
    monkeypatch.delenv("PERQ_EXAMPLES_PATH")
    assert rv.load_examples() == {}


# --- morning step --------------------------------------------------------------------------


def _apply(tmp_path, monkeypatch, columns, *flags):
    import apply_release_batch

    (tmp_path / "snapshot.json").write_text(json.dumps({"pending": [{"id": "recA", "fields": {"Review Status": "Pending Review"}}]}))
    report = tmp_path / "release-2026-12-07.json"
    report.write_text(json.dumps({"sha": "abc", "records": [
        {"record_id": "recA", "decision": "needs check", "state": "NM", "title": "A bill", "flags_open": 2,
         "needs_check": "• Mechanisms for Evaluation? proposed No", "bill_data": {"Summary": "new text"}},
    ]}))
    client = MagicMock()
    client.pending_table_name = "Pending"
    client.get_base_schema.return_value = {"tables": [{"name": "Pending", "fields": [{"name": c} for c in columns]}]}
    client.pending_table.get.return_value = {"fields": {"Review Status": "Pending Review"}}
    monkeypatch.setattr("airtable_client.AirtableClient", lambda: client)
    monkeypatch.setattr(sys, "argv", ["x", "--report", str(report), *flags])
    apply_release_batch.main()
    return client


def test_needs_check_row_gets_flags_and_stays_pending(tmp_path, monkeypatch):
    client = _apply(tmp_path, monkeypatch, ["Summary", "Needs check", "Flags open"], "--apply")
    rid, fields = client.pending_table.update.call_args.args
    assert rid == "recA" and fields["Summary"] == "new text"
    assert fields["Needs check"].startswith("• Mechanisms") and fields["Flags open"] == 2
    assert "Review Status" not in fields


def test_needs_check_row_is_skipped_until_the_flag_columns_exist(tmp_path, monkeypatch):
    client = _apply(tmp_path, monkeypatch, ["Summary"], "--apply")
    client.pending_table.update.assert_not_called()
