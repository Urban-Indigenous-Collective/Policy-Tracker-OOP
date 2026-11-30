"""Regression tests: pros/cons lists must not render duplicate numerals ("1. 1. text")."""

from analysis_schema import ProsConsResult, strip_list_numbering
from analysis_validator import format_numbered_list
from scripts.refresh_pending_validation_warnings import _parse_numbered_list


def test_format_numbered_list_does_not_double_number_llm_items():
    items = ["1. Strengthens coordination", "2. Adds funding"]
    assert format_numbered_list(items) == "1. Strengthens coordination\n2. Adds funding"


def test_format_numbered_list_plain_items_unchanged():
    assert format_numbered_list(["First", "Second"]) == "1. First\n2. Second"


def test_pros_cons_list_input_strips_numbering():
    result = ProsConsResult.model_validate(
        {"uic_pros": ["1. Highlights the crisis", "2. 2. Adds data"], "uic_cons": ["3. Lacks funding"]}
    )
    assert result.uic_pros == ["Highlights the crisis", "Adds data"]
    assert result.uic_cons == ["Lacks funding"]


def test_pros_cons_string_input_strips_numbering():
    result = ProsConsResult.model_validate({"uic_pros": "1. 1. First point\n2. Second point"})
    assert result.uic_pros == ["First point", "Second point"]


def test_parse_numbered_list_strips_repeated_numerals_from_airtable_text():
    text = "1. 1. Highlights the crisis\n2. 2. Identifies gaps in data"
    assert _parse_numbered_list(text) == ["Highlights the crisis", "Identifies gaps in data"]


def test_parse_numbered_list_keeps_decimals_in_body():
    assert _parse_numbered_list("1. Allocates 2.5 million dollars") == ["Allocates 2.5 million dollars"]


def test_strip_list_numbering_keeps_decimal_leading_text():
    assert strip_list_numbering("2.5 million for coordinators") == "2.5 million for coordinators"


def test_round_trip_is_stable_after_fix():
    raw = "1. 1. Mandates training\n2. 2. Requires guidelines"
    once = format_numbered_list(_parse_numbered_list(raw))
    twice = format_numbered_list(_parse_numbered_list(once))
    assert once == twice == "1. Mandates training\n2. Requires guidelines"
