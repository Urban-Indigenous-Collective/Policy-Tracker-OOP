"""S1: document_type + authorizing_instruments on BillAnalysis, with a 'do not invent'
validator; G7: pros/cons now sees document_type, authorizing_instruments, and bounded
primary/related excerpts so it can judge a document relative to its role.
"""

from analysis_schema import AuthorizingInstrument, BillAnalysis, DocumentType
from analysis_validator import filter_invented_instruments
from bill_analyzer import BillAnalyzer


def _analysis_dict(**overrides):
    data = {
        "summary": "Test.",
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


def test_document_type_normalizes_unknown_to_other():
    analysis = BillAnalysis.model_validate(_analysis_dict(document_type="not a real type"))
    assert analysis.document_type == DocumentType.OTHER


def test_document_type_accepts_known_value():
    analysis = BillAnalysis.model_validate(_analysis_dict(document_type="resource_page"))
    assert analysis.document_type == DocumentType.RESOURCE_PAGE


def test_authorizing_instruments_accepts_dicts_and_bare_strings():
    analysis = BillAnalysis.model_validate(
        _analysis_dict(
            authorizing_instruments=[
                {"name": "HB278", "cite": "NM HB278 (2019)", "relationship": "implements"},
                "EO14053",
            ]
        )
    )
    assert len(analysis.authorizing_instruments) == 2
    assert analysis.authorizing_instruments[0].relationship.value == "implements"
    assert analysis.authorizing_instruments[1].name == "EO14053"
    assert analysis.authorizing_instruments[1].relationship.value == "references"


def test_filter_invented_instruments_drops_ungrounded_keeps_grounded():
    analysis = BillAnalysis.model_validate(
        _analysis_dict(
            authorizing_instruments=[
                {"name": "HB278", "cite": ""},
                {"name": "A Completely Fabricated Statute Of Nowhere", "cite": ""},
            ]
        )
    )
    source = "This page implements HB278's directives."
    warnings = filter_invented_instruments(analysis, source, "")
    names = [inst.name for inst in analysis.authorizing_instruments]
    assert names == ["HB278"]
    assert any("Fabricated" in w for w in warnings)


def test_filter_invented_instruments_checks_related_text_too():
    analysis = BillAnalysis.model_validate(
        _analysis_dict(authorizing_instruments=[{"name": "EO14053", "cite": ""}])
    )
    # Not in the primary text, but present in related context — still grounded.
    warnings = filter_invented_instruments(analysis, "Primary text only.", "Builds on EO14053.")
    assert analysis.authorizing_instruments[0].name == "EO14053"
    assert warnings == []


class _MockLLMProvider:
    model = "mock-model"

    def __init__(self, responses):
        self.responses = list(responses)
        self.calls = 0
        self.user_prompts = []

    def complete_json(self, system, user, schema=None):
        self.user_prompts.append(user)
        result = self.responses[self.calls]
        self.calls += 1
        return result


def test_analyze_bill_merges_registry_instrument_llm_missed():
    provider = _MockLLMProvider(
        [_analysis_dict(summary="Implements Ida's Law appropriations.")]
    )
    analyzer = BillAnalyzer(provider, cache_dir="/tmp/policy-tracker-test-cache")
    analyzer.cache_enabled = False

    analysis, _ = analyzer.analyze_bill(
        "An Act requiring implementation of Ida's Law; appropriating funds.",
        "",
    )

    names = [inst.name for inst in analysis.authorizing_instruments]
    assert "Ida's Law" in names
    idas = next(inst for inst in analysis.authorizing_instruments if inst.name == "Ida's Law")
    assert idas.relationship.value == "implements"
    assert idas.found_in.value == "primary"


def test_pros_and_cons_prompt_includes_document_type_and_excerpt():
    analysis = BillAnalysis.model_validate(
        _analysis_dict(
            summary="Implements HB278.",
            document_type="resource_page",
            authorizing_instruments=[{"name": "HB278", "relationship": "implements"}],
        )
    )
    provider = _MockLLMProvider([{"uic_pros": ["A pro."], "uic_cons": ["A con."]}])
    analyzer = BillAnalyzer(provider, cache_dir="/tmp/policy-tracker-test-cache")
    analyzer.cache_enabled = False

    analyzer.pros_and_cons(
        analysis,
        "",
        bill_text="This resources page implements HB278's directory requirement.",
        related_context="HB278 created the task force.",
    )

    sent = provider.user_prompts[0]
    assert "resource_page" in sent
    assert "HB278" in sent
    assert "implements HB278's directory requirement" in sent
    assert "HB278 created the task force" in sent


def test_instrument_kind_normalizes_and_defaults_to_cited():
    analysis = BillAnalysis.model_validate(
        _analysis_dict(
            authorizing_instruments=[
                {"name": "EO 14053", "kind": "executive order"},
                {"name": "MMIP Initiative", "kind": "administrative"},
                {"name": "Something", "kind": "nonsense"},
            ]
        )
    )
    kinds = [inst.kind.value for inst in analysis.authorizing_instruments]
    assert kinds == ["law_or_eo", "administrative", "cited"]


def test_authorizing_instruments_accepts_split_by_kind_shape():
    analysis = BillAnalysis.model_validate(
        _analysis_dict(
            authorizing_instruments={
                "law_or_eo": [{"name": "Ida's Law", "cite": "74 O.S. §150.12A-1"}],
                "other": ["2022 State Response Plan"],
            }
        )
    )
    by_name = {inst.name: inst.kind.value for inst in analysis.authorizing_instruments}
    assert by_name == {"Ida's Law": "law_or_eo", "2022 State Response Plan": "cited"}


def test_merged_registry_instrument_is_law_or_eo_only_when_carried_out():
    implementing = _MockLLMProvider([_analysis_dict()])
    analyzer = BillAnalyzer(implementing, cache_dir="/tmp/policy-tracker-test-cache")
    analyzer.cache_enabled = False
    analysis, _ = analyzer.analyze_bill("Appropriations to implement Ida's Law.", "")
    idas = next(i for i in analysis.authorizing_instruments if i.name == "Ida's Law")
    assert idas.kind.value == "law_or_eo"

    mentioning = _MockLLMProvider([_analysis_dict()])
    analyzer = BillAnalyzer(mentioning, cache_dir="/tmp/policy-tracker-test-cache")
    analyzer.cache_enabled = False
    analysis, _ = analyzer.analyze_bill("A day of remembrance consistent with Ida's Law.", "")
    idas = next(i for i in analysis.authorizing_instruments if i.name == "Ida's Law")
    assert idas.kind.value == "cited"
