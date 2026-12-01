"""S2: parent-requirement compliance check. A registry requirement is only ever
checked once its ``quote`` is confirmed (``verify_quote: false``) — inventing a
verbatim parent-law quote the registry itself hasn't confirmed would violate the
project's "do not invent" rule. The real ``data/instruments.json`` has every
requirement flagged ``verify_quote: true`` today, so this uses a throwaway fixture
registry to exercise the mechanism.
"""

from __future__ import annotations

import json

import pytest

import instruments
from analysis_schema import BillAnalysis
from analysis_validator import compute_parent_requirement_findings

FIXTURE_REGISTRY = [
    {
        "id": "fixture-law",
        "name": "Fixture Law",
        "short_label": "Fixture Law",
        "aliases": ["Fixture Law"],
        "jurisdiction": "XX",
        "type": "law",
        "kind": "law_or_eo",
        "cite": "XX Fixture Law",
        "status": "enacted",
        "established": "A fixture law for testing.",
        "requirements": [
            {
                "summary": "Must submit an annual report.",
                "quote": "shall submit an annual report to the legislature",
                "verify_quote": False,
                "kind": "reporting",
                "due": None,
            },
            {
                "summary": "Unconfirmed requirement, must be skipped.",
                "quote": "shall do some other unverified thing",
                "verify_quote": True,
                "kind": "other",
                "due": None,
            },
        ],
        "parents": [],
        "source_url": "https://example.gov/fixture-law",
        "confirmed": False,
    }
]


def _fixture_registry_path(tmp_path):
    path = tmp_path / "instruments.json"
    path.write_text(json.dumps(FIXTURE_REGISTRY))
    return path


@pytest.fixture
def fixture_registry(monkeypatch, tmp_path):
    path = _fixture_registry_path(tmp_path)
    monkeypatch.setattr(instruments, "DEFAULT_REGISTRY_PATH", path)
    instruments.reset_instrument_registry_cache()
    yield
    # Clear only; the real path is restored by monkeypatch's own teardown, which
    # runs after this fixture's teardown, so the next test's lazy reload picks it up.
    instruments.reset_instrument_registry_cache()


def _analysis(**overrides):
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
        "authorizing_instruments": [{"name": "Fixture Law", "kind": "law_or_eo"}],
    }
    data.update(overrides)
    return BillAnalysis.model_validate(data)


def test_unconfirmed_requirement_is_skipped_entirely(fixture_registry):
    analysis = _analysis()
    compute_parent_requirement_findings(analysis, "No reporting text here.", "")
    kinds_checked = [f.requirement_quote for f in analysis.parent_requirement_findings]
    assert "shall do some other unverified thing" not in kinds_checked


def test_confirmed_requirement_status_not_identified(fixture_registry):
    analysis = _analysis()
    warnings = compute_parent_requirement_findings(
        analysis, "This document has nothing about reporting.", ""
    )
    assert len(analysis.parent_requirement_findings) == 1
    finding = analysis.parent_requirement_findings[0]
    assert finding.instrument == "Fixture Law"
    assert finding.status.value == "not_identified"
    assert finding.evidence_quote == ""
    assert any("not identified" in w for w in warnings)


def test_confirmed_requirement_status_met_when_evidenced(fixture_registry):
    analysis = _analysis()
    child_text = "The agency shall submit an annual report to the legislature each January."
    compute_parent_requirement_findings(analysis, child_text, "")
    finding = analysis.parent_requirement_findings[0]
    assert finding.status.value == "met"
    assert finding.evidence_quote == "shall submit an annual report to the legislature"


def test_no_findings_when_instrument_not_in_registry(fixture_registry):
    analysis = _analysis(authorizing_instruments=[{"name": "Some Other Law"}])
    compute_parent_requirement_findings(analysis, "text", "")
    assert analysis.parent_requirement_findings == []


def test_no_findings_when_instrument_is_not_law_or_eo(fixture_registry):
    # §1b: an initiative, plan or memorial is context, never a compliance target.
    analysis = _analysis(authorizing_instruments=[{"name": "Fixture Law", "kind": "plan"}])
    compute_parent_requirement_findings(analysis, "nothing about reporting", "")
    assert analysis.parent_requirement_findings == []


def test_no_findings_when_registry_entry_is_not_law_or_eo(monkeypatch, tmp_path):
    entry = dict(FIXTURE_REGISTRY[0], kind="administrative")
    path = tmp_path / "instruments.json"
    path.write_text(json.dumps([entry]))
    monkeypatch.setattr(instruments, "DEFAULT_REGISTRY_PATH", path)
    instruments.reset_instrument_registry_cache()
    try:
        analysis = _analysis()
        compute_parent_requirement_findings(analysis, "nothing about reporting", "")
        assert analysis.parent_requirement_findings == []
    finally:
        instruments.reset_instrument_registry_cache()
