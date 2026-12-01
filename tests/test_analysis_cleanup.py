"""Regression tests from the NM MMIWR State Response Plan record (Pending, Nov 2026).

That record shipped with: a 'cleared' Last Update that came back as the discovery
date, eval=No beside long quote lists, PDF-wrapped/heading/duplicate quotes, and
pros/cons/summary that contradicted the Yes/No evals.
"""

from analysis_schema import BillAnalysis, ProsConsResult
from analysis_validator import (
    clean_quote_list,
    collapse_whitespace,
    find_narrative_conflicts,
    format_numbered_list,
    is_heading_only,
    validate_bill_analysis,
)
from airtable_coercion import coerce_bill_fields
from bill_analyzer import _apply_eval_expl_fixes_enabled, _validate_analysis_with_fixes
from content_guard import check_record_consistency
from discovery.status_refresh import diff_status_fields

MMIP_DOC = (
    "Missing and Murdered Indigenous Women and Relatives State Response Plan. "
    "The Task Force shall develop a framework for the State Response Plan and present "
    "proposed legislation to the appropriate legislative interim committees. "
    "Missing and murdered Indigenous women and relatives across tribal communities. "
) * 3


def _analysis(**overrides):
    data = {
        "summary": "Test.",
        "gender_inclusive_eval": "Yes",
        "gender_inclusive_expl": "Uses Relatives language.",
        "mechanisms_eval": "No",
        "mechanisms_expl": [],
        "prevention_efforts_eval": "No",
        "prevention_efforts_expl": [],
        "centering_indigenous_voices_eval": "No",
        "centering_indigenous_voices_expl": "No",
        "survivor_relative_input_eval": "No",
        "survivor_relative_input_expl": "No",
        "categories": ["Taskforce"],
    }
    data.update(overrides)
    return data


# --- 1. Last Update stays cleared --------------------------------------------


def test_cleared_last_update_is_not_refilled_with_today():
    record = {
        "Name": "Missing and Murdered Indigenous Women and Relatives State Response Plan",
        "Bill Number": "",
        "Last Update": "2026-11-12",
        "Bill Text": "https://www.iad.nm.gov/wp-content/uploads/2022/06/plan.pdf",
    }
    result = check_record_consistency(record, MMIP_DOC, source="State Site")
    assert any("Last Update" in w and "cleared" in w for w in result.warnings)
    assert "Last Update" not in coerce_bill_fields(record)


def test_status_refresh_does_not_blank_existing_last_update():
    current = {
        "Status": "Pending",
        "Progression": "Introduced",
        "Chamber": "Senate",
        "Chamber Details": "same",
        "Last Update": "2026-02-01",
    }
    fresh = dict(current, **{"Last Update": ""})
    updates, changes = diff_status_fields(current, fresh)
    assert "Last Update" not in updates
    assert changes == []


# --- 2. Safe eval/expl fixes on by default for new analyses -------------------


def test_eval_expl_fixes_default_on(monkeypatch):
    monkeypatch.delenv("ANALYSIS_APPLY_EVAL_EXPL_FIXES", raising=False)
    assert _apply_eval_expl_fixes_enabled()
    monkeypatch.setenv("ANALYSIS_APPLY_EVAL_EXPL_FIXES", "false")
    assert not _apply_eval_expl_fixes_enabled()


def test_binding_quote_flips_mechanisms_eval_to_yes(monkeypatch):
    monkeypatch.delenv("ANALYSIS_APPLY_EVAL_EXPL_FIXES", raising=False)
    quote = (
        "The Task Force shall develop a framework for the State Response Plan and present "
        "proposed legislation to the appropriate legislative interim committees."
    )
    analysis, warnings = _validate_analysis_with_fixes(
        _analysis(mechanisms_expl=[quote]), MMIP_DOC
    )
    assert analysis.mechanisms_eval.value == "Yes"
    assert any(w.startswith("eval_expl_fix: mechanisms: flipped eval to Yes") for w in warnings)
    assert not any("mechanisms_expl provided but" in w for w in warnings)


def test_fixes_can_be_disabled(monkeypatch):
    monkeypatch.setenv("ANALYSIS_APPLY_EVAL_EXPL_FIXES", "false")
    quote = "The Task Force shall develop a framework for the State Response Plan"
    analysis, warnings = _validate_analysis_with_fixes(
        _analysis(mechanisms_expl=[quote]), MMIP_DOC
    )
    assert analysis.mechanisms_eval.value == "No"
    assert any("mechanisms_expl provided but" in w for w in warnings)


# --- 3. Quote list cleanup ----------------------------------------------------


def test_heading_detection():
    assert is_heading_only(
        "OBJECTIVE 2 \nDevelop Community Outreach, Education, and Prevention Strategies, "
        "\nCommunity Impact Subcommittee"
    )
    assert is_heading_only("Community Impact Subcommittee")
    assert not is_heading_only("Establish a permanent MMIWR office with a standing cold case review team.")
    assert not is_heading_only("3b. Educate youth pre-k-12 about MMIWR, emphasizing prevention")


def test_clean_quote_list_drops_headings_and_duplicates_keeps_elaborations():
    quotes = [
        "OBJECTIVE 2 \nDevelop Community Outreach, Education, and Prevention Strategies, "
        "\nCommunity Impact Subcommittee",
        "2g.1) Revise training standards for NM Law \nEnforcement in collaboration with the "
        "MMIWR Task \nForce and the NMAG Human Trafficking Task Force.",
        "2g 2) Establish a cross-sector statewide training \nbureau around MMIWR and related "
        "issues to \nstrengthen victims’ services.",
        "The MMIWR Task Force recommends revising training standards for NM Law Enforcement in "
        "collaboration with \nthe MMIWR Task Force and the NMAG Human Trafficking Task Force as "
        "a long term and primary priority.",
        "Establishing a cross-sector statewide training bureau around MMIWR and related issues "
        "to strengthen victims’ services has many benefits including strengthening public "
        "awareness, building systems capacity, increasing cross-systems coordination.",
    ]
    cleaned, notes = clean_quote_list(quotes)
    assert len(cleaned) == 3
    assert all("\n" not in q for q in cleaned)
    assert cleaned[0].startswith("2g.1) Revise training standards for NM Law Enforcement")
    assert cleaned[2].startswith("Establishing a cross-sector")  # rationale kept
    assert any("heading" in n for n in notes)
    assert any("duplicate" in n for n in notes)


def test_contained_duplicate_keeps_longer_text():
    cleaned, _ = clean_quote_list(
        ["Establish a permanent MMIWR office", "Establish a permanent MMIWR office with a standing cold case review team."]
    )
    assert cleaned == ["Establish a permanent MMIWR office with a standing cold case review team."]


def test_format_numbered_list_has_one_line_per_item():
    out = format_numbered_list(["First line \nwraps here", "Second"])
    assert out == "1. First line wraps here\n2. Second"
    assert collapse_whitespace(" a \n\n b ") == "a b"


def test_validate_bill_analysis_cleans_quote_lists():
    quote = "The Task Force shall develop a framework for the State Response Plan"
    analysis, _ = validate_bill_analysis(
        _analysis(
            mechanisms_eval="Yes",
            mechanisms_expl=["Community Impact Subcommittee", quote, quote.replace(" ", "\n", 3)],
        ),
        MMIP_DOC,
    )
    assert len(analysis.mechanisms_expl) == 1


# --- 4. Narrative vs eval conflicts -------------------------------------------


def test_narrative_conflicts_from_nm_record():
    analysis = BillAnalysis.model_validate(
        _analysis(
            summary=(
                "The plan emphasizes prevention. It centers Indigenous voices by including family "
                "members and survivors in the Task Force."
            )
        )
    )
    pros_cons = ProsConsResult.model_validate(
        {
            "uic_pros": [
                "Centers Indigenous voices by including family members and survivors in the Task Force structure.",
                "Creates mechanisms for improved coordination.",
            ],
            "uic_cons": [
                "The evaluation indicates the plan is not gender-inclusive, potentially overlooking Two-Spirit individuals.",
                "Provides counseling services to survivors including families.",
            ],
        }
    )
    warnings = find_narrative_conflicts(analysis, pros_cons)
    assert "narrative_conflict: UIC Cons #1 says not gender-inclusive, but Gender Inclusive Language? is Yes" in warnings
    assert any("UIC Pros #1 claims centering Indigenous voices" in w for w in warnings)
    assert any("Summary claims survivor/relative input" in w for w in warnings)
    assert not any("UIC Cons #2" in w or "UIC Pros #2" in w for w in warnings)


def test_no_conflict_when_narrative_agrees_or_eval_somewhat():
    analysis = BillAnalysis.model_validate(
        _analysis(
            gender_inclusive_eval="Somewhat",
            gender_inclusive_expl="Somewhat",
            centering_indigenous_voices_eval="Yes",
            centering_indigenous_voices_expl="Native-led task force.",
        )
    )
    pros_cons = ProsConsResult.model_validate(
        {
            "uic_pros": ["Centers Indigenous voices through a Native-led task force."],
            "uic_cons": ["The plan is not fully gender-inclusive."],
        }
    )
    assert find_narrative_conflicts(analysis, pros_cons) == []
