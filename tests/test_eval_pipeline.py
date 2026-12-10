"""Overnight eval logic: scope, gold labels, lineage scoring, gates, thresholds, report."""

from __future__ import annotations

import json
import sys
from pathlib import Path
from unittest.mock import MagicMock

import eval_pipeline as ep

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))


def _staged(**evals):
    compiled = {
        "chat_summary": "Creates a task force.",
        "uic_pros": "1. Good.",
        "uic_cons": "1. Bad.",
        "validation_warnings": "",
        "categories_eval": "Taskforce",
        "document_type": "bill",
        "authorizing_instruments": [],
        "parent_requirement_findings": [],
    }
    for k in ep.EVAL_FIELDS:
        compiled[f"{k}_eval"] = evals.get(k, "No")
    return {"record_id": "recX", "role": "backlog", "status": "ok", "compiled": compiled}


def _score(answers=None, doc_type="bill", laws=(), unsupported=0, claims=3):
    answers = answers or {}
    return {
        "status": "ok",
        "rederive": {
            **{k: {"answer": answers.get(k, "No"), "evidence": "", "evidence_anchored": False} for k in ep.EVAL_FIELDS},
            "categories": ["Taskforce"],
            "document_type": doc_type,
            "law_or_eo_carried_out": list(laws),
            "other_lineage": [],
        },
        "claimcheck": {
            "claims": [],
            "n_claims": claims,
            "n_unsupported": unsupported,
            "precision": (claims - unsupported) / claims if claims else 0.0,
        },
    }


def _item(**kw):
    base = {"record_id": "recX", "role": "backlog", "doc_type": "bill", "relevance_confidence": 0.9}
    base.update(kw)
    return base


def test_normalize_and_error_weight():
    assert ep.normalize_answer("yes.") == "Yes"
    assert ep.normalize_answer("TBD or TCRP Specific") is None
    assert ep.answer_error_weight("Yes", "No") == 2
    assert ep.answer_error_weight("Somewhat", "No") == 1
    assert ep.answer_error_weight("No", "No") == 0


def test_gold_labels_exclude_hold_and_relevance_only():
    gold = {g["gold_no"]: g for g in ep.load_gold_labels(ROOT / "docs" / "gold_lineage_labels.csv")}
    assert gold["9"]["scorable"] is False
    assert gold["30"]["scorable"] is False
    assert gold["39"]["scorable"] is True
    assert sum(1 for g in gold.values() if g["scorable"]) >= 35


def test_law_or_eo_set_resolves_reviewed_strings_to_registry_ids():
    assert ep.law_or_eo_set(["none"]) == frozenset()
    assert ep.law_or_eo_set(["Oklahoma Ida’s Law (SB172, 2021), 74 O.S. §150.12A-1"]) == {"ok-sb172-idas-law"}
    ids = ep.law_or_eo_set(
        ["EO 14053, §§2 and 4(a); Not Invisible Act of 2019 (Pub. L. 116-166), §4; VAWA 2005 (Pub. L. 109-162), Title IX, §903"]
    )
    assert {"eo-14053-mmip", "not-invisible-act-2020", "vawa-2005-sec-903"} <= ids


def test_lineage_recall_counts_registry_and_token_matches():
    gold_items = ["Colorado SB22-150 (#14)", "Office of Liaison for MMIR"]
    assert ep.lineage_recall(gold_items, ["SB22-150"]) == 0.5
    assert ep.lineage_recall(gold_items, ["SB22-150", "the Office of Liaison for MMIR"]) == 1.0
    assert ep.lineage_recall([], ["x"]) is None


def test_select_work_items_scope_and_exclusions():
    pending = [
        {"id": "recBill", "fields": {"Review Status": "Pending Review", "Bill Overview (Link)": "https://legiscan.com/NM/bill/HB1/2024", "Name": "A bill"}},
        {"id": "recPR", "fields": {"Review Status": "Pending Review", "Bill Overview (Link)": "https://www.justice.gov/usao-nm/pr/x", "Name": "Release"}},
        {"id": "recWNKqOaK5MoqryU", "fields": {"Review Status": "Pending Review", "Bill Overview (Link)": "https://legiscan.com/AK/bill/SB151/2023"}},
        {"id": "recK2wKEFWgQFfVNW", "fields": {"Review Status": "Pending Review"}},
        {"id": "recApproved", "fields": {"Review Status": "Approved", "Bill Overview (Link)": "https://legiscan.com/NM/bill/HB2/2024"}},
    ]
    items, counts = ep.select_work_items(pending, [], [], {"recPR": "press_release"})
    assert [i["record_id"] for i in items] == ["recBill"]
    assert counts["excluded"] == 2
    assert counts["out_of_scope_type"] == 1


def test_resolution_guess():
    assert ep.guess_doc_type({"Bill Overview (Link)": "https://legiscan.com/ID/bill/HCR033/2024", "Name": "x", "Bill Number": "HCR033"}) == "resolution"
    assert ep.guess_doc_type({"Bill Overview (Link)": "https://legiscan.com/ID/bill/HB1/2024", "Name": "Joint Resolution recognizing"}) == "resolution"
    for number in ("AJR17", "ACR25", "AR12", "LR45", "SJM3", "HR159"):
        assert ep.guess_doc_type({"Bill Overview (Link)": f"https://legiscan.com/CA/bill/{number}/2023", "Name": "x"}) == "resolution", number
    for number in ("AB31", "HB958", "SB40", "SF3872", "HF1212", "A08347"):
        assert ep.guess_doc_type({"Bill Overview (Link)": f"https://legiscan.com/MN/bill/{number}/2025", "Name": "x"}) == "bill", number


def test_claimcheck_unanchored_support_is_not_support():
    source = "The task force shall report annually."
    parsed = ep.parse_claimcheck(
        {
            "claims": [
                {"claim": "Requires annual reports", "verdict": "supported", "evidence": "shall report annually"},
                {"claim": "Funds $5M", "verdict": "supported", "evidence": "appropriates five million dollars"},
            ]
        },
        source,
    )
    assert parsed["n_unsupported"] == 1
    assert parsed["precision"] == 0.5


def test_all_agree_scores_high_and_passes_gates():
    staged = _staged()
    conf = ep.record_confidence(staged, _score(), _score())
    assert conf.agreement == 1.0
    look = {"status": "ok", "second_look": {"answer": "No"}}
    assert ep.hard_gate_reasons(_item(), staged, _score(), _score(), human_edited=False, second_look=look) == []


def test_gates_hold_disagreement_missing_gemma_and_unsupported_claims():
    staged = _staged()
    reasons = ep.hard_gate_reasons(_item(), staged, _score({"mechanisms": "Yes"}), None, human_edited=None)
    joined = "; ".join(reasons)
    assert "model disagreement: mechanisms" in joined
    assert "no Gemma second-model check" in joined
    reasons = ep.hard_gate_reasons(_item(), staged, _score(unsupported=1), _score(), human_edited=True)
    joined = "; ".join(reasons)
    assert "unsupported" in joined and "human edit" in joined


def test_gates_hold_low_relevance_and_bad_type_and_gold():
    staged = _staged()
    reasons = ep.hard_gate_reasons(_item(relevance_confidence=0.4), staged, _score(), _score(doc_type="press_release"), human_edited=False)
    joined = "; ".join(reasons)
    assert "relevance confidence 0.40" in joined
    assert "document type not bill/resolution" in joined
    assert ep.hard_gate_reasons(_item(role="gold"), staged, _score(), _score(), human_edited=False)


def test_choose_threshold_and_meets_bar():
    rows = [
        {"score": 0.95, "eval_matches": 5, "eval_total": 5, "n_unsupported": 0},
        {"score": 0.80, "eval_matches": 5, "eval_total": 5, "n_unsupported": 0},
        {"score": 0.60, "eval_matches": 2, "eval_total": 5, "n_unsupported": 0},
    ]
    assert ep.choose_threshold(rows) == 0.80
    rows[0]["n_unsupported"] = 1
    assert ep.choose_threshold(rows) is None
    assert ep.meets_bar([]) is False


def test_discrepancies_log_both_answers_and_evidence():
    q = _score({"gender_inclusive": "Yes"})
    q["rederive"]["gender_inclusive"]["evidence"] = "Women and Relatives"
    out = ep.discrepancies(_staged(), q, _score())
    assert out[0]["field"] == "gender_inclusive"
    assert out[0]["qwen"] == "Yes" and out[0]["gemma"] == "No"
    assert out[0]["qwen_evidence"] == "Women and Relatives"


def _gold_item(no, split, doc_type="bill", human=None):
    human = human or {k: "No" for k in ep.EVAL_FIELDS}
    return {
        "record_id": f"rec{no}", "role": "gold", "gold_no": no, "split": split, "doc_type": doc_type,
        "human": {**human, "categories": ["Taskforce"]}, "gold_law_or_eo": "none", "gold_other_lineage": [],
    }


def test_score_gold_threshold_dev_then_test_and_resolution():
    from score_gold import score_gold

    items = {f"rec{n}": _gold_item(n, s) for n, s in (("1", "dev"), ("2", "dev"), ("3", "test"))}
    staged = {rid: {**_staged(), "record_id": rid, "role": "gold"} for rid in items}
    qwen = {rid: _score() for rid in items}
    gemma = {rid: _score({"gender_inclusive": "Yes"}) if rid == "rec3" else _score() for rid in items}
    perq = {rid: {"status": "ok", "answers": {k: {"answer": "No"} for k in ep.EVAL_FIELDS}} for rid in items}
    result = score_gold(items, staged, qwen, gemma, perq=perq, voters=("draft", "perq", "qwen"))
    bill = result["thresholds"]["bill"]
    assert bill["threshold"] is not None
    assert result["discrepancy_resolution"]["gender_inclusive"]["qwen_right"] == 1
    assert result["metrics"]["draft"]["test"]["evals_overall_accuracy"] == 1.0
    assert result["thresholds"]["resolution"]["release_enabled"] is False


def test_report_and_slack_message(tmp_path, monkeypatch):
    from report_release import write_release_report
    from slack_client import SlackNotifier

    gold = {
        "thresholds": {
            "bill": {"threshold": 0.9, "dev_records": 6, "test_above": 4, "test_accuracy_above": 1.0, "release_enabled": True},
            "resolution": {"threshold": None, "dev_records": 3, "release_enabled": False, "why_disabled": "no resolution threshold meets the bar on dev"},
        },
        "metrics": {
            m: {s: {"evals_overall_accuracy": 0.9, "law_or_eo_exact": {"accuracy": 1.0}, "other_lineage_recall": 0.5} for s in ("dev", "test")}
            for m in ("draft", "qwen", "gemma")
        },
        "draft_accuracy_by_type": {"test": {"bill": {"matches": 60, "total": 64, "accuracy": 0.94}}},
        "discrepancy_resolution": {"mechanisms": {"qwen_right": 2, "gemma_right": 1, "both_wrong": 0}},
        "suggestions": ["Gemma answered mechanisms = Yes where reviewers said No on 3 gold records: ..."],
    }
    rows = [
        {"record_id": "recA", "state": "NM", "title": "A bill", "doc_type": "bill", "url": "u", "decision": "release", "score": 0.95, "agreement": 1, "claim_precision": 1, "hold_reasons": "", "summary": "s", "bill_data": {}},
        {"record_id": "recB", "state": "OK", "title": "B bill", "doc_type": "bill", "url": "u", "decision": "hold", "score": 0.5, "agreement": 0.5, "claim_precision": 1, "hold_reasons": "model disagreement: mechanisms; relevance confidence missing", "summary": "s", "bill_data": {}},
    ]
    monkeypatch.setenv("EVAL_HOST_OUT", "/opt/policy-tracker-eval/data_eval")
    paths = write_release_report(tmp_path, "2026-12-01", rows, gold, 7, sha="abc123def456", timing={})
    md = paths["md"].read_text()
    assert "1 release candidates, 0 need a check, 1 held" in md
    assert "resolution" in md and "no — no resolution threshold" in md
    assert "model disagreement" in md
    assert json.loads(paths["json"].read_text())["records"][0]["record_id"] == "recA"

    notifier = SlackNotifier(webhook_url="https://hooks.example/test")
    notifier._post = MagicMock(return_value=True)
    assert notifier.notify_release_report(paths["summary"])
    payload = notifier._post.call_args.args[0]
    text = "\n".join(b["text"]["text"] for b in payload["blocks"])
    assert "1 release candidates, 0 need a check (0 flagged items), 1 held" in text
    assert "A bill" in text
    assert "bill: threshold 0.90" in text
    assert "resolution: not releasing" in text


def test_claimcheck_accepts_stitched_evidence_and_absence_claims():
    source = "Session of 2020 SENATE BILL No. 455. Be it enacted by the Legislature of the State of Kansas."
    parsed = ep.parse_claimcheck(
        {
            "claims": [
                {"claim": "SB 455 is a Kansas bill", "verdict": "supported",
                 "evidence": "Session of 2020 SENATE BILL No. 455 ... Be it enacted by the Legislature of the State of Kansas"},
                {"claim": "The bill does not require consultation with tribes", "verdict": "supported", "evidence": ""},
                {"claim": "It creates a $2M fund", "verdict": "supported", "evidence": ""},
            ]
        },
        source,
    )
    verdicts = [c["verdict"] for c in parsed["claims"]]
    assert verdicts == ["supported", "supported", "unsupported"]
    assert parsed["claims"][2]["model_verdict"] == "supported"


def test_legiscan_document_type():
    from legiscan_processor import legiscan_document_type

    assert legiscan_document_type({"bill_type": "B", "bill_number": "HR10"}) == "bill"
    assert legiscan_document_type({"bill_type": "JR"}) == "resolution"
    for number, expected in [("HCR033", "resolution"), ("SJM2", "resolution"), ("HR10", "resolution"),
                             ("ACR19", "resolution"), ("SF2208", "bill"), ("LB328", "bill"),
                             ("S4266A", "bill"), ("HB05409", "bill"), ("SR37", "resolution")]:
        assert legiscan_document_type({"bill_number": number}) == expected, number
    assert legiscan_document_type({}) is None


def _claims(*claims, source="The task force shall report annually. 2SSB 5477, Regular Session.", **kw):
    return ep.parse_claimcheck({"claims": list(claims)}, source, **kw)


def test_true_absence_claim_passes_and_found_one_is_contradicted():
    parsed = _claims(
        {"claim": "The bill does not require survivor input", "type": "absence", "verdict": "supported", "evidence": ""},
        {"claim": "No reporting is required", "type": "absence", "verdict": "contradicted", "evidence": "shall report annually"},
    )
    assert [c["verdict"] for c in parsed["claims"]] == ["supported", "contradicted"]
    assert parsed["n_unsupported"] == 1


def test_absence_cannot_be_confirmed_on_a_truncated_document():
    parsed = _claims(
        {"claim": "The bill does not fund training", "type": "absence", "verdict": "supported", "evidence": ""},
        truncated=True,
    )
    assert parsed["claims"][0]["verdict"] == "unsupported"


def test_positive_claim_cannot_skip_the_quote_by_calling_itself_an_absence():
    parsed = _claims({"claim": "The bill creates a $2M fund", "type": "absence", "verdict": "supported", "evidence": ""})
    assert parsed["claims"][0]["type"] == "fact"
    assert parsed["claims"][0]["verdict"] == "unsupported"


def test_opinions_are_recorded_but_not_counted():
    parsed = _claims(
        {"claim": "This is a strong first step", "type": "judgment", "verdict": "opinion", "evidence": ""},
        {"claim": "Requires annual reports", "type": "fact", "verdict": "supported", "evidence": "shall report annually"},
    )
    assert (parsed["n_claims"], parsed["n_opinions"], parsed["n_unsupported"], parsed["precision"]) == (1, 1, 0, 1.0)
    assert ep.parse_claimcheck({"claims": []}, "x")["precision"] == 0.0


def test_evidence_matching_ignores_punctuation_and_accepts_short_numbers():
    source = "SECTION 2. The task force -- shall report, annually. 2SSB 5477."
    assert ep.evidence_anchored("The task force shall report annually", source)
    assert ep.evidence_anchored("2SSB 5477", source)
    assert not ep.evidence_anchored("shall", source)
    assert not ep.evidence_anchored("appropriates five million dollars for county jails", source)


def test_checker_is_shown_the_record_metadata():
    data = {"Bill Number": "HB 5", "Sponsors of the Legislation": "Rep A", "Indigenous Sponsorship": "Rep A (Assiniboine)", "Summary": "draft text"}
    legiscan = {"url": "https://legiscan.com/UT/bill/HB5/2020", "bill_data": data, "compiled": {}}
    meta = ep.record_metadata(legiscan)
    assert "Rep A (Assiniboine)" in meta and "Bill Number: HB 5" in meta and "draft text" not in meta
    assert "Record metadata:" in ep.build_claimcheck_user(legiscan, "text", "", primary_limit=100)[0]
    page = ep.record_metadata({"url": "https://www.justice.gov/x", "bill_data": data})
    assert page == "Indigenous Sponsorship: Rep A (Assiniboine)"


def test_same_executive_order_or_public_law_written_two_ways_is_one_key():
    assert ep.law_or_eo_set([{"name": "Executive Order 14053"}]) == ep.law_or_eo_set(
        [{"name": "Executive Order No. 14053 (2021)"}]
    )
    assert ep.instrument_keys("Executive Order No. 99123") == ep.instrument_keys("EO 99123 (2030)")
    assert ep.instrument_keys("Public Law 999-12") == ep.instrument_keys("Pub. L. 999-12, enacted 2030")


def test_plain_absence_typed_as_fact_is_still_an_absence():
    parsed = _claims({"claim": "The document is not a law or executive order", "type": "fact", "verdict": "supported", "evidence": ""})
    assert (parsed["claims"][0]["type"], parsed["claims"][0]["verdict"]) == ("absence", "supported")


def test_answer_corrections_overlay_only_the_named_gold_answers(tmp_path):
    path = tmp_path / "c.json"
    path.write_text('{"_note": "x", "17": {"gender_inclusive": "Yes"}}')
    items = [
        {"role": "gold", "gold_no": "17", "human": {"gender_inclusive": "No", "mechanisms": "No"}},
        {"role": "gold", "gold_no": "18", "human": {"gender_inclusive": "No"}},
        {"role": "backlog", "gold_no": "17", "human": {"gender_inclusive": "No"}},
    ]
    out = ep.apply_answer_corrections(items, path)
    assert out[0]["human"] == {"gender_inclusive": "Yes", "mechanisms": "No"}
    assert out[1]["human"] == {"gender_inclusive": "No"} and out[2]["human"] == {"gender_inclusive": "No"}
    assert ep.apply_answer_corrections(items, tmp_path / "missing.json") is items



def test_press_release_staff_note_uses_uic_database(monkeypatch):
    import re
    import eval_pipeline as ep

    monkeypatch.setattr(ep, "_STAFF_PATTERNS", [
        (re.compile(r"\bBree\s+(?:[A-Z]\.?\s+)*Black Horse\b"), "Bree Black Horse (Seminole Nation of Oklahoma)"),
    ])
    pr = {"url": "https://www.justice.gov/usao-edwa/pr/x", "bill_data": {}}
    assert "Seminole" in ep.sponsor_note(pr, "AUSA Bree R. Black Horse was sworn in")
    assert ep.sponsor_note(pr, "No one listed here") == ""
    bill = {"url": "https://legiscan.com/OK/bill/HB1/2025", "bill_data": {}}
    assert ep.sponsor_note(bill, "Bree Black Horse") == ""
