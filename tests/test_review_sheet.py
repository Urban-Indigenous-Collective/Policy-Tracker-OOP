import csv

import review_sheet as rs


def _item(rid, doc_type="bill", **kw):
    return {"record_id": rid, "role": "backlog", "doc_type": doc_type, "state": "MN", "title": "T " + rid, "url": "http://x/" + rid, **kw}


def test_selection_keeps_only_pending_bills_and_resolutions():
    rows = [
        {"record_id": "a", "document_type": "bill", "priority": "P1 family exemplar", "order": "1", "similar_records_in_family": "3"},
        {"record_id": "b", "document_type": "press_release", "priority": "P1", "order": "2"},
        {"record_id": "c", "document_type": "resolution", "priority": "P3", "order": "5"},
        {"record_id": "d", "document_type": "bill", "priority": "P2", "order": "3"},
        {"record_id": "z", "document_type": "bill", "priority": "P2", "order": "4"},
    ]
    source = [_item("a"), _item("b", "press_release"), _item("c", "resolution"), _item("d")]
    got = rs.select_review_items(rows, source, still_pending={"a", "b", "c", "z"})
    assert [i["record_id"] for i in got] == ["a", "c"]
    assert got[0]["family_similar"] == "3" and got[0]["review_priority"].startswith("P1")


def test_rows_show_answer_quote_and_what_changed(tmp_path):
    item = _item("a", review_priority="P1", review_order="1", family_similar="2")
    compiled = {
        "gender_inclusive_eval": "Yes", "gender_inclusive_expl": "Uses people framing.",
        "mechanisms_eval": "Yes", "mechanisms_expl": ["shall report annually", "to the legislature"],
        "prevention_efforts_eval": "No", "prevention_efforts_expl": [],
        "centering_indigenous_voices_eval": "Somewhat", "centering_indigenous_voices_expl": "Sponsored by Rep A.",
        "survivor_relative_input_eval": "No", "survivor_relative_input_expl": "No",
        "categories_eval": "Taskforce, Data Collection", "chat_summary": "It does X.",
        "uic_pros": "1. Good", "uic_cons": "1. Bad", "validation_warnings": "",
        "authorizing_instruments": [
            {"name": "Ida's Law", "cite": "OK SB172", "kind": "law_or_eo"},
            {"name": "A plan", "cite": "", "kind": "plan"},
        ],
    }
    staged = {"a": {"status": "ok", "compiled": compiled, "bill_data": {"Bill Number": "HB 5"}}}
    old = {"a": {"gender_inclusive": "No", "mechanisms": "Yes", "prevention_efforts": "No"}}
    rows = rs.build_review_rows([item, _item("b", review_priority="P2", review_order="2")], staged, old, {"a": "https://airtable.com/x/y/a"})
    first, second = rows
    assert first["Gender inclusive language: proposed"] == "Yes"
    assert first["Mechanisms for evaluation: why"] == "shall report annually | to the legislature"
    assert first["Survivor / relative input: why"] == ""
    assert first["Changed from the draft now in Airtable"] == "Gender inclusive language (No -> Yes)"
    assert first["Parent law or order"] == "Ida's Law OK SB172"
    assert first["Airtable link"].endswith("/a") and first["Bill"] == "HB 5"
    assert "Draft failed" in second["Notes"]

    out = tmp_path / "sheet.csv"
    rs.write_csv(rows, out)
    header = next(csv.reader(open(out, encoding="utf-8-sig")))
    assert header[:5] == ["Priority", "Type", "State", "Bill", "Title"]
    assert header.index("All five answers OK? (Y/N)") < header.index("Gender inclusive language: proposed")
