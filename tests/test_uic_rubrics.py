"""UIC's confirmed rules for the five questions are in every prompt, and the sponsor
floor and parent-law evidence behave as agreed (2026-12-01)."""

import eval_pipeline as ep
from bill_analyzer import ANALYSIS_SYSTEM, BillAnalyzer
from constants import (
    CATEGORY_RUBRIC,
    CENTERING_RUBRIC,
    MECHANISMS_RUBRIC,
    PARENT_RULE,
    PREVENTION_RUBRIC,
    REPRESENTATION_RUBRIC,
    SUMMARY_RULE,
    SURVIVOR_RUBRIC,
)
from tests.test_mmiwr_related_context import _MockLLMProvider, _analysis_payload

BILL = "Section 1. The department shall study missing person response in this state."


def _run(sponsors="", related="", **payload):
    provider = _MockLLMProvider([_analysis_payload(**payload)] * 3)
    analyzer = BillAnalyzer(provider, cache_dir="/tmp/policy-tracker-test-cache")
    analyzer.cache_enabled = False
    analysis, warnings = analyzer.analyze_bill(BILL, sponsors, related_context=related)
    return analysis, warnings, provider


def test_every_rule_is_in_the_drafting_and_recheck_prompts():
    for rule in (CENTERING_RUBRIC, SURVIVOR_RUBRIC, REPRESENTATION_RUBRIC, MECHANISMS_RUBRIC, PREVENTION_RUBRIC, PARENT_RULE, CATEGORY_RUBRIC, SUMMARY_RULE):
        assert rule in ANALYSIS_SYSTEM
        assert rule in ep.REDERIVE_SYSTEM


def test_indigenous_sponsor_alone_is_somewhat_not_no():
    analysis, warnings, _ = _run(sponsors="Rep Ruth Buffalo (D) (Mandan, Hidatsa, and Arikara Nation)")
    assert analysis.centering_indigenous_voices_eval.value == "Somewhat"
    assert "Ruth Buffalo" in analysis.centering_indigenous_voices_expl
    assert any("Indigenous sponsor" in w for w in warnings)


def test_no_sponsor_stays_no_and_real_consultation_is_not_overwritten():
    analysis, _, _ = _run(sponsors="")
    assert analysis.centering_indigenous_voices_eval.value == "No"
    analysis, _, _ = _run(
        sponsors="Rep A (Navajo)",
        centering_indigenous_voices_eval="Yes",
        centering_indigenous_voices_expl="Requires consultation with Tribes.",
    )
    assert analysis.centering_indigenous_voices_eval.value == "Yes"


def test_parent_law_quote_is_accepted_as_evidence_for_a_child_bill():
    parent = "The director shall submit an annual report on the task force to the legislature each January."
    analysis, warnings, _ = _run(
        related=parent,
        mechanisms_eval="Yes",
        mechanisms_expl=["submit an annual report on the task force to the legislature each January"],
    )
    assert analysis.mechanisms_eval.value == "Yes"
    assert not any("mechanisms_expl" in w and "not found" in w for w in warnings)


def test_invented_quote_is_still_rejected():
    analysis, _, _ = _run(
        related="The director convenes the task force.",
        mechanisms_eval="Yes",
        mechanisms_expl=["an independent auditor shall review every grant"],
    )
    assert analysis.mechanisms_eval.value == "No" and analysis.mechanisms_expl == []


def test_recheck_is_told_who_sponsored_the_record():
    user, _ = ep.build_rederive_user("text", "", primary_limit=1000, sponsors="Rep A (Navajo)")
    assert "Indigenous sponsors: Rep A (Navajo)" in user
    user, _ = ep.build_rederive_user("text", "", primary_limit=1000)
    assert "None identified" in user
    assert ep.sponsor_note({"bill_data": {"Indigenous Sponsorship": " Rep A "}}) == "Rep A"


def test_law_enforcement_categories_follow_uic_definitions():
    assert "BIA police, who answer to the federal government" in CATEGORY_RUBRIC
    assert "sovereign Tribal nations" in CATEGORY_RUBRIC


def test_gender_somewhat_means_mmiw_language_that_extends_past_women():
    from constants import GENDER_RUBRIC

    assert "Somewhat when it uses MMIW or women-only language but its text or content extends past women" in GENDER_RUBRIC.replace("\n", " ")


def test_pros_cons_prompt_weighs_impact_and_credits_the_parent_law():
    from bill_analyzer import PROS_CONS_SYSTEM

    assert "efficacy and impact" in PROS_CONS_SYSTEM and "Savanna's Act" in PROS_CONS_SYSTEM


def test_pros_cons_with_internal_field_names_are_flagged():
    from analysis_validator import validate_pros_cons

    _, warnings = validate_pros_cons({"uic_pros": ["Funds training."], "uic_cons": ["The gender_inclusive_eval is No."]})
    assert warnings and "internal field name" in warnings[0]
    assert validate_pros_cons({"uic_pros": ["Funds training."], "uic_cons": ["No survivor input."]})[1] == []



def test_somewhat_must_say_why():
    reason = "Only four of the seven listed member types are required, so the survivor seat is optional."
    analysis, warnings, provider = _run(survivor_relative_input_eval="Somewhat", survivor_relative_input_expl=reason)
    assert analysis.survivor_relative_input_expl == reason
    assert not any("without a reason" in w for w in warnings)
    _, warnings, _ = _run(survivor_relative_input_eval="Somewhat", survivor_relative_input_expl="Somewhat")
    assert "survivor_relative_input: Somewhat without a reason" in warnings
