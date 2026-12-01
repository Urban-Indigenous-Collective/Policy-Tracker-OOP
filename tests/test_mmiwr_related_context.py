"""G8: the MMIWR gender-inclusive auto-upgrade must look only at the primary document.

Before the fix, ``analyze_bill`` called ``apply_mmiwr_gender_inclusive_fix`` with both
the primary text *and* Related context. Combined with G2 (justice.gov ancestry
fetch), an MMIWR headline on an unrelated USAO listing page swept into Related
context could flip an unrelated child record's gender_inclusive_eval to Yes.
"""

from bill_analyzer import BillAnalyzer

UNRELATED_BILL_TEXT = (
    "Section 1. Designates May 5 as a day of awareness for missing persons generally. "
    "No gender-specific language is used anywhere in this proclamation."
)

MMIWR_RELATED_CONTEXT = (
    "U.S. Attorney's Office — recent releases. Missing and Murdered Indigenous Women "
    "and Relatives (MMIWR) Task Force Announces New Coordinator. Other unrelated "
    "headlines follow on this listing page."
)


class _MockLLMProvider:
    model = "mock-model"

    def __init__(self, responses):
        self.responses = list(responses)
        self.calls = 0

    def complete_json(self, system, user, schema=None):
        result = self.responses[self.calls]
        self.calls += 1
        return result


def _analysis_payload(**overrides):
    data = {
        "summary": "Test summary.",
        "gender_inclusive_eval": "No",
        "gender_inclusive_expl": "No",
        "mechanisms_eval": "No",
        "mechanisms_expl": [],
        "prevention_efforts_eval": "No",
        "prevention_efforts_expl": [],
        "centering_indigenous_voices_eval": "No",
        "centering_indigenous_voices_expl": "No",
        "survivor_relative_input_eval": "No",
        "survivor_relative_input_expl": "No",
        "categories": [],
    }
    data.update(overrides)
    return data


def test_mmiwr_in_related_context_only_does_not_flip_eval():
    provider = _MockLLMProvider([_analysis_payload()])
    analyzer = BillAnalyzer(provider, cache_dir="/tmp/policy-tracker-test-cache")
    analyzer.cache_enabled = False

    analysis, warnings = analyzer.analyze_bill(
        UNRELATED_BILL_TEXT,
        "",
        related_context=MMIWR_RELATED_CONTEXT,
    )

    assert analysis.gender_inclusive_eval.value == "No"
    assert "related" in analysis.gender_inclusive_expl.lower()
    assert any("not upgraded" in w for w in warnings)


def test_mmiwr_in_primary_text_still_upgrades_eval():
    provider = _MockLLMProvider([_analysis_payload()])
    analyzer = BillAnalyzer(provider, cache_dir="/tmp/policy-tracker-test-cache")
    analyzer.cache_enabled = False

    primary_text = (
        "Section 1. Establishes the Missing and Murdered Indigenous Women and "
        "Relatives (MMIWR) Task Force."
    )
    analysis, warnings = analyzer.analyze_bill(
        primary_text,
        "",
        related_context=MMIWR_RELATED_CONTEXT,
    )

    assert analysis.gender_inclusive_eval.value == "Yes"
    assert "Women and Relatives" in analysis.gender_inclusive_expl
