"""'Indigenous Representation Required?' is answered Yes, No or Somewhat, or left blank when never assessed."""

from __future__ import annotations

import eval_pipeline as ep
from airtable_coercion import coerce_bill_fields
from analysis_schema import BillAnalysis
from approval_sync import _coerce_live_selects
from public_api.serialize import record_to_bill_dto
from tests.test_uic_rubrics import _run

FIELD = "Indigenous Representation Required?"
TEXT = "Indigenous Representation Required"


def test_drafted_answer_reaches_the_analysis():
    analysis, warnings, _ = _run(
        indigenous_representation_eval="Yes",
        indigenous_representation_expl="one representative of a Tribe",
    )
    assert analysis.indigenous_representation_eval.value == "Yes"
    assert not any("indigenous_representation" in w for w in warnings)


def test_skipped_answer_is_blank_and_flagged_never_no():
    analysis, warnings, _ = _run()
    assert analysis.indigenous_representation_eval is None
    assert "indigenous_representation: not answered; left blank" in warnings


def test_somewhat_means_possible_but_not_guaranteed():
    assert BillAnalysis.normalize_representation("Somewhat").value == "Somewhat"
    assert coerce_bill_fields({FIELD: "somewhat"})[FIELD] == "Somewhat"
    assert _coerce_live_selects({FIELD: "Somewhat"})[FIELD] == "Somewhat"
    analysis, _, _ = _run(
        indigenous_representation_eval="Somewhat",
        indigenous_representation_expl="Indigenous applicants are only preferred.",
    )
    assert analysis.indigenous_representation_expl == "Indigenous applicants are only preferred."


def test_unassessed_records_are_not_written_to_airtable():
    assert FIELD not in coerce_bill_fields({"Name": "x"})
    assert TEXT not in coerce_bill_fields({"Name": "x", TEXT: ""})
    assert FIELD not in _coerce_live_selects({FIELD: ""})
    assert coerce_bill_fields({FIELD: "yes"})[FIELD] == "Yes"
    assert coerce_bill_fields({FIELD: "no"})[FIELD] == "No"


def test_public_data_shows_blank_until_answered():
    dto = record_to_bill_dto({"id": "rec1", "fields": {"Name": "x"}})
    assert not dto["indigenousRepresentationRequired"]
    dto = record_to_bill_dto({"id": "rec1", "fields": {"Name": "x", FIELD: "Yes"}})
    assert dto["indigenousRepresentationRequired"] == "Yes"


def test_it_is_scored_and_compared_like_the_other_questions():
    assert ep.EVAL_FIELDS["indigenous_representation"] == FIELD
    assert "indigenous_representation" in ep.REDERIVE_SCHEMA
    assert "indigenous_representation" in ep.AGREEMENT_FIELDS
    assert ep.human_answers({})["indigenous_representation"] is None
