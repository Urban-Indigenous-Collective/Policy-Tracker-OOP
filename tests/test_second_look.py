"""The second look: representation asked on its own, quotes first; disagreement holds."""

from __future__ import annotations

import eval_pipeline as ep
import review_sheet as rs

SOURCE = "Members shall be representative of the communities experiencing this crisis."


def _staged(answer):
    return {"record_id": "r", "status": "ok", "compiled": {"indigenous_representation_eval": answer}}


def _look(answer, **kw):
    return {"status": "ok", "second_look": {"answer": answer, **kw}}


def test_prompt_carries_the_rubric_and_both_texts():
    assert ep.REPRESENTATION_RUBRIC in ep.SECOND_LOOK_SYSTEM
    user, cut = ep.build_second_look_user("the bill", "")
    assert "the bill" in user and "(none)" in user and not cut
    assert ep.build_second_look_user("x" * 20, "", primary_limit=10)[1]


def test_only_quotes_found_in_the_text_are_kept():
    parsed = ep.parse_second_look(
        {"answer": "somewhat", "phrases": ["representative of the communities experiencing this crisis", "two seats for the Ute Tribe"]},
        SOURCE,
    )
    assert parsed["answer"] == "Somewhat"
    assert parsed["quotes"] == ["representative of the communities experiencing this crisis"]
    assert parsed["unverified_quotes"] == 1


def test_agreement_passes_and_disagreement_or_absence_holds():
    assert ep.second_look_hold_reason(_staged("No"), _look("No")) == ""
    assert "draft No, second look Somewhat" in ep.second_look_hold_reason(_staged("No"), _look("Somewhat"))
    assert ep.second_look_hold_reason(_staged("No"), None).startswith("no second look")
    assert ep.second_look_hold_reason(_staged("No"), {"status": "error"}).startswith("no second look")
    assert ep.second_look_hold_reason(_staged("No"), _look(None)).startswith("no second look")
    assert ep.second_look_hold_reason(_staged(""), None) == ""


def test_review_sheet_shows_the_suggestion_and_quotes():
    item = {"record_id": "r", "doc_type": "bill", "state": "OH", "title": "t", "url": "u", "review_order": "1"}
    rows = rs.build_review_rows([item], {"r": _staged("No")}, {}, {}, {"r": _look("Somewhat", quotes=["a quote"], unverified_quotes=1)})
    label = "Indigenous representation required"
    assert rows[0][f"{label}: second look"] == "Somewhat"
    assert rows[0][f"{label}: second look quotes"].startswith("a quote (1 quote(s) not found")
    assert "second look disagrees" in rows[0][f"{label}: needs your decision"]
