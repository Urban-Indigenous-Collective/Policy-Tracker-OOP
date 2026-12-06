"""UIC 2026-12-05: a parent law's reporting counts for mechanisms only when the document
changes or extends it."""

from constants import MECHANISMS_RUBRIC, PARENT_RULE


def test_rule_is_stated_in_both_places():
    assert "judged on what the document itself requires or changes" in MECHANISMS_RUBRIC
    assert "counts only when the document changes or extends that reporting" in MECHANISMS_RUBRIC
    assert "note the parent's reporting in the explanation" in MECHANISMS_RUBRIC
    assert "Mechanisms for evaluation is judged on what the document itself requires or changes" in PARENT_RULE


def test_continuing_a_body_extends_its_reporting_but_funding_alone_does_not():
    assert "expressly continues a body or its work also extends that body's reporting" in MECHANISMS_RUBRIC
    assert "funding alone does not" in MECHANISMS_RUBRIC


def test_promised_publication_counts_but_citing_a_report_does_not():
    assert "A promised public publication" in MECHANISMS_RUBRIC
    assert "Citing an existing report does not count, but name it in the explanation" in MECHANISMS_RUBRIC
